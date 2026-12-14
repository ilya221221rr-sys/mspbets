"""
Самопроверка 📺 трансляций (extras/streams.py), PandaScore заглушен:
    python tests/streams_selftest.py
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  PANDASCORE_TOKEN="test", DOTABET_SOURCE="model")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, streams as S
from fastapi.testclient import TestClient

core.ctx.bot = None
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


print("\n== Разбор ссылок")
p = S.parse("https://www.twitch.tv/ESL_DOTA2", "en")
check("Twitch → плеер player.twitch.tv (parent добавит клиент)", p["platform"] == "twitch" and p["channel"] == "esl_dota2"
      and p["embed"].startswith("https://player.twitch.tv/?channel=esl_dota2") and "parent=" not in p["embed"], p)
p = S.parse("https://player.twitch.tv/?channel=betboom_ru&parent=x.com", "ru")
check("ссылка плеера PandaScore (player.twitch.tv?channel=) понимается", p["channel"] == "betboom_ru" and p["url"] == "https://www.twitch.tv/betboom_ru")
check("twitch.tv/videos/… — не канал, только «Открыть»", S.parse("https://twitch.tv/videos/123")["embed"] is None)
p = S.parse("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10")
check("YouTube watch?v= → /embed/<id>", p["platform"] == "youtube" and p["embed"].startswith("https://www.youtube.com/embed/dQw4w9WgXcQ?"))
check("youtu.be/<id> и youtube.com/live/<id>", S.parse("youtu.be/abcDEF12345")["video"] == "abcDEF12345"
      and S.parse("https://youtube.com/live/abcDEF12345?si=1")["video"] == "abcDEF12345")
p = S.parse("https://www.youtube.com/channel/UCabcdefghij/live")
check("YouTube /channel/UC… → live_stream?channel=", "live_stream?channel=UCabcdefghij" in p["embed"])
p = S.parse("https://www.youtube.com/embed/live_stream?channel=UCxyz123")
check("YouTube embed live_stream (как отдаёт PandaScore)", p["embed"] and "UCxyz123" in p["embed"])
check("YouTube @handle — встроить нельзя, кнопка «Открыть»", S.parse("https://youtube.com/@ESLCS")["embed"] is None
      and S.parse("https://youtube.com/@ESLCS")["platform"] == "youtube")
check("Kick → player.kick.com", S.parse("https://kick.com/Pgl")["embed"].startswith("https://player.kick.com/pgl"))
check("VK Видео → live.vkvideo.ru/app/embed/…", S.parse("https://live.vkvideo.ru/dota2ru")["embed"] == "https://live.vkvideo.ru/app/embed/dota2ru"
      and S.parse("vkplay.live/dota2ru")["embed"] == "https://live.vkvideo.ru/app/embed/dota2ru")
check("чужой сайт — без плеера, только ссылка (https)", (lambda q: q["platform"] == "other" and q["embed"] is None and q["url"].startswith("https://"))(
    S.parse("http://trovo.live/s/x")))
check("javascript: / data: / мусор / пусто — не ссылка", S.parse("javascript:alert(1)") is None and S.parse("data:text/html,x") is None
      and S.parse("") is None and S.parse("x" * 500) is None and S.parse("просто текст") is None)
check("адрес с портом не путается со схемой", S.parse("twitch.tv:443/abc") is not None)
check("инъекция в имени канала не проходит", S.parse("https://twitch.tv/a\"><script>")["embed"] is None)

print("\n== Порядок эфиров")
o = S.order([S.parse("twitch.tv/en_main", "en", True, True), S.parse("twitch.tv/ru_side", "ru", False, False),
             S.parse("twitch.tv/ru_main", "ru", True, True), S.parse("twitch.tv/es1", "es"), S.parse("twitch.tv/RU_MAIN", "ru"),
             S.parse("kick.com/adm", "en", True, True, "admin")])
check("ручная ссылка админа первой, затем русский основной → русский → английский → прочие",
      [x.get("channel") for x in o] == ["adm", "ru_main", "ru_side", "en_main", "es1"], [x.get("channel") for x in o])
check("дубли убраны, подписи языков RU / EN / ES", len(o) == 5 and [x["lang_label"] for x in o[1:]] == ["RU", "RU", "EN", "ES"])

# ---------------------------------------------------------------- база
now = datetime.now(timezone.utc)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S+00:00")
c = TestClient(A.app)
c.__enter__()
ADM, USR = 1, 972
HA = {"X-Telegram-Init-Data": init_data(ADM, "Админ")}
HU = {"X-Telegram-Init-Data": init_data(USR, "Игрок")}
c.get("/api/me", headers=HA); c.get("/api/me", headers=HU)


def add_event(sport, start, ext=None, status="open"):
    with core.db() as conn:
        conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (sport, f"Team Spirit — Tundra #{time.time_ns() % 10000}", iso(start), status, 1.8, None, 2.0, core.now_iso()))
    with core.db() as conn:
        eid = core.one(conn, "SELECT MAX(id) FROM events")[0]
        if ext:
            conn.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (eid, "panda", ext, "PGL", "panda/x", "Team Spirit", "Tundra", iso(start), core.now_iso()))
    return eid


E_LIVE = add_event("Dota 2", now - timedelta(minutes=40), "ps:dota2:5001", "closed")
E_SOON = add_event("CS2", now + timedelta(minutes=30), "ps:csgo:7002")
E_FAR = add_event("CS2", now + timedelta(hours=5), "ps:csgo:7003")
E_DONE = add_event("Dota 2", now - timedelta(hours=2), "ps:dota2:5004", "settled")
E_NOPS = add_event("Dota 2", now - timedelta(minutes=10), "ps:dota2:5999", "closed")
E_FOOT = add_event("Футбол", now - timedelta(minutes=10), "espn:x:1", "closed")

CALLS = []
PS = {
    ("dota2", "running"): {5001: [{"raw_url": "https://www.twitch.tv/pgl_dota2", "embed_url": "https://player.twitch.tv/?channel=pgl_dota2",
                                   "language": "en", "main": True, "official": True},
                                  {"raw_url": "https://www.twitch.tv/dota2ruhub", "language": "ru", "main": False, "official": True},
                                  {"raw_url": "https://www.youtube.com/@pgl", "embed_url": "https://www.youtube.com/embed/live_stream?channel=UCpgl000",
                                   "language": "en", "main": False, "official": True}],
                           5004: [{"raw_url": "https://twitch.tv/x", "language": "en"}]},
    ("dota2", "upcoming"): {},
    ("csgo", "running"): {},
    ("csgo", "upcoming"): {7002: [{"raw_url": "https://kick.com/pgl_cs", "language": "en", "main": True, "official": True}],
                           7003: [{"raw_url": "https://twitch.tv/far", "language": "en"}]},
}
FAILS = {"on": False}


def fake_fetch(game, which):
    CALLS.append((game, which))
    time.sleep(0.2)          # «сеть»: ответ API не должен её ждать
    if FAILS["on"]:
        raise RuntimeError("429 Too Many Requests")
    return PS[(game, which)]


S._fetch = fake_fetch


def wait_bg():
    for _ in range(50):
        if not S._busy:
            return
        time.sleep(0.05)


print("\n== Карточки: /available")
r = c.get("/api/v2/stream/available", headers=HU).json()
check("первый запрос не ждёт сети: эфиров ещё нет в кеше (грузятся в фоне)", r["events"] == {} and r["admin"] is False, r)
wait_bg()
check("в фоне загружены идущие и ближайшие матчи обеих игр (4 запроса)", sorted(CALLS) == sorted(PS.keys()), CALLS)
r = c.get("/api/v2/stream/available", headers=HU).json()
ev = r["events"]
check("идущий матч Dota 2: 3 эфира, есть русский, live", ev.get(str(E_LIVE)) == {"n": 3, "ru": True, "live": True}, ev)
check("CS2 через 30 мин: эфир Kick, не live", ev.get(str(E_SOON)) == {"n": 1, "ru": False, "live": False}, ev)
check("матч через 5 ч, рассчитанный, без эфира, футбол — кнопки нет",
      all(str(x) not in ev for x in (E_FAR, E_DONE, E_NOPS, E_FOOT)), ev)
n = len(CALLS)
c.get("/api/v2/stream/available", headers=HU)
wait_bg()
check("повторный запрос — из кеша, без новых запросов к PandaScore", len(CALLS) == n)
ra = c.get("/api/v2/stream/available", headers=HA).json()
check("админу видны и матчи без эфира (n=0 → «Добавить эфир»), футбола нет", ra["admin"] is True and ra["events"].get(str(E_NOPS), {}).get("n") == 0
      and str(E_FOOT) not in ra["events"], ra)

print("\n== Окно эфира: /event")
d = c.get(f"/api/v2/stream/event/{E_LIVE}", headers=HU).json()
st = d["streams"]
check("русский эфир первым, затем основной английский", [s.get("channel") for s in st[:2]] == ["dota2ruhub", "pgl_dota2"], st)
check("YouTube @handle заменён на плеер PandaScore (embed live_stream)", st[2]["platform"] == "youtube" and "UCpgl000" in (st[2]["embed"] or ""), st[2])
check("в ответе: название, live, не админ", d["title"].startswith("Team Spirit") and d["live"] is True and d["admin"] is False)
check("матч без эфира — пустой список, не ошибка", c.get(f"/api/v2/stream/event/{E_NOPS}", headers=HU).json()["streams"] == [])
check("несуществующий матч → 404", c.get("/api/v2/stream/event/999999", headers=HU).status_code == 404)

print("\n== Ручные ссылки админа")
r = c.post("/api/v2/stream/admin/add", headers=HU, json={"event_id": E_NOPS, "url": "https://twitch.tv/hack"})
check("игроку добавлять нельзя → 403", r.status_code == 403)
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_NOPS, "url": "javascript:alert(1)"})
check("не ссылка → 400 с подсказкой", r.status_code == 400 and "twitch.tv" in r.json()["detail"])
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": 999999, "url": "twitch.tv/x"})
check("несуществующий матч → 404", r.status_code == 404)
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_NOPS, "url": "twitch.tv/RuStream", "lang": "ru"})
check("ссылка добавлена", r.status_code == 200 and r.json()["embed"] is True, r.text)
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_NOPS, "url": "https://www.twitch.tv/rustream"})
check("та же ссылка второй раз → 400", r.status_code == 400)
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_NOPS, "url": "https://youtube.com/@channel", "lang": "en"})
check("не встраиваемая ссылка принимается с предупреждением", r.status_code == 200 and r.json()["embed"] is False and "Открыть" in r.json()["message"])
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_LIVE, "url": "kick.com/myru", "lang": "ru"})
d = c.get(f"/api/v2/stream/event/{E_LIVE}", headers=HU).json()
check("ручная ссылка показывается первой, перед эфирами PandaScore", d["streams"][0]["src"] == "admin" and d["streams"][0]["channel"] == "myru"
      and len(d["streams"]) == 4, [s.get("channel") for s in d["streams"]])
c.get("/api/v2/stream/available", headers=HU)
ev = c.get("/api/v2/stream/available", headers=HU).json()["events"]
check("матч без эфира PandaScore с ручной ссылкой теперь виден игрокам (2 эфира, RU)", ev.get(str(E_NOPS)) == {"n": 2, "ru": True, "live": True}, ev)
lid = d["streams"][0]["id"]
check("удалять может только админ", c.post("/api/v2/stream/admin/del", headers=HU, json={"id": lid}).status_code == 403)
r = c.post("/api/v2/stream/admin/del", headers=HA, json={"id": lid})
d = c.get(f"/api/v2/stream/event/{E_LIVE}", headers=HU).json()
check("ссылка удалена", r.status_code == 200 and len(d["streams"]) == 3 and d["streams"][0]["src"] == "ps")
check("удалить ещё раз → 404", c.post("/api/v2/stream/admin/del", headers=HA, json={"id": lid}).status_code == 404)
for i in range(5):
    c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_FAR, "url": f"twitch.tv/ch{i}"})
r = c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_FAR, "url": "twitch.tv/ch9"})
c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_FAR, "url": "twitch.tv/ch10"})
check("не больше 6 ручных ссылок на матч", r.status_code == 200 and
      c.post("/api/v2/stream/admin/add", headers=HA, json={"event_id": E_FAR, "url": "twitch.tv/ch11"}).status_code == 400)

print("\n== Сбой PandaScore")
S._cache.clear(); CALLS.clear(); FAILS["on"] = True
r = c.get("/api/v2/stream/available", headers=HU)
wait_bg()
check("ошибка API (429) не ломает ленту: 200, только ручные ссылки", r.status_code == 200 and len(CALLS) == 4)
c.get("/api/v2/stream/available", headers=HU); wait_bg()
check("после ошибки повтор не сразу (пауза ~60 с), а не на каждый запрос", len(CALLS) == 4, CALLS)
FAILS["on"] = False
for k in list(S._cache):
    S._cache[k] = (0, S._cache[k][1])
c.get("/api/v2/stream/available", headers=HU); wait_bg()
ev = c.get("/api/v2/stream/available", headers=HU).json()["events"]
check("когда API ожил — эфиры вернулись", ev.get(str(E_LIVE), {}).get("n") == 3, ev)

print("\n== Без PANDASCORE_TOKEN")
S._cache.clear(); CALLS.clear(); S.PANDA_TOKEN = ""
c.get("/api/v2/stream/available", headers=HU); c.get(f"/api/v2/stream/event/{E_LIVE}", headers=HU); wait_bg()
check("без токена к PandaScore не ходим, ручные ссылки работают", CALLS == [] and
      c.get("/api/v2/stream/available", headers=HU).json()["events"].get(str(E_NOPS), {}).get("n") == 2)

c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
