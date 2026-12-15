"""
Самопроверка: счёт раундов из Fonbet не принимается за счёт карт (extras/fonodds.py root_kind / quote, cslive, esmarkets).
У BO1 и у матчей без отдельных событий «N-я карта» Fonbet пишет в счёт матча раунды.
    python tests/fonscore_selftest.py
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_SOURCE="model")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app  # noqa: F401  (создаёт таблицы)
from extras import cslive, fonodds as FO

OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


print("\n== Что в счёте матча (root_kind)")
rk = FO.root_kind
check("BO1: 3:2 — раунды", rk("cs", (3, 2), 1, False, False) == "rounds")
check("BO1: даже 1:0 — раунды", rk("cs", (1, 0), 1, True, False) == "rounds")
check("BO3, есть карты: 1:0 — карты", rk("cs", (1, 0), 3, True, False) == "maps")
check("BO3: 3:2 (больше 2 для победы) — раунды", rk("cs", (3, 2), 3, True, False) == "rounds")
check("BO5: 3:2 — карты", rk("cs", (3, 2), 5, True, False) == "maps")
check("формат неизвестен, есть карты: 1:1 — карты", rk("cs", (1, 1), 0, True, False) == "maps")
check("формат неизвестен: 4:2 — раунды", rk("cs", (4, 2), 0, True, False) == "rounds")
check("формат неизвестен, отдельных карт у Fonbet нет — раунды", rk("cs", (1, 0), 0, False, False) == "rounds")
check("быстро растёт — раунды", rk("cs", (1, 1), 3, True, True) == "rounds")
check("Dota 2 — всегда карты", rk("dota", (3, 2), 1, False, False) == "maps")

print("\n== Быстрый рост счёта")
FO._rk.clear()
t = 1000.0
check("0:0 → 1:0 — пока не ясно", FO._root_rounds(1, (0, 0), t) is False and FO._root_rounds(1, (1, 0), t + 60) is False)
check("→ 1:1 через 2 мин — раунды", FO._root_rounds(1, (1, 1), t + 180) is True)
FO._rk.clear()
FO._root_rounds(2, (0, 0), t); FO._root_rounds(2, (1, 0), t + 10)
check("карты: 1:0 → 1:1 через 40 мин — не раунды", FO._root_rounds(2, (1, 1), t + 2400) is False)
FO._rk.clear()
FO._root_rounds(3, (1, 0), t); FO._root_rounds(3, (1, 1), t + 5); FO._root_rounds(3, (1, 0), t + 10)
check("мигание 1:0 → 1:1 → 1:0 → 1:1 — не раунды", FO._root_rounds(3, (1, 1), t + 15) is False)

# ---------------------------------------------------------------- quote на снимках
NOW = time.time()


def setup(eid, fid, root_score, children=None, child_scores=None, tour="CCT", kind="cs"):
    children = children or {}
    FO._disc["found"][eid] = {"fid": fid, "t1": "Magic", "t2": "WBT Academy", "kind": kind, "live": True, "children": dict(children),
                              "tour": tour, "swap": False}
    FO._disc["tried"].add(eid)
    evs = {fid: {"id": fid, "place": "live"}}
    misc = {fid: {"id": fid, "score1": root_score[0], "score2": root_score[1]}}
    for n, cid in children.items():
        evs[cid] = {"id": cid, "parentId": fid, "name": f"{n}-я карта"}
        if child_scores and n in child_scores:
            misc[cid] = {"id": cid, "score1": child_scores[n][0], "score2": child_scores[n][1]}
    FO._snap[fid] = {"t": NOW, "ok_t": NOW, "err": None, "events": evs, "factors": {}, "blocks": {}, "miscs": misc}


def set_root(fid, score, child=None, child_score=None):
    FO._snap[fid]["miscs"][fid] = {"id": fid, "score1": score[0], "score2": score[1]}
    if child:
        FO._snap[fid]["miscs"][child] = {"id": child, "score1": child_score[0], "score2": child_score[1]}
    FO._snap[fid]["ok_t"] = time.time()


print("\n== quote: BO1 без отдельной карты (раунды в счёте матча)")
FO._reset_for_tests()
FO.hint_bo(1, 1)
setup(1, 100, (3, 2))
q = FO.quote(1, 1)
check("карты 0:0, раунды 3:2, score_kind=rounds", q["series"] == (0, 0) and q["rounds"] == (3, 2) and q["score_kind"] == "rounds", q)
g = cslive.game_from_quote({"id": 1, "title": "Magic — WBT Academy", "home": "Magic", "away": "WBT Academy", "bo": 1}, q)
check("в CS2 live: карта 1, карты 0:0, раунды 3:2", g["map_no"] == 1 and g["maps"] == [0, 0] and g["rounds"] == [3, 2], (g["map_no"], g["maps"], g["rounds"]))

print("\n== quote: формат неизвестен, отдельных карт нет (BO1 по факту)")
FO._reset_for_tests()
setup(2, 200, (3, 2), tour="ESL Challenger")
q = FO.quote(2, 1)
check("3:2 — раунды, карты 0:0", q["series"] == (0, 0) and q["rounds"] == (3, 2), q)
FO._reset_for_tests()
setup(3, 300, (2, 0), tour="CCT Europe. BO1")
q = FO.quote(3, 1)
check("BO1 из названия турнира: 2:0 — раунды", q["series"] == (0, 0) and q["rounds"] == (2, 0), q)

print("\n== quote: BO3 с отдельными картами — счёт матча = карты (как раньше)")
FO._reset_for_tests()
FO.hint_bo(4, 3)
setup(4, 400, (1, 0), children={1: 401, 2: 402}, child_scores={2: (7, 5)})
q = FO.quote(4, 2)
check("карты 1:0, раунды карты 2 — 7:5", q["series"] == (1, 0) and q["rounds"] == (7, 5) and q["score_kind"] == "maps", q)

print("\n== quote: BO3, но в счёте матча раунды (счёт 3:1 при BO3)")
FO._reset_for_tests()
FO.hint_bo(5, 3)
setup(5, 500, (3, 1), children={1: 501}, child_scores={1: (3, 1)})
q = FO.quote(5, 1)
check("счёт карт неизвестен (None), раунды 3:1", q["series"] is None and q["rounds"] == (3, 1) and q["score_kind"] == "rounds", q)
g = cslive.game_from_quote({"id": 5, "title": "Magic — WBT Academy", "home": "Magic", "away": "WBT Academy", "bo": 3}, q)
check("в CS2 live ставки закрыты: «Букмекер не даёт счёт карт»", all(not m["open"] for m in g["markets"]) and "счёт карт" in (g["markets"][0]["reason"] or ""), g["markets"])
set_root(500, (0, 0), 501, (0, 0))
check("…и раз увидели раунды — до конца матча (новая карта снова 0:0)", FO.quote(5, 1)["series"] is None)

print("\n== quote: формат неизвестен, раунды растут быстро")
FO._reset_for_tests()
setup(6, 600, (0, 0), children={1: 601}, child_scores={1: (0, 0)})
FO.quote(6, 1)
set_root(600, (1, 0), 601, (1, 0))
q1 = FO.quote(6, 1)
set_root(600, (1, 1), 601, (1, 1))
q2 = FO.quote(6, 1)
check("1:0 ещё похоже на карты, на 1:1 через секунды — раунды", q1["score_kind"] == "maps" and q2["score_kind"] == "rounds" and q2["series"] is None, (q1, q2))

print("\n== Первый раунд не засчитывается как карта")
check("раунды 0:0 / 5:3 — карта кончиться не могла", not cslive.map_could_end([0, 0]) and not cslive.map_could_end([5, 3]))
check("раунды 12:10 / 13:9 / неизвестно — могла", cslive.map_could_end([12, 10]) and cslive.map_could_end([13, 9]) and cslive.map_could_end(None))
cslive._reset_for_tests()
EV = {"id": 7, "title": "Magic — WBT Academy", "home": "Magic", "away": "WBT Academy", "status": "closed", "starts_at": "2026-01-01T00:00:00+00:00", "bo": 0}
FO._reset_for_tests()
setup(7, 700, (0, 0), children={1: 701}, child_scores={1: (0, 0)})
games, order, wins = cslive._build([EV], [EV], time.time())
cslive._state["games"] = games
set_root(700, (1, 0), 701, (1, 0))
games, order, wins = cslive._build([EV], [EV], time.time())
check("счёт «карт» 0:0 → 1:0 при раундах 0:0 — победы на карте нет", wins == [], wins)
cslive._state["games"] = games
FO._reset_for_tests(); cslive._reset_for_tests()
setup(8, 800, (0, 0), children={1: 801, 2: 802}, child_scores={1: (12, 10)})
EV8 = {**EV, "id": 8, "bo": 3}
FO.hint_bo(8, 3)
cslive._state["games"], _, _ = cslive._build([EV8], [EV8], time.time())
set_root(800, (1, 0), 802, (0, 0))
_, _, wins = cslive._build([EV8], [EV8], time.time())
check("настоящий конец карты (раунды 12:10 → карты 1:0) — карта 1 за Magic", wins == [(8, 1, "home")], wins)

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
