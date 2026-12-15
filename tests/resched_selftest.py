"""
Самопроверка extras/resched.py: перенос времени матчей Dota 2 / CS2 и повторное открытие приёма ставок.
    python tests/resched_selftest.py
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
                  PANDASCORE_TOKEN="test", DOTABET_SOURCE="model", EVENTS_CACHE_SECONDS="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, dotalive, esmarkets, feed, resched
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


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


NOW = datetime.now(timezone.utc).replace(microsecond=0)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S+00:00")
M = lambda m: NOW + timedelta(minutes=m)

print("\n== Решение по матчу (plan)")
ev = lambda status, start_m, manual=False, reopens=0: {"status": status, "starts_at": M(start_m), "manual": manual, "reopens": reopens}
check("открыт, PandaScore перенёс на +60 мин → новое время, не «открыть»", resched.plan(ev("open", 20), M(80), None, False, False, NOW)[:3] == (M(80), False, "pandascore"))
check("открыт, перенос назад тоже применяется", resched.plan(ev("open", 60), M(30), None, False, False, NOW)[:2] == (M(30), False))
check("сдвиг 2 мин — не трогаем", resched.plan(ev("open", 60), M(62), None, False, False, NOW)[0] is None)
check("закрыт по старому времени, новый старт через 60 мин → открыть", resched.plan(ev("closed", -10), M(60), None, False, False, NOW)[:2] == (M(60), True))
check("закрыт, новый старт через 4 мин → не открываем", resched.plan(ev("closed", -10), M(4), None, False, False, NOW)[0] is None)
check("закрыт админом → никогда", resched.plan(ev("closed", -10, manual=True), M(60), None, False, False, NOW)[3] == "закрыт админом")
check("Fonbet ведёт в live → не открываем", resched.plan(ev("closed", -10), M(60), M(60), True, False, NOW)[3] == "матч уже идёт")
check("Steam / CS2 live видят матч → не открываем", resched.plan(ev("closed", -10), M(60), None, False, True, NOW)[3] == "матч уже идёт")
check("PandaScore время в прошлом, Fonbet — через 50 мин → по Fonbet", resched.plan(ev("closed", -10), M(-10), M(50), False, False, NOW)[:3] == (M(50), True, "fonbet"))
check("оба в будущем → более раннее (безопаснее)", resched.plan(ev("closed", -10), M(90), M(40), False, False, NOW)[:3] == (M(40), True, "fonbet"))
check("нового времени нет (оба в прошлом)", resched.plan(ev("closed", -10), M(-5), M(-1), False, False, NOW)[0] is None)
check("3 повторных открытия — хватит", resched.plan(ev("closed", -10, reopens=3), M(60), None, False, False, NOW)[3] == "слишком много переносов")

# ---------------------------------------------------------------- база
c = TestClient(A.app)
c.__enter__()
H = {"X-Telegram-Init-Data": init_data(501, "Игрок")}
c.get("/api/me", headers=H)


def add(title, sport, start_m, status, ext):
    with core.db() as conn:
        conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (sport, title, iso(M(start_m)), status, 1.8, None, 2.0, core.now_iso()))
    eid = sql("SELECT MAX(id) FROM events", fetch=True)[0][0]
    h, a = title.split(" — ")
    sql("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (eid, "panda", ext, "CCT", "panda/x", h, a, iso(M(start_m)), core.now_iso()))
    return eid


def ev_row(eid):
    return sql("SELECT status, starts_at FROM events WHERE id=?", (eid,), fetch=True)[0]


def fstart(eid):
    return sql("SELECT starts_at FROM feed_events WHERE event_id=?", (eid,), fetch=True)[0][0]


E_OPEN = add("Aurora — Nemiga", "Dota 2", 20, "open", "ps:dota2:1")           # открыт, перенесли на +80
E_LATE = add("Magic — WBT Academy", "CS2", -10, "closed", "ps:csgo:2")      # закрылся по старому времени, игра через час
E_SOON = add("A — B", "CS2", -10, "closed", "ps:csgo:3")                    # новый старт через 3 мин
E_ADM = add("C — D", "CS2", 120, "closed", "ps:csgo:4")                     # закрыл админ
E_FONLIVE = add("E — F", "CS2", -15, "closed", "ps:csgo:5")                 # у Fonbet уже live
E_FON = add("G — H", "Dota 2", -20, "closed", "ps:dota2:6")                 # PandaScore не знает, Fonbet: через 45 мин
E_BETS = add("I — J", "CS2", -10, "closed", "ps:csgo:7")                    # есть live-ставки
E_STEAM = add("K — L", "Dota 2", -10, "closed", "ps:dota2:8")               # Steam видит live
E_SET = add("M — N", "CS2", -60, "closed", "ps:csgo:9")
sql("UPDATE events SET status='settled', result='1' WHERE id=?", (E_SET,))
E_ESPN = add("Arsenal — Chelsea", "Футбол", -10, "closed", "espn:x:1")

# PandaScore: список предстоящих (как его видит синхронизация ленты)
UP = {"dota2": [{"id": 1, "begin_at": iso(M(80)), "a": "Aurora", "b": "Nemiga"}, {"id": 6, "begin_at": iso(M(-20)), "a": "G", "b": "H"},
                {"id": 8, "begin_at": iso(M(60)), "a": "K", "b": "L"}],
      "csgo": [{"id": n, "begin_at": iso(M(m)), "a": a, "b": b} for n, m, a, b in
               ((2, 60, "Magic", "WBT Academy"), (3, 3, "A", "B"), (4, 180, "C", "D"), (5, 60, "E", "F"), (7, 60, "I", "J"), (9, 60, "M", "N"))]}


def fake_panda(path, params=None):
    if path.endswith("/matches/upcoming"):
        g = path.split("/")[1]
        return [{"id": m["id"], "begin_at": m["begin_at"], "number_of_games": 3, "league": {"name": "CCT"},
                 "opponents": [{"opponent": {"id": m["id"] * 10, "name": m["a"]}}, {"opponent": {"id": m["id"] * 10 + 1, "name": m["b"]}}]}
                for m in UP[g]]
    return []


feed._panda = fake_panda
print("\n== Хук в синхронизации ленты")
for game, label in (("dota2", "Dota 2"), ("csgo", "CS2")):
    feed.panda_matches(game, label)
check("feed.panda_matches передаёт время начала в resched (9 матчей)", len(resched._panda) == 9 and resched._panda["ps:csgo:2"][0] == M(60), list(resched._panda))

# Fonbet: прематч-линия esmarkets
with esmarkets._lock:
    esmarkets._pre["ok_t"] = time.time()
    esmarkets._pairs.update({
        E_FONLIVE: {"m": {"fid": 55, "t1": "E", "t2": "F", "live": True, "start": int(M(-15).timestamp()), "children": {}}, "swap": False, "kind": "cs"},
        E_FON: {"m": {"fid": 66, "t1": "G", "t2": "H", "live": False, "start": int(M(45).timestamp()) * 1000, "children": {}}, "swap": False, "kind": "dota"},
    })
sql("""INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, amount, odds, status, created_at)
       VALUES (501, ?, 'map', 'home', 'I', 'I — победа (карта 1)', 1, 1000, 1.9, 'pending', ?)""", (E_BETS, core.now_iso()))
dotalive._seen[E_STEAM] = time.time() - 30

print("\n== Перенос / повторное открытие")
n = resched.tick(force=True)
check("изменено 3 матча (открытый перенесён, два открыты снова)", n == 3, n)
check("открытый матч: время +80 мин, по-прежнему открыт; в feed_events тоже", ev_row(E_OPEN) == ("open", iso(M(80))) and fstart(E_OPEN) == iso(M(80)), ev_row(E_OPEN))
check("«Magic — WBT Academy» закрылся по старому времени → снова открыт, начало через 60 мин", ev_row(E_LATE) == ("open", iso(M(60))), ev_row(E_LATE))
check("матч по времени Fonbet (мс) → открыт, начало через 45 мин", ev_row(E_FON) == ("open", iso(M(45))), ev_row(E_FON))
check("новый старт через 3 мин — остаётся закрытым, время старое", ev_row(E_SOON) == ("closed", iso(M(-10))))
check("закрыт админом — не тронут и помечен вручную", ev_row(E_ADM) == ("closed", iso(M(120))) and
      sql("SELECT manual FROM event_resched WHERE event_id=?", (E_ADM,), fetch=True) == [(1,)])
check("Fonbet ведёт в live — не открываем", ev_row(E_FONLIVE)[0] == "closed")
check("на матч уже есть live-ставки — не открываем", ev_row(E_BETS) == ("closed", iso(M(-10))))
check("Steam видит матч в live — не открываем", ev_row(E_STEAM)[0] == "closed")
check("рассчитанный матч и футбол не трогаем", ev_row(E_SET)[0] == "settled" and ev_row(E_ESPN) == ("closed", iso(M(-10))))
r = sql("SELECT orig_start, last_start, moves, reopens, src FROM event_resched WHERE event_id=?", (E_LATE,), fetch=True)[0]
check("журнал: исходное и новое время, 1 перенос, 1 открытие, источник pandascore", r == (iso(M(-10)), iso(M(60)), 1, 1, "pandascore"), r)

print("\n== Игрок видит матч и может ставить")
evs = {e["id"]: e for e in c.get("/api/events", headers=H).json()}
check("в /api/events матч открыт с новым временем", evs.get(E_LATE, {}).get("status") == "open" and evs[E_LATE]["starts_at"] == iso(M(60)), evs.get(E_LATE))
r = c.post("/api/predict", headers=H, json={"event_id": E_LATE, "choice": "1", "points": 1000})
check("ставка на открытый снова матч принимается", r.status_code == 200, r.text[:200])
check("доп. рынки: фаза «до матча», а не «закрыт»", esmarkets.phase_of({"status": "open", "starts_at": iso(M(60))}) == "pre")

print("\n== Повторы и закрытие в новое время")
check("второй вызов в пределах минуты — ничего не делает", resched.tick() == 0)
check("повторный проход: уже перенесённые не трогаем", resched.tick(force=True) == 0)
sql("UPDATE events SET status='closed' WHERE id=?", (E_OPEN,))       # админ закрыл открытый матч до начала
resched.tick(force=True)
check("админ закрыл матч до начала → помечен вручную, больше не трогаем", sql("SELECT manual FROM event_resched WHERE event_id=?", (E_OPEN,), fetch=True) == [(1,)])
UP["dota2"][0]["begin_at"] = iso(M(150))
feed.panda_matches("dota2", "Dota 2")
resched.tick(force=True)
check("…даже если PandaScore снова перенёс", ev_row(E_OPEN) == ("closed", iso(M(80))))
sql("UPDATE events SET starts_at=? WHERE id=?", (iso(M(-1)), E_LATE))
feed.close_started()
check("в новое время матч закрывается как обычно (feed.close_started)", ev_row(E_LATE)[0] == "closed")
for i in range(4):
    UP["csgo"][0]["begin_at"] = iso(M(60 + 30 * (i + 1)))
    feed.panda_matches("csgo", "CS2")
    resched.tick(force=True)
    sql("UPDATE events SET status='closed', starts_at=? WHERE id=?", (iso(M(-1)), E_LATE))
check("не больше 3 повторных открытий на матч", sql("SELECT reopens FROM event_resched WHERE event_id=?", (E_LATE,), fetch=True)[0][0] == 3)
print("\n== Матч пропал из списка предстоящих PandaScore")
E_RUN = add("O — P", "CS2", -10, "closed", "ps:csgo:10")
with esmarkets._lock:
    esmarkets._pairs[E_RUN] = {"m": {"fid": 77, "t1": "O", "t2": "P", "live": False, "start": int(M(40).timestamp()), "children": {}}, "swap": False, "kind": "cs"}
feed.panda_matches("csgo", "CS2")                 # O — P в списке нет (идёт у PandaScore)
resched.tick(force=True)
check("Fonbet даёт время в будущем, но PandaScore уже не считает матч предстоящим → не открываем", ev_row(E_RUN) == ("closed", iso(M(-10))))
resched._lists.clear()
resched.tick(force=True)
check("…а без свежего списка PandaScore — открываем по Fonbet", ev_row(E_RUN) == ("open", iso(M(40))))
resched.ENABLED = False
check("RESCHED_ENABLED=0 — выключено", resched.tick(force=True) == 0)

c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
