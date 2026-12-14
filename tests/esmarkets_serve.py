"""Локальный сервер для UI-проверки доп. рынков (tests/esmarkets_ui.js): как tests/serve_local.py, но линия Fonbet подменена.
В линии: прематч CS2 «FaZe Clan — Natus Vincere» (фора/тотал карт, раунды карты 1) и live CS2 «Vitality — MOUZ» (1:0, карта 2, 8:5)."""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.environ.get("LOCAL_DB") or os.path.join(tempfile.mkdtemp(), "ui.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1,777", FEED_ENABLED="0",
                  PLUS_BG="0", EVENTS_CACHE_SECONDS="0", ESM_DELAY=os.environ.get("ESM_DELAY", "1"), DOTABET_SOURCE="model")
import libsql; _r = libsql.connect; libsql.connect = lambda *a, **k: _r(DB)
import uvicorn
import app
from extras import core, fonodds

core.ctx.bot = None
CSP = {"id": 2000, "level": 1, "sportId": 20, "team1": "Natus Vincere", "team2": "FaZe Clan", "place": "line"}
CSL = {"id": 3000, "level": 1, "sportId": 20, "team1": "Vitality", "team2": "MOUZ", "place": "live"}
FAC = [{"e": 2000, "factors": [{"f": 921, "v": 2.0}, {"f": 923, "v": 1.8}, {"f": 927, "v": 1.25, "pt": "+1.5"}, {"f": 928, "v": 3.6, "pt": "-1.5"},
                               {"f": 930, "v": 2.1, "pt": "2.5"}, {"f": 931, "v": 1.7, "pt": "2.5"}]},
       {"e": 2001, "factors": [{"f": 921, "v": 1.9}, {"f": 923, "v": 1.9}, {"f": 930, "v": 1.85, "pt": "21.5"}, {"f": 931, "v": 1.95, "pt": "21.5"}]}]


def fon_get(path, params, timeout):
    if path == "/events/listBase":
        return {"sports": [{"id": 20, "name": "Counter-Strike. IEM. Bo3"}],
                "events": [CSP, {"id": 2001, "parentId": 2000, "level": 2, "sportId": 20, "name": "1-я карта"},
                           CSL, {"id": 3002, "parentId": 3000, "level": 2, "sportId": 20, "name": "2-я карта"}],
                "customFactors": FAC, "eventBlocks": []}, 5000
    if path == "/events/event" and params["eventId"] == 2000:
        return {"events": [CSP, {"id": 2001, "parentId": 2000, "name": "1-я карта"}], "customFactors": FAC, "eventBlocks": []}, 700
    if path == "/events/event" and params["eventId"] == 3000:
        return {"packetVersion": int(time.time() * 1000), "events": [CSL, {"id": 3002, "parentId": 3000, "level": 2, "name": "2-я карта"}],
                "customFactors": [{"e": 3000, "factors": [{"f": 921, "v": 1.2}, {"f": 923, "v": 4.5}]},
                                  {"e": 3002, "factors": [{"f": 921, "v": 1.5}, {"f": 923, "v": 2.6}]}],
                "eventMiscs": [{"id": 3000, "score1": 1, "score2": 0}, {"id": 3002, "score1": 8, "score2": 5}]}, 500
    raise RuntimeError("404")


fonodds._http_get = fon_get
fonodds.POLL_TTL = 0
uvicorn.run(app.app, host="127.0.0.1", port=8123, log_level="warning")
