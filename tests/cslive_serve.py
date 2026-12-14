"""Локальный сервер для UI-проверки CS2 live (tests/cslive_ui.js): как tests/serve_local.py, но линия Fonbet подменена.
Состояние фейковой линии — JSON-файл CS_STATE (series, rounds, map, match, block); тест меняет его на ходу."""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.environ.get("LOCAL_DB") or os.path.join(tempfile.mkdtemp(), "ui.db")
STATE = os.environ.get("CS_STATE") or "/tmp/ui/cs_state.json"
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1,777", FEED_ENABLED="0",
                  PLUS_BG="0", CSBET_DELAY=os.environ.get("CSBET_DELAY", "1"))
import libsql; _r = libsql.connect; libsql.connect = lambda *a, **k: _r(DB)
import uvicorn
import app
from extras import core, fonodds

core.ctx.bot = None
ROOTEV = {"id": 700, "level": 1, "sportId": 20, "team1": "Natus Vincere", "team2": "FaZe Clan", "place": "live"}


def st():
    try:
        return json.load(open(STATE))
    except Exception:
        return {"series": [1, 0], "rounds": [9, 7], "map": [1.6, 2.3], "match": [1.3, 3.4], "block": False}


def fon_get(path, params, timeout):
    s = st()
    if path == "/events/listBase":
        return {"sports": [{"id": 20, "name": "Counter-Strike. IEM Katowice. Bo3"}],
                "events": [ROOTEV, {"id": 701, "parentId": 700, "level": 2, "sportId": 20, "name": "1-я карта"},
                           {"id": 702, "parentId": 700, "level": 2, "sportId": 20, "name": "2-я карта"}], "customFactors": []}, 1000
    if path == "/events/event" and params["eventId"] == 700:
        n = sum(s["series"]) + 1
        blk = {"b": True} if s.get("block") else {}
        return {"packetVersion": int(time.time() * 1000), "events": [ROOTEV, {"id": 700 + n, "parentId": 700, "level": 2, "name": f"{n}-я карта"}],
                "customFactors": [{"e": 700, "factors": [{"f": 921, "v": s["match"][0], **blk}, {"f": 923, "v": s["match"][1]}]},
                                  {"e": 700 + n, "factors": [{"f": 921, "v": s["map"][0]}, {"f": 923, "v": s["map"][1]}]}],
                "eventMiscs": [{"id": 700, "score1": s["series"][0], "score2": s["series"][1]},
                               {"id": 700 + n, "score1": s["rounds"][0], "score2": s["rounds"][1]}]}, 500
    raise RuntimeError("404")


fonodds._http_get = fon_get
fonodds.POLL_TTL = 0
uvicorn.run(app.app, host="127.0.0.1", port=8123, log_level="warning")
