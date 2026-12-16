"""
Самопроверка: вход на сайте (extras/webauth.py) — почта + пароль, вход через Telegram (подтверждение в боте),
виджет Telegram, сброс пароля кодом в бота, токен сайта во всех старых эндпоинтах:
    python tests/webauth_selftest.py
Локальная база, сеть не нужна.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_SOURCE="model", WEB_SECRET="test-secret")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, webauth as W
from fastapi.testclient import TestClient

OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


def init_data(uid, name="U"):
    d = {"user": json.dumps({"id": uid, "first_name": name, "username": f"u{uid}"}), "auth_date": str(int(time.time()))}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sec = hmac.new(b"WebAppData", os.environ["BOT_TOKEN"].encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(sec, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


c = TestClient(A.app)
c.__enter__()
core.ctx.bot = None
H = lambda tok: {"X-Telegram-Init-Data": tok}
TG = H(init_data(42, "Тел"))


def fresh():
    W._reset_for_tests()


print("\n— токены")
u = {"id": 5, "first_name": "Ива́н", "username": "ivan"}
t = W.make_token(u)
check("свой токен читается", (W.read_token(t, check_ver=False) or {}).get("id") == 5)
check("кириллица в имени", W.read_token(t, check_ver=False)["first_name"] == "Ива́н")
raw, sig = t.split(".")
check("подделка подписи → None", W.read_token(raw + "." + sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB"), check_ver=False) is None)
body = json.loads(W._unb64(raw)); body["i"] = 1
forged = W._b64(json.dumps(body).encode()) + "." + sig
check("подмена id → None", W.read_token(forged, check_ver=False) is None)
check("просроченный → None", W.read_token(W.make_token(u, now=time.time() - W.TTL - 5), check_ver=False) is None)
check("мусор → None", W.read_token("abc", check_ver=False) is None and W.session_user("") is None and W.session_user("query_id=1") is None)
os.environ["WEB_SECRET"] = "other"
check("другой секрет → None", W.read_token(t, check_ver=False) is None)
os.environ["WEB_SECRET"] = "test-secret"
v = W.wrap(lambda s: {"id": 99} if s == "tg" else None)
check("wrap: подпись Telegram как раньше", v("tg") == {"id": 99} and v("zzz") is None)
check("wrap: токен сайта", (v(W.PREFIX + t) or {}).get("id") == 5)
check("ctx.validate обёрнут", (core.ctx.validate(W.PREFIX + t) or {}).get("id") == 5 and (core.ctx.validate(init_data(7)) or {}).get("id") == 7)

print("\n— регистрация и вход по почте")
fresh()
r = c.get("/api/v2/web/config")
check("config", r.status_code == 200 and r.json()["bot"] and r.json()["widget"] is False and r.json()["days"] == 30, r.text)
r = c.get("/api/me")
check("/api/me без входа → 401", r.status_code == 401)
bad = [({"email": "nope", "password": "abcdefgh1", "name": "Вася"}, 400, "почта"),
       ({"email": "a@b.ru", "password": "short", "name": "Вася"}, 400, "короткий пароль"),
       ({"email": "a@b.ru", "password": "12345678901", "name": "Вася"}, 400, "одни цифры"),
       ({"email": "a@b.ru", "password": "abcdefgh1", "name": "В"}, 400, "имя 1 символ")]
for b, code, what in bad:
    r = c.post("/api/v2/web/register", json=b)
    check(f"регистрация: {what} → {code}", r.status_code == code, r.text)
fresh()
r = c.post("/api/v2/web/register", json={"email": " Vasya@Mail.RU ", "password": "пароль-123", "name": "  Вася <b>Пупкин</b> "})
check("регистрация ок", r.status_code == 200 and r.json()["ok"] and r.json()["token"].startswith("web1."), r.text)
reg = r.json()
uid = reg["user"]["id"]
check("id сайта выше всех id Telegram и точен в JS", W.WEB_UID_BASE < uid < 2 ** 53)
check("имя очищено", reg["user"]["name"] == "Вася bПупкин/b", reg["user"]["name"])
row = sql("SELECT email, pass_hash FROM web_accounts WHERE user_id=?", (uid,), True)[0]
check("почта в нижнем регистре, пароль — scrypt (не открытым текстом)", row[0] == "vasya@mail.ru" and row[1].startswith("scrypt$") and "пароль" not in row[1])
WT = H(reg["token"])
r = c.get("/api/me", headers=WT)
check("/api/me с токеном сайта", r.status_code == 200 and int(r.json().get("id", r.json().get("user_id", 0)) or 0) in (uid, 0), r.text[:200])
bal = sql("SELECT balance FROM users WHERE user_id=?", (uid,), True)
check("игрок создан в users с 1000 PTS", bal and bal[0][0] == 1000, bal)
r = c.get("/api/v2/web/account", headers=WT)
check("account: kind=web, on_site", r.status_code == 200 and r.json()["kind"] == "web" and r.json()["on_site"] and r.json()["email"] == "vasya@mail.ru", r.text)
r = c.post("/api/v2/web/register", json={"email": "vasya@mail.ru", "password": "другой-пароль", "name": "Вася2"})
check("та же почта второй раз → 409", r.status_code == 409, r.text)
r = c.post("/api/v2/web/register", json={"email": "x1@mail.ru", "password": "abcdefgh1", "name": "Икс"})
check("третья регистрация за час ещё можно", r.status_code == 200, r.text)
r = c.post("/api/v2/web/register", json={"email": "x2@mail.ru", "password": "abcdefgh1", "name": "Игрек"})
check("лимит регистраций с одного IP: 3/час → 429", r.status_code == 429, r.text)

fresh()
r = c.post("/api/v2/web/login", json={"email": "VASYA@mail.ru", "password": "пароль-123"})
check("вход по почте (регистр не важен)", r.status_code == 200 and r.json()["user"]["id"] == uid, r.text)
r = c.post("/api/v2/web/login", json={"email": "vasya@mail.ru", "password": "неверный-1"})
check("неверный пароль → 401", r.status_code == 401 and "Неверная почта или пароль" in r.text)
r = c.post("/api/v2/web/login", json={"email": "nobody@mail.ru", "password": "неверный-1"})
check("нет такой почты → тот же ответ 401", r.status_code == 401 and "Неверная почта или пароль" in r.text)
for _ in range(7):
    r = c.post("/api/v2/web/login", json={"email": "vasya@mail.ru", "password": "неверный-1"})
check("подбор пароля к почте: 8 за 10 мин → 429", r.status_code == 429, r.text)
r = c.post("/api/v2/web/login", json={"email": "vasya@mail.ru", "password": "пароль-123"})
check("…и даже верный пароль ждёт", r.status_code == 429)

print("\n— старые эндпоинты с токеном сайта")
r = c.get("/api/events", headers=WT)
check("/api/events", r.status_code == 200, r.status_code)
r = c.get("/api/history", headers=WT)
check("/api/history", r.status_code == 200, r.status_code)
r = c.get("/api/v2/profile", headers=WT)
check("/api/v2/profile (extras, core.auth)", r.status_code in (200, 404), r.status_code)
r = c.get("/api/me", headers=H("web1.fake.xx"))
check("поддельный токен → 401", r.status_code == 401)

print("\n— имя и смена пароля")
fresh()
r = c.post("/api/v2/web/name", json={"name": "Василий"}, headers=WT)
check("смена имени (аккаунт сайта)", r.status_code == 200 and r.json()["name"] == "Василий", r.text)
WT_old = WT
WT = H(r.json()["token"])
check("старый токен на другом устройстве — имя из базы", (W.session_user(WT_old["X-Telegram-Init-Data"]) or {}).get("first_name") == "Василий")
r = c.post("/api/v2/web/name", json={"name": "Тест"}, headers=TG)
check("имя Telegram-аккаунта не меняется → 400", r.status_code == 400)
r = c.post("/api/v2/web/email", json={"email": "vasya@mail.ru", "password": "новый-пароль-1", "old_password": "не тот"}, headers=WT)
check("смена пароля без верного текущего → 403", r.status_code == 403, r.text)
r = c.post("/api/v2/web/email", json={"email": "vasya@mail.ru", "password": "новый-пароль-1", "old_password": "пароль-123"}, headers=WT)
check("смена пароля ок + новый токен", r.status_code == 200 and r.json().get("token"), r.text)
WT2 = H(r.json()["token"])
check("старые сессии сразу недействительны", c.get("/api/me", headers=WT).status_code == 401 and c.get("/api/me", headers=WT_old).status_code == 401)
check("новая сессия работает", c.get("/api/me", headers=WT2).status_code == 200)
check("вход старым паролем → 401", c.post("/api/v2/web/login", json={"email": "vasya@mail.ru", "password": "пароль-123"}).status_code == 401)
check("вход новым паролем", c.post("/api/v2/web/login", json={"email": "vasya@mail.ru", "password": "новый-пароль-1"}).status_code == 200)

print("\n— почта для Telegram-аккаунта (из приложения) и вход ею на сайте")
fresh()
c.get("/api/me", headers=TG)
r = c.get("/api/v2/web/account", headers=TG)
check("account в Telegram: kind=telegram, не на сайте, почты нет", r.json()["kind"] == "telegram" and not r.json()["on_site"] and r.json()["email"] is None, r.text)
r = c.post("/api/v2/web/email", json={"email": "vasya@mail.ru", "password": "abcdefgh-9"}, headers=TG)
check("чужая почта → 409", r.status_code == 409, r.text)
r = c.post("/api/v2/web/email", json={"email": "tel@mail.ru", "password": "abcdefgh-9"}, headers=TG)
check("привязка почты ок, токена в Mini App не выдаём", r.status_code == 200 and "token" not in r.json(), r.text)
r = c.post("/api/v2/web/login", json={"email": "tel@mail.ru", "password": "abcdefgh-9"})
check("вход на сайте почтой → тот же Telegram-аккаунт 42", r.status_code == 200 and r.json()["user"]["id"] == 42, r.text)
TT = H(r.json()["token"])
sql("UPDATE users SET balance=777777 WHERE user_id=42")
check("тот же баланс на сайте", (c.get("/api/me", headers=TT).json() or {}).get("balance") == 777777, c.get("/api/me", headers=TT).text[:200])
r = c.get("/api/v2/web/account", headers=TT)
check("account на сайте: kind=telegram, on_site", r.json()["kind"] == "telegram" and r.json()["on_site"])
r = c.post("/api/v2/web/email", json={"email": "tel2@mail.ru", "password": "abcdefgh-10"}, headers=TG)
check("смена почты без текущего пароля → 403", r.status_code == 403)

print("\n— сброс пароля кодом в бота")
fresh()
sent = []
_orig_notify = core.notify
core.notify = lambda uid_, text: sent.append((uid_, text))
W.core.notify = core.notify
r = c.post("/api/v2/web/reset/start", json={"email": "vasya@mail.ru"})
check("аккаунт сайта: тот же ответ, но код не шлём (бота нет)", r.status_code == 200 and not sent, sent)
r2 = c.post("/api/v2/web/reset/start", json={"email": "never@mail.ru"})
check("несуществующая почта: тот же ответ", r2.status_code == 200 and r2.json() == r.json())
r = c.post("/api/v2/web/reset/start", json={"email": "tel@mail.ru"})
check("Telegram-аккаунт: код ушёл в бота игроку 42", sent and sent[-1][0] == 42 and len(W._resets["tel@mail.ru"]["code"]) == 6, sent)
code = W._resets["tel@mail.ru"]["code"]
r = c.post("/api/v2/web/reset/finish", json={"email": "tel@mail.ru", "code": "000000" if code != "000000" else "111111", "password": "сброшен-пароль"})
check("неверный код → 400", r.status_code == 400, r.text)
r = c.post("/api/v2/web/reset/finish", json={"email": "tel@mail.ru", "code": code, "password": "сброшен-пароль"})
check("верный код → новый пароль и сессия", r.status_code == 200 and r.json()["user"]["id"] == 42, r.text)
check("старый токен сайта больше не действует", c.get("/api/me", headers=TT).status_code == 401)
check("Mini App продолжает работать", c.get("/api/me", headers=TG).status_code == 200)
check("код одноразовый", c.post("/api/v2/web/reset/finish", json={"email": "tel@mail.ru", "code": code, "password": "ещё-пароль-1"}).status_code == 400)
check("вход новым паролем", c.post("/api/v2/web/login", json={"email": "tel@mail.ru", "password": "сброшен-пароль"}).status_code == 200)
fresh()
c.post("/api/v2/web/reset/start", json={"email": "tel@mail.ru"})
codes = [c.post("/api/v2/web/reset/finish", json={"email": "tel@mail.ru", "code": "x", "password": "сброшен-пароль2"}).status_code for _ in range(6)]
check("перебор кода: после 5 попыток код сгорает", codes[:5] == [400] * 5 and codes[5] == 429, codes)
W._resets["tel@mail.ru"] = {"t": time.time() - W.RESET_TTL - 1, "code": "123456", "uid": 42, "tries": 0}
check("просроченный код → 400", c.post("/api/v2/web/reset/finish", json={"email": "tel@mail.ru", "code": "123456", "password": "сброшен-пароль3"}).status_code == 400)
core.notify = _orig_notify
W.core.notify = _orig_notify

print("\n— вход через Telegram: ссылка → бот → сайт")
fresh()


class FakeBot:
    def __init__(self):
        self.msgs = []

    async def send_message(self, chat_id, text, **kw):
        self.msgs.append((chat_id, text, kw))


class FakeUser:
    def __init__(self, id_, first_name="Тел", username="u42"):
        self.id, self.first_name, self.username = id_, first_name, username


class FakeMsg:
    def __init__(self):
        self.edited = None

    async def edit_text(self, text, **kw):
        self.edited = text
        self.kw = kw


class FakeCb:
    def __init__(self, data, user):
        self.data, self.from_user, self.message, self.answers = data, user, FakeMsg(), []

    async def answer(self, text=None, show_alert=False):
        self.answers.append(text)


bot = FakeBot()
core.ctx.bot = bot
r = c.post("/api/v2/web/tg/start")
st = r.json()
check("tg/start: код и ссылка на бота", r.status_code == 200 and st["link"].endswith("?start=login_" + st["code"]) and st["ttl"] == 300, st)
payload = "login_" + st["code"]
check("payload /start ≤ 64 символа и только [A-Za-z0-9_-]", len(payload) <= 64 and all(ch.isalnum() or ch in "_-" for ch in payload))
check("callback_data ≤ 64 байт", len(("wl:ok:" + st["code"]).encode()) <= 64)
check("poll до подтверждения → pending", c.get("/api/v2/web/tg/poll", params={"code": st["code"]}).json()["status"] == "pending")
import extras
asyncio.run(extras.handle_start(FakeUser(42), payload))
check("бот спросил «Это вы?» с кнопками", bot.msgs and "Вход на сайт" in bot.msgs[-1][1] and bot.msgs[-1][2].get("reply_markup") is not None, bot.msgs)
kb = bot.msgs[-1][2]["reply_markup"].inline_keyboard[0]
check("кнопки wl:ok / wl:no", kb[0].callback_data == "wl:ok:" + st["code"] and kb[1].callback_data == "wl:no:" + st["code"])
cb = FakeCb("wl:ok:" + st["code"], FakeUser(42, "Тел", "u42"))
asyncio.run(W.on_callback(cb))
check("кнопка «Да» → сообщение изменено", cb.message.edited and "Готово" in cb.message.edited, cb.message.edited)
r = c.get("/api/v2/web/tg/poll", params={"code": st["code"]})
check("poll → ok + сессия игрока 42", r.json()["status"] == "ok" and r.json()["user"]["id"] == 42 and r.json()["token"].startswith("web1."), r.text)
TS = H(r.json()["token"])
check("сессия работает, тот же аккаунт", c.get("/api/me", headers=TS).status_code == 200)
check("код одноразовый: второй poll → expired", c.get("/api/v2/web/tg/poll", params={"code": st["code"]}).json()["status"] == "expired")
cb2 = FakeCb("wl:ok:" + st["code"], FakeUser(42))
asyncio.run(W.on_callback(cb2))
check("повторное нажатие → «устарела»", cb2.answers and "устарела" in (cb2.answers[-1] or ""))

st = c.post("/api/v2/web/tg/start").json()
asyncio.run(extras.handle_start(FakeUser(43), "login_" + st["code"]))
cb = FakeCb("wl:no:" + st["code"], FakeUser(43))
asyncio.run(W.on_callback(cb))
check("«Это не я» → denied", c.get("/api/v2/web/tg/poll", params={"code": st["code"]}).json()["status"] == "denied")
asyncio.run(extras.handle_start(FakeUser(43), "login_неттакого"))
check("устаревшая ссылка → бот так и пишет", "устарела" in bot.msgs[-1][1])
st = c.post("/api/v2/web/tg/start").json()
W._logins[st["code"]]["t"] -= W.LOGIN_TTL + 1
check("через 5 минут → expired", c.get("/api/v2/web/tg/poll", params={"code": st["code"]}).json()["status"] == "expired")
# кнопка «📱 Открыть MSPBETS» (Mini App, вход автоматический) — для тех, кто открыл сайт ссылкой внутри Telegram
core.ctx.webapp_url = "https://mspbets-1.onrender.com/"
st = c.post("/api/v2/web/tg/start").json()
asyncio.run(extras.handle_start(FakeUser(45), "login_" + st["code"]))
rows = bot.msgs[-1][2]["reply_markup"].inline_keyboard
check("«Это вы?»: ✅ / ✖️ и отдельной строкой «📱 Открыть MSPBETS» (web_app)", len(rows) == 2 and rows[1][0].web_app and rows[1][0].web_app.url == core.ctx.webapp_url
      and "Открыть MSPBETS" in rows[1][0].text and "автоматический" in bot.msgs[-1][1], [[b.text for b in r] for r in rows])
cb = FakeCb("wl:ok:" + st["code"], FakeUser(45))
asyncio.run(W.on_callback(cb))
rm = cb.message.kw.get("reply_markup")
check("после «Да» — «вернитесь на сайт» + кнопка Mini App (если сайт закрылся)", "Готово" in cb.message.edited and rm and rm.inline_keyboard[0][0].web_app, cb.message.edited)
st = c.post("/api/v2/web/tg/start").json()
asyncio.run(extras.handle_start(FakeUser(46), "login_" + st["code"]))
cb = FakeCb("wl:no:" + st["code"], FakeUser(46))
asyncio.run(W.on_callback(cb))
check("«Это не я» — без кнопки входа", cb.message.kw.get("reply_markup") is None and "отменён" in cb.message.edited)
asyncio.run(extras.handle_start(FakeUser(46), "login_старыйкод"))
check("устаревшая ссылка → кнопка «📱 Открыть MSPBETS»", "устарела" in bot.msgs[-1][1] and bot.msgs[-1][2]["reply_markup"].inline_keyboard[0][0].web_app)
core.ctx.webapp_url = "http://insecure.example/"
assert W._app_row() is None
check("без https-адреса кнопки Mini App нет (Telegram её не примет)", W._app_row() is None)
core.ctx.webapp_url = ""
n0 = len(bot.msgs)
asyncio.run(extras.handle_start(FakeUser(44), "ref_42"))
check("ref_ по-прежнему не трогает вход", len(bot.msgs) == n0)
fresh()
codes = [c.post("/api/v2/web/tg/start").status_code for _ in range(21)]
check("лимит tg/start 20/10 мин → 429", codes[-1] == 429 and codes[0] == 200)
check("бот: обработчик wl: зарегистрирован в dp", any(getattr(r_, "name", "") == "webauth" for r_ in A.dp.sub_routers))
core.ctx.bot = None

print("\n— официальный виджет Telegram")
fresh()


def widget(uid_, auth_date=None, **extra):
    d = {"id": str(uid_), "first_name": "Вид", "username": "vid", "auth_date": str(int(auth_date or time.time())), **extra}
    chk = "\n".join(f"{k}={d[k]}" for k in sorted(d))
    d["hash"] = hmac.new(hashlib.sha256(os.environ["BOT_TOKEN"].encode()).digest(), chk.encode(), hashlib.sha256).hexdigest()
    return d


check("подпись виджета верна", (W.check_widget(widget(55)) or {}).get("id") == 55)
d = widget(55); d["id"] = "1"
check("подмена id → None", W.check_widget(d) is None)
check("старше суток → None", W.check_widget(widget(55, time.time() - 90000)) is None)
r = c.post("/api/v2/web/tg/widget", json=widget(55, photo_url="https://t.me/i/x.jpg"))
check("POST tg/widget → сессия", r.status_code == 200 and r.json()["user"]["id"] == 55, r.text)
check("плохая подпись → 401", c.post("/api/v2/web/tg/widget", json={**widget(55), "hash": "00"}).status_code == 401)

print("\n— прочее")
r = c.get("/robots.txt")
check("robots.txt закрывает /api/", r.status_code == 200 and "Disallow: /api/" in r.text)
check("stats()", W.stats()["accounts"] >= 2 and W.stats()["site_only"] >= 1, W.stats())
html = open("web/index.html", encoding="utf-8").read()
check("index.html: webauth.js до app.js", html.index("/web/webauth.js") < html.index("/web/app.js"))

print(f"\nИтого: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
