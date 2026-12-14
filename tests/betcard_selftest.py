"""
Самопроверка: ставку фрибетом нельзя выкупить; победитель завершённой карты в Dota 2 Live;
«движение кэфов» в карточке live-ставки (/api/v2/betview/move):
    python tests/betcard_selftest.py
Локальная база, сеть не нужна (эфир Dota 2 / CS2 и OpenDota подменяются).
"""
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_SOURCE="model")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import betting, core, cslive, dotabet, dotalive, freebets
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


now = datetime.now(timezone.utc)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def add_event(sport, title, minutes=180, status="open", o1=1.8, o2=2.0):
    with core.db() as conn:
        eid = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                           (sport, title, iso(now + timedelta(minutes=minutes)), status, o1, None, o2, core.now_iso())).lastrowid
        h, a = title.split(" — ")
        conn.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (eid, "panda", f"ps:x:{eid}", "Лига", "panda/x", h, a, iso(now + timedelta(minutes=minutes)), core.now_iso()))
    return eid


c = TestClient(A.app)
c.__enter__()
UID, U2 = 961, 962
H = {"X-Telegram-Init-Data": init_data(UID, "Билет")}
H2 = {"X-Telegram-Init-Data": init_data(U2, "Чужой")}
c.get("/api/me", headers=H); c.get("/api/me", headers=H2)
with core.db() as conn:
    core.adjust(conn, UID, 10_000_000, "admin", "тест")

# ====================================================================== 1. фрибет без выкупа
print("\n== Ставка фрибетом не выкупается")
E_F = add_event("Футбол", "Arsenal — Chelsea", minutes=600, o1=2.0, o2=3.5)
with core.db() as conn:
    fid = freebets.issue(conn, UID, 50_000, "admin", "тест")
fid = sql("SELECT MAX(id) FROM w1_freebets WHERE user_id=?", (UID,), fetch=True)[0][0]
r = c.post("/api/v2/freebets/use", headers=H, json={"freebet_id": fid, "type": "single", "event_id": E_F, "choice": "1", "odds": 2.0}).json()
check("ставка фрибетом принята", r.get("ok") and r["kind"] == "single", r)
FB_BID = r["id"]
r = c.post("/api/predict", headers=H, json={"event_id": E_F, "choice": "2", "points": 20_000})
PLAIN = sql("SELECT MAX(id) FROM predictions WHERE user_id=? AND choice='2'", (UID,), fetch=True)[0][0]
check("обычная ставка принята", r.status_code == 200 and PLAIN, r.text)
hist = {(h["kind"], h["id"]): h for h in c.get("/api/history", headers=H).json()}
check("в истории у фрибета нет цены выкупа и есть пометка", hist[("single", FB_BID)]["cashout_offer"] is None and hist[("single", FB_BID)].get("freebet"),
      hist.get(("single", FB_BID)))
check("у обычной ставки цена выкупа есть", (hist[("single", PLAIN)]["cashout_offer"] or 0) > 0, hist.get(("single", PLAIN)))
check("/api/cashout/offer для фрибета — null", c.get(f"/api/cashout/offer?kind=single&id={FB_BID}", headers=H).json()["offer"] is None)
r = c.post("/api/cashout", headers=H, json={"kind": "single", "id": FB_BID})
check("выкуп фрибета → 400 «нельзя выкупить», ставка в игре", r.status_code == 400 and "фрибетом" in r.json()["detail"]
      and sql("SELECT status FROM predictions WHERE id=?", (FB_BID,), fetch=True)[0][0] == "pending", r.text)
off = c.get(f"/api/cashout/offer?kind=single&id={PLAIN}", headers=H).json()["offer"]
r = c.post("/api/cashout", headers=H, json={"kind": "single", "id": PLAIN, "expected": off})
check("обычная ставка выкупается как раньше", r.status_code == 200 and r.json()["amount"] == off, r.text)
check("обёртка ставится один раз (повторный импорт не оборачивает дважды)", betting.cashout._fb_guard and (freebets._install_cashout_guard() or True)
      and betting.cashout.__closure__ is not None)
# экспресс фрибетом
E_F2 = add_event("Футбол", "Real — Barca", minutes=700, o1=2.1, o2=3.1)
with core.db() as conn:
    freebets.issue(conn, UID, 30_000, "admin", "тест")
fid2 = sql("SELECT MAX(id) FROM w1_freebets WHERE user_id=? AND status='active'", (UID,), fetch=True)[0][0]
r = c.post("/api/v2/freebets/use", headers=H, json={"freebet_id": fid2, "type": "express",
                                                    "items": [{"event_id": E_F, "choice": "1"}, {"event_id": E_F2, "choice": "1"}]}).json()
check("экспресс фрибетом: в истории без выкупа, выкуп — 400", r.get("ok") and c.post("/api/cashout", headers=H, json={"kind": "express", "id": r["id"]}).status_code == 400
      and next(h for h in c.get("/api/history", headers=H).json() if h["kind"] == "express" and h["id"] == r["id"])["cashout_offer"] is None, r)

# ====================================================================== 2. победитель карты Dota
print("\n== Dota 2 Live: победитель завершённой карты")
E_D = add_event("Dota 2", "Team Spirit — Tundra Esports", minutes=-60, status="closed")


def game(mid, rw=0, dw=0, swap=False, rk=30, dk=20):
    return {"id": str(mid), "league": "DreamLeague", "time": 2300, "lead": 9000, "best_of": 3, "spectators": 1000, "detailed": False,
            "event": {"id": E_D, "title": "Team Spirit — Tundra Esports", "status": "closed", "swap": swap},
            "radiant": {"name": "Tundra Esports" if swap else "Team Spirit", "score": rk, "series_wins": rw, "players": [], "logo": None},
            "dire": {"name": "Team Spirit" if swap else "Tundra Esports", "score": dk, "series_wins": dw, "players": [], "logo": None}, "live": None}


ST = {"t": time.time(), "games": {}, "order": [], "events": [{"id": E_D, "title": "Team Spirit — Tundra Esports", "status": "closed",
                                                             "starts_at": iso(now - timedelta(minutes=60)), "league": "DL"}], "source": "steam", "error": None}
_refresh = dotalive.refresh
dotalive.refresh = lambda force=False: ST
dotalive._ended.clear(); dotalive._win.clear()
g1 = game(7001)
dotalive._ended["7001"] = (time.time() - 10, g1)
r = c.get("/api/v2/dotalive/match/7001", headers=H).json()
check("карта только закончилась, данных нет → winner null (экран пишет «уточняется»)", r["ended"] and r["winner"] is None, r.get("winner"))
# (1) счёт карт в live-линии букмекера
sql("INSERT INTO dota_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)", (E_D, 1, "away", "fonbet", core.now_iso()))
r = c.get("/api/v2/dotalive/match/7001", headers=H).json()
check("по счёту карт в линии: карту 1 выиграла Tundra (Dire)", r["winner"] == {"side": "d", "name": "Tundra Esports", "src": "line"}, r.get("winner"))
lst = c.get("/api/v2/dotalive/list", headers=H).json()
br = next((g for g in lst["games"] if g["state"] == "break"), None)
check("список: карточка «перерыв» с победителем", br and br["winner"]["name"] == "Tundra Esports", br)
# (2) swap: хозяин ленты (Spirit) играет за Dire
dotalive._win.clear(); dotalive._ended.clear()
g2 = game(7002, rw=0, dw=1, swap=True)      # карта 2, Spirit (Dire) уже 1 победа
dotalive._ended["7002"] = (time.time() - 10, g2)
sql("INSERT INTO dota_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)", (E_D, 2, "home", "fonbet", core.now_iso()))
r = c.get("/api/v2/dotalive/match/7002", headers=H).json()
check("хозяин за Dire: победа хозяина (Spirit) → сторона Dire", r["winner"] and r["winner"]["side"] == "d" and r["winner"]["name"] == "Team Spirit", r.get("winner"))
# (3) Steam: началась следующая карта
dotalive._win.clear(); dotalive._ended.clear()
g3 = game(7003, rw=1, dw=1)
dotalive._ended["7003"] = (time.time() - 10, g3)
dotalive._map_wins["7003"] = ("Team Spirit", time.time())
r = c.get("/api/v2/dotalive/match/7003", headers=H).json()
check("по счёту серии в Steam: Spirit (Radiant)", r["winner"] == {"side": "r", "name": "Team Spirit", "src": "steam"}, r.get("winner"))
# (4) OpenDota: не раньше 45 с, не чаще раза в минуту, кеш
dotalive._win.clear(); dotalive._ended.clear(); dotalive._win_try.clear()
g4 = game(7004, rw=2, dw=2)
dotalive._ended["7004"] = (time.time() - 10, g4)
CALLS = []


class _R:
    status_code = 200

    def json(self):
        return {"radiant_win": False}


_get = dotalive.requests.get
dotalive.requests.get = lambda url, **k: CALLS.append(url) or _R()
r = c.get("/api/v2/dotalive/match/7004", headers=H).json()
check("OpenDota не спрашиваем первые 45 с после конца карты", r["winner"] is None and not CALLS)
dotalive._ended["7004"] = (time.time() - 60, g4)
r = c.get("/api/v2/dotalive/match/7004", headers=H).json()
check("через 45 с — OpenDota: победа Dire (Tundra)", r["winner"] == {"side": "d", "name": "Tundra Esports", "src": "opendota"} and len(CALLS) == 1, r.get("winner"))
c.get("/api/v2/dotalive/match/7004", headers=H)
check("дальше — из кеша, без запросов", len(CALLS) == 1)
dotalive.requests.get = _get
dotalive._ended.clear(); dotalive._win.clear()

# ====================================================================== 3. движение кэфов
print("\n== Карточка live-ставки: движение кэфов")
E_C = add_event("CS2", "FaZe Clan — Natus Vincere", minutes=-30, status="closed", o1=1.9, o2=1.95)
q = dotabet.qodds
CSST = {"t": time.time(), "games": {E_C: {"event_id": E_C, "maps": [1, 0], "map_no": 2, "rounds": [9, 4],
                                         "markets": [{"key": "match", "title": "Победа в матче", "open": True, "p": 0.8, "odds": {}},
                                                     {"key": "map", "title": "Победа на карте 2", "open": False, "reason": "⏸ Приостановлено", "p": 0.7, "odds": None}]}},
        "order": [E_C], "error": None}
_cr = cslive.refresh
cslive.refresh = lambda force=False: CSST
sql("""INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
    (UID, E_C, "match", "away", "Natus Vincere", "NaVi — победа в матче", 1, 10000, 2.5, core.now_iso()))
CS_BID = sql("SELECT MAX(id) FROM cs_live_bets", fetch=True)[0][0]
d = c.get(f"/api/v2/betview/move?kind=cslive&id={CS_BID}", headers=H).json()
check("CS2 live: блок есть, счёт карт 1:0, идёт 2-я, раунды 9:4", d["live"] and d["score"] == {"series": [1, 0], "map_no": 2, "rounds": [9, 4]}, d)
m = d["markets"][0]
check("рынок «матч»: сейчас FaZe/NaVi по линии с нашей маржой, шансы 80/20", m["home"]["now"] == q(0.8) and m["away"]["now"] == q(0.2)
      and m["home"]["p"] == 80 and m["away"]["p"] == 20, m)
check("NaVi (ставка) «при ставке» = кэф ставки 2.50, FaZe — восстановлен из маржи", m["pick"] == "away" and m["away"]["then"] == 2.5
      and m["home"]["then"] == round(1 / (1 / q(0.8) + 1 / q(0.2) - 1 / 2.5), 2) and m["then_label"] == "при ставке", m)
check("итог: кэф на NaVi вырос → шансы упали", d["my"]["dir"] == "up" and d["my"]["then"] == 2.5 and d["my"]["now"] == q(0.2), d["my"])
m2 = d["markets"][1]
check("рынок карты закрыт — показан с причиной, без «было»", m2["key"] == "map" and not m2["open"] and "Приостановлено" in m2["reason"]
      and m2["home"].get("then") is None and m2["pick"] is None, m2)
# ординар до матча на тот же матч — «было» = прематч, у ставки — свой кэф
sql("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)",
    (UID, E_C, "1", 5000, 1.9, "pending", core.now_iso()))
SG = sql("SELECT MAX(id) FROM predictions", fetch=True)[0][0]
d = c.get(f"/api/v2/betview/move?kind=single&id={SG}", headers=H).json()
m = d["markets"][0]
check("ординар на FaZe: кэф 1.90 → сейчас ниже — упал, шансы выросли", m["pick"] == "home" and m["home"]["then"] == 1.9 and d["my"]["dir"] == "down", d.get("my"))
# Dota live-ставка на карту, хозяин за Dire
E_D2 = add_event("Dota 2", "OG — Team Liquid", minutes=-50, status="closed", o1=2.2, o2=1.7)
gd = {"id": "8100", "event": {"id": E_D2, "swap": True}, "time": 1500, "radiant": {"name": "Team Liquid", "score": 12, "series_wins": 1},
      "dire": {"name": "OG", "score": 20, "series_wins": 0},
      "live": {"suspended": False, "markets": [{"key": "map", "title": "Победа на карте 2", "open": True, "p": 0.35},
                                                {"key": "match", "title": "Победа в матче", "open": True, "p": 0.55}]}}
ST["games"] = {"8100": gd}
sql("""INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, amount, odds, created_at)
       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (UID, E_D2, "8100", "map", "d", "d", "OG", "OG — карта 2", 2, 10000, 2.4, core.now_iso()))
DB_ID = sql("SELECT MAX(id) FROM dota_live_bets", fetch=True)[0][0]
d = c.get(f"/api/v2/betview/move?kind=dotalive&id={DB_ID}", headers=H).json()
mm = {m["key"]: m for m in d["markets"]}
check("Dota: счёт по хозяину ленты (OG за Dire): карты 0:1, убийства 20:12, карта 2", d["score"]["series"] == [0, 1] and d["score"]["kills"] == [20, 12]
      and d["score"]["map_no"] == 2, d.get("score"))
check("карта 2: OG (Dire) шансы 65% — сейчас ниже 2.40, ставка на OG «при ставке» 2.40", mm["map"]["home"]["p"] == 65 and mm["map"]["pick"] == "home"
      and mm["map"]["home"]["then"] == 2.4 and mm["map"]["home"]["now"] == q(0.65) and d["my"]["dir"] == "down", mm.get("map"))
check("матч: прематч 2.20/1.70 → сейчас (OG 45%)", mm["match"]["home"]["then"] == 2.2 and mm["match"]["away"]["then"] == 1.7
      and mm["match"]["home"]["now"] == q(0.45) and mm["match"]["then_label"] == "до матча", mm.get("match"))
check("матч не в эфире → live: false", (ST.update(games={}) or True) and c.get(f"/api/v2/betview/move?kind=dotalive&id={DB_ID}", headers=H).json() == {"live": False})
check("ставка рассчитана → live: false", (sql("UPDATE cs_live_bets SET status='won' WHERE id=?", (CS_BID,)) or True)
      and c.get(f"/api/v2/betview/move?kind=cslive&id={CS_BID}", headers=H).json() == {"live": False})
check("футбол → live: false", c.get(f"/api/v2/betview/move?kind=single&id={PLAIN}", headers=H).json() == {"live": False})
check("чужая ставка → 404", c.get(f"/api/v2/betview/move?kind=single&id={SG}", headers=H2).status_code == 404)
check("экспресс/неизвестный вид → live: false", c.get("/api/v2/betview/move?kind=express&id=1", headers=H).json() == {"live": False})

print("\n== Статика")
for n in ("football", "cs2", "dota"):
    r = c.get(f"/web/betart/{n}.webp")
    check(f"арт {n}.webp отдаётся ({len(r.content) // 1024} КБ)", r.status_code == 200 and 10_000 < len(r.content) < 150_000)
html = c.get("/").text
check("index.html подключает betcard.css и betcard.js", "/web/betcard.css" in html and "/web/betcard.js" in html)

dotalive.refresh, cslive.refresh = _refresh, _cr
c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
