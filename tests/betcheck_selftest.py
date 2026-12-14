"""
Самопроверка исправлений расчёта live-ставок (случай «Magic — WBT Academy»):
  * академия / второй / женский состав ≠ основной (dotalive.same_team), неоднозначная пара в линии Fonbet не привязывается;
  * победа на карте — только если новый счёт в линии продержался (мигнувший счёт не засчитывается) — CS2 и Dota 2;
  * автосверка карт CS2 с PandaScore после матча: ошибочно проигранные доплачиваются, ошибочно выигранные — админу;
  * админский «🔎 Разбор ставки»: поиск, источники, вердикт, пересчёт только в пользу игрока.
    python tests/livefix_selftest.py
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
os.environ.pop("LIVE_MAP_CONFIRM_S", None)
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, cslive, dotabet, feed, fonodds
from extras.dotalive import same_team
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


print("\n== Команды: академия ≠ основной состав")
for a, b, exp in [("WBT", "WBT Academy", False), ("Magic", "Magic Academy", False), ("NAVI", "NAVI Junior", False), ("Vitality", "Vitality.Bee", False),
                  ("MOUZ", "MOUZ NXT", False), ("Spirit", "Spirit 2", False), ("Imperial", "Imperial Fe", False), ("Astralis", "Astralis Talent", False),
                  ("WBT", "WBT.A", False), ("Team Spirit", "Spirit", True), ("FaZe Clan", "FaZe", True), ("Tundra Esports", "Tundra", True),
                  ("Falcons", "Team Falcons", True), ("Virtus.pro", "Virtus pro", True), ("WBT Academy", "WBT Academy", True), ("G2 Esports", "G2", True)]:
    check(f"«{a}» {'=' if exp else '≠'} «{b}»", same_team(a, b) == exp)

print("\n== Пара в линии Fonbet")
mk = lambda fid, t1, t2: {"fid": fid, "t1": t1, "t2": t2, "children": {}}
line = [mk(11, "Magic", "WBT"), mk(12, "WBT Academy", "Magic"), mk(13, "Aurora", "Nemiga")]
m, sw = fonodds.pair({"home": "Magic", "away": "WBT Academy"}, line)
check("«Magic — WBT Academy» → матч академии (12), команды перевёрнуты", m and m["fid"] == 12 and sw is True, (m, sw))
m, sw = fonodds.pair({"home": "Magic", "away": "WBT"}, line)
check("«Magic — WBT» → матч основного состава (11), не академии", m and m["fid"] == 11 and sw is False, (m, sw))
m, sw = fonodds.pair({"home": "Team Magic", "away": "WBT Esports"}, [mk(21, "Magic", "WBT"), mk(22, "Magic Gaming", "WBT")])
check("два одинаково похожих матча — не привязываем (лучше без линии, чем по чужому)", m is None, m)
m, sw = fonodds.pair({"home": "Aurora Gaming", "away": "Nemiga"}, line)
check("обычный случай: «Aurora Gaming» ~ «Aurora»", m and m["fid"] == 13 and sw is False)

print("\n== Счёт карт должен продержаться")
P, Q = {}, {}
T = 1000.0
check("первый снимок 0:0 — базовый", cslive.track_series(P, Q, 1, (0, 0), T, 20) is None and P[1] == (0, 0))
check("мигнул 1:0 — пока не засчитываем", cslive.track_series(P, Q, 1, (1, 0), T + 1, 20) is None)
check("через 10 с вернулся 0:0 — карту не засчитали, база прежняя", cslive.track_series(P, Q, 1, (0, 0), T + 11, 20) is None and P[1] == (0, 0) and 1 not in Q)
check("0:1 держится 10 с — ждём", cslive.track_series(P, Q, 1, (0, 1), T + 20, 20) is None and cslive.track_series(P, Q, 1, (0, 1), T + 30, 20) is None)
check("0:1 держится 21 с — карта 1 за гостем", cslive.track_series(P, Q, 1, (0, 1), T + 41, 20) == (1, "away") and P[1] == (0, 1))
cslive.track_series(P, Q, 1, (1, 2), T + 50, 20)
check("скачок сразу на две карты — новый счёт принят без победителя", cslive.track_series(P, Q, 1, (1, 2), T + 71, 20) is None and P[1] == (1, 2))
P2 = {1: (0, 0)}
check("LIVE_MAP_CONFIRM_S=0 — сразу, как раньше", cslive.track_series(P2, {}, 1, (1, 0), T, 0) == (1, "home"))
check("по умолчанию ждём 20 с", cslive.CONFIRM_S == 20)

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


print("\n== Dota 2: мигнувший счёт в линии не засчитывает карту")
ED = add_event("Team Spirit — Tundra", "Dota 2", now - timedelta(minutes=50), "ps:dota2:700", "closed", None)
dotabet.track_fon_series(ED, {"status": "ok", "series": (0, 0), "swap": False})
w1 = dotabet.track_fon_series(ED, {"status": "ok", "series": (1, 0), "swap": False})
w2 = dotabet.track_fon_series(ED, {"status": "ok", "series": (0, 0), "swap": False})
check("0:0 → 1:0 → 0:0 подряд: итога карты нет", w1 is None and w2 is None and not sql("SELECT 1 FROM dota_map_results WHERE event_id=?", (ED,), fetch=True))

# ---------------------------------------------------------------- PandaScore: Magic 2:1 WBT Academy
PS = {
    "555": {"status": "finished", "number_of_games": 3, "winner_id": 1, "opponents": [{"opponent": {"id": 1, "name": "Magic"}}, {"opponent": {"id": 2, "name": "WBT Academy"}}],
            "games": [{"position": 1, "status": "finished", "winner": {"id": 1}}, {"position": 2, "status": "finished", "winner": {"id": 2}},
                      {"position": 3, "status": "finished", "winner": {"id": 1}}]},
    "556": {"status": "finished", "number_of_games": 3, "winner_id": 1, "opponents": [{"opponent": {"id": 1, "name": "A"}}, {"opponent": {"id": 2, "name": "B"}}],
            "games": [{"position": 1, "status": "finished", "winner": {"id": 1}}]},          # неполные карты
    "557": {"status": "finished", "number_of_games": 3, "winner_id": 2, "opponents": [{"opponent": {"id": 1, "name": "C"}}, {"opponent": {"id": 2, "name": "D"}}],
            "games": []},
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
E2 = add_event("A — B", "CS2", now - timedelta(hours=5), "ps:csgo:556")
cs_bet(P1, E2, "map", "home", "A", 2, 5_000, 2.0, "lost")
E3 = add_event("C — D", "CS2", now - timedelta(hours=60), "ps:csgo:557", result="2")
cs_bet(P1, E3, "map", "home", "C", 1, 5_000, 2.0, "lost")

print("\n== Разбор ставки (до автосверки)")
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

print("\n== Автосверка карт с PandaScore")
b1, b2 = bal(P1), bal(P2u)
n = cslive.reconcile()
check("доплачена 1 ошибочно проигранная ставка", n == 1, n)
check("ставка на Magic (карта 1) → выигрыш 190 000, баланс +190 000", sql("SELECT status, payout FROM cs_live_bets WHERE id=?", (A_,), fetch=True)[0] == ("won", 190_000)
      and bal(P1) - b1 == 190_000, (bal(P1) - b1))
check("ошибочный выигрыш WBT не списан (только админу)", sql("SELECT status FROM cs_live_bets WHERE id=?", (B_,), fetch=True)[0][0] == "won" and bal(P2u) == b2)
check("верные ставки не тронуты", sql("SELECT status FROM cs_live_bets WHERE id IN (?,?) ORDER BY id", (C_, D_), fetch=True) == [("won",), ("lost",)])
check("итог карты 1 исправлен (pandascore-fix), карта 3 добавлена",
      sql("SELECT map_no, winner, source FROM cs_map_results WHERE event_id=? ORDER BY map_no", (E,), fetch=True)
      == [(1, "home", "pandascore-fix"), (2, "away", "fonbet"), (3, "home", "pandascore")])
check("в журнале — «Пересчёт live-ставки CS2 (сверка карт)»", sql("SELECT COUNT(*) FROM transactions WHERE user_id=? AND ref=? AND note LIKE 'Пересчёт live-ставки CS2%'",
                                                                  (P1, f"clb:{A_}"), fetch=True)[0][0] == 1)
chk = dict(zip(("status", "fixed", "note"), sql("SELECT status, fixed, note FROM cs_map_checks WHERE event_id=?", (E,), fetch=True)[0]))
check("сверка записана: fixed, доплачено 1, ошибочно выиграно 1", chk["status"] == "fixed" and chk["fixed"] == 1 and "1" in (chk["note"] or ""), chk)
check("неполные карты PandaScore (матч 4 ч назад) — не трогаем, ждём", not sql("SELECT 1 FROM cs_map_checks WHERE event_id=?", (E2,), fetch=True))
check("нет карт и прошло > 48 ч — сверку прекращаем (nodata)", sql("SELECT status FROM cs_map_checks WHERE event_id=?", (E3,), fetch=True) == [("nodata",)])
calls = len(PCALLS)
check("повторная сверка: проверенные матчи не трогаем, недавний неполный — не раньше чем через 3 мин", cslive.reconcile() == 0 and len(PCALLS) == calls)
check("баланс не задвоился", bal(P1) - b1 == 190_000)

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
check("после сверки в разборе: ставка Magic карта 1 — выигрыш ✓, автосверка видна", {b["id"]: b for b in d["bets"]}[A_]["mismatch"] is False and d["check"]["status"] == "fixed")
check("матч не найден → 404", c.get("/api/v2/betcheck/event/999999", headers=HA).status_code == 404)

c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
