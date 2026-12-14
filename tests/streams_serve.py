"""Локальный сервер для UI-проверки 📺 трансляций (tests/streams_ui.js): как tests/betcard_serve.py, но ещё
подменён PandaScore — эфиры берутся из JSON-файла STM_STATE {"<игра>|<running|upcoming>": {id матча: streams_list}}.
CS2 live и Dota 2 Live — из того же файла (ключи cs, dota_games, dota_events, dota_ended — как в betcard_serve.py)."""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.environ.get("LOCAL_DB") or os.path.join(tempfile.mkdtemp(), "ui.db")
STATE = os.environ.get("STM_STATE") or "/tmp/ui/stm_state.json"
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1,777", FEED_ENABLED="0",
                  PLUS_BG="0", DOTABET_SOURCE="model", EVENTS_CACHE_SECONDS="0", PANDASCORE_TOKEN="test", STREAMS_RUNNING_TTL="2", STREAMS_UPCOMING_TTL="2")
import libsql; _r = libsql.connect; libsql.connect = lambda *a, **k: _r(DB)
import uvicorn
import app
from extras import core, cslive, dotalive, streams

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


def ps_fetch(game, which):
    return {int(k): v for k, v in (st().get(f"{game}|{which}") or {}).items()}


cslive.refresh = cs_refresh
dotalive.refresh = dota_refresh
streams._fetch = ps_fetch
uvicorn.run(app.app, host="127.0.0.1", port=8123, log_level="warning")
