"""
Самопроверка: live-ставки CS2 / Dota 2 и доп. рынки киберспорта в «Ленте ставок игроков» и «Поделиться»:
    python tests/esfeed_selftest.py
Локальная база, Turso не трогается, сети нет.
"""
import datetime
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "esfeed.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import betcards, core, markets
from fastapi.testclient import TestClient

core.ctx.bot = None
markets._espn_score = lambda *a, **k: None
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


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else cur.lastrowid
        conn.commit()
        return r
    finally:
        conn.close()


def maxid(t):
    return sql(f"SELECT MAX(id) FROM {t}", fetch=True)[0][0]


def ts(hours):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def event(sport, title, hours, status="closed"):
    sql("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (sport, title, ts(hours), status, 1.8, None, 2.0, core.now_iso()))
    return maxid("events")


def feed(u, f="all"):
    betcards._feed_cache.clear()
    return u.get("/api/v2/betcards/feed", params={"f": f}).json()["bets"]


with TestClient(A.app) as c:
    a, b = U(c, 100, "Алиса"), U(c, 200, "Боб")
    a.get("/api/v2/me"); b.get("/api/v2/me")

    cs_ev = event("CS2", "NaVi — Vitality", -1)
    dota_ev = event("Dota 2", "Team Spirit — Tundra", -0.5)
    esm_ev = event("Dota 2", "Falcons — Liquid", 6, "open")
    old_ev = event("CS2", "G2 — FaZe", -30, "settled")
    now = core.now_iso()
    sql("""INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, amount, odds, status, created_at)
           VALUES (100, ?, 'map', 'home', 'NaVi', 'Победа на 2-й карте: NaVi', 2, 5000, 1.75, 'pending', ?)""", (cs_ev, now))
    clb = maxid("cs_live_bets")
    sql("""INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, amount, odds, status, payout, created_at)
           VALUES (100, ?, '777', 'match', 'away', 'dire', 'Tundra', 'Победа в матче: Tundra', 3000, 2.4, 'won', 7200, ?)""", (dota_ev, now))
    dlb = maxid("dota_live_bets")
    sql("""INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, amount, odds, status, created_at)
           VALUES (100, ?, 'Dota 2', 'pre', 'anymap', 'home', 'Хоть одну карту: Falcons', 2000, 1.3, 'pending', ?)""", (esm_ev, now))
    esm = maxid("esm_bets")
    sql("""INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, amount, odds, status, created_at)
           VALUES (100, ?, 'CS2', 'live', 'maptotal', 'over', 'Тотал раундов 1-й карты: больше 26.5', 1000, 1.9, 'refund', ?)""", (old_ev, now))
    esm_live = maxid("esm_bets")

    print("\n== лента «Все»")
    fa = feed(b)
    kinds = {(x["kind"], x["id"]) for x in fa}
    check("CS2 live-ставка в ленте", ("cslive", clb) in kinds, kinds)
    check("Dota 2 live-ставка в ленте", ("dotalive", dlb) in kinds)
    check("доп. рынок киберспорта в ленте", ("esm", esm) in kinds and ("esm", esm_live) in kinds)
    x = next(x for x in fa if x["kind"] == "cslive")
    check("карточка: имя игрока, событие, рынок, кэф", x["name"] == "Алиса" and x["legs"][0]["title"] == "NaVi — Vitality"
          and "2-й карте" in x["legs"][0]["label"] and x["odds"] == 1.75 and x["live"] and x["sport"].startswith("CS2"), x)
    check("идущий матч — open (кнопка «Открыть live»)", x["legs"][0]["open"] and x["status"] == "pending")
    check("live-ставку нельзя скопировать в один клик", all(not y["copyable"] for y in fa if y["kind"] in ("cslive", "dotalive", "esm")))
    d = next(x for x in fa if x["kind"] == "dotalive")
    check("выигранная Dota-ставка: статус и выплата", d["status"] == "won" and d["payout"] == 7200)
    e2 = next(x for x in fa if x["id"] == esm_live and x["kind"] == "esm")
    check("возврат по esm → void, рассчитанный матч не open", e2["status"] == "void" and not e2["legs"][0]["open"])

    print("\n== фильтры")
    fl = feed(b, "live")
    check("«⚡ Live»: только live", fl and all(x["live"] for x in fl) and {x["kind"] for x in fl} == {"cslive", "dotalive", "esm"}, [(x["kind"], x["live"]) for x in fl])
    check("«⚡ Live»: без прематч доп. рынков", ("esm", esm) not in {(x["kind"], x["id"]) for x in fl})
    fm = feed(b, "markets")
    check("«Тоталы, форы, счёт»: доп. рынки киберспорта есть", ("esm", esm) in {(x["kind"], x["id"]) for x in fm})
    check("«П1/X/П2» и «Экспрессы» — без киберспорта", not any(x["kind"] in betcards.ES_TABLE for x in feed(b, "single") + feed(b, "express")))
    check("«Можно скопировать» — без live", not any(x["kind"] in betcards.ES_TABLE for x in feed(b, "copy")))
    sql("UPDATE profiles SET hide_bets=1 WHERE user_id=100")
    check("игрок скрыл ставки — live тоже скрыты", not any(x["uid"] == 100 for x in feed(b)))
    sql("UPDATE profiles SET hide_bets=0 WHERE user_id=100")

    print("\n== «Поделиться»")
    for kind, bid in (("cslive", clb), ("dotalive", dlb), ("esm", esm)):
        r = a.post("/api/v2/betcards/share", {"kind": kind, "id": bid})
        check(f"{kind}: ссылка на свою ставку", r.status_code == 200 and "startapp=bet_" in r.json()["link"], r.text)
        p = r.json()["payload"]
        sv = b.get("/api/v2/betcards/shared", params={"p": p})
        check(f"{kind}: друг открывает карточку", sv.status_code == 200 and sv.json()["kind"] == kind and sv.json()["id"] == bid
              and sv.json()["name"] == "Алиса" and not sv.json()["me"] and not sv.json()["copyable"], sv.text)
        cp = b.post("/api/v2/betcards/shared/copy", {"p": p, "amount": 100})
        check(f"{kind}: «поставить так же» → 400 с объяснением", cp.status_code == 400 and "нельзя" in cp.json().get("detail", ""), cp.text)
    check("чужую live-ставку не расшарить", b.post("/api/v2/betcards/share", {"kind": "cslive", "id": clb}).status_code == 404)
    p = a.post("/api/v2/betcards/share", {"kind": "cslive", "id": clb}).json()["payload"]
    check("подпись не подходит к другой ставке", b.get("/api/v2/betcards/shared", params={"p": p.replace("bet_c", "bet_d")}).status_code == 404)
    check("автор видит свою ставку как «me»", a.get("/api/v2/betcards/shared", params={"p": p}).json()["me"])
    check("старые виды не сломались: неверный вид → 400", a.post("/api/v2/betcards/share", {"kind": "zzz", "id": 1}).status_code == 400)

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
