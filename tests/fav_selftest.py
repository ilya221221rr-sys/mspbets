"""
Самопроверка «⭐ Мои команды» (extras/favteams.py):
    python tests/fav_selftest.py
Локальная база, сеть не нужна.
"""
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "fav.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, favteams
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


class U:
    def __init__(s, c, uid, name="U"):
        s.c, s.uid, s.h = c, uid, {"X-Telegram-Init-Data": init_data(uid, name)}
    def get(s, p, **kw): return s.c.get(p, headers=s.h, **kw)
    def post(s, p, j=None): return s.c.post(p, headers=s.h, json=j or {})
    def bal(s): return s.get("/api/v2/me").json()["balance"]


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




def last_tx():
    return sql("select coalesce(max(id),0) from transactions", fetch=True)[0][0]


def kind_sum(uid, kind, since=0):
    return sql("select coalesce(sum(amount),0) from transactions where user_id=? and kind=? and id>?", (uid, kind, since), fetch=True)[0][0]


def journal_ok(uid, label):
    b = sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]
    sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
    check(f"журнал сходится с балансом ({label})", 1000 + sm == b, (1000 + sm, b))


SENT = []
core.notify_many = lambda conn, items: SENT.extend(items or [])



def ev(title, sport, mins, status="open", o=(1.9, 3.4, 4.1)):
    at = (datetime.now(timezone.utc) + timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    sql("insert into events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) values (?,?,?,?,?,?,?,?)",
        (sport, title, at, status, *o, at))
    return sql("select max(id) from events", fetch=True)[0][0]


with TestClient(A.app) as c:
    a, b = U(c, 801, "Фан"), U(c, 802, "Другой")
    a.bal(); b.bal()
    e1 = ev("Зенит — Спартак", "Футбол", 40)
    e2 = ev("Team Spirit — NAVI", "CS2", 50, o=(1.7, None, 2.1))
    e3 = ev("ЦСКА — Зенит", "Футбол", 60 * 30)
    e4 = ev("Локомотив — Ростов", "Футбол", 45)
    ev("Зенит — Динамо", "Футбол", -60 * 24 * 10, status="settled")
    ev("Ёлки — Палки", "Хоккей", 120)

    print("\n== поиск")
    it = a.get("/api/v2/fav/search", params={"q": "зен"}).json()["items"]
    check("поиск по кириллице без учёта регистра", [i["team"] for i in it] == ["Зенит"] and it[0]["sport"] == "Футбол", it)
    it = a.get("/api/v2/fav/search", params={"q": "spi"}).json()["items"]
    check("поиск по латинице", [i["team"] for i in it] == ["Team Spirit"], it)
    it = a.get("/api/v2/fav/search", params={"q": "елки"}).json()["items"]
    check("«ё» и «е» — одно и то же", [i["team"] for i in it] == ["Ёлки"], it)
    check("короткий запрос — пусто", a.get("/api/v2/fav/search", params={"q": "з"}).json()["items"] == [])

    print("\n== избранное")
    st = a.get("/api/v2/fav").json()
    check("по умолчанию пусто, уведомления включены", st["teams"] == [] and st["notify"] is True and st["max"] == 30, st)
    r = a.post("/api/v2/fav/toggle", {"team": "  Зенит ", "sport": "Футбол"}).json()
    check("добавлена команда", r["on"] and r["state"]["keys"] == ["зенит"], r)
    check("ближайшие матчи команды за 3 дня (2 матча Зенита)", [u["id"] for u in r["state"]["upcoming"]] == [e1, e3], r["state"]["upcoming"])
    check("в матче отмечено, какая команда своя", r["state"]["upcoming"][0]["fav"] == ["Зенит"])
    a.post("/api/v2/fav/toggle", {"team": "Team Spirit", "sport": "CS2"})
    r = a.post("/api/v2/fav/toggle", {"team": "ЗЕНИТ"}).json()
    check("повторное нажатие (любой регистр) убирает", not r["on"] and r["state"]["keys"] == ["team spirit"], r["state"]["keys"])
    a.post("/api/v2/fav/toggle", {"team": "Зенит", "sport": "Футбол"})
    check("пустая команда → 400", a.post("/api/v2/fav/toggle", {"team": "  "}).status_code == 400)
    check("у другого игрока своё избранное", b.get("/api/v2/fav").json()["teams"] == [])
    for i in range(28):
        b.post("/api/v2/fav/toggle", {"team": f"Команда {i}"})
    b.post("/api/v2/fav/toggle", {"team": "Локомотив"})
    b.post("/api/v2/fav/toggle", {"team": "Зенит"})
    check("не больше 30 команд", b.post("/api/v2/fav/toggle", {"team": "Лишняя"}).status_code == 400 and len(b.get("/api/v2/fav").json()["teams"]) == 30)

    print("\n== уведомления за час")
    core.ctx.bot = object()
    SENT.clear()
    n = favteams.notify_due()
    msg = {u: t for u, t in SENT}
    check("уведомлены оба фаната", n == 2 and set(msg) == {801, 802}, SENT)
    check("два матча в одном сообщении (Зенит и Spirit)", "твои команды (2)" in msg[801] and "Зенит — Спартак" in msg[801] and "Team Spirit — NAVI" in msg[801], msg.get(801))
    check("ссылка на ставку startapp=ev_<id> и кэфы", f"startapp=ev_{e1}" in msg[801] and "П1 <b>1.90</b>" in msg[801] and "X <b>3.40</b>" in msg[801], msg.get(801))
    check("без ничьей — без X", "П1 <b>1.70</b> · П2 <b>2.10</b>" in msg[801])
    check("матч через 30 часов не попал", "ЦСКА" not in msg[801])
    check("второму — про Зенит и Локомотив", "Локомотив — Ростов" in msg[802] and "Зенит — Спартак" in msg[802])
    SENT.clear()
    check("повторно не шлём", favteams.notify_due() == 0 and SENT == [])
    e5 = ev("Зенит — Краснодар", "Футбол", 30)
    a.post("/api/v2/fav/notify", {"on": False})
    SENT.clear()
    favteams.notify_due()
    check("выключил напоминания — не пишем ему, другому пишем", [u for u, _ in SENT] == [802] and f"ev_{e5}" in SENT[0][1], SENT)
    check("настройка сохраняется", a.get("/api/v2/fav").json()["notify"] is False)
    core.ctx.bot = None
    check("без бота — тишина", favteams.notify_due() == 0)
    del e2, e4

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
