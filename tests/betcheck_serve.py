"""Локальный сервер для UI-проверки 🔎 «Разбора ставки» (tests/betcheck_ui.js). PandaScore подменён: матч из файла BCK_STATE (JSON)."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.environ.get("LOCAL_DB") or os.path.join(tempfile.mkdtemp(), "ui.db")
STATE = os.environ.get("BCK_STATE") or "/tmp/ui/bck_state.json"
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1,777", FEED_ENABLED="0",
                  PLUS_BG="0", DOTABET_SOURCE="model", EVENTS_CACHE_SECONDS="0", PANDASCORE_TOKEN="test")
import libsql; _r = libsql.connect; libsql.connect = lambda *a, **k: _r(DB)
import uvicorn
import app
from extras import core, feed

core.ctx.bot = None
feed.PANDA_TOKEN = "test"
feed._panda = lambda path, params=None: json.load(open(STATE))[path.rsplit("/", 1)[-1]]
uvicorn.run(app.app, host="127.0.0.1", port=8124, log_level="warning")
