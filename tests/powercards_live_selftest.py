"""
Самопроверка: карты усилений («ставочные») срабатывают на live-ставки Dota 2 / CS2 и доп. рынки киберспорта,
а выигрыши этих ставок дают урон по боссу (+50% ставки), как у обычных ставок:
    python tests/powercards_live_selftest.py
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_SOURCE="model")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, powercards as P, wave2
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


now = datetime.now(timezone.utc)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S+00:00")
c = TestClient(A.app)
c.__enter__()
UID = 971
H = {"X-Telegram-Init-Data": init_data(UID, "Карты")}
c.get("/api/me", headers=H)
with core.db() as conn:
    core.adjust(conn, UID, 100_000_000, "admin", "тест")
with core.db() as conn:
    eid = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                       ("CS2", "FaZe Clan — Natus Vincere", iso(now - timedelta(minutes=30)), "closed", 1.8, None, 2.0, core.now_iso())).lastrowid
E = sql("SELECT MAX(id) FROM events", fetch=True)[0][0]


def card(t):
    with core.db() as conn:
        P.give(conn, UID, t, "test")
    r = c.post("/api/v2/w2/cards/activate", headers=H, json={"type": t})
    assert r.status_code == 200, r.text
    time.sleep(1.1)       # ставка строго позже активации (время с точностью до секунды)
    return sql("SELECT MAX(id) FROM w2_cards WHERE user_id=? AND type=?", (UID, t), fetch=True)[0][0]


def bet(kind, amount, odds):
    """Ставка, как её пишут dotabet / cslive / esmarkets: строка в своей таблице + журнал bet с ref=event:<id>."""
    with core.db() as conn:
        if kind == "cslive":
            conn.execute("""INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, amount, odds, created_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?)""", (UID, E, "match", "home", "FaZe Clan", "FaZe — матч", 1, amount, odds, core.now_iso()))
            tbl = "cs_live_bets"
        elif kind == "dotalive":
            conn.execute("""INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, amount, odds, created_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (UID, E, "8100", "map", "r", "r", "FaZe Clan", "FaZe — карта", 1, amount, odds, core.now_iso()))
            tbl = "dota_live_bets"
        else:
            conn.execute("""INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, best_of, amount, odds, created_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (UID, E, "CS2", "live", "tot:2.5", "over", "Тотал карт больше 2.5", 3, amount, odds, core.now_iso()))
            tbl = "esm_bets"
        core.adjust(conn, UID, -amount, "bet", f"Ставка {kind}", ref=f"event:{E}")
    return tbl, sql(f"SELECT MAX(id) FROM {tbl}", fetch=True)[0][0]


def settle(tbl, bid, status, payout=0):
    sql(f"UPDATE {tbl} SET status=?, payout=? WHERE id=?", (status, payout, bid))


def cstate(cid):
    return sql("SELECT status, bind_kind, bind_id, bonus FROM w2_cards WHERE id=?", (cid,), fetch=True)[0]


def card_sum():
    return sql("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE user_id=? AND kind='w2_card'", (UID,), fetch=True)[0][0]


print("\n== Карты на live-ставки и доп. рынки")
# 1. +0.10 к кэфу → live-ставка CS2, зашла
cid = card("odds10")
tbl, bid = bet("cslive", 100_000, 2.0)
P.process()
check("«+0.10 к кэфу» привязалась к live-ставке CS2 (раньше пропускалась)", cstate(cid)[:3] == ("bound", "cslive", bid), cstate(cid))
P.process()
check("пока ставка в игре — бонуса нет", cstate(cid)[0] == "bound" and card_sum() == 0)
settle(tbl, bid, "won", 200_000)
P.process()
check("ставка зашла → +10% от суммы (10 000)", cstate(cid)[0] == "used" and cstate(cid)[3] == 10_000 and card_sum() == 10_000, cstate(cid))

# 2. Страховка → доп. рынок киберспорта, не зашла
cid = card("sins50")
tbl, bid = bet("esm", 40_000, 1.9)
P.process()
settle(tbl, bid, "lost")
P.process()
check("«Страховка ставки» на доп. рынок: не зашла → вернули 50% (20 000)", cstate(cid)[1:3] == ("esm", bid) and cstate(cid)[3] == 20_000
      and card_sum() == 30_000, cstate(cid))

# 3. ×2 к выигрышу → live-ставка Dota 2, зашла
cid = card("sx2")
tbl, bid = bet("dotalive", 50_000, 3.0)
P.process()
settle(tbl, bid, "won", 150_000)
P.process()
check("«×2 к выигрышу» на live-ставку Dota 2: чистый выигрыш 100 000 удвоен", cstate(cid)[1] == "dotalive" and cstate(cid)[3] == 100_000
      and card_sum() == 130_000, cstate(cid))

# 4. Возврат live-ставки (карта не сыграна / нет итога) → карта вернулась в инвентарь
cid = card("odds25")
tbl, bid = bet("dotalive", 30_000, 2.2)
P.process()
settle(tbl, bid, "refund", 30_000)
n = P.process()
check("возврат ставки → карта вернулась в инвентарь, бонуса нет", cstate(cid)[0] == "inv" and card_sum() == 130_000, cstate(cid))

# 5. Выкуп → карта сгорает без бонуса (как у обычных ставок)
cid = sql("SELECT id FROM w2_cards WHERE user_id=? AND type='odds25' AND status='inv'", (UID,), fetch=True)[0][0]
c.post("/api/v2/w2/cards/activate", headers=H, json={"type": "odds25"}); time.sleep(1.1)
tbl, bid = bet("esm", 25_000, 2.5)
P.process()
settle(tbl, bid, "cashed", 30_000)
P.process()
check("выкуп доп. рынка → карта сгорела без бонуса", cstate(cid)[0] == "used" and not cstate(cid)[3] and card_sum() == 130_000, cstate(cid))

# 6. Ставка до активации не считается; первая после — да (даже если потом идёт обычная)
tbl0, early = bet("cslive", 11_000, 2.0)
time.sleep(1.1)
cid = card("odds10")
tbl, bid = bet("cslive", 12_000, 2.0)
with core.db() as conn:
    conn.execute("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)",
                 (UID, E, "1", 13_000, 1.8, "pending", core.now_iso()))
    core.adjust(conn, UID, -13_000, "bet", "одинар", ref=f"event:{E}")
P.process()
check("ставка до активации пропущена, привязалась первая live после активации", cstate(cid)[:3] == ("bound", "cslive", bid), (cstate(cid), early))

print("\n== Урон по боссу за выигрыш live-ставок и доп. рынков")
check("сумма ставки находится по ссылке выигрыша live CS2 (clb:)", wave2._win_stake(core.ctx.get_db(), f"clb:{bid}") == 12_000)
dl = sql("SELECT MAX(id) FROM dota_live_bets", fetch=True)[0][0]
es = sql("SELECT MAX(id) FROM esm_bets", fetch=True)[0][0]
check("… live Dota 2 (dlb:) и доп. рынка (esm:)", wave2._win_stake(core.ctx.get_db(), f"dlb:{dl}") == 30_000
      and wave2._win_stake(core.ctx.get_db(), f"esm:{es}") == 25_000)
check("старые виды по-прежнему находятся (pred:)", wave2._win_stake(core.ctx.get_db(), "pred:999999") is None)

c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
