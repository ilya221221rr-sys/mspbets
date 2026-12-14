"""Локальный сервер для UI-проверки карточки ставки и победителя карты Dota (tests/betcard_ui.js): как tests/serve_local.py,
но эфир CS2 live и Dota 2 Live подменён состоянием из JSON-файла BC_STATE (тест пишет его после засева базы):
  {"cs": {event_id: игра cslive}, "dota_events": [...], "dota_games": {mid: игра}, "dota_ended": {mid: игра}}"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.environ.get("LOCAL_DB") or os.path.join(tempfile.mkdtemp(), "ui.db")
STATE = os.environ.get("BC_STATE") or "/tmp/ui/bc_state.json"
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1,777", FEED_ENABLED="0",
                  PLUS_BG="0", DOTABET_SOURCE="model", EVENTS_CACHE_SECONDS="0")
import libsql; _r = libsql.connect; libsql.connect = lambda *a, **k: _r(DB)
import uvicorn
import app
from extras import core, cslive, dotalive

core.ctx.bot = None


def st():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def cs_refresh(force=False):
    s = st()
    cslive._state.update(t=time.time(), games={int(k): v for k, v in (s.get("cs") or {}).items()}, order=[int(k) for k in s.get("cs") or {}])
    return cslive._state


def dota_refresh(force=False):
    s = st()
    games = s.get("dota_games") or {}
    for mid, g in (s.get("dota_ended") or {}).items():
        if mid not in dotalive._ended:
            dotalive._ended[mid] = (time.time() - 10, g)
    dotalive._state.update(t=time.time(), games=games, order=list(games), events=s.get("dota_events") or [], source="steam", error=None)
    return dotalive._state


cslive.refresh = cs_refresh
dotalive.refresh = dota_refresh
uvicorn.run(app.app, host="127.0.0.1", port=8123, log_level="warning")
