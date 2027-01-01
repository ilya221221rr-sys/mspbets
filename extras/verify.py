"""
extras/verify.py — 🛡 проверка аккаунта (верификация лицом, без паспорта).

Когда ставится
  * «крупный выигрыш»: за последние WINDOW секунд (по умолчанию 60) чистый выигрыш игрока ≥ 100 000 000 PTS
    И ≥ 4 × баланса, который был до этого окна. Считаются ставки на матчи (можно выключить в настройках),
    мини-игры, кейсы и продажа предметов; не считаются выдачи админа, возвраты, вклады, бонусы, задания;
  * «выдача админом»: при начислении ≥ порога (100 000 000) админ сам выбирает «Просто выдать» или
    «Выдать и поставить проверку» (web/verify.js, /admin/grant — одной транзакцией);
  * вручную из админки (🛡 Верификации → «Назначить»).

Что запрещено, пока проверка висит
  ЛЮБЫЕ операции с баллами, которые игрок делает сам: ставки, мини-игры, кейсы, продажа, вклады, кэшаут, бонусы.
  Проверка встроена в core.adjust (через него проходят все списания и начисления) и срабатывает только в запросе
  самого игрока (не GET). Расчёт уже сделанных ставок, вклады по сроку и другие фоновые начисления идут как обычно.
  Ответ — 403 с текстом, который начинается с «🛡» (фронт по нему открывает окно проверки).

Как снимается
  * автоматически: проверка лица в браузере (web/verify.js, @vladmandic/face-api — модель работает на телефоне игрока,
    сервер лица не анализирует). Сервер выдаёт случайное задание (поверни голову влево / вправо / открой рот), игрок
    присылает кадр на каждом шаге; кадры видит только админ и они удаляются через FRAMES_DAYS дней;
  * админом: «Снять» в админке.

Нагрузка: список игроков на проверке и окна выигрышей — в памяти процесса (1 воркер), в обычной ставке нет ни одного
лишнего запроса к базе. Запрос к базе — только у игрока, который сейчас на проверке.
"""
import base64
import collections
import contextvars
import hashlib
import html
import json
import logging
import secrets
import threading
import time

from fastapi import APIRouter, Body, HTTPException, Request

from . import core, plus
from .core import all_, auth, db, money, now_iso, one

log = logging.getLogger("mspbets.verify")
router = APIRouter(prefix="/api/v2/verify")

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS verifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, reason TEXT NOT NULL, note TEXT,
        status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, created_by INTEGER,
        resolved_at TEXT, resolved_by INTEGER, how TEXT, frames TEXT, frames_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_verifications_user ON verifications (user_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_verifications_status ON verifications (status, id)",
]

MSG = "🛡 Нужна проверка аккаунта: пройдите проверку лица (это минута). До этого операции с баллами недоступны."
REASONS = {"win": "Крупный выигрыш за короткое время", "grant": "Крупное начисление от администратора",
           "admin": "Проверку назначил администратор", "self_ban": "Снятие самозапрета через поддержку"}
DEFAULTS = {"auto": True, "win_min": 100_000_000, "win_mult": 4.0, "window": 60, "match_wins": True,
            "grant_min": 100_000_000}
GAME_KINDS = {"game_bet", "game_win", "case", "sell", "jackpot", "w2_card"}
MATCH_KINDS = {"bet", "win", "cashout", "freebet", "freebet_stake", "acca_boost"}
STEPS = ("left", "right", "mouth")
CHALLENGE_TTL = 300
FRAMES_DAYS = 7
FRAME_MIN, FRAME_MAX = 2_000, 160_000        # байт JPEG
STARTS_PER_HOUR = 8

_acting = contextvars.ContextVar("msp_acting", default=None)     # (uid, метод) запроса игрока
_fresh = contextvars.ContextVar("msp_verify_fresh", default=())   # проверка поставлена в этом же запросе
_pending = set()          # user_id с активной проверкой
_wins = {}                # user_id → deque[(t, delta)] за окно
_chal = {}                # user_id → задание
_starts = {}              # user_id → deque[t] (ограничение попыток)
_lock = threading.Lock()
_cfg = dict(DEFAULTS)
_state = {"loaded": False}


# ====================================================================== настройки
def cfg():
    return dict(_cfg)


def _load_cfg(conn):
    raw = plus.meta_get(conn, "verify_cfg")
    c = dict(DEFAULTS)
    if raw:
        try:
            c.update({k: v for k, v in json.loads(raw).items() if k in DEFAULTS})
        except Exception:
            pass
    _cfg.clear()
    _cfg.update(c)


def init():
    """Таблица, настройки, список игроков на проверке; удаление старых кадров; хуки в core.adjust."""
    with db() as conn:
        for s in SCHEMA:
            conn.execute(s)
    with db() as conn:
        _load_cfg(conn)
        rows = all_(conn, "SELECT DISTINCT user_id FROM verifications WHERE status='pending'")
        _purge_frames(conn)
    with _lock:
        _pending.clear()
        _pending.update(int(r[0]) for r in rows)
    core.adjust_guard, core.adjust_after = guard, after
    _state["loaded"] = True


def _purge_frames(conn):
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - FRAMES_DAYS * 86400))
    conn.execute("UPDATE verifications SET frames=NULL WHERE frames IS NOT NULL AND frames_at < ?", (cutoff,))


# ====================================================================== кто делает запрос
class ActingUser:
    """ASGI-прослойка: для /api/* запоминает, какой игрок делает запрос (подпись Telegram или токен сайта).
    Нужна, чтобы блок срабатывал только на действия самого игрока, а не на фоновые расчёты и действия админа."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith("/api/"):
            return await self.app(scope, receive, send)
        uid = None
        try:
            hdr = next((v for k, v in scope.get("headers") or [] if k == b"x-telegram-init-data"), b"")
            if hdr and core.ctx.validate:
                u = core.ctx.validate(hdr.decode("utf-8", "replace"))
                uid = int(u["id"]) if u and u.get("id") else None
        except Exception:
            uid = None
        t1 = _acting.set((uid, scope.get("method", "GET")) if uid else None)
        t2 = _fresh.set(())
        try:
            await self.app(scope, receive, send)
        finally:
            _acting.reset(t1)
            _fresh.reset(t2)


# ====================================================================== хуки core.adjust
def blocked(uid):
    return int(uid) in _pending


def guard(conn, uid, delta, kind):
    """До изменения баланса: игрок на проверке не может сам проводить операции с баллами."""
    if not _pending or int(uid) not in _pending:
        return
    act = _acting.get()
    if not act or act[0] != int(uid) or act[1] in ("GET", "HEAD") or int(uid) in _fresh.get():
        return
    if not one(conn, "SELECT 1 FROM verifications WHERE user_id=? AND status='pending' LIMIT 1", (int(uid),)):
        with _lock:
            _pending.discard(int(uid))      # запись откатилась / снята в другом месте — не блокируем
        return
    raise HTTPException(403, MSG)


def after(conn, uid, delta, kind, balance):
    """После изменения баланса: окно выигрышей и автопроверка."""
    c = _cfg
    if not c["auto"] or not delta:
        return
    if kind not in GAME_KINDS and not (c["match_wins"] and kind in MATCH_KINDS):
        return
    uid, now = int(uid), time.time()
    with _lock:
        dq = _wins.get(uid)
        if dq is None:
            if len(_wins) > 20000:
                _wins.clear()
            dq = _wins[uid] = collections.deque(maxlen=500)
        dq.append((now, int(delta)))
        while dq and now - dq[0][0] > c["window"]:
            dq.popleft()
        if delta <= 0 or uid in _pending:
            return
        profit = sum(d for _, d in dq)
    start = int(balance) - profit
    if profit >= c["win_min"] and profit >= c["win_mult"] * max(start, 0):
        note = (f"+{money(profit)} PTS за {int(c['window'])} с (баланс до этого: {money(max(start, 0))}; "
                f"последняя операция: {kind})")
        _open(conn, uid, "win", note, None)
        with _lock:
            _wins.pop(uid, None)


def _open(conn, uid, reason, note, by):
    """Поставить проверку (в текущей транзакции). Если уже висит — ничего не делает. Возвращает id или None."""
    uid = int(uid)
    if one(conn, "SELECT 1 FROM verifications WHERE user_id=? AND status='pending' LIMIT 1", (uid,)):
        with _lock:
            _pending.add(uid)
        return None
    conn.execute("INSERT INTO verifications (user_id, reason, note, status, created_at, created_by) VALUES (?,?,?,?,?,?)",
                 (uid, reason, (note or "")[:300], "pending", now_iso(), by))
    vid = one(conn, "SELECT MAX(id) FROM verifications WHERE user_id=?", (uid,))[0]
    with _lock:
        _pending.add(uid)
    _fresh.set(tuple(_fresh.get()) + (uid,))     # в этом же запросе дальше не блокируем (иначе откатится сам выигрыш)
    name = one(conn, "SELECT COALESCE(first_name, username, 'Игрок'), username FROM users WHERE user_id=?", (uid,))
    who = (html.escape(str(name[0])) + (f" (@{html.escape(str(name[1]))})" if name[1] else "")) if name else str(uid)
    core.notify(uid, "🛡 <b>Нужна проверка аккаунта</b>\n" + REASONS.get(reason, "") +
                ".\nОткройте MSPBETS и пройдите проверку лица — это минута. До этого ставки, игры и другие операции с баллами недоступны.")
    for a in core.ctx.admin_ids:
        if a != by:
            core.notify(a, f"🛡 <b>Проверка аккаунта</b>: {who}, ID {uid}\n{REASONS.get(reason, reason)}" +
                        (f"\n{note}" if note else "") + "\nАдминка → 🛡 Верификации")
    return vid


def _close(conn, uid, how, by):
    # если проверка была назначена на снятие самозапрета — при закрытии очищать самозапрет
    reason = (one(conn, "SELECT reason FROM verifications WHERE user_id=? AND status='pending' LIMIT 1", (int(uid),)) or [None])[0]
    n = core.changed(conn.execute(
        "UPDATE verifications SET status=?, resolved_at=?, resolved_by=?, how=? WHERE user_id=? AND status='pending'",
        ("passed" if how == "auto" else "off", now_iso(), by, how, int(uid))), conn)
    with _lock:
        _pending.discard(int(uid))
        _chal.pop(int(uid), None)
    if n and reason == "self_ban":
        core.clear_self_ban(conn, int(uid))
        core.log_op_note(conn, int(uid), "self_ban_removed",
                         f"Самозапрет снят: проверка аккаунта {'пройдена' if how == 'auto' else 'снята админом'}", ref="self_ban")
    return n


# ====================================================================== игрок
def _row(conn, uid):
    return one(conn, "SELECT id, reason, note, created_at FROM verifications WHERE user_id=? AND status='pending' "
                     "ORDER BY id DESC LIMIT 1", (int(uid),))


@router.get("/status")
def status(request: Request):
    uid = int(auth(request)["id"])
    if uid not in _pending:
        return {"required": False}
    with db() as conn:
        r = _row(conn, uid)
    if not r:
        with _lock:
            _pending.discard(uid)
        return {"required": False}
    return {"required": True, "reason": r[1], "reason_text": REASONS.get(r[1], ""), "since": r[3],
            "frames_days": FRAMES_DAYS}


@router.post("/start")
def start(request: Request):
    """Случайное задание: прямо → 3 шага в случайном порядке. Действует 5 минут."""
    uid = int(auth(request)["id"])
    if uid not in _pending:
        raise HTTPException(400, "Проверка не требуется")
    now = time.time()
    with _lock:
        dq = _starts.setdefault(uid, collections.deque(maxlen=STARTS_PER_HOUR))
        while dq and now - dq[0] > 3600:
            dq.popleft()
        if len(dq) >= STARTS_PER_HOUR:
            raise HTTPException(429, "Слишком много попыток — попробуйте через час")
        dq.append(now)
        steps = list(STEPS)
        core.RNG.shuffle(steps)
        ch = _chal[uid] = {"nonce": secrets.token_urlsafe(16), "steps": ["center", *steps], "exp": now + CHALLENGE_TTL}
    return {"nonce": ch["nonce"], "steps": ch["steps"], "ttl": CHALLENGE_TTL}


def _jpeg(b64):
    s = str(b64 or "")
    if s.startswith("data:"):
        s = s.split(",", 1)[-1]
    try:
        raw = base64.b64decode(s, validate=True)
    except Exception:
        raise HTTPException(400, "Кадр повреждён")
    if not (FRAME_MIN <= len(raw) <= FRAME_MAX) or raw[:3] != b"\xff\xd8\xff":
        raise HTTPException(400, "Кадр не похож на фото с камеры")
    return raw


@router.post("/submit")
def submit(request: Request, body: dict = Body(...)):
    """Кадры по шагам задания. Лицо проверяет телефон игрока; сервер сверяет задание, время и сами кадры."""
    uid = int(auth(request)["id"])
    with _lock:
        ch = _chal.get(uid)
    if not ch or body.get("nonce") != ch["nonce"]:
        raise HTTPException(400, "Задание устарело — начните проверку заново")
    if time.time() > ch["exp"]:
        with _lock:
            _chal.pop(uid, None)
        raise HTTPException(400, "Время вышло — начните проверку заново")
    frames = body.get("frames") or []
    if not isinstance(frames, list) or [f.get("step") for f in frames if isinstance(f, dict)] != ch["steps"]:
        raise HTTPException(400, "Шаги проверки не совпадают с заданием")
    raws = [_jpeg(f.get("jpeg")) for f in frames]
    if len({hashlib.sha1(r).hexdigest() for r in raws}) != len(raws):
        raise HTTPException(400, "Кадры одинаковые — нужна живая съёмка")
    metrics = body.get("metrics") if isinstance(body.get("metrics"), dict) else {}
    keep = json.dumps([{"step": s, "jpeg": base64.b64encode(r).decode()} for s, r in zip(ch["steps"], raws)] +
                      [{"metrics": {k: metrics[k] for k in list(metrics)[:12]}}], ensure_ascii=False)
    with core.user_lock(uid), db() as conn:
        r = _row(conn, uid)
        if not r:
            with _lock:
                _pending.discard(uid)
                _chal.pop(uid, None)
            return {"ok": True, "already": True}
        conn.execute("UPDATE verifications SET frames=?, frames_at=? WHERE id=?", (keep, now_iso(), r[0]))
        _close(conn, uid, "auto", None)
        name = one(conn, "SELECT COALESCE(first_name, username, 'Игрок') FROM users WHERE user_id=?", (uid,))
    for a in core.ctx.admin_ids:
        core.notify(a, f"🛡 {html.escape(str(name[0])) if name else uid} (ID {uid}) прошёл проверку лица автоматически.\n"
                       f"Кадры в админке (🛡 Верификации) {FRAMES_DAYS} дней — если что-то не так, назначьте проверку снова.")
    return {"ok": True}


# ====================================================================== админ
def _admin(request):
    user = auth(request)
    aid = int(user["id"])
    if aid not in core.ctx.admin_ids:
        raise HTTPException(403, "Только для админа")
    return aid


def _find(conn, target):
    from .freebets import _find_user
    return _find_user(conn, target)


@router.get("/admin/list")
def admin_list(request: Request, status: str = "active", limit: int = 60):
    _admin(request)
    limit = max(1, min(int(limit), 200))
    where = "WHERE v.status='pending'" if status == "active" else ""
    with db() as conn:
        _purge_frames(conn)
        rows = all_(conn, f"""SELECT v.id, v.user_id, v.reason, v.note, v.status, v.created_at, v.created_by, v.resolved_at,
                                     v.resolved_by, v.how, v.frames IS NOT NULL, u.first_name, u.username, u.balance
                              FROM verifications v LEFT JOIN users u ON u.user_id=v.user_id {where}
                              ORDER BY v.id DESC LIMIT ?""", (limit,))
        n_active = one(conn, "SELECT COUNT(*) FROM verifications WHERE status='pending'")[0]
    return {"items": [{"id": r[0], "user_id": r[1], "reason": r[2], "reason_text": REASONS.get(r[2], r[2]), "note": r[3],
                       "status": r[4], "created_at": r[5], "created_by": r[6], "resolved_at": r[7], "resolved_by": r[8],
                       "how": r[9], "has_frames": bool(r[10]), "name": r[11] or r[12] or "Игрок", "username": r[12],
                       "balance": r[13]} for r in rows],
            "active": n_active, "cfg": cfg(), "frames_days": FRAMES_DAYS}


@router.get("/admin/frames/{vid}")
def admin_frames(vid: int, request: Request):
    _admin(request)
    with db() as conn:
        r = one(conn, "SELECT frames FROM verifications WHERE id=?", (int(vid),))
    if not r or not r[0]:
        raise HTTPException(404, "Кадров нет (удаляются через %d дней)" % FRAMES_DAYS)
    data = json.loads(r[0])
    return {"frames": [f for f in data if "jpeg" in f], "metrics": next((f["metrics"] for f in data if "metrics" in f), {})}


@router.post("/admin/assign")
def admin_assign(request: Request, body: dict = Body(...)):
    aid = _admin(request)
    with db() as conn:
        uid, name = _find(conn, body.get("target"))
        if uid == aid:
            raise HTTPException(400, "Себе проверку назначить нельзя")
        vid = _open(conn, uid, "admin", str(body.get("note") or "").strip()[:300] or None, aid)
    if vid is None:
        return {"ok": True, "message": f"У игрока {name} проверка уже висит"}
    return {"ok": True, "id": vid, "message": f"Проверка назначена: {name}"}


@router.post("/admin/off")
def admin_off(request: Request, body: dict = Body(...)):
    aid = _admin(request)
    with db() as conn:
        if body.get("target"):
            uid, name = _find(conn, body.get("target"))
        else:
            r = one(conn, "SELECT v.user_id, COALESCE(u.first_name, u.username, 'Игрок') FROM verifications v "
                          "LEFT JOIN users u ON u.user_id=v.user_id WHERE v.id=?", (int(body.get("id") or 0),))
            if not r:
                raise HTTPException(404, "Проверка не найдена")
            uid, name = r
        n = _close(conn, uid, "admin", aid)
    if not n:
        return {"ok": True, "message": f"У игрока {name} нет активной проверки"}
    core.notify(uid, "✅ <b>Проверка аккаунта снята</b>\nСтавки и игры снова доступны.")
    return {"ok": True, "message": f"Проверка снята: {name}"}


@router.post("/admin/grant")
def admin_grant(request: Request, body: dict = Body(...)):
    """Начисление от админа + (по выбору) проверка — одной транзакцией."""
    aid = _admin(request)
    try:
        amount = int(float(body.get("amount") or 0))
    except Exception:
        raise HTTPException(400, "Неверная сумма")
    if amount < 1:
        raise HTTPException(400, "Сумма должна быть больше нуля")
    want = bool(body.get("verify"))
    with db() as conn:
        uid, name = _find(conn, body.get("target"))
        bal = core.adjust(conn, uid, amount, "admin", "Админ: начисление", ref=str(aid))
        if want:
            _open(conn, uid, "grant", f"Начислено {money(amount)} PTS (админ {aid})", aid)
    msg = f"Начислено {money(amount)} баллов. Баланс игрока: {money(bal)}" + (" · 🛡 поставлена проверка" if want else "")
    return {"ok": True, "balance": bal, "message": msg}


@router.post("/admin/settings")
def admin_settings(request: Request, body: dict = Body(...)):
    _admin(request)
    c = cfg()
    try:
        if "auto" in body:
            c["auto"] = bool(body["auto"])
        if "match_wins" in body:
            c["match_wins"] = bool(body["match_wins"])
        for k, lo, hi in (("win_min", 1_000, 10 ** 13), ("grant_min", 1_000, 10 ** 13), ("window", 10, 3600)):
            if k in body:
                c[k] = max(lo, min(hi, int(float(body[k]))))
        if "win_mult" in body:
            c["win_mult"] = max(0.0, min(1000.0, float(body["win_mult"])))
    except (TypeError, ValueError):
        raise HTTPException(400, "Неверное значение")
    with db() as conn:
        plus.meta_set(conn, "verify_cfg", json.dumps(c))
    _cfg.update(c)
    return {"ok": True, "cfg": cfg()}
