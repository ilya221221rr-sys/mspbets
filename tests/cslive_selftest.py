"""
Самопроверка: CS2 live в ленте (extras/cslive.py), общая линия Fonbet для Dota и CS2 (extras/fonodds.py),
live-ставки в истории и их выкуп (extras/livebets.py + /api/history, /api/cashout), быстрые данные Dota (extras/dotart.py):
    python tests/cslive_selftest.py
Локальная база, сеть не нужна: линия Fonbet, Steam и PandaScore подменяются.
"""
import copy
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
STEAM_TMP = os.path.join(tempfile.mkdtemp(), "s.json")
os.environ.update(LIVE_MAP_CONFIRM_S="0", BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_DELAY="1", DOTABET_SOURCE="model", CSBET_DELAY="0.6", DOTALIVE_FIXTURE=STEAM_TMP)
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import requests as _rq
import app as A
from extras import core, cslive as CL, dotabet as B, dotalive as DLV, dotart as RT, fonodds as FO, livebets as LB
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


def give(uid, amount):
    conn = core.ctx.get_db(); core.adjust(conn, uid, amount, "admin", "тест"); conn.commit(); conn.close()


def kind_sum(uid, kind):
    return sql("select coalesce(sum(amount),0) from transactions where user_id=? and kind=?", (uid, kind), fetch=True)[0][0]


def fair(a, b):
    return (1 / a) / (1 / a + 1 / b)


def wait_disc():
    for _ in range(80):
        if not FO._disc["busy"] and FO._disc["ok_t"]:
            return
        time.sleep(0.05)


# ====================================================================== фейковая линия Fonbet
F = {"series": (1, 0), "rounds": (9, 7), "map": (1.6, 2.3), "match": (1.3, 3.4), "block": False, "place": "live", "calls": [],
     "fail": False, "map_no": 2}
DOTA_ROOT = {"id": 500, "level": 1, "sportId": 10, "team1": "Team Spirit", "team2": "Gaimin Gladiators", "place": "live"}
CS_ROOT = {"id": 700, "level": 1, "sportId": 20, "team1": "Natus Vincere", "team2": "FaZe Clan", "place": "live"}
CS_SPIRIT = {"id": 600, "level": 1, "sportId": 21, "team1": "Team Spirit", "team2": "Gaimin Gladiators", "place": "line"}


def kid(n):
    return 700 + n


def fon_get(path, params, timeout):
    F["calls"].append((path, params.get("eventId")))
    if F["fail"]:
        raise _rq.ConnectionError("линия не отвечает")
    if path == "/events/listBase":
        time.sleep(0.2)
        return {"sports": [{"id": 10, "name": "Dota 2. DreamLeague"}, {"id": 20, "name": "Counter-Strike. IEM Katowice. Bo3"},
                           {"id": 21, "name": "CS2. Европа. Pro League"}, {"id": 30, "name": "Футбол. Англия"}],
                "events": [DOTA_ROOT, {"id": 501, "parentId": 500, "level": 2, "sportId": 10, "name": "1-я карта"},
                           CS_ROOT, {"id": 701, "parentId": 700, "level": 2, "sportId": 20, "name": "1-я карта"},
                           {"id": 702, "parentId": 700, "level": 2, "sportId": 20, "name": "2-я карта"},
                           {"id": 709, "parentId": 700, "level": 2, "sportId": 20, "name": "Показатели 2-я карта"},
                           CS_SPIRIT, {"id": 900, "level": 1, "sportId": 30, "team1": "Natus Vincere", "team2": "FaZe Clan"}],
                "customFactors": []}, 6000
    if path == "/events/event" and params["eventId"] == 700:
        n = sum(F["series"]) + 1
        fac = [{"e": 700, "factors": [{"f": 921, "v": F["match"][0], **({"b": True} if F["block"] else {})}, {"f": 923, "v": F["match"][1]}]},
               {"e": kid(n), "factors": [{"f": 921, "v": F["map"][0]}, {"f": 923, "v": F["map"][1]}]}]
        return {"packetVersion": int(time.time() * 1000), "events": [{**CS_ROOT, "place": F["place"]},
                                                                       {"id": kid(n), "parentId": 700, "level": 2, "name": f"{n}-я карта"}],
                "customFactors": fac, "eventBlocks": [],
                "eventMiscs": [{"id": 700, "score1": F["series"][0], "score2": F["series"][1]},
                               {"id": kid(n), "score1": F["rounds"][0], "score2": F["rounds"][1]}]}, 900
    if path == "/events/event" and params["eventId"] == 500:
        return {"packetVersion": 1, "events": [DOTA_ROOT], "customFactors": [{"e": 500, "factors": [{"f": 921, "v": 1.8}, {"f": 923, "v": 1.95}]}],
                "eventMiscs": [{"id": 500, "score1": 0, "score2": 1}]}, 500
    if path == "/events/event" and params["eventId"] == 600:
        return {"packetVersion": 1, "events": [CS_SPIRIT], "customFactors": [], "eventMiscs": []}, 300
    raise _rq.HTTPError("404")


FO._http_get = fon_get
FO.POLL_TTL = 0

# ====================================================================== линия: Dota и CS2 вместе
print("\n== Линия Fonbet: Dota 2 и CS2 в одной загрузке")
line = fon_get("/events/listBase", {}, 1)[0]; F["calls"].clear()
cs = {m["fid"]: m for m in FO.sport_matches(line, "cs")}
check("CS: «Counter-Strike…» и «CS2. …» — матчи 700 и 600; футбол и Dota не попали", set(cs) == {700, 600}, cs.keys())
check("CS: карты 1 и 2 (без «Показатели»), турнир с «Bo3»", cs[700]["children"] == {1: 701, 2: 702} and "Bo3" in cs[700]["tour"])
check("Dota по-прежнему только свой матч", [m["fid"] for m in FO.dota_matches(line)] == [500])

now = datetime.now(timezone.utc)
iso = lambda d: d.strftime(CL.ISO)


def add_event(sport, title, minutes_ago=30, status="closed", o1=1.8, o2=2.0):
    with core.db() as conn:
        return conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                            (sport, title, iso(now - timedelta(minutes=minutes_ago)), status, o1, None, o2, core.now_iso())).lastrowid


c = TestClient(A.app)
c.__enter__()
UID = 901
H = {"X-Telegram-Init-Data": init_data(UID, "Контра")}
c.get("/api/me", headers=H)
give(UID, 60_000_000)
E_CS = add_event("CS2", "FaZe Clan — Natus Vincere")          # хозяин FaZe = team2 Fonbet (swap)
E_CS2 = add_event("CS2", "Team Spirit — Gaimin Gladiators")   # CS-состав Spirit (не путать с Dota)
E_CS3 = add_event("CS2", "Astralis — Vitality")               # букмекер не ведёт
E_FUT = add_event("CS2", "MOUZ — G2", minutes_ago=-120)       # ещё не скоро — линию не трогаем
E_D = add_event("Dota 2", "Gaimin Gladiators — Spirit")

FO._reset_for_tests(); CL._reset_for_tests(); DLV._reset_for_tests()
r = c.get("/api/v2/cslive/live", headers=H).json()
check("первый запрос: линия качается в фоне, live-матчей пока нет", r["games"] == [] and r["refresh"] == 5, r)
wait_disc()
fd = FO._disc["found"]
check("одна загрузка линии: CS2 FaZe—NaVi ↔ 700 (swap), CS2 Spirit—Gaimin ↔ 600, а не Dota-матч 500",
      fd.get(E_CS, {}).get("fid") == 700 and fd[E_CS]["swap"] is True and fd.get(E_CS2, {}).get("fid") == 600
      and F["calls"].count(("/events/listBase", None)) == 1, {k: v.get("fid") for k, v in fd.items()})
check("матч, который начнётся через 2 часа, в поиск не попал", E_FUT not in FO._disc["tried"])

# Dota-модуль регистрирует свои матчи — CS-пары не теряются, Dota-матч находит СВОЮ пару
FO._disc["t"] = 0
FO.update([{"id": E_D, "home": "Gaimin Gladiators", "away": "Spirit"}], [(E_D, 2)])
wait_disc()
check("Dota: событие ленты ↔ Dota-матч 500; CS-пары остались", FO._disc["found"].get(E_D, {}).get("fid") == 500
      and FO._disc["found"].get(E_CS, {}).get("fid") == 700, {k: v.get("fid") for k, v in FO._disc["found"].items()})

CL._state["t"] = 0
r = c.get("/api/v2/cslive/live", headers=H).json()
gs = {g["event_id"]: g for g in r["games"]}
check("в ленте только матч, который букмекер ведёт в live (Spirit—Gaimin ещё «line», Astralis нет в линии)", list(gs) == [E_CS], list(gs))
g = gs[E_CS]
check("счёт по картам с точки зрения ленты: FaZe 0 : 1 NaVi, идёт 2-я карта", g["maps"] == [0, 1] and g["map_no"] == 2, g)
check("раунды 2-й карты: FaZe 7 : 9 NaVi", g["rounds"] == [7, 9], g["rounds"])
check("BO3 из названия турнира", g["best_of"] == 3)
mk = {m["key"]: m for m in g["markets"]}
check("рынки: карта 2 и матч, оба открыты", mk["map"]["open"] and mk["match"]["open"] and mk["map"]["title"] == "Победа на карте 2", mk)
check("кэфы: без маржи букмекера + наша 8% (FaZe = team2 Fonbet)",
      mk["map"]["odds"]["home"] == B.qodds(fair(2.3, 1.6)) and mk["map"]["odds"]["away"] == B.qodds(fair(1.6, 2.3))
      and mk["match"]["odds"]["home"] == B.qodds(fair(3.4, 1.3)), mk)
check("лимит 10 000 000, задержка из CSBET_DELAY", g["max"] == 10_000_000 and g["delay"] == 0.6)

# чистые функции
q = {"swap": False, "series": (1, 1), "rounds": (3, 2), "map": (1.02, 25.0, False), "match": (1.9, 1.9, True), "tour": "IEM. Bo3"}
gg = CL.game_from_quote({"id": 1, "title": "A — B", "home": "A", "away": "B"}, q)
m2 = {m["key"]: m for m in gg["markets"]}
check("почти решено (> 95%) → рынок закрыт; приостановлен у букмекера → закрыт", not m2["map"]["open"] and "почти" in m2["map"]["reason"]
      and not m2["match"]["open"] and "Приостановлено" in m2["match"]["reason"], m2)
gg = CL.game_from_quote({"id": 1, "title": "A — B", "home": "A", "away": "B"}, {**q, "series": (2, 0), "map": (1.5, 2.5, False)})
check("серия решена (2:0 в BO3) → рынки закрыты", not gg["open"] and gg["markets"][0]["reason"] == "Серия уже решена")
gg = CL.game_from_quote({"id": 1, "title": "A — B", "home": "A", "away": "B", "league": "BLAST. Bo1"}, {**q, "tour": None, "series": (0, 0)})
check("BO1 — только рынок карты", [m["key"] for m in gg["markets"]] == ["map"])
check("победитель карты по счёту карт: 1:0 → 1:1 = гость; скачок на 2 — не угадываем",
      CL._map_winner((1, 0), (1, 1)) == (2, "away") and CL._map_winner((0, 0), (1, 1)) is None and CL._map_winner(None, (1, 0)) is None)

# ====================================================================== ставки
print("\n== CS2: приём live-ставки в два шага")
P = "/api/v2/cslive/bet/"
check("больше 10 000 000 — 400", c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "map", "pick": "home", "odds": 2, "amount": 10_000_001}).status_code == 400)
check("неверный исход — 400", c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "map", "pick": "r", "odds": 2, "amount": 1000}).status_code == 400)
check("матч не в live — 409", c.post(P + "start", headers=H, json={"event_id": E_CS3, "market": "map", "pick": "home", "odds": 2, "amount": 1000}).status_code == 409)
o_map = mk["map"]["odds"]["home"]
b0 = kind_sum(UID, "bet")
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "map", "pick": "home", "odds": o_map, "amount": 3_000_000}).json()
check("шаг 1: заявка, деньги не списаны", s["ok"] and s["wait"] == 0.6 and kind_sum(UID, "bet") == b0, s)
r2 = c.post(P + "confirm", headers=H, json={"token": s["token"]}).json()
check("раньше задержки → «подождите»", not r2["ok"] and r2.get("wait"), r2)
time.sleep(0.65)
r3 = c.post(P + "confirm", headers=H, json={"token": s["token"]}).json()
check("шаг 2: принято по тому же кэфу, «FaZe Clan — победа (карта 2)»", r3["ok"] and r3["odds"] == o_map and r3["label"] == "FaZe Clan — победа (карта 2)", r3)
check("списано 3 000 000 (журнал «bet», «Live-ставка CS2: …»)", kind_sum(UID, "bet") - b0 == -3_000_000
      and sql("select count(*) from transactions where user_id=? and note like 'Live-ставка CS2:%'", (UID,), fetch=True)[0][0] == 1)
row = sql("select market, pick, team, map_no, best_of, maps_home, maps_away, rounds_home, rounds_away, status from cs_live_bets where id=?", (r3["id"],), fetch=True)[0]
check("в базе: карта 2 из BO3, счёт 0:1, раунды 7:9", tuple(row) == ("map", "home", "FaZe Clan", 2, 3, 0, 1, 7, 9, "pending"), row)
BET_MAP = r3["id"]

# кэф упал за задержку
o_m = mk["match"]["odds"]["away"]
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "match", "pick": "away", "odds": o_m, "amount": 2_000_000}).json()
F["match"] = (1.2, 4.5)
time.sleep(0.65)
r4 = c.post(P + "confirm", headers=H, json={"token": s["token"]}).json()
check("кэф NaVi на матч упал за 5 с → «Кэф изменился», не списано", not r4["ok"] and r4["changed"] and r4["odds"] < o_m
      and kind_sum(UID, "bet") - b0 == -3_000_000, r4)
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "match", "pick": "away", "odds": r4["odds"], "amount": 2_000_000}).json()
time.sleep(0.65)
r5 = c.post(P + "confirm", headers=H, json={"token": s["token"]}).json()
check("по новому кэфу — принято", r5["ok"] and r5["label"] == "Natus Vincere — победа (матч)", r5)
BET_MATCH = r5["id"]
F["block"] = True
CL._state["t"] = 0
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "match", "pick": "away", "odds": 1.1, "amount": 1000})
check("рынок приостановлен у букмекера → 409", s.status_code == 409 and "Приостановлено" in s.json()["detail"], s.text)
F["block"] = False
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "map", "pick": "home", "odds": 99, "amount": 1000}).json()
check("«слишком хороший» кэф на старте → сразу «Кэф изменился»", not s["ok"] and s["changed"])
my = c.get("/api/v2/cslive/mybets", headers=H).json()["bets"]
check("мои live-ставки CS2: две, с возможной выплатой", len(my) == 2 and my[0]["potential"] == core.pay(2_000_000, r5["odds"]))

# ====================================================================== история и выкуп
print("\n== История: live-ставки, карточка и выкуп")
CL._state["t"] = 0
hist = c.get("/api/history", headers=H).json()
lv = [h for h in hist if h["kind"] == "cslive"]
check("в истории две live-ставки CS2 (kind cslive, «CS2 · Live»)", len(lv) == 2 and all(h["sport"] == "CS2 · Live" for h in lv), hist)
hm = next(h for h in lv if h["id"] == BET_MATCH)
check("формат как у ординара: название матча, исход «📈 Live: …», кэф, ставка, 1 строка исхода",
      hm["title"] == "FaZe Clan — Natus Vincere" and hm["choice"] == "📈 Live: Natus Vincere — победа (матч)" and hm["points"] == 2_000_000
      and hm["locked_odds"] == r5["odds"] and hm["status"] == "pending" and len(hm["legs"]) == 1, hm)
p_away = 1 - round(fair(4.5, 1.2), 4)   # FaZe (хозяин) = team2 Fonbet: П2 4.5; NaVi — П1 1.2 (p рынка — 4 знака)
exp = int(2_000_000 * r5["odds"] * p_away * 0.93)
check("цена выкупа = ставка × кэф × вероятность без маржи × 0.93", hm["cashout_offer"] == exp, (hm["cashout_offer"], exp))
o = c.get(f"/api/cashout/offer?kind=cslive&id={BET_MATCH}", headers=H).json()
check("/api/cashout/offer для live — та же цена", o["offer"] == exp, o)
check("чужая ставка — 404", c.get(f"/api/cashout/offer?kind=cslive&id={BET_MATCH}", headers={"X-Telegram-Init-Data": init_data(902, "Ч")}).status_code == 404)
F["block"] = True
CL._state["t"] = 0
check("рынок приостановлен → выкупа нет", c.get(f"/api/cashout/offer?kind=cslive&id={BET_MATCH}", headers=H).json()["offer"] is None)
rc = c.post("/api/cashout", headers=H, json={"kind": "cslive", "id": BET_MATCH, "expected": exp})
check("выкуп при приостановке — 400, ставка в ожидании", rc.status_code == 400 and sql("select status from cs_live_bets where id=?", (BET_MATCH,), fetch=True)[0][0] == "pending", rc.text)
F["block"] = False
F["match"] = (1.25, 4.0)    # NaVi стали чуть менее вероятными → цена ниже показанной
rc = c.post("/api/cashout", headers=H, json={"kind": "cslive", "id": BET_MATCH, "expected": exp})
check("цена упала → 409 с новой ценой", rc.status_code == 409 and "изменилась" in rc.json()["detail"], rc.text)
new = c.get(f"/api/cashout/offer?kind=cslive&id={BET_MATCH}", headers=H).json()["offer"]
cs0 = kind_sum(UID, "cashout")
rc = c.post("/api/cashout", headers=H, json={"kind": "cslive", "id": BET_MATCH, "expected": new}).json()
check("выкуп по новой цене: +сумма, журнал «cashout»", rc["ok"] and rc["amount"] == new and kind_sum(UID, "cashout") - cs0 == new, rc)
check("ставка «cashed», повторный выкуп — 400", sql("select status, payout from cs_live_bets where id=?", (BET_MATCH,), fetch=True)[0] == ("cashed", new)
      and c.post("/api/cashout", headers=H, json={"kind": "cslive", "id": BET_MATCH}).status_code == 400)
hc = next(h for h in c.get("/api/history", headers=H).json() if h["kind"] == "cslive" and h["id"] == BET_MATCH)
check("в истории: «Выкуплена», сумма выкупа", hc["status"] == "cashed" and hc["cashout"] == new and hc["cashout_offer"] is None, hc)

# ====================================================================== расчёт карты по счёту в линии
print("\n== Расчёт live-ставок CS2")
F["series"], F["rounds"] = (1, 1), (0, 0)        # FaZe (team2) взяли 2-ю карту
CL._state["t"] = 0
r = c.get("/api/v2/cslive/live", headers=H).json()
g = r["games"][0]
check("началась 3-я карта: счёт 1:1, рынок «карта 3»", g["maps"] == [1, 1] and g["map_no"] == 3 and g["markets"][0]["title"] == "Победа на карте 3", g)
check("итог 2-й карты записан: победил хозяин (FaZe)", sql("select winner, source from cs_map_results where event_id=? and map_no=2", (E_CS,), fetch=True) == [("home", "fonbet")])
check("ставка на 2-ю карту больше не выкупается (карта завершена)", c.get(f"/api/cashout/offer?kind=cslive&id={BET_MAP}", headers=H).json()["offer"] is None)
w0 = kind_sum(UID, "win")
n = CL.settle()
check("сверка: ставка на FaZe (карта 2) выиграла, выплата = ставка × кэф", n == 1 and kind_sum(UID, "win") - w0 == core.pay(3_000_000, o_map)
      and sql("select status from cs_live_bets where id=?", (BET_MAP,), fetch=True)[0][0] == "won")
check("повторная сверка ничего не делает", CL.settle() == 0)

# матч: по результату события ленты
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "match", "pick": "home",
                                          "odds": g["markets"][1]["odds"]["home"], "amount": 1_000_000}).json()
time.sleep(0.65)
rm = c.post(P + "confirm", headers=H, json={"token": s["token"]}).json()
s = c.post(P + "start", headers=H, json={"event_id": E_CS, "market": "map", "pick": "away",
                                          "odds": g["markets"][0]["odds"]["away"], "amount": 1_000_000}).json()
time.sleep(0.65)
rmap3 = c.post(P + "confirm", headers=H, json={"token": s["token"]}).json()
check("ставки на матч (FaZe) и на 3-ю карту (NaVi) приняты", rm.get("ok") and rmap3.get("ok") and "карта 3" in rmap3["label"], (rm, rmap3))
check("пока матч не рассчитан и карта не сыграна — ждём", CL.settle() == 0)
F["place"] = "line"                               # матч ушёл из live-линии (закончился)
sql("update events set status='settled', result='1' where id=?", (E_CS,))
with core.db() as conn:
    conn.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                 (E_CS, "panda", "ps:csgo:4242", "IEM", "panda/csgo", "FaZe Clan", "Natus Vincere", iso(now), core.now_iso()))
from extras import feed as FD
FD.PANDA_TOKEN = "t"
FD._panda = lambda path, params=None: {"opponents": [{"opponent": {"id": 11}}, {"opponent": {"id": 22}}],
                                       "games": [{"position": 1, "status": "finished", "winner": {"id": 22}},
                                                 {"position": 2, "status": "finished", "winner": {"id": 11}},
                                                 {"position": 3, "status": "finished", "winner": {"id": 11}}]} if path == "/matches/4242" else {}
w0 = kind_sum(UID, "win")
n = CL.settle()
check("матч FaZe (П1 ленты) — выиграла; 3-я карта (NaVi) — проиграла по PandaScore games[]", n == 2
      and sql("select status from cs_live_bets where id=?", (rm["id"],), fetch=True)[0][0] == "won"
      and sql("select status from cs_live_bets where id=?", (rmap3["id"],), fetch=True)[0][0] == "lost"
      and kind_sum(UID, "win") - w0 == core.pay(1_000_000, rm["odds"]))
# возврат: карта так и не нашлась за 24 ч
sql("""insert into cs_live_bets (user_id, event_id, market, pick, team, label, map_no, amount, odds, created_at)
       values (?,?,?,?,?,?,?,?,?,?)""", (UID, E_CS3, "map", "home", "Astralis", "Astralis — победа (карта 1)", 1, 500_000, 1.9,
                                          (now - timedelta(hours=25)).isoformat()))
rf0 = kind_sum(UID, "refund")
check("карта не нашлась за 24 ч → возврат ставки", CL.settle() == 1 and kind_sum(UID, "refund") - rf0 == 500_000)

# ====================================================================== Dota 2 Live: история и выкуп
print("\n== Dota 2 Live: ставки в истории и выкуп")
steam = json.load(open("tests/fixtures/dotalive_steam.json", encoding="utf-8"))
json.dump(steam, open(STEAM_TMP, "w"))
DLV._reset_for_tests()
FO._http_get = lambda *a, **k: (_ for _ in ()).throw(_rq.ConnectionError("нет"))
L = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()["game"]["live"]
mk = {m["key"]: m for m in L["markets"]}
s = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "match", "pick": "r", "odds": mk["match"]["odds"]["r"], "amount": 2_000_000}).json()
time.sleep(1.05)
rd = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": s["token"]}).json()
check("Dota live-ставка принята", rd.get("ok"), rd)
hd = next((h for h in c.get("/api/history", headers=H).json() if h["kind"] == "dotalive"), None)
check("в истории — «Dota 2 · Live», название матча из ленты, «📈 Live: Team Spirit — победа (матч)»", hd and hd["sport"] == "Dota 2 · Live"
      and hd["title"] == "Gaimin Gladiators — Spirit" and hd["choice"] == "📈 Live: Team Spirit — победа (матч)", hd)
p_r = next(m for m in c.get("/api/v2/dotalive/match/8123456789", headers=H).json()["game"]["live"]["markets"] if m["key"] == "match")["p"]
exp_d = int(2_000_000 * rd["odds"] * p_r * 0.93)
check("цена выкупа Dota = ставка × кэф × вероятность Radiant-команды × 0.93", hd["cashout_offer"] == exp_d, (hd["cashout_offer"], exp_d))
c0 = kind_sum(UID, "cashout")
rc = c.post("/api/cashout", headers=H, json={"kind": "dotalive", "id": rd["id"], "expected": hd["cashout_offer"]}).json()
check("выкуп Dota live: +сумма, ставка «cashed», сверка её больше не трогает", rc["ok"] and kind_sum(UID, "cashout") - c0 == rc["amount"]
      and sql("select status from dota_live_bets where id=?", (rd["id"],), fetch=True)[0][0] == "cashed" and B.settle() == 0, rc)
E_OPEN = add_event("Футбол", "Arsenal — Chelsea", minutes_ago=-600, status="open", o1=2.1, o2=3.2)
rp = c.post("/api/predict", headers=H, json={"event_id": E_OPEN, "choice": "1", "points": 10_000})
hh = c.get("/api/history", headers=H).json()
hs = [h for h in hh if h["kind"] == "single"]
check("обычный ординар в той же истории (kind single, с ценой выкупа), сортировка по времени — новые сверху",
      rp.status_code == 200 and len(hs) == 1 and hs[0]["title"] == "Arsenal — Chelsea" and hh[0]["kind"] == "single"
      and [h["created_at"] for h in hh] == sorted([h["created_at"] for h in hh], reverse=True), (rp.text[:200], hh[:2]))
H3 = {"X-Telegram-Init-Data": init_data(903, "Новый")}
check("история без live-ставок — как раньше (пустой список)", c.get("/api/history", headers=H3).json() == [])
check("неизвестный kind по-прежнему идёт в обычный выкуп (404 для несуществующей ставки)",
      c.get("/api/cashout/offer?kind=single&id=999999", headers=H).status_code in (200, 404))
# карта: ставка на 2-ю карту — после смены игры (match_id другой) выкупа нет
b = {"event_id": E_D, "match_id": "999", "market": "map", "side": "r", "team": "Team Spirit", "status": "pending", "amount": 1000, "odds": 2.0}
check("ставка на карту другой игры (карта завершена) — выкупа нет", LB.offer_for("dotalive", b) is None)

# ====================================================================== быстрые данные Dota (realtime)
print("\n== Dota 2 Live: быстрые данные (GetRealtimeStats)")
TW = RT.tower_world()
check("башни текущего патча прочитаны из web/dotamap.js: 22 шт. в координатах мира", len(TW) == 22 and all(-9000 < t[2] < 9000 for t in TW))
AX, BX, AY, BY = 16900.0, 120.0, 16700.0, -80.0
blds = [{"team": 2 if t[0] == "r" else 3, "type": 0, "tier": t[1], "lane": 9, "x": (t[2] - BX) / AX, "y": (t[3] - BY) / AY, "destroyed": False} for t in TW]
blds.append({"team": 2, "type": 2, "tier": 0, "x": 0.9, "y": 0.9})   # не башня — пропускается
fit = RT.fit(blds)
check("подгонка по башням восстановила масштаб и сдвиг", fit and abs(fit[0] - AX) < 1 and abs(fit[1] - BX) < 1 and abs(fit[2] - AY) < 1 and abs(fit[3] - BY) < 1, fit)
check("мало башен / мусор — подгонки нет", RT.fit(blds[:3]) is None and RT.fit([{**b, "x": (i * 37 % 11) / 10, "y": (i * 53 % 7) / 10} for i, b in enumerate(blds)]) is None)
g0 = DLV.norm_steam(copy.deepcopy(steam["result"]["games"][0]))
hero0 = g0["radiant"]["players"][0]["hero"]
rt = {"match": {"matchid": g0["id"], "game_time": g0["time"] + 12},
      "teams": [{"team_number": 2, "score": g0["radiant"]["score"] + 1, "players": [{"heroid": hero0, "kill_count": 9, "death_count": 1, "assists_count": 4,
                                                                                    "net_worth": 25000, "level": 20, "x": (1000 - BX) / AX, "y": (-2000 - BY) / AY}]},
                {"team_number": 3, "score": g0["dire"]["score"], "players": []}], "buildings": blds}
ok_ = RT.apply(g0, rt, fit)
p0 = g0["radiant"]["players"][0]
check("наложено: время +12 с, счёт +1, K/D/A, позиция героя в координатах мира", ok_ and g0["rt"] and p0["k"] == 9 and abs(p0["x"] - 1000) <= 1
      and abs(p0["y"] + 2000) <= 1 and g0["time"] == DLV.norm_steam(steam["result"]["games"][0])["time"] + 12, p0)
g1 = DLV.norm_steam(copy.deepcopy(steam["result"]["games"][0]))
check("realtime старее данных лиги — не накладывается", not RT.apply(g1, {**rt, "match": {"matchid": g1["id"], "game_time": g1["time"] - 30}}))
check("снимок другой игры — не накладывается", not RT.apply(g1, {**rt, "match": {"matchid": "1", "game_time": g1["time"] + 5}}))

# overlay: только для открытых игр; server_steam_id из GetTopLiveGame раз в минуту
calls = []


def fake_get(url, params=None):
    calls.append(url.rstrip("/").split("/")[-3])
    if "GetTopLiveGame" in url:
        return {"game_list": [{"match_id": int(g0["id"]), "server_steam_id": "9000"}] if params["partner"] == 0 else []}
    if "GetRealtimeStats" in url:
        assert params["server_steam_id"] == "9000"
        return {**rt, "match": {"matchid": g0["id"], "game_time": 99999}}
    raise AssertionError(url)


RT._reset_for_tests()
DLV._get = fake_get
DLV.FIXTURE, DLV.STEAM_KEY = "", "k"
gs = [DLV.norm_steam(copy.deepcopy(x)) for x in steam["result"]["games"]]
check("никто не смотрит — Steam realtime не запрашивается", RT.overlay(gs) == 0 and not calls)
RT.viewed(g0["id"])


def bg_done(t=5):
    t0 = time.time()
    while RT._busy and time.time() - t0 < t:
        time.sleep(0.02)


n1 = RT.overlay(gs)          # фон: GetTopLiveGame
bg_done()
n2 = RT.overlay(gs)          # фон: GetRealtimeStats
bg_done()
n = RT.overlay(gs)           # наложено то, что пришло
gv = next(x for x in gs if x["id"] == g0["id"])
check("открытая игра: GetTopLiveGame (4 партнёра) → GetRealtimeStats в фоне → наложено", n1 == 0 and n == 1 and gv["time"] == 99999
      and gv["rt"] and calls.count("IDOTA2Match_570") == 4 and calls.count("IDOTA2MatchStats_570") == 1, (n1, n2, n, calls))
calls.clear()
RT._snap[str(g0["id"])] = (time.time() - 5, RT._snap[str(g0["id"])][1])
RT.overlay(gs)
bg_done()
check("повтор: server_steam_id уже известен — только GetRealtimeStats", calls == ["IDOTA2MatchStats_570"], calls)
# медленный Steam не тормозит цикл Dota 2 Live (а с ним — опрос кэфов Fonbet)
_fast_get = DLV._get


def slow_get(url, params=None):
    time.sleep(1.5)
    return _fast_get(url, params)


DLV._get = slow_get
RT._snap[str(g0["id"])] = (time.time() - 5, RT._snap[str(g0["id"])][1])
t0 = time.time()
RT.overlay(gs)
dt = time.time() - t0
check("Steam отвечает 1.5 с — overlay не ждёт (< 0.3 с), прежние данные наложены", dt < 0.3, round(dt, 2))
bg_done()
DLV._get = _fast_get
RT.ON = False
calls.clear()
check("DOTALIVE_REALTIME=0 — выключено", RT.overlay(gs) == 0 and not calls)
RT.ON = True
DLV.FIXTURE = STEAM_TMP

# ====================================================================== кэфы Fonbet не «застывают»
print("\n== Кэфы Fonbet в Dota 2 Live не застывают")
D = {"o": (1.8, 1.95), "slow": 0.0, "n500": 0, "n600": 0}


def fon3(path, params, timeout):
    eid = params.get("eventId")
    if eid == 500:
        D["n500"] += 1
        if D["slow"]:
            time.sleep(D["slow"])
        return {"packetVersion": D["n500"], "events": [DOTA_ROOT, {"id": 501, "parentId": 500, "level": 2, "name": "1-я карта"},
                                                        {"id": 502, "parentId": 500, "level": 2, "name": "2-я карта"}],
                "customFactors": [{"e": 500, "factors": [{"f": 921, "v": D["o"][0]}, {"f": 923, "v": D["o"][1]}]},
                                  {"e": 502, "factors": [{"f": 921, "v": 1.7}, {"f": 923, "v": 2.1}]}],
                "eventMiscs": [{"id": 500, "score1": D.get("series", (1, 0))[0], "score2": D.get("series", (1, 0))[1]}]}, 500
    if eid == 600:
        D["n600"] += 1
    return fon_get(path, params, timeout)


FO._http_get = fon3
FO._reset_for_tests(); DLV._reset_for_tests()
B.SOURCE = "fonbet"
_fetch_orig = DLV.fetch
DLV.refresh(force=True)
wait_disc()
st = DLV.refresh(force=True)
g = st["games"].get("8123456789")
m0 = g and g["live"] and next((m for m in g["live"]["markets"] if m["key"] == "match"), None)
check("Fonbet-источник: рынок «матч» открыт по кэфам линии", m0 and m0["open"] and g["live"]["source"] == "fonbet",
      g and g["live"] and (g["live"]["reason"], g["live"].get("fon_status"), g["live"].get("fon_err")))
D["o"] = (2.6, 1.5)
DLV.fetch = lambda: ("steam", None, "Steam 503")
n_before = D["n500"]
DLV._state["t"] = 0.1
st = DLV.refresh()
g = st["games"].get("8123456789")
m1 = g and g["live"] and next((m for m in g["live"]["markets"] if m["key"] == "match"), None)
check("Steam не ответил: игра осталась, линия опрошена, кэф «матч» обновился", g and D["n500"] > n_before and m1 and m0
      and m1["p"] != m0["p"] and st["error"] == "Steam 503", (m0 and m0["p"], m1 and m1["p"], D["n500"] - n_before))
check("повтор Steam — через обычный TTL (≤ 5 с)", 0 < DLV.STEAM_TTL - (time.time() - DLV._state["t"]) <= DLV.STEAM_TTL)
DLV.fetch = _fetch_orig

# опрос, который ещё идёт, второй раз не запускается
D["slow"], D["n500"] = 0.8, 0
evs_d = DLV._cached_events()
t1 = threading.Thread(target=FO.update, args=(evs_d, [(E_D, 2)]), kwargs={"force": True})
t1.start(); time.sleep(0.15)
FO.update(evs_d, [(E_D, 2)])
t1.join(); D["slow"] = 0
check("пока опрос матча идёт, второй не запускается", D["n500"] == 1, D["n500"])
q = FO.quote(E_D, 2)
check("после медленного ответа снимок свежий, кэфы на месте", q["status"] == "ok" and q["match"] and q["match"][0] == 2.6, q)

# CS2: матч, который у букмекера ещё не в live, — раз в IDLE_POLL
FO._disc["found"][E_CS2] = {"fid": 600, "children": {}, "swap": False, "live": False, "tour": "CS2"}
ev_cs2 = {"id": E_CS2, "home": "Team Spirit", "away": "Gaimin Gladiators"}
D["n600"] = 0
FO.update([ev_cs2], [(E_CS2, 1)], kind="cs", idle_ttl=30)
FO.update([ev_cs2], [(E_CS2, 1)], kind="cs", idle_ttl=30)
check("CS2 не в live у букмекера: повторный опрос не раньше чем через 30 с", D["n600"] == 1, D["n600"])
FO.update([ev_cs2], [(E_CS2, 1)], kind="cs", idle_ttl=30, force=True)
check("…а перед ставкой (force) — опрашивается сразу", D["n600"] == 2, D["n600"])
FO._feeds["cs"] = [ev_cs2, {"id": 1, "home": "A", "away": "B"}]
FO.update([ev_cs2], [], kind="cs", register=False)
check("разовый опрос одного матча (приём ставки CS2) не урезает список матчей для поиска в линии", len(FO._feeds["cs"]) == 2)

# ====================================================================== расчёт ставок на карту Dota по линии
print("\n== Dota: ставка на карту рассчитывается сразу после карты (счёт карт в линии)")
# лента: «Gaimin Gladiators — Spirit», у букмекера team1 = Team Spirit → swap; счёт карт в линии 1:0 = Spirit ведёт
B._reset_for_tests()
D.update(series=(1, 0), slow=0)


def add_map_bet(pick, team):
    with core.db() as conn:
        conn.execute("""INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, best_of,
                        wins_home, wins_away, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (UID, E_D, "8123456789", "map", pick, "r" if pick == "away" else "d", team, f"{team} — победа (карта 2)", 2, 3, 0, 1,
                      100_000, 2.0, core.now_iso()))
        return conn.execute("SELECT max(id) FROM dota_live_bets").fetchone()[0]


b_home, b_away = add_map_bet("home", "Gaimin Gladiators"), add_map_bet("away", "Team Spirit")
st_of = lambda i: sql("select status from dota_live_bets where id=?", (i,), fetch=True)[0][0]
DLV._state["t"] = time.time() - 600            # Dota 2 Live давно никто не открывал
B.settle()
check("никто не смотрит Dota 2 Live — расчёт сам освежил данные (Steam + линия)", time.time() - DLV._state["t"] < 30, time.time() - DLV._state["t"])
check("карта ещё идёт (счёт карт в линии не менялся) — ставки ждут", st_of(b_home) == "pending" and st_of(b_away) == "pending")
D["series"] = (1, 1)                            # Gaimin (team2 у букмекера = хозяин ленты) взял карту 2
w0 = kind_sum(UID, "win")
B.settle()
check("счёт карт в линии 1:0 → 1:1: карту 2 взял хозяин ленты — ставка на него выиграла, на гостя проиграла",
      st_of(b_home) == "won" and st_of(b_away) == "lost" and kind_sum(UID, "win") - w0 == 200_000, (st_of(b_home), st_of(b_away)))
check("результат карты записан (dota_map_results, источник fonbet)",
      sql("select winner, source from dota_map_results where event_id=? and map_no=2", (E_D,), fetch=True) == [("home", "fonbet")])
check("Steam ещё показывает карту 2 (задержка DotaTV), а ставка уже рассчитана", "8123456789" in DLV._state["games"])
# скачок счёта сразу на 2 карты (пропустили промежуточный) — не угадываем
B._reset_for_tests()
B.track_fon_series(E_D, {"status": "ok", "series": (0, 0), "swap": True})
check("счёт вырос сразу на две карты — победителя не выдумываем", B.track_fon_series(E_D, {"status": "ok", "series": (1, 1), "swap": True}) is None)
B.SOURCE = "model"

print(f"\nИтого: {OK} ✓, {FAIL} ✗")
c.__exit__(None, None, None)
sys.exit(1 if FAIL else 0)
