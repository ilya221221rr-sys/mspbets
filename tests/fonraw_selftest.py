"""Самопроверка extras/fonraw.py (сырые данные Fonbet: есть ли драфт) и строки в админской проверке (extras/oddsprobe.py).
Сеть не нужна: ответы Fonbet подменяются. Запуск: BOT_TOKEN=1:x TURSO_DATABASE_URL=x TURSO_AUTH_TOKEN=y python tests/fonraw_selftest.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for k, v in {"BOT_TOKEN": "1:x", "TURSO_DATABASE_URL": "x", "TURSO_AUTH_TOKEN": "y"}.items():
    os.environ.setdefault(k, v)

import requests as _rq
from extras import fonodds as FO, fonraw as FR, oddsprobe as OP

OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


S = {"draft": True, "sc": True, "calls": []}
LINE = {"sports": [{"id": 10, "name": "Dota 2. DreamLeague"}, {"id": 20, "name": "Counter-Strike. IEM"}],
        "events": [{"id": 500, "level": 1, "sportId": 10, "team1": "Team Spirit", "team2": "Tundra", "place": "live"},
                   {"id": 501, "parentId": 500, "level": 2, "sportId": 10, "name": "1-я карта"},
                   {"id": 510, "level": 1, "sportId": 10, "team1": "OG", "team2": "Liquid", "place": "line"},
                   {"id": 700, "level": 1, "sportId": 20, "team1": "NaVi", "team2": "FaZe", "place": "live"}]}


def fake(path, params, timeout):
    S["calls"].append(path)
    if path == "/events/listBase":
        return LINE, 7_000_000
    if path == "/events/event":
        eid = params["eventId"]
        misc = {"id": eid, "score1": 0, "score2": 0, "liveDelay": 5, "comment": "Пик: Pudge, Invoker" if S["draft"] and eid == 500 else ""}
        return {"packetVersion": 77, "events": [{"id": eid, "level": 1, "team1": "Team Spirit", "team2": "Tundra", "place": "live", "timer": "00:00"},
                                                {"id": eid + 1, "parentId": eid, "level": 2, "name": "1-я карта"}],
                "customFactors": [{"e": eid, "factors": [{"f": 921, "v": 1.8}, {"f": 923, "v": 2.0}]}, {"e": eid + 1, "factors": [{"f": 921, "v": 1.7}]}],
                "eventMiscs": [misc], "liveEventInfos": [{"eventId": eid, "timerSeconds": 0, "scoreComment": "драфт"}] if S["draft"] else []}, 900
    if path == "/sportscast/actrans":
        if not S["sc"]:
            raise _rq.HTTPError("404")
        return {"items": [{"fon_code": 500, "code": "abc", "sport_code": "999", "fon_team1": "Team Spirit", "fon_team2": "Tundra", "caption": "Dota 2"},
                          {"fon_code": 1, "code": "x", "sport_code": "11726632", "fon_team1": "A", "fon_team2": "B", "caption": "Basketball"}]}, 2000
    if path == "/ma/sportscast/actrans":
        raise _rq.HTTPError("404")
    if path == "/sportscast/events":
        assert params == {"foncode": 500, "code": "abc", "needextra": 1}, params
        return {"extraInfo": {"id": "abc", "teamsReverse": False}, "events": [{"id": 1, "type": 9001, "s1": "Invoker"}, {"id": 2, "type": 9001}]}, 300
    raise _rq.HTTPError("404 " + path)


FO._http_get = fake
print("\n== Герои и слова драфта")
check("справочник героев из web/dotaconst.js загружен", len(FR.heroes()) > 100 and "Invoker" in FR.heroes())
h = FR.find_hints({"a": {"b": "Пик: Pudge"}, "c": ["бан Axe"], "d": "Spirit — Tundra", "e": "Banner", "f": "Axel"})
check("находит героев и «пик/бан», не путает «Banner»/«Axel»", {x["path"] for x in h} == {".a.b", ".c[0]"}, h)

print("\n== Сырые данные: драфт есть")
r = FR.raw_dump()
m0 = r["matches"][0]
check("сначала live-матч Dota, потом прематч; CS не берём, если Dota есть", [m["fid"] for m in r["matches"]] == [500, 510], [m["fid"] for m in r["matches"]])
check("снимок матча: все поля событий, eventMiscs, liveEventInfos, номера рынков", "timer" in m0["event_keys"] and "comment" in m0["misc_keys"]
      and m0["liveEventInfos"] and m0["factor_ids"] == {"500": [921, 923], "501": [921]}, m0.get("event_keys"))
check("совпадения в снимке: Pudge/Invoker в comment, «драфт» в liveEventInfos", any(x["hit"] == "Pudge" for x in m0["hints"])
      and any("liveEventInfos" in x["path"] for x in m0["hints"]), m0["hints"])
sc = r["sportscast"]
check("матч-центр: /sportscast/actrans, наш матч найден, поток событий снят", sc["list_path"] == "/sportscast/actrans" and len(sc["ours"]) == 1
      and sc["events"]["types"] == {"9001": 2} and any(x["hit"] == "Invoker" for x in sc["events"]["hints"]), sc)
check("вывод: «есть совпадения с героями/словами драфта»", r["ok"] and "есть совпадения" in r["verdict"], r["verdict"])
row = OP.raw_row(r)
check("строка для экрана проверки: те же поля, что у остальных источников", all(k in row for k in ("name", "ok", "status", "ms", "bytes", "dota", "note", "snippet"))
      and row["dota"] == 2 and json.loads(row["snippet"])["матч-центр"]["наш матч"] is True, row)

print("\n== Сырые данные: драфта нет, матч-центра нет")
S.update(draft=False, sc=False)
FR._heroes["names"] = None
r = FR.raw_dump()
check("без совпадений: «героев и драфта в ответе нет; в матч-центре этого матча нет»", r["verdict"] == "героев и драфта в ответе нет; в матч-центре этого матча нет", r["verdict"])
check("ошибка матч-центра записана (оба пути)", "/ma/sportscast/actrans" in (r["sportscast"]["error"] or ""), r["sportscast"])

print("\n== Нет матчей Dota в линии")
LINE["events"] = [e for e in LINE["events"] if e["sportId"] != 10]
r = FR.raw_dump()
check("берёт live CS2 и честно пишет, что Dota нет", [m["fid"] for m in r["matches"]] == [700] and "Dota" in r["verdict"], r["verdict"])
LINE["events"] = []
r = FR.raw_dump()
check("пустая линия: «нажми проверку во время матча»", not r["matches"] and "во время матча" in r["verdict"], r["verdict"])


def boom(path, params, timeout):
    raise _rq.ConnectionError("линия не отвечает")


FO._http_get = boom
r = FR.raw_dump()
check("линия не отвечает — ошибка в результате, без исключения", r["error"] and "ConnectionError" in r["error"] and not r["ok"], r)

print(f"\nИтого: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
