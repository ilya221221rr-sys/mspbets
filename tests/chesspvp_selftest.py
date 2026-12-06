"""
Самопроверка «Шахмат с другом» (extras/chesspvp.py):
    python tests/chesspvp_selftest.py
Локальная база, Turso не трогается; сеть не нужна.
"""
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
DB = os.path.join(tempfile.mkdtemp(), "cpvp.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import chesspvp, core, w2base, wave2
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


def G(gid):
    return sql("select status, result, reason, w_ms, b_ms, turn_ts, draw_offer, white_id, black_id from chess_pvp where id=?", (gid,), fetch=True)[0]


def mk(a, b, bet=100_000, tc="15m", color="w"):
    r = a.post("/api/v2/chess/pvp/create", {"bet": bet, "tc": tc, "color": color}).json()
    g = b.post("/api/v2/chess/pvp/accept", {"code": r["game"]["code"]}).json()["game"]
    return g["id"]


def play(gid, seq, w, b):
    out = None
    for i, mv in enumerate(seq):
        out = (w if i % 2 == 0 else b).post("/api/v2/chess/pvp/move", {"id": gid, "move": mv})
        if out.status_code != 200:
            return out
    return out




FOOL = ["f2f3", "e7e5", "g2g4", "d8h4"]  # мат чёрных в 2 хода
with TestClient(A.app) as c:
    a, b, x = U(c, 701, "Аня"), U(c, 702, "Боря"), U(c, 703, "Чужой")
    for u in (a, b, x):
        u.bal()
    for uid in (701, 702, 703):
        give(uid, 50_000_000)

    print("\n== вызов и принятие")
    t0 = last_tx()
    r = a.post("/api/v2/chess/pvp/create", {"bet": 1_000_000, "tc": "15m", "color": "w"})
    j = r.json()
    check("вызов создан, ставка создателя списана сразу", r.status_code == 200 and kind_sum(701, "game_bet", t0) == -1_000_000, r.text[:200])
    code = j["game"]["code"]
    check("код 6 символов и ссылка startapp=chess_", len(code) == 6 and j["game"]["link"].endswith("startapp=chess_" + code), j["game"]["link"])
    check("банк = 2 ставки минус 5%", j["game"]["prize"] == 1_900_000, j["game"]["prize"])
    v = b.get("/api/v2/chess/pvp/code/" + code.lower()).json()
    check("друг видит вызов по коду (регистр не важен)", v["status"] == "open" and v["creator_name"] == "Аня" and not v["mine"], v)
    check("свой вызов принять нельзя", a.post("/api/v2/chess/pvp/accept", {"code": code}).status_code == 400)
    check("неверный цвет / контроль / ставка → 400", a.post("/api/v2/chess/pvp/create", {"bet": 100, "color": "x"}).status_code == 400
          and a.post("/api/v2/chess/pvp/create", {"bet": 100, "tc": "3m"}).status_code == 400
          and a.post("/api/v2/chess/pvp/create", {"bet": 5}).status_code == 400)
    r = b.post("/api/v2/chess/pvp/accept", {"code": code})
    g = r.json()["game"]
    check("принят: ставка друга списана, партия идёт", r.status_code == 200 and kind_sum(702, "game_bet", t0) == -1_000_000 and g["status"] == "active", r.text[:200])
    check("цвета: создатель белыми", g["white"]["id"] == 701 and g["black"]["id"] == 702 and g["me"] == "b")
    check("второй раз принять нельзя", x.post("/api/v2/chess/pvp/accept", {"code": code}).status_code == 400)
    check("уведомление создателю о принятии", any(u == 701 and "принял вызов" in t for u, t in SENT), SENT[-1:])
    check("чужой не видит партию", x.get(f"/api/v2/chess/pvp/game/{g['id']}").status_code == 404)
    gid = g["id"]

    print("\n== ходы и часы")
    check("не твой ход → 400", b.post("/api/v2/chess/pvp/move", {"id": gid, "move": "e7e5"}).status_code == 400)
    check("нелегальный ход → 400", a.post("/api/v2/chess/pvp/move", {"id": gid, "move": "e2e5"}).status_code == 400)
    check("чужой не может ходить → 403", x.post("/api/v2/chess/pvp/move", {"id": gid, "move": "e2e4"}).status_code == 403)
    v = a.get(f"/api/v2/chess/pvp/game/{gid}").json()
    check("до первого хода часы стоят, есть срок 30 минут", v["running"] is None and v["first_move_deadline"] and v["w_ms"] == 900_000, v)
    check("белым показаны 20 легальных ходов, чёрным — ни одного", len(v["legal"]) == 20 and b.get(f"/api/v2/chess/pvp/game/{gid}").json()["legal"] == [])
    sql("update chess_pvp set turn_ts=turn_ts-100 where id=?", (gid,))
    play(gid, ["e2e4"], a, b)
    check("первый ход белых не тратит их время", G(gid)[3] == 900_000, G(gid))
    b.post("/api/v2/chess/pvp/move", {"id": gid, "move": "e7e5"})
    sql("update chess_pvp set turn_ts=turn_ts-60 where id=?", (gid,))
    r = a.post("/api/v2/chess/pvp/move", {"id": gid, "move": "g1f3"}).json()["game"]
    check("после первых ходов время белых идёт (~60 с списано)", 838_000 <= r["w_ms"] <= 841_000 and r["b_ms"] >= 899_000, (r["w_ms"], r["b_ms"]))
    check("ходы в нотации SAN", r["moves"] == ["e4", "e5", "Nf3"], r["moves"])
    check("у чёрных часы идут", r["running"] == "b")
    sql("update chess_pvp set moves=? where id=?", (json.dumps(["e2e4", "e7e5"]), gid))  # подсунем «устаревшее» число ходов
    r = b.post("/api/v2/chess/pvp/move", {"id": gid, "move": "b8c6"})
    check("ход по устаревшей позиции не ломает партию (ход белых)", r.status_code == 400, r.text[:120])
    sql("update chess_pvp set moves=? where id=?", (json.dumps(["e2e4", "e7e5", "g1f3"]), gid))

    print("\n== ничья по согласию")
    r = a.post("/api/v2/chess/pvp/draw", {"id": gid, "action": "offer"}).json()["game"]
    check("предложение ничьей записано", r["draw_offer"] == "w")
    check("принять своё предложение нельзя", a.post("/api/v2/chess/pvp/draw", {"id": gid, "action": "accept"}).status_code == 400)
    check("сопернику пришло уведомление", any(u == 702 and "ничью" in t for u, t in SENT))
    r = b.post("/api/v2/chess/pvp/draw", {"id": gid, "action": "decline"}).json()["game"]
    check("отклонено", r["draw_offer"] is None)
    a.post("/api/v2/chess/pvp/draw", {"id": gid, "action": "offer"})
    t1 = last_tx()
    r = b.post("/api/v2/chess/pvp/draw", {"id": gid, "action": "offer"}).json()["game"]  # встречное = согласие
    check("встречное предложение = ничья", r["status"] == "done" and r["result"] == "draw" and r["reason"] == "agreed", r)
    check("ничья: обе ставки вернулись", kind_sum(701, "refund", t1) == 1_000_000 and kind_sum(702, "refund", t1) == 1_000_000)
    check("payout у ничьей = ставка", r["payout"] == 1_000_000 and r["outcome"] == "draw")

    print("\n== мат и выплата")
    gid = mk(a, b, 2_000_000)
    t1 = last_tx()
    r = play(gid, FOOL, a, b).json()["game"]
    check("мат: победили чёрные", r["status"] == "done" and r["result"] == "b" and r["reason"] == "checkmate", r)
    check("победителю 2×2 000 000 − 5% = 3 800 000", kind_sum(702, "game_win", t1) == 3_800_000 and r["payout"] == 3_800_000)
    check("проигравшему ничего", kind_sum(701, "game_win", t1) == 0 and a.get(f"/api/v2/chess/pvp/game/{gid}").json()["outcome"] == "loss")
    check("после конца ходить нельзя", a.post("/api/v2/chess/pvp/move", {"id": gid, "move": "e2e4"}).status_code == 400)
    rd = sql("select user_id, game, bet, payout from game_rounds where game='chess_pvp' order by id desc limit 2", fetch=True)
    check("раунды записаны как chess_pvp обоим", sorted((r_[0], r_[3]) for r_ in rd) == [(701, 0), (702, 3_800_000)], rd)

    print("\n== сдаться")
    gid = mk(a, b, 500_000)
    t1 = last_tx()
    r = b.post("/api/v2/chess/pvp/resign", {"id": gid}).json()
    check("сдался — победа сопернику", r["game"]["result"] == "w" and r["game"]["reason"] == "resign" and kind_sum(701, "game_win", t1) == 950_000)

    print("\n== время")
    gid = mk(a, b, 300_000, tc="5m")
    play(gid, ["e2e4", "e7e5"], a, b)
    sql("update chess_pvp set turn_ts=turn_ts-301 where id=?", (gid,))
    v = b.get(f"/api/v2/chess/pvp/game/{gid}").json()
    check("флажок виден сопернику", v["flagged"] and v["w_ms"] == 0, v)
    t1 = last_tx()
    r = b.post("/api/v2/chess/pvp/timeout", {"id": gid}).json()["game"]
    check("«Время вышло»: белые проиграли", r["result"] == "b" and r["reason"] == "time" and kind_sum(702, "game_win", t1) == 570_000, r)
    gid = mk(a, b, 300_000, tc="5m")
    play(gid, ["e2e4", "e7e5"], a, b)
    sql("update chess_pvp set turn_ts=turn_ts-400 where id=?", (gid,))
    r = a.post("/api/v2/chess/pvp/move", {"id": gid, "move": "g1f3"}).json()["game"]
    check("ход после флажка не засчитан — поражение по времени", r["result"] == "b" and r["reason"] == "time", r)
    gid = mk(a, b, 300_000, tc="15m")
    sql("update chess_pvp set turn_ts=turn_ts-1801 where id=?", (gid,))
    t1 = last_tx()
    r = b.post("/api/v2/chess/pvp/timeout", {"id": gid}).json()["game"]
    check("первый ход не сделан за 30 минут — партия отменена, ставки назад", r["status"] == "aborted" and kind_sum(701, "refund", t1) == 300_000
          and kind_sum(702, "refund", t1) == 300_000, r)
    gid = mk(a, b, 300_000, tc="5m")
    play(gid, ["e2e4", "e7e5"], a, b)
    sql("update chess_pvp set turn_ts=turn_ts-200 where id=?", (gid,))
    check("timeout раньше времени ничего не делает", b.post("/api/v2/chess/pvp/timeout", {"id": gid}).json()["game"]["status"] == "active")
    sql("update chess_pvp set turn_ts=turn_ts-400 where id=?", (gid,))
    n = chesspvp.sweep()
    check("фоновая сверка закрыла партию по времени", n >= 1 and G(gid)[1] == "b", G(gid))

    print("\n== по переписке (1 день на ход)")
    gid = mk(a, b, 100_000, tc="1d")
    SENT.clear()
    r = a.post("/api/v2/chess/pvp/move", {"id": gid, "move": "d2d4"}).json()["game"]
    check("часы идут сразу, у чёрных 24 ч", r["running"] == "b" and r["b_ms"] > 86_000_000)
    check("сопернику уведомление о ходе", any(u == 702 and "твой ход" in t for u, t in SENT), SENT)
    sql("update chess_pvp set turn_ts=turn_ts-80000 where id=?", (gid,))
    r = b.post("/api/v2/chess/pvp/move", {"id": gid, "move": "d7d5"}).json()["game"]
    check("лимит восстанавливается после каждого хода", r["status"] == "active" and r["w_ms"] > 86_000_000 and r["b_ms"] == 86_400_000, (r["w_ms"], r["b_ms"]))
    sql("update chess_pvp set turn_ts=turn_ts-86500 where id=?", (gid,))
    chesspvp.sweep()
    check("не ответил за сутки — поражение", G(gid)[1] == "b" and G(gid)[2] == "time", G(gid))

    print("\n== приглашение по @username, отклонить, отменить, сгорание")
    check("неизвестный @ → 400", a.post("/api/v2/chess/pvp/create", {"bet": 1000, "username": "@nobody_here"}).status_code == 400)
    check("себя вызвать нельзя", a.post("/api/v2/chess/pvp/create", {"bet": 1000, "username": "@u701"}).status_code == 400)
    SENT.clear()
    j = a.post("/api/v2/chess/pvp/create", {"bet": 200_000, "username": "@U702", "tc": "5m"}).json()["game"]
    check("приглашение ушло в бота", j["invited"] and any(u == 702 and "вызывает тебя" in t and "chess_" + j["code"] in t for u, t in SENT), SENT)
    lb = b.get("/api/v2/chess/pvp/list").json()
    check("у друга вызов в «Вызовы тебе»", [i["code"] for i in lb["invites"]] == [j["code"]], lb["invites"])
    check("чужой не может принять личный вызов", x.post("/api/v2/chess/pvp/accept", {"code": j["code"]}).status_code == 403)
    check("чужой не может отклонить", x.post("/api/v2/chess/pvp/decline", {"code": j["code"]}).status_code == 400)
    t1 = last_tx()
    b.post("/api/v2/chess/pvp/decline", {"code": j["code"]})
    check("отклонил — ставка создателю вернулась", kind_sum(701, "refund", t1) == 200_000)
    check("повторное отклонение без второго возврата", b.post("/api/v2/chess/pvp/decline", {"code": j["code"]}).status_code == 400 and kind_sum(701, "refund", t1) == 200_000)
    j = a.post("/api/v2/chess/pvp/create", {"bet": 150_000}).json()["game"]
    t1 = last_tx()
    r = a.post("/api/v2/chess/pvp/cancel", {"id": j["id"]})
    check("отмена своего вызова — ставка вернулась", r.status_code == 200 and kind_sum(701, "refund", t1) == 150_000)
    check("повторная отмена → 400 без второго возврата", a.post("/api/v2/chess/pvp/cancel", {"id": j["id"]}).status_code == 400 and kind_sum(701, "refund", t1) == 150_000)
    j = a.post("/api/v2/chess/pvp/create", {"bet": 120_000}).json()["game"]
    check("чужой не отменит", b.post("/api/v2/chess/pvp/cancel", {"id": j["id"]}).status_code == 400)
    sql("update chess_pvp set created_at='2020-01-01T00:00:00+00:00' where id=?", (j["id"],))
    t1 = last_tx()
    chesspvp.sweep()
    check("вызов старше 24 ч сгорел, ставка вернулась", kind_sum(701, "refund", t1) == 120_000 and G(j["id"])[0] == "expired")
    for i in range(5):
        a.post("/api/v2/chess/pvp/create", {"bet": 1000})
    check("не больше 5 открытых вызовов", a.post("/api/v2/chess/pvp/create", {"bet": 1000}).status_code == 400)
    poor = U(c, 705, "Бедный"); poor.bal()
    check("мало баллов на вызов → 400", poor.post("/api/v2/chess/pvp/create", {"bet": 5000}).status_code == 400)
    code = b.post("/api/v2/chess/pvp/create", {"bet": 5000}).json()["game"]["code"]
    check("мало баллов на принятие → 400, вызов остаётся открытым", poor.post("/api/v2/chess/pvp/accept", {"code": code}).status_code == 400
          and b.get("/api/v2/chess/pvp/code/" + code).json()["status"] == "open")

    print("\n== список")
    gid = mk(b, a, 10_000, color="b")
    la = a.get("/api/v2/chess/pvp/list").json()
    check("список: активная партия, мой ход первым", la["active"][0]["id"] == gid and la["active"][0]["my_turn"] and la["my_turn"] >= 1, la["active"][:1])
    check("список: мои вызовы, последние партии, бот, комиссия", len(la["mine"]) == 5 and len(la["done"]) == 5 and la["fee_pct"] == 5.0 and la["bot"])

    print("\n== волна 2 не начисляет за партии с другом")
    sql("insert or replace into plus_meta (k, v) values ('w2_week_mode_force', 'cashback')") if False else None
    before = sql("select coalesce(sum(dmg),0) from w2_boss", fetch=True)[0][0]
    mx0 = sql("select count(*) from w2_mastery where game='chess_pvp'", fetch=True)[0][0]
    for _ in range(3):
        wave2.process()
    gid = mk(b, x, 5_000_000)
    play(gid, FOOL, b, x)
    for _ in range(3):
        wave2.process()
    after = sql("select coalesce(sum(dmg),0) from w2_boss", fetch=True)[0][0]
    check("chess_pvp не в списке игр волны 2", "chess_pvp" not in w2base.GAMES)
    check("партия с другом не наносит урон боссу", after == before, (before, after))
    check("мастерства за chess_pvp нет", sql("select count(*) from w2_mastery where game='chess_pvp'", fetch=True)[0][0] == mx0 == 0)
    conn = core.ctx.get_db(); core.log_round(conn, 703, "dice", 1_000_000, 0, 0); conn.commit(); conn.close()
    for _ in range(3):
        wave2.process()
    ctl = sql("select coalesce(sum(dmg),0) from w2_boss", fetch=True)[0][0]
    check("контроль: обычная игра урон боссу наносит (30% = 300 000, в «Неделю охоты» ×2)", ctl - after in (300_000, 600_000), (after, ctl))
    for uid in (701, 702, 703):
        journal_ok(uid, f"игрок {uid}")

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
