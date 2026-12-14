"""
Самопроверка 🔎 «Разбора ставки» (extras/betcheck.py): поиск матча, источники расчёта (линия, PandaScore), вердикт по ставкам,
пересчёт только в пользу игрока; новые виды ставок в админском «Отчёте по ставкам».
    python tests/betcheck_selftest.py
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
from extras import core, feed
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


# ---------------------------------------------------------------- база
c = TestClient(A.app)
c.__enter__()
ADM, P1, P2u = 1, 981, 982
HA = {"X-Telegram-Init-Data": init_data(ADM, "Админ")}
HP = {"X-Telegram-Init-Data": init_data(P1, "Игрок")}
for uid, h in ((ADM, HA), (P1, HP), (P2u, {"X-Telegram-Init-Data": init_data(P2u, "Второй")})):
    c.get("/api/me", headers=h)
now = datetime.now(timezone.utc)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def add_event(title, sport, start, ext, status="settled", result="1"):
    with core.db() as conn:
        conn.execute("INSERT INTO events (sport, title, starts_at, status, result, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (sport, title, iso(start), status, result, 1.8, None, 2.0, core.now_iso()))
    eid = sql("SELECT MAX(id) FROM events", fetch=True)[0][0]
    h, a = title.split(" — ")
    sql("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (eid, "panda", ext, "CCT", "panda/csgo", h, a, iso(start), core.now_iso()))
    return eid


def cs_bet(uid, eid, market, pick, team, map_no, amount, odds, status, payout=0):
    sql("""INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, best_of, amount, odds, status, payout, created_at, settled_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (uid, eid, market, pick, team, f"{team} — победа (карта {map_no})" if market == "map" else f"{team} — победа (матч)",
                                                    map_no, 3, amount, odds, status, payout, iso(now - timedelta(hours=3)), iso(now - timedelta(hours=1))))
    return sql("SELECT MAX(id) FROM cs_live_bets", fetch=True)[0][0]


def bal(uid):
    return sql("SELECT balance FROM users WHERE user_id=?", (uid,), fetch=True)[0][0]


# ---------------------------------------------------------------- PandaScore: Magic 2:1 WBT Academy
PS = {
    "555": {"status": "finished", "number_of_games": 3, "winner_id": 1, "opponents": [{"opponent": {"id": 1, "name": "Magic"}}, {"opponent": {"id": 2, "name": "WBT Academy"}}],
            "games": [{"position": 1, "status": "finished", "winner": {"id": 1}}, {"position": 2, "status": "finished", "winner": {"id": 2}},
                      {"position": 3, "status": "finished", "winner": {"id": 1}}]},
}
PCALLS = []


def fake_panda(path, params=None):
    PCALLS.append(path)
    return PS[path.rsplit("/", 1)[-1]]


feed._panda = fake_panda
feed.PANDA_TOKEN = "test"

E = add_event("Magic — WBT Academy", "CS2", now - timedelta(hours=4), "ps:csgo:555")
sql("INSERT INTO cs_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)", (E, 1, "away", "fonbet", core.now_iso()))   # линия ошиблась
sql("INSERT INTO cs_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)", (E, 2, "away", "fonbet", core.now_iso()))
A_ = cs_bet(P1, E, "map", "home", "Magic", 1, 100_000, 1.9, "lost")              # ошибочно проиграна
B_ = cs_bet(P2u, E, "map", "away", "WBT Academy", 1, 50_000, 2.0, "won", 100_000)  # ошибочно выиграна
C_ = cs_bet(P1, E, "map", "away", "WBT Academy", 2, 30_000, 2.1, "won", 63_000)    # верно
D_ = cs_bet(P1, E, "map", "home", "Magic", 2, 20_000, 1.7, "lost")               # верно
M_ = cs_bet(P1, E, "match", "home", "Magic", 1, 10_000, 1.5, "won", 15_000)
ED = add_event("Team Spirit — Tundra", "Dota 2", now - timedelta(minutes=50), "ps:dota2:700", "closed", None)

print("\n== Разбор ставки")
r = c.get("/api/v2/betcheck/search?q=magic", headers=HP)
check("игроку разбор недоступен → 403", r.status_code == 403)
r = c.get("/api/v2/betcheck/search?q=MAGIC wbt", headers=HA).json()
check("поиск «MAGIC wbt» без учёта регистра находит матч, ставок 5", [e["id"] for e in r["events"]] == [E] and r["events"][0]["bets"]["cslive"] == 5, r)
d = c.get(f"/api/v2/betcheck/event/{E}", headers=HA).json()
check("PandaScore: Magic хозяин, победитель хозяин, карты 1/3 — хозяин, 2 — гость, данные полные",
      d["panda"]["opponents"][0]["name"] == "Magic" and d["panda"]["winner"] == "home" and d["panda"]["maps"] == {"1": "home", "2": "away", "3": "home"}
      and d["panda"]["complete"] is True, d["panda"])
bets = {b["id"]: b for b in d["bets"]}
check("ставка на Magic (карта 1) — проигрыш, по PandaScore выигрыш ⚠️", bets[A_]["status"] == "lost" and bets[A_]["expect"] == "won" and bets[A_]["mismatch"])
check("ставка на WBT (карта 1) — выигрыш, по PandaScore проигрыш ⚠️", bets[B_]["mismatch"] and bets[B_]["expect"] == "lost")
check("верные ставки и ставка на матч — без пометки", not bets[C_]["mismatch"] and not bets[D_]["mismatch"] and bets[M_]["expect"] == "won" and not bets[M_]["mismatch"])
check("итоги карт по линии видны с источником", [(m["map_no"], m["winner"], m["source"]) for m in d["maps"]] == [(1, "away", "fonbet"), (2, "away", "fonbet")])
check("имя игрока в ставке", bets[A_]["user"] == f"@u{P1}")

print("\n== Пересчёт админом (только в пользу игрока)")
r = c.post("/api/v2/betcheck/fix", headers=HP, json={"kind": "cslive", "id": D_, "result": "won"})
check("игроку нельзя → 403", r.status_code == 403)
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": C_, "result": "refund"})
check("выигрыш → возврат (меньше выплаты) — нельзя, подсказка про «Списать баллы»", r.status_code == 400 and "Списать" in r.json()["detail"])
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": C_, "result": "lost"})
check("засчитать проигрыш — нельзя", r.status_code == 400)
b1 = bal(P1)
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": D_, "result": "refund"})
check("проигрыш → возврат: +20 000", r.status_code == 200 and bal(P1) - b1 == 20_000 and r.json()["delta"] == 20_000, r.text)
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": D_, "result": "won"})
check("возврат → выигрыш: доплата только разницы (34 000 − 20 000 = 14 000)", r.status_code == 200 and r.json()["delta"] == 14_000 and bal(P1) - b1 == 34_000, r.text)
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": D_, "result": "won"})
check("повторно — нельзя (уже выигрыш)", r.status_code == 400 and bal(P1) - b1 == 34_000)
sql("""INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, best_of, amount, odds, status, payout, created_at)
       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (P1, E, "CS2", "live", "tot:2.5", "over", "Тотал карт больше 2.5", 3, 10_000, 2.0, "lost", 0, core.now_iso()))
es = sql("SELECT MAX(id) FROM esm_bets", fetch=True)[0][0]
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "esm", "id": es, "result": "won"})
check("доп. рынок тоже можно пересчитать: +20 000", r.status_code == 200 and r.json()["delta"] == 20_000)
sql("INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
    (P1, ED, "8100", "map", "home", "r", "Team Spirit", "Team Spirit — победа (карта 1)", 1, 5000, 2.0, core.now_iso()))
dl = sql("SELECT MAX(id) FROM dota_live_bets", fetch=True)[0][0]
check("нерассчитанную ставку пересчитать нельзя", c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "dotalive", "id": dl, "result": "won"}).status_code == 400)
check("неизвестный вид / ставка → 400 / 404", c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "x", "id": 1, "result": "won"}).status_code == 400
      and c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": 99999, "result": "won"}).status_code == 404)
d = c.get(f"/api/v2/betcheck/event/{E}", headers=HA).json()
b1 = bal(P1)
r = c.post("/api/v2/betcheck/fix", headers=HA, json={"kind": "cslive", "id": A_, "result": "won"})
check("ставка на Magic (карта 1): проигрыш → выигрыш, +190 000, запись в журнале", r.status_code == 200 and bal(P1) - b1 == 190_000
      and sql("SELECT COUNT(*) FROM transactions WHERE ref=? AND note LIKE 'Пересчёт ставки%'", (f"clb:{A_}",), fetch=True)[0][0] == 1)
check("ошибочный выигрыш WBT разбор сам не списывает", sql("SELECT status FROM cs_live_bets WHERE id=?", (B_,), fetch=True)[0][0] == "won")
d = c.get(f"/api/v2/betcheck/event/{E}", headers=HA).json()
check("в разборе ставка Magic карта 1 — выигрыш ✓, без пометки", {b["id"]: b for b in d["bets"]}[A_]["mismatch"] is False and "check" not in d)
check("матч не найден → 404", c.get("/api/v2/betcheck/event/999999", headers=HA).status_code == 404)


print("\n== Отчёт по ставкам: новые виды ставок")
sql("""INSERT INTO market_bets (user_id, event_id, market, pick, label, amount, odds, status, payout, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
    (P1, E, "total", "over", "Тотал больше 2.5", 7_000, 1.85, "refund", 7_000, core.now_iso()))
sql("INSERT INTO mx_bets (user_id, amount, total_odds, status, created_at) VALUES (?,?,?,?,?)", (P2u, 3_000, 4.2, "pending", core.now_iso()))
mx = sql("SELECT MAX(id) FROM mx_bets", fetch=True)[0][0]
sql("INSERT INTO mx_legs (bet_id, event_id, market, pick, label, odds) VALUES (?,?,?,?,?,?)", (mx, E, "1x2", "1", "П1", 2.0))
sql("INSERT INTO mx_legs (bet_id, event_id, market, pick, label, odds) VALUES (?,?,?,?,?,?)", (mx, ED, "total", "over", "Тотал карт больше 2.5", 2.1))
check("игроку отчёт закрыт", c.get("/api/admin/bets-report", headers=HP).status_code == 403)
rep = c.get("/api/admin/bets-report", headers=HA).json()
types = {}
for x in rep:
    types.setdefault(x["type"], []).append(x)
check("в отчёте Live CS2 (5 ставок на матч Magic)", len(types.get("Live CS2", [])) == 5, list(types))
check("в отчёте Live Dota 2", len(types.get("Live Dota 2", [])) == 1 and types["Live Dota 2"][0]["event"] == "Team Spirit — Tundra · Team Spirit — победа (карта 1)")
check("в отчёте доп. рынок CS2 · live", [x["choice"] for x in types.get("Доп. рынок CS2 · live", [])] == ["Тотал карт больше 2.5"], list(types))
check("рынок футбола: возврат подписан как void («Возврат» в app.js)", types.get("Рынок") and types["Рынок"][0]["status"] == "void")
ex = (types.get("Экспресс+") or [{}])[0]
check("экспресс+ с событиями ног", ex.get("event") == "Magic — WBT Academy (П1); Team Spirit — Tundra (Тотал карт больше 2.5)" and ex.get("odds") == 4.2, ex)
live = next(x for x in types["Live CS2"] if x["id"] == A_)
check("строка live: игрок, матч + исход (app.js показывает только event), выбор, сумма, кф, статус", live["user"] == "Игрок" and live["event"] == "Magic — WBT Academy · Magic — победа (карта 1)" and live["choice"] == "Magic — победа (карта 1)"
      and live["points"] == 100_000 and live["odds"] == 1.9 and live["status"] == "won", live)
check("отчёт по-прежнему не больше 50 строк и отсортирован по времени", len(rep) <= 50 and [x["time"] for x in rep] == sorted([x["time"] for x in rep], reverse=True))

c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
