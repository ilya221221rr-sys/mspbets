"""
extras/webauth.py — 🌐 вход на САЙТЕ MSPBETS (в браузере, без Telegram Mini App).

Способы входа:
  * через Telegram — подтверждение в боте: сайт даёт ссылку t.me/<бот>?start=login_<код>, бот спрашивает «Это вы?»,
    после «✅ Да» сайт получает сессию. Тот же аккаунт, баланс и уровень, что в приложении. Без настройки домена.
    Дополнительно — официальный виджет «Войти через Telegram» (WEB_TG_WIDGET=1; нужен /setdomain у BotFather);
  * почта + пароль — регистрация нового аккаунта на сайте (свой id из диапазона WEB_UID_BASE…, не пересекается
    с id Telegram) или вход по почте, привязанной к Telegram-аккаунту (привязка — в профиле внутри приложения).

Сессия — подписанный токен на 30 дней (HMAC от секрета WEB_SECRET или от токена бота). Сайт передаёт его в том же
заголовке, что и Mini App (X-Telegram-Init-Data: «web1.<токен>»), поэтому ВСЕ существующие эндпоинты работают без
изменений: проверка подписи подменяется в extras.setup (ctx.validate) и одной строкой в app.current_user.
Смена/сброс пароля увеличивает версию сессий — старые токены перестают действовать.

Восстановление пароля — код в бота (только для почты, привязанной к Telegram: почтовой рассылки у нас нет).
Защита: лимиты попыток по IP, пароль — scrypt с солью, ответы не раскрывают, есть ли такая почта.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response

from . import core
from .core import all_, db, now_iso, one

log = logging.getLogger("mspbets.webauth")
router = APIRouter(prefix="/api/v2/web")
root_router = APIRouter()

PREFIX = "web1."
TTL = int(os.getenv("WEB_SESSION_DAYS", "30")) * 86400
WEB_UID_BASE = 8_000_000_000_000_000        # id аккаунтов сайта: выше любых id Telegram (≤ 2^52), ниже 2^53 (точно в JS)
LOGIN_TTL = 300                              # ссылка «войти через Telegram» действует 5 минут
RESET_TTL = 900                              # код сброса пароля — 15 минут
WIDGET = os.getenv("WEB_TG_WIDGET", "0") in ("1", "true", "on")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
VER_TTL = 60

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS web_accounts (
        user_id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, pass_hash TEXT NOT NULL, ver INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, last_login TEXT)""",
]

_lock = threading.Lock()
_logins = {}      # код входа → {"t", "user" | None, "denied"}
_resets = {}      # почта → {"t", "code", "uid", "tries"}
_hits = {}        # (действие, ключ) → [моменты попыток]
_ver = {}         # uid → (версия сессий, когда прочитали)


# ------------------------------- секрет и токены -------------------------------
def _secret():
    s = os.getenv("WEB_SECRET") or ""
    if not s:
        s = "web:" + (os.getenv("BOT_TOKEN") or "")
    return hashlib.sha256(s.encode()).digest()


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user, ver=0, now=None):
    """Токен сессии: имя и ник внутри — app.ensure_user обновляет их в users на каждом запросе."""
    body = {"i": int(user["id"]), "n": (user.get("first_name") or "Игрок")[:64], "u": user.get("username") or None,
            "v": int(ver), "e": int((now or time.time()) + TTL)}
    raw = _b64(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_secret(), raw.encode(), hashlib.sha256).digest()[:24])
    return f"{raw}.{sig}"


def _acct(uid):
    """(версия сессий, имя из базы для аккаунтов сайта | None) — кэш VER_TTL секунд."""
    hit = _ver.get(uid)
    if hit and time.time() - hit[1] < VER_TTL:
        return hit[0], (hit[2] if len(hit) > 2 else None)
    try:
        with db() as conn:
            r = one(conn, "SELECT w.ver, u.first_name FROM web_accounts w LEFT JOIN users u ON u.user_id = w.user_id "
                          "WHERE w.user_id=?", (uid,))
    except Exception as e:      # база недоступна — не выкидываем игрока, версию проверим позже
        log.info("webauth ver: %s", e)
        return (hit[0], (hit[2] if len(hit) > 2 else None)) if hit else (0, None)
    v = int(r[0]) if r else 0
    name = (r[1] if r else None) if uid >= WEB_UID_BASE else None
    _ver[uid] = (v, time.time(), name)
    return v, name


def _cur_ver(uid):
    return _acct(uid)[0]


def read_token(tok, check_ver=True):
    """Пользователь {id, first_name, username} из токена или None."""
    try:
        raw, sig = tok.split(".", 1)
        good = _b64(hmac.new(_secret(), raw.encode(), hashlib.sha256).digest()[:24])
        if not hmac.compare_digest(good, sig):
            return None
        b = json.loads(_unb64(raw))
        if int(b.get("e", 0)) < time.time():
            return None
        uid = int(b["i"])
        name = None
        if check_ver:
            ver, name = _acct(uid)
            if int(b.get("v", 0)) != ver:
                return None
        # имя аккаунта сайта — из базы (иначе старый токен на другом устройстве вернул бы прежнее имя)
        return {"id": uid, "first_name": name or b.get("n") or "Игрок", "username": b.get("u"), "web": True}
    except Exception:
        return None


def session_user(header):
    """Для app.current_user / ctx.validate: заголовок «web1.<токен>» → пользователь."""
    if header and header.startswith(PREFIX):
        return read_token(header[len(PREFIX):])
    return None


def wrap(validate):
    """ctx.validate: сначала подпись Telegram Mini App, потом токен сайта."""
    def v(init_data):
        if init_data and init_data.startswith(PREFIX):
            return session_user(init_data)
        return validate(init_data)
    return v


# ------------------------------- пароли -------------------------------
def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${_b64(salt)}${_b64(h)}"


def check_password(pw, stored):
    try:
        kind, n, r, p, salt, h = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(pw.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(_b64(got), h)
    except Exception:
        return False


# ------------------------------- лимиты -------------------------------
def _ip(request):
    fwd = request.headers.get("x-forwarded-for") or ""
    return (fwd.split(",")[0].strip() or (request.client.host if request.client else "") or "?")[:64]


def limit(action, key, n, window):
    """Не больше n попыток за window секунд; иначе 429."""
    now = time.time()
    with _lock:
        if len(_hits) > 50000:
            _hits.clear()
        q = [t for t in _hits.get((action, key), []) if now - t < window]
        if len(q) >= n:
            raise HTTPException(429, "Слишком много попыток — попробуйте позже")
        q.append(now)
        _hits[(action, key)] = q


# ------------------------------- проверки ввода -------------------------------
def norm_email(e):
    e = str(e or "").strip().lower()
    if len(e) > 254 or not EMAIL_RE.match(e):
        raise HTTPException(400, "Неверная почта")
    return e


def check_new_password(pw):
    pw = str(pw or "")
    if len(pw) < 8:
        raise HTTPException(400, "Пароль — минимум 8 символов")
    if len(pw) > 128:
        raise HTTPException(400, "Пароль слишком длинный")
    if pw.isdigit() or pw.lower() in ("password", "qwertyui", "12345678", "11111111"):
        raise HTTPException(400, "Слишком простой пароль")
    return pw


def norm_name(n):
    n = re.sub(r"[<>\"'`\\\x00-\x1f]", "", str(n or "")).strip()
    n = re.sub(r"\s+", " ", n)
    if len(n) < 2 or len(n) > 24:
        raise HTTPException(400, "Имя — от 2 до 24 символов")
    return n


def _user_row(conn, uid):
    r = one(conn, "SELECT user_id, username, first_name FROM users WHERE user_id=?", (uid,))
    return {"id": r[0], "username": r[1], "first_name": r[2] or "Игрок"} if r else None


def _session(user, ver=0):
    return {"ok": True, "token": PREFIX + make_token(user, ver), "user": {"id": int(user["id"]), "name": user.get("first_name") or "Игрок"},
            "days": TTL // 86400}


# ------------------------------- почта и пароль -------------------------------
@router.get("/config")
def config():
    return {"bot": core.ctx.bot_username or "mspbetsbot", "widget": WIDGET, "days": TTL // 86400}


@router.post("/register")
def register(request: Request, body: dict = Body(...)):
    email, pw, name = norm_email(body.get("email")), check_new_password(body.get("password")), norm_name(body.get("name"))
    ip = _ip(request)               # лимит — после проверки формы (опечатки не съедают попытки), но до scrypt и базы
    limit("reg", ip, 3, 3600)
    limit("reg_day", ip, 8, 86400)
    ph = hash_password(pw)
    with db() as conn:
        if one(conn, "SELECT 1 FROM web_accounts WHERE email=?", (email,)):
            raise HTTPException(409, "Эта почта уже зарегистрирована — войдите")
        uid = None
        for _ in range(5):
            top = one(conn, "SELECT MAX(user_id) FROM web_accounts WHERE user_id >= ?", (WEB_UID_BASE,))
            cand = max(int(top[0] or 0), WEB_UID_BASE) + 1 + secrets.randbelow(3)
            try:
                conn.execute("INSERT INTO web_accounts (user_id, email, pass_hash, ver, created_at, last_login) VALUES (?,?,?,?,?,?)",
                             (cand, email, ph, 0, now_iso(), now_iso()))
                uid = cand
                break
            except Exception as e:
                if "UNIQUE" in str(e).upper() and "email" in str(e).lower():
                    raise HTTPException(409, "Эта почта уже зарегистрирована — войдите")
        if not uid:
            raise HTTPException(503, "Не удалось создать аккаунт — попробуйте ещё раз")
        user = {"id": uid, "first_name": name, "username": None}
        core.touch_user(conn, user)
    log.info("webauth: новый аккаунт сайта %s", uid)
    return _session(user)


@router.post("/login")
def login(request: Request, body: dict = Body(...)):
    ip = _ip(request)
    email = norm_email(body.get("email"))
    limit("login_ip", ip, 20, 600)
    limit("login_mail", email, 8, 600)
    pw = str(body.get("password") or "")
    with db() as conn:
        r = one(conn, "SELECT user_id, pass_hash, ver FROM web_accounts WHERE email=?", (email,))
    if not r or not check_password(pw, r[1]):
        raise HTTPException(401, "Неверная почта или пароль")
    with db() as conn:
        conn.execute("UPDATE web_accounts SET last_login=? WHERE user_id=?", (now_iso(), r[0]))
        user = _user_row(conn, r[0]) or {"id": r[0], "first_name": "Игрок", "username": None}
        core.touch_user(conn, user)
    _ver.pop(int(r[0]), None)
    return _session(user, r[2])


# ------------------------------- аккаунт (для вошедших) -------------------------------
@router.get("/account")
def account(request: Request):
    user = core.auth(request)
    uid = int(user["id"])
    with db() as conn:
        r = one(conn, "SELECT email FROM web_accounts WHERE user_id=?", (uid,))
    return {"uid": uid, "kind": "web" if uid >= WEB_UID_BASE else "telegram", "email": r[0] if r else None,
            "on_site": bool(user.get("web")), "bot": core.ctx.bot_username or "mspbetsbot",
            "site": (core.ctx.webapp_url or "").rstrip("/") or None}


@router.post("/email")
def set_email(request: Request, body: dict = Body(...)):
    """Привязать / сменить почту и пароль для входа на сайте. Если пароль уже есть — нужен текущий."""
    user = core.auth(request)
    uid = int(user["id"])
    limit("email", uid, 6, 3600)
    email, pw = norm_email(body.get("email")), check_new_password(body.get("password"))
    with db() as conn:
        cur = one(conn, "SELECT email, pass_hash, ver FROM web_accounts WHERE user_id=?", (uid,))
        if cur and not check_password(str(body.get("old_password") or ""), cur[1]):
            raise HTTPException(403, "Неверный текущий пароль")
        other = one(conn, "SELECT user_id FROM web_accounts WHERE email=?", (email,))
        if other and int(other[0]) != uid:
            raise HTTPException(409, "Эта почта уже занята другим аккаунтом")
        ver = (int(cur[2]) + 1) if cur else 0
        if cur:
            conn.execute("UPDATE web_accounts SET email=?, pass_hash=?, ver=? WHERE user_id=?", (email, hash_password(pw), ver, uid))
        else:
            conn.execute("INSERT INTO web_accounts (user_id, email, pass_hash, ver, created_at) VALUES (?,?,?,?,?)",
                         (uid, email, hash_password(pw), 0, now_iso()))
        u = _user_row(conn, uid) or {"id": uid, "first_name": user.get("first_name"), "username": user.get("username")}
    _ver.pop(uid, None)
    out = {"ok": True, "email": email, "message": "Почта и пароль сохранены — теперь можно входить на сайте"}
    if user.get("web"):     # на сайте старые сессии сброшены — выдаём новую этому устройству
        out["token"] = PREFIX + make_token(u, ver)
    return out


@router.post("/name")
def set_name(request: Request, body: dict = Body(...)):
    """Имя игрока для аккаунтов сайта (у Telegram-аккаунтов имя берётся из Telegram)."""
    user = core.auth(request)
    uid = int(user["id"])
    if uid < WEB_UID_BASE:
        raise HTTPException(400, "Имя берётся из Telegram")
    name = norm_name(body.get("name"))
    with db() as conn:
        conn.execute("UPDATE users SET first_name=? WHERE user_id=?", (name, uid))
    _ver.pop(uid, None)
    u = {"id": uid, "first_name": name, "username": None}
    return {"ok": True, "token": PREFIX + make_token(u, _cur_ver(uid)), "name": name}


# ------------------------------- восстановление пароля (код в бота) -------------------------------
@router.post("/reset/start")
def reset_start(request: Request, body: dict = Body(...)):
    limit("reset_ip", _ip(request), 5, 3600)
    email = norm_email(body.get("email"))
    limit("reset_mail", email, 3, 3600)
    with db() as conn:
        r = one(conn, "SELECT user_id FROM web_accounts WHERE email=?", (email,))
    msg = {"ok": True, "message": "Если эта почта привязана к Telegram-аккаунту, бот прислал код — он действует 15 минут"}
    if not r or int(r[0]) >= WEB_UID_BASE:
        return msg        # не раскрываем, есть ли почта; у аккаунтов сайта без Telegram бота нет
    code = f"{secrets.randbelow(1_000_000):06d}"
    with _lock:
        _resets[email] = {"t": time.time(), "code": code, "uid": int(r[0]), "tries": 0}
    core.notify(int(r[0]), f"🔐 <b>Код для сброса пароля на сайте MSPBETS:</b> <code>{code}</code>\n"
                           f"Действует 15 минут. Если это не вы — просто ничего не делайте.")
    return msg


@router.post("/reset/finish")
def reset_finish(request: Request, body: dict = Body(...)):
    limit("reset_fin", _ip(request), 10, 3600)
    email = norm_email(body.get("email"))
    pw = check_new_password(body.get("password"))
    with _lock:
        rec = _resets.get(email)
        if not rec or time.time() - rec["t"] > RESET_TTL:
            _resets.pop(email, None)
            raise HTTPException(400, "Код устарел — запросите новый")
        rec["tries"] += 1
        if rec["tries"] > 5:
            _resets.pop(email, None)
            raise HTTPException(429, "Слишком много попыток — запросите новый код")
        if not hmac.compare_digest(str(body.get("code") or "").strip(), rec["code"]):
            raise HTTPException(400, "Неверный код")
        _resets.pop(email, None)
    uid = rec["uid"]
    with db() as conn:
        r = one(conn, "SELECT ver FROM web_accounts WHERE user_id=?", (uid,))
        ver = (int(r[0]) + 1) if r else 0
        conn.execute("UPDATE web_accounts SET pass_hash=?, ver=? WHERE user_id=?", (hash_password(pw), ver, uid))
        user = _user_row(conn, uid) or {"id": uid, "first_name": "Игрок", "username": None}
    _ver.pop(uid, None)
    return _session(user, ver)


# ------------------------------- вход через Telegram: подтверждение в боте -------------------------------
def _gc(now):
    for k in [k for k, v in _logins.items() if now - v["t"] > LOGIN_TTL]:
        _logins.pop(k, None)
    for k in [k for k, v in _resets.items() if now - v["t"] > RESET_TTL]:
        _resets.pop(k, None)


@router.post("/tg/start")
def tg_start(request: Request):
    limit("tg_start", _ip(request), 20, 600)
    code = secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")
    now = time.time()
    with _lock:
        _gc(now)
        if len(_logins) > 5000:
            raise HTTPException(503, "Слишком много входов — попробуйте через минуту")
        _logins[code] = {"t": now, "user": None, "denied": False}
    bot = core.ctx.bot_username or "mspbetsbot"
    return {"code": code, "link": f"https://t.me/{bot}?start=login_{code}", "ttl": LOGIN_TTL}


@router.get("/tg/poll")
def tg_poll(code: str):
    now = time.time()
    with _lock:
        rec = _logins.get(code)
        if not rec or now - rec["t"] > LOGIN_TTL:
            return {"status": "expired"}
        if rec["denied"]:
            _logins.pop(code, None)
            return {"status": "denied"}
        if not rec["user"]:
            return {"status": "pending"}
        _logins.pop(code, None)
        user = rec["user"]
    with db() as conn:
        core.touch_user(conn, user)
    return {"status": "ok", **_session(user, _cur_ver(int(user["id"])))}


def _app_row():
    """Кнопка «📱 Открыть MSPBETS» — Mini App прямо в чате с ботом: Telegram сам передаёт данные входа (без подтверждений).
    Нужна тем, кто открыл сайт ссылкой внутри Telegram: «Войти через Telegram» уводит в бота и закрывает браузер."""
    from aiogram.types import InlineKeyboardButton, WebAppInfo
    url = (core.ctx.webapp_url or "").strip()
    if not url.startswith("https://"):
        return None
    return [InlineKeyboardButton(text="📱 Открыть MSPBETS", web_app=WebAppInfo(url=url))]


async def on_start(from_user, payload):
    """/start login_<код> → бот спрашивает «Это вы входите на сайте?» (кнопки ✅ / ✖️)."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    code = payload[len("login_"):]
    app_row = _app_row()
    with _lock:
        rec = _logins.get(code)
        alive = rec and time.time() - rec["t"] <= LOGIN_TTL and not rec["user"]
    if not core.ctx.bot:
        return
    if not alive:
        await core.ctx.bot.send_message(
            from_user.id, "⌛ Ссылка для входа устарела.\n\n📱 Играете с телефона в Telegram? Откройте MSPBETS кнопкой ниже — "
                          "вход автоматический, ничего подтверждать не нужно.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[app_row]) if app_row else None)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Да, войти", callback_data=f"wl:ok:{code}"),
                                                InlineKeyboardButton(text="✖️ Это не я", callback_data=f"wl:no:{code}")]]
                                              + ([app_row] if app_row else []))
    await core.ctx.bot.send_message(
        from_user.id, "🌐 <b>Вход на сайт MSPBETS</b>\n\nКто-то хочет войти в ваш аккаунт на сайте. Это вы?\n"
                      "Нажимайте «Да», только если сами только что нажали «Войти через Telegram».\n\n"
                      "📱 <b>Вы в Telegram на телефоне?</b> Не нужно входить на сайт — нажмите «Открыть MSPBETS»: "
                      "приложение откроется прямо здесь, вход автоматический.",
        parse_mode="HTML", reply_markup=kb)


async def on_callback(cb):
    try:
        _, act, code = cb.data.split(":", 2)
    except ValueError:
        await cb.answer()
        return
    u = cb.from_user
    with _lock:
        rec = _logins.get(code)
        alive = rec and time.time() - rec["t"] <= LOGIN_TTL and not rec["user"] and not rec["denied"]
        if alive and act == "ok":
            rec["user"] = {"id": u.id, "first_name": u.first_name or "Игрок", "username": u.username}
        elif alive:
            rec["denied"] = True
    if not alive:
        await cb.answer("Ссылка устарела — начните вход на сайте заново", show_alert=True)
    elif act == "ok":
        await cb.answer("Готово!")
    else:
        await cb.answer("Вход отменён")
    try:
        from aiogram.types import InlineKeyboardMarkup
        row = _app_row()
        await cb.message.edit_text(("✅ Готово — вернитесь на сайт, вход выполнен.\n\n📱 Сайт закрылся? Откройте MSPBETS кнопкой ниже — "
                                    "прямо в Telegram, без входа." if alive and act == "ok"
                                    else "✖️ Вход отменён." if alive else "⌛ Ссылка устарела. Откройте MSPBETS кнопкой ниже — вход автоматический."),
                                   reply_markup=InlineKeyboardMarkup(inline_keyboard=[row]) if row and not (alive and act == "no") else None)
    except Exception:
        pass


def bot_router():
    """Router aiogram для кнопок «вход на сайт» (подключается в app.py: dp.include_router)."""
    from aiogram import F, Router
    r = Router(name="webauth")
    r.callback_query.register(on_callback, F.data.startswith("wl:"))
    return r


# ------------------------------- официальный виджет Telegram (по желанию) -------------------------------
def check_widget(data, now=None):
    """Проверка подписи виджета «Войти через Telegram»: ключ — sha256(токен бота)."""
    data = {k: str(v) for k, v in (data or {}).items() if v is not None}
    h = data.pop("hash", "")
    if not h or not data.get("id"):
        return None
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    key = hashlib.sha256((os.getenv("BOT_TOKEN") or "").encode()).digest()
    if not hmac.compare_digest(hmac.new(key, check.encode(), hashlib.sha256).hexdigest(), h):
        return None
    if abs((now or time.time()) - int(data.get("auth_date") or 0)) > 86400:
        return None
    return {"id": int(data["id"]), "first_name": data.get("first_name") or "Игрок", "username": data.get("username") or None}


@router.post("/tg/widget")
def tg_widget(request: Request, body: dict = Body(...)):
    limit("tg_widget", _ip(request), 20, 600)
    user = check_widget(body)
    if not user:
        raise HTTPException(401, "Подпись Telegram не прошла проверку")
    with db() as conn:
        core.touch_user(conn, user)
    return _session(user, _cur_ver(int(user["id"])))


# ------------------------------- robots.txt -------------------------------
@root_router.get("/robots.txt", include_in_schema=False)
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /api/\nDisallow: /telegram/\nAllow: /\n")


# ------------------------------- файлы подтверждения сайта (Google / Яндекс / Bing) -------------------------------
# Положи файл в папку seo/ в корне репозитория — он будет доступен по адресу https://<сайт>/<имя файла>
# (например, googlef028db4df172f8ee.html для Google Search Console). Только .html / .txt / .xml, без подпапок.
SEO_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seo")
SEO_TYPES = {".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".xml": "application/xml; charset=utf-8"}


def _seo_route(name, ctype):
    def serve():
        with open(os.path.join(SEO_DIR, name), "rb") as f:
            return Response(f.read(), media_type=ctype)
    root_router.add_api_route(f"/{name}", serve, methods=["GET", "HEAD"], include_in_schema=False)


if os.path.isdir(SEO_DIR):
    for _n in sorted(os.listdir(SEO_DIR)):
        _ext = os.path.splitext(_n)[1].lower()
        if _ext in SEO_TYPES and re.fullmatch(r"[A-Za-z0-9_.-]+", _n) and _n != "robots.txt" and os.path.isfile(os.path.join(SEO_DIR, _n)):
            _seo_route(_n, SEO_TYPES[_ext])


def stats():
    with db() as conn:
        r = all_(conn, "SELECT COUNT(*), SUM(CASE WHEN user_id >= ? THEN 1 ELSE 0 END) FROM web_accounts", (WEB_UID_BASE,))
    return {"accounts": r[0][0] or 0, "site_only": r[0][1] or 0}


def _reset_for_tests():
    _logins.clear()
    _resets.clear()
    _hits.clear()
    _ver.clear()
