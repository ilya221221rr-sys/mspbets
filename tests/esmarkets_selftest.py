"""
Самопроверка: доп. рынки киберспорта (extras/esmarkets.py) — прематч-кэфы по линии Fonbet поверх модели, рынки серии и карт,
раунды CS2, статистика Dota, live (по live-линии), приём ставок, слежение за счётом, расчёт, история и выкуп:
    python tests/esmarkets_selftest.py
Локальная база, сеть не нужна: линия Fonbet, PandaScore и OpenDota подменяются.
"""
import hashlib
import hmac
import json
import logging
import math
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
                  DOTABET_SOURCE="model", ESM_DELAY="0.5", PANDASCORE_TOKEN="test")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import requests as _rq
import app as A
from extras import askai, core, esmarkets as E, esports_odds, feed, fonodds as FO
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


def near(a, b, eps=1e-6):
    return abs(a - b) < eps


# ====================================================================== 1. математика
print("\n== Математика рынков")
p = 0.6
d3 = E.series_dist(3, [p, p, p])
check("BO3: распределение счёта суммируется в 1, счета 2:0/2:1/1:2/0:2", near(sum(d3.values()), 1) and set(d3) == {(2, 0), (2, 1), (1, 2), (0, 2)})
check("BO3: «хоть одну карту» = 1−(1−p)²", near(sum(v for (x, y), v in d3.items() if x >= 1), 1 - (1 - p) ** 2))
check("BO3: тотал больше 2.5 = 2p(1−p)", near(sum(v for (x, y), v in d3.items() if x + y > 2.5), 2 * p * (1 - p)))
d5 = E.series_dist(5, [p] * 5)
check("BO5: 6 счетов, сумма 1; серия = series_prob из esports_odds", len(d5) == 6 and near(sum(d5.values()), 1)
      and near(sum(v for (x, y), v in d5.items() if x == 3), esports_odds.series_prob(p, 5)))
d2 = E.series_dist(2, [p, p])
check("BO2: 2:0 / 1:1 / 0:2", near(d2[(2, 0)], p * p) and near(d2[(1, 1)], 2 * p * (1 - p)))
check("сила на карту из серии — обратная функция", near(E.map_p_from_series(esports_odds.series_prob(0.63, 3), 3), 0.63, 1e-4))
check("BO2 с ничьей: p карты из П1/П2 = √(P1/P2)", near(E.base_p(1 / 0.36, 1 / 0.48, 1 / 0.16, 2), 0.6, 1e-9))
pf = E.solve_future(3, 1, 0, 0.55, 0.85)
dl = E.series_dist(3, [0.5, 0.55, pf], 1, 0)
check("live: p будущих карт подобрана под вероятность матча букмекера", near(sum(v for (x, y), v in dl.items() if x == 2), 0.85, 1e-4))
check("CS2: конец карты 13:11, не конец 13:12/12:12; овертайм 16:14, 16:12, 19:17; не конец 16:15",
      E.cs_ended(13, 11) and not E.cs_ended(13, 12) and not E.cs_ended(12, 12) and E.cs_ended(16, 14) and E.cs_ended(12, 16)
      and E.cs_ended(19, 17) and not E.cs_ended(16, 15))
check("финальный счёт раундов и победитель", E.cs_final_ok(13, 9, "home") and not E.cs_final_ok(13, 9, "away") and not E.cs_final_ok(12, 9, "home"))
rd = E.cs_rounds_dist(0.6)
check("модель раундов: сумма 1, карта у хозяина ≈ p, средний тотал 21–24", near(sum(rd.values()), 1, 1e-6)
      and abs(sum(v for (x, y), v in rd.items() if x > y) - 0.6) < 0.02 and 21 <= sum((x + y) * v for (x, y), v in rd.items()) <= 24)
rl = E.cs_rounds_dist(0.7, 10, 4)
check("модель раундов от текущего счёта 10:4: все исходы законченные и не меньше текущего", all(E.cs_ended(x, y) and x >= 10 and y >= 4 for x, y in rl))
o_h, o_a = E.qodds(0.6), E.qodds(0.4)
check("маржа 8%: 1/кэф ≈ 1.08 (с округлением вниз)", 1.08 <= 1 / o_h + 1 / o_a <= 1.13, (o_h, o_a))
fs = {921: (2.0, None, False), 923: (1.8, None, False), 927: (1.25, "+1.5", False), 928: (3.6, "-1.5", False),
      930: (2.1, "2.5", False), 931: (1.7, "2.5", False), 1696: (1.5, "3", False), 1697: (2.5, "3", False)}
fl = E.fon_lines(fs, swap=True)
check("строки Fonbet с перестановкой команд: П1/П2, фора хозяина −1.5 (= team2), тотал 2.5; целая линия 3 отброшена",
      fl["win"] == (1.8, 2.0) and fl["hcp"] == {-1.5: (3.6, 1.25)} and fl["tot"] == {2.5: (2.1, 1.7)}, fl)
check("заблокированный фактор — строки нет", E.fon_lines({**fs, 930: (2.1, "2.5", True)}, False)["tot"] == {})
check("pick_lines: линия ближе всего к 50% и соседние", E.pick_lines(lambda L: 1 / (1 + math.exp((L - 21.6) / 3)), [x + 0.5 for x in range(17, 31)]) == [19.5, 21.5, 23.5])

# ====================================================================== 2. линия Fonbet и база
F = {"series": (1, 0), "rounds": (8, 5), "map": (1.5, 2.6), "match": (1.2, 4.5), "calls": [], "fail": False, "place": "live"}
DOTA = {"id": 1000, "level": 1, "sportId": 10, "team1": "Team Spirit", "team2": "Tundra Esports", "place": "line"}
CSP = {"id": 2000, "level": 1, "sportId": 20, "team1": "Natus Vincere", "team2": "FaZe Clan", "place": "line"}
CSL = {"id": 3000, "level": 1, "sportId": 20, "team1": "Vitality", "team2": "MOUZ", "place": "live"}
DTL = {"id": 4000, "level": 1, "sportId": 10, "team1": "BetBoom Team", "team2": "Xtreme Gaming", "place": "live"}
CSP_FAC = [{"e": 2000, "factors": [{"f": 921, "v": 2.0}, {"f": 923, "v": 1.8}, {"f": 927, "v": 1.25, "pt": "+1.5"}, {"f": 928, "v": 3.6, "pt": "-1.5"},
                                   {"f": 930, "v": 2.1, "pt": "2.5"}, {"f": 931, "v": 1.7, "pt": "2.5"}]},
           {"e": 2001, "factors": [{"f": 921, "v": 1.9}, {"f": 923, "v": 1.9}, {"f": 930, "v": 1.85, "pt": "21.5"}, {"f": 931, "v": 1.95, "pt": "21.5"},
                                   {"f": 927, "v": 2.4, "pt": "-3.5"}, {"f": 928, "v": 1.55, "pt": "+3.5"}]}]


def kid(n):
    return 3000 + n


def fon_get(path, params, timeout):
    F["calls"].append((path, params.get("eventId")))
    if F["fail"]:
        raise _rq.ConnectionError("линия не отвечает")
    if path == "/events/listBase":
        return {"sports": [{"id": 10, "name": "Dota 2. DreamLeague"}, {"id": 20, "name": "Counter-Strike. IEM. Bo3"}],
                "events": [DOTA, {"id": 1001, "parentId": 1000, "level": 2, "sportId": 10, "name": "1-я карта"},
                           CSP, {"id": 2001, "parentId": 2000, "level": 2, "sportId": 20, "name": "1-я карта"},
                           {"id": 2002, "parentId": 2000, "level": 2, "sportId": 20, "name": "2-я карта"},
                           CSL, {"id": 3001, "parentId": 3000, "level": 2, "sportId": 20, "name": "1-я карта"},
                           DTL, {"id": 4003, "parentId": 4000, "level": 2, "sportId": 10, "name": "3-я карта"}],
                "customFactors": [{"e": 1000, "factors": [{"f": 921, "v": 1.6}, {"f": 923, "v": 2.3}]}] + CSP_FAC,
                "eventBlocks": []}, 9000
    if path == "/events/event" and params["eventId"] == 2000:
        return {"events": [CSP, {"id": 2001, "parentId": 2000, "name": "1-я карта"}, {"id": 2003, "parentId": 2000, "name": "3-я карта"}],
                "customFactors": CSP_FAC, "eventBlocks": []}, 800
    if path == "/events/event" and params["eventId"] == 1000:
        return {"events": [DOTA], "customFactors": [{"e": 1000, "factors": [{"f": 921, "v": 1.6}, {"f": 923, "v": 2.3}]}]}, 300
    if path == "/events/event" and params["eventId"] == 3000:
        n = sum(F["series"]) + 1
        fac = [{"e": 3000, "factors": [{"f": 921, "v": F["match"][0]}, {"f": 923, "v": F["match"][1]}]},
               {"e": kid(n), "factors": [{"f": 921, "v": F["map"][0]}, {"f": 923, "v": F["map"][1]}]}]
        return {"packetVersion": int(time.time() * 1000), "events": [{**CSL, "place": F["place"]}, {"id": kid(n), "parentId": 3000, "level": 2, "name": f"{n}-я карта"}],
                "customFactors": fac, "eventBlocks": [],
                "eventMiscs": [{"id": 3000, "score1": F["series"][0], "score2": F["series"][1]}, {"id": kid(n), "score1": F["rounds"][0], "score2": F["rounds"][1]}]}, 900
    if path == "/events/event" and params["eventId"] == 4000:
        return {"packetVersion": int(time.time() * 1000), "events": [DTL, {"id": 4003, "parentId": 4000, "level": 2, "name": "3-я карта"}],
                "customFactors": [{"e": 4000, "factors": [{"f": 921, "v": 1.7}, {"f": 923, "v": 2.1}]},
                                  {"e": 4003, "factors": [{"f": 921, "v": 1.7}, {"f": 923, "v": 2.1}]}],
                "eventMiscs": [{"id": 4000, "score1": 1, "score2": 1}, {"id": 4003, "score1": 7, "score2": 4}]}, 600
    raise _rq.HTTPError("404")


FO._http_get = fon_get
FO.POLL_TTL = 0

PANDA = {}


def panda(path, params=None):
    mid = path.rsplit("/", 1)[-1]
    if mid in PANDA:
        return PANDA[mid]
    raise _rq.HTTPError("404")


feed._panda = panda
feed.PANDA_TOKEN = "test"

OD = {"pro": [], "match": {}, "calls": []}
_real_get = _rq.get


class _R:
    def __init__(self, data, code=200):
        self._d, self.status_code = data, code

    def json(self):
        return self._d


def fake_get(url, *a, **k):
    if "api.opendota.com" in url:
        OD["calls"].append(url)
        if url.endswith("/proMatches"):
            return _R(OD["pro"])
        mid = url.rsplit("/", 1)[-1]
        return _R(OD["match"].get(mid), 200 if mid in OD["match"] else 404)
    return _real_get(url, *a, **k)


E.requests.get = fake_get

NOTES = []
_nm = core.notify_many
core.notify_many = lambda conn, items: NOTES.extend(items or [])

now = datetime.now(timezone.utc)
iso = lambda d: d.strftime(E.ISO)


def add_event(sport, title, minutes=180, status="open", o1=1.8, ox=None, o2=2.0, bo=3):
    with core.db() as conn:
        eid = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                           (sport, title, iso(now + timedelta(minutes=minutes)), status, o1, ox, o2, core.now_iso())).lastrowid
        h, a = title.split(" — ")
        conn.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (eid, "panda", f"ps:{'dota2' if sport == 'Dota 2' else 'csgo'}:{eid * 10}", "Лига", "panda/x", h, a,
                      iso(now + timedelta(minutes=minutes)), core.now_iso()))
    E._bo_ext[f"ps:{'dota2' if sport == 'Dota 2' else 'csgo'}:{eid * 10}"] = bo
    return eid


c = TestClient(A.app)
c.__enter__()
UID, ADM = 951, 1
H = {"X-Telegram-Init-Data": init_data(UID, "Кибер")}
HA = {"X-Telegram-Init-Data": init_data(ADM, "Админ")}
c.get("/api/me", headers=H); c.get("/api/me", headers=HA)
give(UID, 100_000_000)

E_D = add_event("Dota 2", "Team Spirit — Tundra Esports", o1=1.7, o2=2.1)
E_C = add_event("CS2", "FaZe Clan — Natus Vincere", minutes=300, o1=1.9, o2=1.9)     # хозяин FaZe = team2 Fonbet (swap)
E_N = add_event("CS2", "Astralis — G2", minutes=360, o1=1.6, o2=2.3)                  # нет в линии
E_2 = add_event("Dota 2", "OG — Team Liquid", minutes=240, o1=3.1, ox=2.4, o2=2.9, bo=2)
E_L = add_event("CS2", "Vitality — MOUZ", minutes=-40, status="closed", o1=1.5, o2=2.6)  # идёт
E_1 = add_event("CS2", "Heroic — Falcons", minutes=400, o1=1.8, o2=2.0, bo=1)
E_DL = add_event("Dota 2", "BetBoom Team — Xtreme Gaming", minutes=-90, status="closed", o1=1.8, o2=2.0)  # идёт, 1:1

print("\n== Прематч: линия Fonbet поверх модели")
FO._reset_for_tests(); E._reset_for_tests()
for ev in (E_D, E_C, E_N, E_2, E_L, E_1, E_DL):
    sql("UPDATE events SET status=status WHERE id=?", (ev,))
E._bo_ext.update({f"ps:{'dota2' if s == 'Dota 2' else 'csgo'}:{e * 10}": b for e, s, b in
                  ((E_D, "Dota 2", 3), (E_C, "CS2", 3), (E_N, "CS2", 3), (E_2, "Dota 2", 2), (E_L, "CS2", 3), (E_1, "CS2", 1), (E_DL, "Dota 2", 3))})
n = E.discover()
check("одна загрузка линии: пары Dota Spirit—Tundra, CS FaZe—NaVi (swap), Vitality—MOUZ и BetBoom—XG (live); Astralis нет",
      n == 4 and E._pairs[E_C]["swap"] is True and E._pairs[E_D]["m"]["fid"] == 1000 and E_L in E._pairs and E_N not in E._pairs, list(E._pairs))
check("полные снимки — только для ближайших прематч-матчей (не live)", ("/events/event", 2000) in F["calls"] and ("/events/event", 3000) not in F["calls"])
check("в снимке нашлась 3-я карта CS-матча", E._pairs[E_C]["m"]["children"].get(3) == 2003)
check("пара передана в fonodds для live-опроса", FO._disc["found"].get(E_L, {}).get("fid") == 3000)
ev_c = sql("SELECT odds_1, odds_x, odds_2 FROM events WHERE id=?", (E_C,), fetch=True)[0]
want = tuple(esports_odds.apply_margin([1 / 1.8, 1 / 2.0], 0.08))
check("П1/П2 FaZe—NaVi = линия Fonbet без её маржи + наша 8% (FaZe — team2)", (ev_c[0], ev_c[2]) == want and ev_c[1] is None, (ev_c, want))
ev_d = sql("SELECT odds_1, odds_2 FROM events WHERE id=?", (E_D,), fetch=True)[0]
check("Dota Spirit—Tundra: тоже по линии", tuple(ev_d) == tuple(esports_odds.apply_margin([1 / 1.6, 1 / 2.3], 0.08)), ev_d)
check("Astralis—G2 (нет в линии): кэфы модели не тронуты", sql("SELECT odds_1, odds_2 FROM events WHERE id=?", (E_N,), fetch=True)[0] == (1.6, 2.3))
check("идущий матч (closed) не перезаписан", sql("SELECT odds_1 FROM events WHERE id=?", (E_L,), fetch=True)[0][0] == 1.5)
src = dict(sql("SELECT event_id, src FROM esm_events", fetch=True))
check("источник записан: fonbet / model", src.get(E_C) == "fonbet" and src.get(E_D) == "fonbet" and src.get(E_N) == "model", src)
bo = dict(sql("SELECT event_id, bo FROM esm_events", fetch=True))
check("формат серии сохранён в базе (переживёт перезапуск)", bo.get(E_C) == 3 and bo.get(E_2) == 2, bo)
check("хук ленты: overlay отдаёт ту же цифру, что в базе", E.overlay("CS2", "FaZe Clan", "Natus Vincere", (1.9, None, 1.9), 3, "ps:x:1")[::2] == want
      and E._bo_ext.get("ps:x:1") == 3)
check("хук ленты: матча нет в линии — модель как есть", E.overlay("CS2", "Astralis", "G2", (1.6, None, 2.3), 3) == (1.6, None, 2.3))
check("хук ленты: серия с ничьей, а у букмекера ничьей нет — модель", E.overlay("CS2", "FaZe Clan", "Natus Vincere", (2.5, 3.0, 2.6), 2) == (2.5, 3.0, 2.6))
check("хук ленты: не киберспорт — без изменений", E.overlay("Футбол", "A", "B", (2.0, 3.0, 4.0)) == (2.0, 3.0, 4.0))
_E1, _E2 = feed.elo_ratings, feed._panda
feed.elo_ratings = lambda g: ({}, {})
feed._panda = lambda path, params=None: [{"id": 77, "begin_at": iso(now + timedelta(hours=5)).replace("+00:00", "Z"), "number_of_games": 3,
                                          "opponents": [{"opponent": {"id": 1, "name": "FaZe Clan"}}, {"opponent": {"id": 2, "name": "Natus Vincere"}}],
                                          "league": {"name": "IEM"}}]
pm = feed.panda_matches("csgo", "CS2")
feed.elo_ratings, feed._panda = _E1, _E2
check("feed.panda_matches: кэфы матча из линии, формат серии запомнен", pm and pm[0]["odds"][::2] == want and E._bo_ext.get("ps:csgo:77") == 3, pm and pm[0]["odds"])

print("\n== Прематч: рынки")
r = c.get("/api/v2/esm/available", headers=H).json()["events"]
check("/available: открытые матчи с числом исходов и источником П1/П2; идущего нет", str(E_C) in r and r[str(E_C)]["src"] == "fonbet"
      and r[str(E_N)]["src"] == "model" and r[str(E_C)]["n"] > 10 and str(E_L) not in r, r)
v = c.get(f"/api/v2/esm/event/{E_C}", headers=H).json()
gs = {g["key"]: g for g in v["groups"]}
check("вкладки: Серия, Карта 1–3", [t["title"] for t in v["tabs"]] == ["Серия", "Карта 1", "Карта 2", "Карта 3"], v["tabs"])
check("точный счёт серии BO3: 4 исхода", [i["pick"] for i in gs["cs"]["items"]] == ["2:0", "2:1", "1:2", "0:2"], gs.get("cs"))
one = {i["pick"]: i for i in gs["one"]["items"]}
check("«хоть одну карту»: NaVi (гость) по форе Fonbet +1.5, FaZe — по модели", one["away"]["src"] == "fonbet"
      and one["away"]["odds"] == E.qodds(1 - E.devig(3.6, 1.25)) and one["home"]["src"] == "model" and "(+1.5)" in one["home"]["label"], one)
tot = {i["pick"]: i for i in gs["tot:2.5"]["items"]}
check("тотал карт 2.5 — по линии Fonbet", tot["over"]["odds"] == E.qodds(E.devig(2.1, 1.7)) and tot["over"]["src"] == "fonbet", tot)
m1 = {i["pick"]: i for i in gs["map:1"]["items"]}
check("победа на карте 1 — кэф карты из линии (1.9/1.9 → 50%)", m1["home"]["p"] == 0.5 and m1["home"]["src"] == "fonbet", m1)
rt = gs.get("rtot:1:21.5")
check("карта 1: тотал раундов 21.5 из линии", rt and rt["items"][0]["odds"] == E.qodds(E.devig(1.85, 1.95)), rt)
rh = gs.get("rhcp:1:3.5")
check("карта 1: фора раундов — FaZe +3.5 (team2 Fonbet) по линии", rh and rh["items"][0]["label"] == "FaZe Clan (+3.5)"
      and rh["items"][0]["odds"] == E.qodds(E.devig(1.55, 2.4)), rh)
check("карта 2: раунды по модели (у букмекера строк нет)", any(k.startswith("rtot:2:") for k in gs) and all(i["src"] == "model" for k, g in gs.items()
                                                                                                    if k.startswith("rtot:2:") for i in g["items"]))
vd = c.get(f"/api/v2/esm/event/{E_D}", headers=H).json()
dk = {g["key"] for g in vd["groups"]}
check("Dota: убийства, длительность, первая кровь, Рошан, башня по картам", {"kills:1:52.5", "dur:1:38.5", "fb:1", "rosh:1", "tower:1", "fb:3"} <= dk, sorted(dk)[:12])
v2 = c.get(f"/api/v2/esm/event/{E_2}", headers=H).json()
k2 = {g["key"] for g in v2["groups"]}
check("BO2: «хоть одну карту» есть, точного счёта и тотала карт нет", "one" in k2 and "cs" not in k2 and not any(k.startswith("tot:") for k in k2), k2)
v1 = c.get(f"/api/v2/esm/event/{E_1}", headers=H).json()
k1 = {g["key"] for g in v1["groups"]}
check("BO1: только раунды карты 1 (без серии и победы на карте)", k1 and all(k.startswith(("rtot:1", "rhcp:1")) for k in k1), k1)
vn = c.get(f"/api/v2/esm/event/{E_N}", headers=H).json()
check("матч без линии: всё по модели", vn["groups"] and all(i["src"] == "model" for g in vn["groups"] for i in g["items"]))

print("\n== Прематч: приём ставок")
b0 = kind_sum(UID, "bet")
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_C, "market": "one", "pick": "away", "amount": 1_000_000, "odds": one["away"]["odds"]}).json()
check("ставка принята сразу (прематч), подпись с рынком", r.get("ok") and r["label"] == "Выиграет хотя бы одну карту: Natus Vincere (+1.5)", r)
check("списание = сумма ставки (журнал)", kind_sum(UID, "bet") - b0 == -1_000_000, kind_sum(UID, "bet") - b0)
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_C, "market": "tot:2.5", "pick": "over", "amount": 1000, "odds": 9.9}).json()
check("кэф ниже показанного → «Кэф изменился» с новым кэфом", r.get("changed") and r["odds"] == tot["over"]["odds"], r)
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_C, "market": "tot:2.5", "pick": "over", "amount": 10_000_001, "odds": 1.5})
check("лимит 10 000 000", r.status_code == 400, r.text)
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_C, "market": "map:9", "pick": "home", "amount": 1000, "odds": 1.5})
check("несуществующий рынок → 409", r.status_code == 409, r.text)
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_C, "market": "tot:2.5", "pick": "over", "amount": 50, "odds": 1.5})
check("минимум 100", r.status_code == 400)
bets = {}
for mk, pk, ev in (("cs", "2:1", E_C), ("map:1", "away", E_C), ("map:3", "home", E_C), ("rtot:1:21.5", "over", E_C), ("tot:2.5", "under", E_C),
                   ("kills:1:52.5", "over", E_D), ("dur:1:38.5", "under", E_D), ("fb:1", "home", E_D), ("rosh:1", "away", E_D), ("tower:1", "home", E_D),
                   ("map:3", "away", E_D), ("one", "home", E_N)):
    vv = c.get(f"/api/v2/esm/event/{ev}", headers=H).json()
    it = next(i for g in vv["groups"] for i in g["items"] if i["market"] == mk and i["pick"] == pk)
    rr = c.post("/api/v2/esm/bet", headers=H, json={"event_id": ev, "market": mk, "pick": pk, "amount": 10_000, "odds": it["odds"]}).json()
    bets[(ev, mk, pk)] = rr.get("id")
check("12 прематч-ставок на разные рынки приняты", all(bets.values()) and len(bets) == 12, bets)
check("ставки видны в «Мои ставки на матч»", len(c.get(f"/api/v2/esm/event/{E_C}", headers=H).json()["my_bets"]) == 6)

print("\n== Live: рынки по live-линии")
E._vcache.clear()
v = c.get(f"/api/v2/esm/event/{E_L}", headers=H).json()
check("фаза live, счёт серии 1:0, идёт карта 2, раунды 8:5", v["phase"] == "live" and v["score"] == [1, 0] and v["map_no"] == 2 and v["rounds"] == [8, 5], v)
gl = {g["key"]: g for g in v["groups"]}
check("точный счёт: 0:2 уже невозможен", [i["pick"] for i in gl["cs"]["items"]] == ["2:0", "2:1", "1:2"], gl.get("cs"))
check("«хоть одну карту»: Vitality уже выиграла карту → только MOUZ", [i["pick"] for i in gl["one"]["items"]] == ["away"], gl.get("one"))
pm_live = E.devig(1.2, 4.5)
cs_items = {i["pick"]: i["p"] for i in gl["cs"]["items"]}
check("вероятность серии из рынков = вероятность матча у букмекера", abs(cs_items["2:0"] + cs_items["2:1"] - pm_live) < 0.002, (cs_items, pm_live))
check("победа на карте 3 и раунды карты 2 (от счёта 8:5)", "map:3" in gl and any(k.startswith("rtot:2:") for k in gl) and "map:2" not in gl, list(gl))
check("каждая группа помечена как live, задержка 0.5 с", all(g.get("live") for g in v["groups"]) and v["delay"] == 0.5)
it = gl["one"]["items"][0]
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_L, "market": "one", "pick": "away", "amount": 20_000, "odds": it["odds"]}).json()
check("live: заявка с токеном и ожиданием", r.get("token") and r["wait"] == 0.5, r)
r2 = c.post("/api/v2/esm/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("подтверждение раньше срока → ждать", r2.get("ok") is False and r2.get("wait"), r2)
time.sleep(0.6)
r2 = c.post("/api/v2/esm/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("через 0.5 с по свежей линии — принята, фаза live", r2.get("ok") and sql("SELECT phase, maps_home FROM esm_bets WHERE id=?", (r2["id"],), fetch=True)[0] == ("live", 1), r2)
LIVE_ONE = r2["id"]
it = next(i for i in gl["cs"]["items"] if i["pick"] == "2:0")
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_L, "market": "cs", "pick": "2:0", "amount": 20_000, "odds": it["odds"]}).json()
F["series"], F["rounds"] = (1, 1), (0, 0)
time.sleep(0.6)
r2 = c.post("/api/v2/esm/bet/confirm", headers=H, json={"token": r["token"]})
check("счёт серии изменился за 0.5 с → 409", r2.status_code == 409 and "Счёт" in r2.json()["detail"], r2.text)
F["series"], F["rounds"] = (1, 0), (8, 5)
sql("DELETE FROM esm_maps WHERE event_id=?", (E_L,))   # искусственный откат счёта в тесте — убираем «карту 2», записанную слежением
E._trk.clear()
E._vcache.clear()
v = c.get(f"/api/v2/esm/event/{E_L}", headers=H).json()
rt_key = next(k for k in (g["key"] for g in v["groups"]) if k.startswith("rtot:2:"))
it = next(g for g in v["groups"] if g["key"] == rt_key)["items"][0]
r = c.post("/api/v2/esm/bet", headers=H, json={"event_id": E_L, "market": rt_key, "pick": "over", "amount": 15_000, "odds": it["odds"]}).json()
time.sleep(0.6)
r2 = c.post("/api/v2/esm/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("live-ставка на тотал раундов карты 2 принята", r2.get("ok"), r2)
LIVE_RT = (r2.get("id"), float(rt_key.split(":")[2]))
F["fail"] = True
FO._snap.clear(); E._vcache.clear()
v = c.get(f"/api/v2/esm/event/{E_L}", headers=H).json()
check("линия не отвечает → рынки закрыты с причиной", not v["groups"] and "не отвечает" in (v["reason"] or ""), v["reason"])
F["fail"] = False

E._vcache.clear()
vdl = c.get(f"/api/v2/esm/event/{E_DL}", headers=H).json()
kdl = [g["key"] for g in vdl["groups"]]
check("Dota live 1:1: фаза live, карта 3, точный счёт 2:1/1:2, без «хоть одну карту» и без раундов",
      vdl["phase"] == "live" and vdl["score"] == [1, 1] and vdl["map_no"] == 3 and "one" not in kdl and not any(k.startswith("r") for k in kdl)
      and [i["pick"] for i in next(g for g in vdl["groups"] if g["key"] == "cs")["items"]] == ["2:1", "1:2"], (vdl.get("score"), kdl, vdl.get("reason")))

print("\n== Live: слежение за счётом и раундами")
E._trk.clear()
ev_l = E.load_event(core.ctx.get_db(), E_L)
E.live_quote(ev_l)
F["rounds"] = (13, 9)
E.live_quote(ev_l)
row = sql("SELECT winner, r_home, r_away FROM esm_maps WHERE event_id=? AND map_no=2", (E_L,), fetch=True)
check("законченный счёт раундов 13:9 записан сразу (карта 2, Vitality)", row == [("home", 13, 9)], row)
F["series"], F["rounds"] = (2, 0), (0, 0)
w = E.live_quote(ev_l)
check("скачок счёта серии 1:0 → 2:0 не портит записанное", sql("SELECT winner, r_home FROM esm_maps WHERE event_id=? AND map_no=2", (E_L,), fetch=True) == [("home", 13)])
E._vcache.clear()
v = c.get(f"/api/v2/esm/event/{E_L}", headers=H).json()
check("серия решена (2:0) → рынки закрыты", not v["groups"] and v["reason"] == "Серия уже решена", v["reason"])
E._trk.clear()
E._trk[E_L] = {"series": (0, 0), "map_no": 1, "rounds": {1: (11, 12)}}
F["series"], F["rounds"] = (0, 1), (0, 0)
E.live_quote(ev_l)
row = sql("SELECT winner, r_home, r_away, source FROM esm_maps WHERE event_id=? AND map_no=1", (E_L,), fetch=True)
check("карта 1 по скачку счёта: победитель есть, счёт раундов 11:12 не финальный → раундов нет (будет возврат)", row == [("away", None, None, "fonbet")], row)
sql("DELETE FROM esm_maps WHERE event_id=? AND map_no=1", (E_L,))

print("\n== История и выкуп")
hist = c.get("/api/history", headers=H).json()
esm = [h for h in hist if h["kind"] == "esm"]
check("ставки доп. рынков в «Истории» (kind esm), live помечены", len(esm) >= 14 and any(h["live"] for h in esm) and any(h["sport"] == "CS2 · Доп. рынок" for h in esm),
      len(esm))
bid = bets[(E_N, "one", "home")]
off = c.get(f"/api/cashout/offer?kind=esm&id={bid}", headers=H).json()["offer"]
check("цена выкупа прематч-ставки > 0", off and off > 0, off)
cb = kind_sum(UID, "cashout")
r = c.post("/api/cashout", headers=H, json={"kind": "esm", "id": bid, "expected": off}).json()
check("выкуп: статус cashed, начисление в журнале", r.get("ok") and sql("SELECT status FROM esm_bets WHERE id=?", (bid,), fetch=True)[0][0] == "cashed"
      and kind_sum(UID, "cashout") - cb == r["amount"], r)
r = c.post("/api/cashout", headers=H, json={"kind": "esm", "id": bid})
check("повторный выкуп — 400", r.status_code == 400)
r = c.get(f"/api/cashout/offer?kind=esm&id={bid}", headers=HA)
check("чужая ставка — 404", r.status_code == 404, r.status_code)
lbl, dossier, meta = askai.bet_dossier(UID, "esm", bets[(E_C, "cs", "2:1")])
check("ИИ в «Поддержке» видит ставку доп. рынка", "Киберспорт" in lbl and meta["legs"][0]["pick"].startswith("Точный счёт"), lbl)
check("ИИ: список ставок включает доп. рынки", any(b["kind"] == "esm" for b in askai.bets_list(UID)))

print("\n== Расчёт")
win0, ref0 = kind_sum(UID, "win"), kind_sum(UID, "refund")
# CS FaZe—NaVi: PandaScore 1:2 (NaVi), карты: 1 — NaVi, 2 — FaZe, 3 — NaVi; раунды карты 1 поймали 9:13
sql("UPDATE events SET status='settled', result='2', starts_at=? WHERE id=?", (iso(now - timedelta(hours=3)), E_C))
ext_c = sql("SELECT ext_id FROM feed_events WHERE event_id=?", (E_C,), fetch=True)[0][0].rsplit(":", 1)[-1]
PANDA[ext_c] = {"status": "finished", "opponents": [{"opponent": {"id": 11}}, {"opponent": {"id": 22}}],
                "games": [{"position": 1, "status": "finished", "winner": {"id": 22}}, {"position": 2, "status": "finished", "winner": {"id": 11}},
                          {"position": 3, "status": "finished", "winner": {"id": 22}}],
                "results": [{"team_id": 11, "score": 1}, {"team_id": 22, "score": 2}]}
sql("INSERT INTO esm_maps (event_id, map_no, winner, r_home, r_away, source, created_at) VALUES (?,?,?,?,?,?,?)", (E_C, 1, "away", 9, 13, "fonbet", core.now_iso()))
# Dota Spirit—Tundra: 2:0, карты по OpenDota
sql("UPDATE events SET status='settled', result='1', starts_at=? WHERE id=?", (iso(now - timedelta(hours=3)), E_D))
ext_d = sql("SELECT ext_id FROM feed_events WHERE event_id=?", (E_D,), fetch=True)[0][0].rsplit(":", 1)[-1]
PANDA[ext_d] = {"status": "finished", "opponents": [{"opponent": {"id": 1}}, {"opponent": {"id": 2}}],
                "games": [{"position": 1, "status": "finished", "winner": {"id": 1}}, {"position": 2, "status": "finished", "winner": {"id": 1}}],
                "results": [{"team_id": 1, "score": 2}, {"team_id": 2, "score": 0}]}
t0 = int((now - timedelta(hours=3)).timestamp())
OD["pro"] = [{"match_id": 8002, "start_time": t0 + 3600, "radiant_name": "Tundra Esports", "dire_name": "Team Spirit", "series_id": 77,
              "radiant_score": 20, "dire_score": 30, "duration": 2700, "radiant_win": False},
             {"match_id": 8001, "start_time": t0 + 60, "radiant_name": "Team Spirit", "dire_name": "Tundra Esports", "series_id": 77,
              "radiant_score": 30, "dire_score": 25, "duration": 2100, "radiant_win": True},
             {"match_id": 9999, "start_time": t0 + 100, "radiant_name": "OG", "dire_name": "Gaimin Gladiators", "series_id": 5,
              "radiant_score": 1, "dire_score": 1, "duration": 60, "radiant_win": True}]
OD["match"]["8001"] = {"objectives": [{"time": 200, "type": "CHAT_MESSAGE_FIRSTBLOOD", "player_slot": 130},
                                      {"time": 600, "type": "building_kill", "key": "npc_dota_goodguys_tower1_mid"},
                                      {"time": 1400, "type": "CHAT_MESSAGE_ROSHAN_KILL", "team": 3}]}
# идущий CS Vitality—MOUZ: Fonbet поймал карту 2 (13:9), PandaScore 2:0, лента — «1»
sql("UPDATE events SET status='settled', result='1' WHERE id=?", (E_L,))
ext_l = sql("SELECT ext_id FROM feed_events WHERE event_id=?", (E_L,), fetch=True)[0][0].rsplit(":", 1)[-1]
PANDA[ext_l] = {"status": "finished", "opponents": [{"opponent": {"id": 5}}, {"opponent": {"id": 6}}],
                "games": [{"position": 1, "status": "finished", "winner": {"id": 5}}, {"position": 2, "status": "finished", "winner": {"id": 5}}],
                "results": [{"team_id": 5, "score": 2}, {"team_id": 6, "score": 0}]}
E._panda.clear()
n = E.settle()
st = {k: sql("SELECT status FROM esm_bets WHERE id=?", (i,), fetch=True)[0][0] for k, i in bets.items()}
check("CS: точный счёт 2:1 (за FaZe) — проигрыш (итог 1:2)", st[(E_C, "cs", "2:1")] == "lost", st)
check("CS: NaVi хоть одну карту — выигрыш; карта 1 за NaVi — выигрыш; карта 3 за FaZe — проигрыш",
      sql("SELECT status FROM esm_bets WHERE market='one' AND event_id=? AND phase='pre'", (E_C,), fetch=True)[0][0] == "won"
      and st[(E_C, "map:1", "away")] == "won" and st[(E_C, "map:3", "home")] == "lost", st)
check("CS: тотал раундов карты 1 (9:13 = 22) больше 21.5 — выигрыш; тотал карт 2.5 меньше — проигрыш",
      st[(E_C, "rtot:1:21.5", "over")] == "won" and st[(E_C, "tot:2.5", "under")] == "lost", st)
check("Dota: убийства 55 > 52.5 — выигрыш; 35 мин < 38.5 — выигрыш",
      st[(E_D, "kills:1:52.5", "over")] == "won" and st[(E_D, "dur:1:38.5", "under")] == "won", st)
check("Dota: первая кровь у Tundra (Spirit — проигрыш), Рошан у Tundra (выигрыш), башня у Tundra (проигрыш)",
      st[(E_D, "fb:1", "home")] == "lost" and st[(E_D, "rosh:1", "away")] == "won" and st[(E_D, "tower:1", "home")] == "lost", st)
check("Dota: карта 3 не сыграна (2:0) → возврат", st[(E_D, "map:3", "away")] == "refund", st)
lv = dict(sql("SELECT id, status FROM esm_bets WHERE event_id=? AND phase='live'", (E_L,), fetch=True))
check("live: MOUZ хоть одну карту при 2:0 — проигрыш", lv[LIVE_ONE] == "lost", lv)
check(f"live: тотал раундов карты 2 (13:9 = 22) vs {LIVE_RT[1]}", lv[LIVE_RT[0]] == ("won" if 22 > LIVE_RT[1] else "lost"), (lv, LIVE_RT))
won_sum = sum(core.pay(a, o) for a, o in sql("SELECT amount, odds FROM esm_bets WHERE status='won' AND user_id=?", (UID,), fetch=True))
check("выплаты в журнале = сумма выигрышей", kind_sum(UID, "win") - win0 == won_sum, (kind_sum(UID, "win") - win0, won_sum))
check("уведомления о выигрышах", any("Ставка сыграла" in t for _, t in NOTES))
check("OpenDota: матчи другой серии не перепутаны (карта 1 = 8001)", E.dota_series(E.load_event(core.ctx.get_db(), E_D), OD["pro"])[1]["match_id"] == 8001)

print("\n== Расхождение источников → возврат и сообщение админу")
E_X = add_event("CS2", "Cloud9 — Liquid", minutes=-200, status="settled", o1=1.8, o2=2.0)
sql("UPDATE events SET result='1' WHERE id=?", (E_X,))
ext_x = sql("SELECT ext_id FROM feed_events WHERE event_id=?", (E_X,), fetch=True)[0][0].rsplit(":", 1)[-1]
PANDA[ext_x] = {"status": "finished", "opponents": [{"opponent": {"id": 7}}, {"opponent": {"id": 8}}], "games": [],
                "results": [{"team_id": 7, "score": 2}, {"team_id": 8, "score": 1}]}
for n_, w_ in ((1, "home"), (2, "home")):
    sql("INSERT INTO esm_maps (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)", (E_X, n_, w_, "fonbet", core.now_iso()))
for mk, pk in (("cs", "2:1"), ("cs", "2:0"), ("tot:2.5", "over")):
    sql("INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, best_of, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (UID, E_X, "CS2", "pre", mk, pk, "тест", 3, 5000, 2.0, iso(now - timedelta(hours=4))))
NOTES.clear(); ref1 = kind_sum(UID, "refund")
E.settle()
xs = [r_[0] for r_ in sql("SELECT status FROM esm_bets WHERE event_id=?", (E_X,), fetch=True)]
check("Fonbet 2:0, PandaScore 2:1 → все ставки серии возвращены", xs == ["refund"] * 3 and kind_sum(UID, "refund") - ref1 == 15000, xs)
check("админ получил сообщение о расхождении (один раз)", sum(1 for u, t in NOTES if u == ADM and "Fonbet 2:0" in t) == 1, NOTES)
E.settle()
check("повторная сверка — без второго сообщения", sum(1 for u, t in NOTES if u == ADM) == 1)

print("\n== Возвраты: нет счёта раундов, матч отменён, нет данных 48 ч")
E_R = add_event("CS2", "Spirit — NIP", minutes=-200, status="settled", o1=1.8, o2=2.0)
sql("UPDATE events SET result='1' WHERE id=?", (E_R,))
ext_r = sql("SELECT ext_id FROM feed_events WHERE event_id=?", (E_R,), fetch=True)[0][0].rsplit(":", 1)[-1]
PANDA[ext_r] = {"status": "finished", "opponents": [{"opponent": {"id": 3}}, {"opponent": {"id": 4}}],
                "games": [{"position": 1, "status": "finished", "winner": {"id": 3}}, {"position": 2, "status": "finished", "winner": {"id": 3}}],
                "results": [{"team_id": 3, "score": 2}, {"team_id": 4, "score": 0}]}
E_V = add_event("CS2", "Apeks — BIG", minutes=-300, status="settled", o1=1.8, o2=2.0)
sql("UPDATE events SET result='void' WHERE id=?", (E_V,))
E_O = add_event("CS2", "ENCE — 9z", minutes=-60 * 50, status="closed", o1=1.8, o2=2.0)
for ev_, mk, pk, ago in ((E_R, "rtot:1:21.5", "over", 4), (E_R, "map:1", "home", 4), (E_V, "cs", "2:0", 5), (E_O, "map:1", "home", 49)):
    sql("INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, map_no, best_of, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (UID, ev_, "CS2", "pre", mk, pk, "тест", 1, 3, 1000, 2.0, iso(now - timedelta(hours=ago))))
E.settle()
rs = {(e_, m_): s_ for e_, m_, s_ in sql("SELECT event_id, market, status FROM esm_bets WHERE event_id IN (?,?,?)", (E_R, E_V, E_O), fetch=True)}
check("счёт раундов не поймали → возврат; победа на карте — по PandaScore", rs[(E_R, "rtot:1:21.5")] == "refund" and rs[(E_R, "map:1")] == "won", rs)
check("матч отменён (void) → возврат", rs[(E_V, "cs")] == "refund", rs)
check("нет данных дольше 48 ч → возврат", rs[(E_O, "map:1")] == "refund", rs)
check("ничего не осталось «в игре» по рассчитанным матчам",
      not sql("SELECT COUNT(*) FROM esm_bets WHERE status='pending' AND event_id IN (?,?,?,?)", (E_C, E_D, E_L, E_X), fetch=True)[0][0])

print("\n== Админ")
r = c.get("/api/v2/esm/admin/status", headers=H)
check("статус — только админу", r.status_code == 403)
r = c.get("/api/v2/esm/admin/status", headers=HA).json()
check("статус: пары, возраст линии, номера факторов", r["pairs"] and r["line_age"] is not None and r["hcp_pairs"] == [[927, 928]], r.get("hcp_pairs"))
r = c.get("/api/v2/esm/admin/factors?q=faze", headers=HA).json()
check("проба факторов: матч по части названия, все факторы с pt", r["ok"] and r["fid"] == 2000 and any(f.get("pt") == "+1.5" for f in r["factors"]["2000"]), r.get("match"))
check("проба факторов — не админу 403", c.get("/api/v2/esm/admin/factors", headers=H).status_code == 403)

print("\n== Выключатели")
E.ENABLED = False; E._vcache.clear()
v = c.get(f"/api/v2/esm/event/{E_N}", headers=H).json()
check("ESM_ENABLED=0 → рынки закрыты", not v["groups"] and "закрыты" in v["reason"])
E.ENABLED = True
E.OVERLAY = False
check("ESM_OVERLAY=0 → хук ленты не меняет кэфы", E.overlay("CS2", "FaZe Clan", "Natus Vincere", (1.9, None, 1.9), 3) == (1.9, None, 1.9))
E.OVERLAY = True

core.notify_many = _nm
c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
