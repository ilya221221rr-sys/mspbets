"""
Самопроверка игры «Шахматы» (extras/chessgame.py, extras/chessbot.py) и мгновенной сверки бонусов (/api/v2/w2/sync):
    python tests/chess_selftest.py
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
DB = os.path.join(tempfile.mkdtemp(), "chess.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
import chess
from extras import boss, chessbot, chessgame, core, mastery, powercards, w2base, wave2  # noqa: F401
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


def set_moves(uid, moves):
    sql("update chess_games set moves=? where user_id=?", (json.dumps(moves), uid))


def last_tx():
    return sql("select coalesce(max(id),0) from transactions", fetch=True)[0][0]


def kind_sum(uid, kind, since=0):
    return sql("select coalesce(sum(amount),0) from transactions where user_id=? and kind=? and id>?", (uid, kind, since), fetch=True)[0][0]


def journal_ok(uid, label):
    b = sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]
    sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
    check(f"журнал сходится с балансом ({label})", 1000 + sm == b, (1000 + sm, b))


print("\n== бот")
check("10 уровней, множители растут", len(chessbot.LEVELS) == 10 and all(chessbot.LEVELS[i][1] < chessbot.LEVELS[i + 1][1] for i in range(9)),
      [lv[1] for lv in chessbot.LEVELS])
mate1 = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
found = {L: mate1.san(chessbot.best_move(mate1, L)) for L in range(7, 11)}
check("мат в 1 ход (Qxf7#) находят уровни 7–10 (без случайных зевков)", all(v == "Qxf7#" for v in found.values()), found)
hang = chess.Board("rnb1kbnr/pppp1ppp/8/4p1q1/4P3/3P4/PPP2PPP/RNBQKBNR w KQkq - 1 3")  # ферзь g5 под слоном c1
got = {L: hang.san(chessbot.best_move(hang, L)) for L in range(7, 11)}
check("висящего ферзя забирают уровни 7–10 (Bxg5)", all(v == "Bxg5" for v in got.values()), got)
save = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/4P1q1/3P1N2/PPP2PPP/RNBQKB1R b KQkq - 0 1")  # ферзь g4 не под боем — проверим что ход легален
check("бот всегда делает легальный ход", all(chessbot.best_move(save, L) in save.legal_moves for L in range(1, 11)))
t = time.monotonic(); chessbot.best_move(chess.Board(), 10); dt = time.monotonic() - t
check(f"уровень 10 укладывается в лимит времени ({dt:.2f} с ≤ 3 с)", dt <= 3.0)
rnd_moves = {chessbot.best_move(chess.Board(), 1).uci() for _ in range(30)}
check("уровень 1 играет случайно (разные первые ходы)", len(rnd_moves) >= 5, rnd_moves)

with TestClient(A.app) as c:
    adm, p = U(c, 1, "Админ"), U(c, 600, "Шахматист")
    adm.bal(); p.bal(); give(600, 100_000_000)
    wave2.process()

    print("\n== старт и ходы")
    cfg = p.get("/api/v2/chess/config").json()
    check("конфиг: 10 уровней с множителями", len(cfg["levels"]) == 10 and cfg["levels"][9]["mult"] == 4.5, cfg["levels"][9])
    check("«Шахматы» в мастерстве и бонусах волны 2", "chess" in w2base.GAMES and "chess" in powercards.CARD_GAMES)
    check("нельзя ходить без партии", p.post("/api/v2/chess/move", {"move": "e2e4"}).status_code == 400)
    check("неизвестный уровень → 400", p.post("/api/v2/chess/start", {"bet": 1000, "level": 11}).status_code == 400)
    t0 = last_tx()
    r = p.post("/api/v2/chess/start", {"bet": 1_000_000, "level": 3, "color": "w"})
    check("партия начата: ставка 1 000 000 списана", r.status_code == 200 and kind_sum(600, "game_bet", t0) == -1_000_000, r.text[:200])
    st = r.json()["state"]
    check("белые: мой ход, 20 легальных ходов", st["my_turn"] and len(st["legal"]) == 20 and st["win"] == 1_350_000, st.get("win"))
    check("вторую партию параллельно не начать", p.post("/api/v2/chess/start", {"bet": 1000, "level": 1}).status_code == 400)
    check("незаконный ход e2e5 → 400", p.post("/api/v2/chess/move", {"move": "e2e5"}).status_code == 400)
    check("ход чужой фигурой e7e5 → 400", p.post("/api/v2/chess/move", {"move": "e7e5"}).status_code == 400)
    check("мусор вместо хода → 400", p.post("/api/v2/chess/move", {"move": "zzz"}).status_code == 400)
    r = p.post("/api/v2/chess/move", {"move": "e2e4"})
    j = r.json()
    check("ход e2e4 принят, бот ответил", r.status_code == 200 and j["mine"]["san"] == "e4" and j["bot"] and len(j["state"]["moves"]) == 2, r.text)
    check("после ответа бота снова мой ход", j["state"]["my_turn"] and j["state"]["legal"])
    s2 = p.get("/api/v2/chess/state").json()
    check("состояние сохраняется (можно вернуться к партии)", s2["active"] and s2["moves"] == j["state"]["moves"])

    print("\n== победа: мат боту")
    # позиция «детского мата»: белые ставят мат Qxf7#
    set_moves(600, ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6"])
    b0 = p.bal(); t0 = last_tx()
    r = p.post("/api/v2/chess/move", {"move": "h5f7"})
    j = r.json()
    check("мат: победа, причина «мат»", r.status_code == 200 and j["over"] and j["result"] == "win" and j["reason"] == "checkmate", r.text)
    check("выплата 1 000 000 × 1.35 = 1 350 000", j["payout"] == 1_350_000 and kind_sum(600, "game_win", t0) == 1_350_000, (j.get("payout"), kind_sum(600, "game_win", t0)))
    check("бот после мата не ходит", j["bot"] is None)
    check("партия закрыта", p.get("/api/v2/chess/state").json() == {"active": False})
    rd = sql("select bet, payout, detail from game_rounds where user_id=600 and game='chess' order by id desc limit 1", fetch=True)[0]
    check("раунд записан в game_rounds как chess", rd[0] == 1_000_000 and rd[1] == 1_350_000 and json.loads(rd[2])["level"] == 3)

    print("\n== поражение: мат от бота")
    r = p.post("/api/v2/chess/start", {"bet": 500_000, "level": 10, "color": "w"})
    # белые зевают мат: 1.f3 e5 2.g4?? — ход белых g2g4, бот (уровень 10) обязан поставить Qh4#
    set_moves(600, ["f2f3", "e7e5"])
    b0 = p.bal()
    j = p.post("/api/v2/chess/move", {"move": "g2g4"}).json()
    check("бот нашёл мат Qh4#: поражение", j.get("over") and j["result"] == "loss" and j["bot"]["san"] == "Qh4#", j)
    check("при поражении ничего не начислено", j["payout"] == 0 and p.bal() == b0)

    print("\n== ничья: пат → ставка возвращается")
    p.post("/api/v2/chess/start", {"bet": 200_000, "level": 1, "color": "w"})
    # ходы, ведущие к позиции, где ход Qg6?? даёт пат — проще через известную пат-партию (Лойд, 10 ходов)
    stale = ["e2e3", "a7a5", "d1h5", "a8a6", "h5a5", "h7h5", "h2h4", "a6h6", "a5c7", "f7f6", "c7d7", "e8f7", "d7b7", "d8d3",
             "b7b8", "d3h7", "b8c8", "f7g6"]
    set_moves(600, stale)
    b0 = p.bal()
    j = p.post("/api/v2/chess/move", {"move": "c8e6"}).json()
    check("пат после Qe6: ничья", j.get("over") and j["result"] == "draw" and j["reason"] == "stalemate", j)
    check("ставка 200 000 вернулась", j["payout"] == 200_000 and p.bal() - b0 == 200_000)

    print("\n== сдаться, чёрные, превращение")
    b0 = p.bal()
    r = p.post("/api/v2/chess/start", {"bet": 300_000, "level": 2, "color": "b"})
    st = r.json()["state"]
    check("за чёрных бот ходит первым", st["color"] == "b" and len(st["moves"]) == 1 and st["my_turn"], st.get("moves"))
    j = p.post("/api/v2/chess/resign").json()
    check("сдался: поражение, ставка сгорела", j["result"] == "loss" and j["reason"] == "resign" and p.bal() == b0 - 300_000)
    check("после сдачи сдаться ещё раз нельзя", p.post("/api/v2/chess/resign").status_code == 400)
    r = p.post("/api/v2/chess/start", {"bet": 1000, "level": 1, "color": "random"})
    check("случайный цвет", r.status_code == 200 and r.json()["state"]["color"] in ("w", "b"))
    p.post("/api/v2/chess/resign")
    p.post("/api/v2/chess/start", {"bet": 1000, "level": 1, "color": "w"})
    set_moves(600, ["a2a4", "b7b5", "a4b5", "a7a6", "b5a6", "c8b7", "a6a7", "g8f6"])
    st = p.get("/api/v2/chess/state").json()
    check("превращение: варианты axb8=Q/R/B/N в списке ходов", {"a7b8q", "a7b8r", "a7b8b", "a7b8n"} <= set(st["legal"]), st["legal"])
    j = p.post("/api/v2/chess/move", {"move": "a7b8n"}).json()
    check("превращение в коня принято (axb8=N)", (j.get("mine") or {}).get("san", "").startswith("axb8=N"), j.get("mine"))
    set_moves(600, ["a2a4", "b7b5", "a4b5", "a7a6", "b5a6", "c8b7", "a6a7", "g8f6"])
    j = p.post("/api/v2/chess/move", {"move": "a7b8"}).json()
    check("превращение без фигуры → ферзь (axb8=Q)", (j.get("mine") or {}).get("san", "").startswith("axb8=Q"), j.get("mine"))
    p.post("/api/v2/chess/resign")
    journal_ok(600, "шахматы")

    print("\n== часы: 5 минут на все ходы")
    r = p.post("/api/v2/chess/start", {"bet": 100_000, "level": 2, "color": "w"}).json()["state"]
    check("старт: на часах 5:00", 299_000 <= r["clock_ms"] <= 300_000 and r["clock_total"] == 300_000 and not r["expired"], r["clock_ms"])
    sql("update chess_games set turn_ts=turn_ts-40 where user_id=600")   # думал 40 секунд
    j = p.post("/api/v2/chess/move", {"move": "e2e4"}).json()
    check("после хода, обдуманного 40 с, осталось ≈ 4:20", 258_000 <= j["state"]["clock_ms"] <= 261_000, j["state"]["clock_ms"])
    row = sql("select clock_ms, turn_ts from chess_games where user_id=600", fetch=True)[0]
    check("время бота не списано: часы пошли заново после его хода", abs(row[1] - time.time()) < 3 and 258_000 <= row[0] <= 261_000, row)
    st = p.get("/api/v2/chess/state").json()
    check("state показывает остаток и не считает время вышедшим", 255_000 <= st["clock_ms"] <= 261_000 and not st["expired"])
    check("/timeout до конца времени партию не закрывает", p.post("/api/v2/chess/timeout").json()["over"] is False)
    sql("update chess_games set turn_ts=turn_ts-300 where user_id=600")  # «ушёл в движок» и просрочил
    st = p.get("/api/v2/chess/state").json()
    check("state: время вышло (expired, 0:00)", st["expired"] and st["clock_ms"] == 0)
    b0 = kind_sum(600, "game_win")
    j = p.post("/api/v2/chess/move", {"move": "d2d4"}).json()
    check("ход после флажка не принят: поражение «время вышло»", j.get("over") and j["result"] == "loss" and j["reason"] == "time" and j.get("bot") is None, j)
    check("при поражении по времени ничего не выплачено", j["payout"] == 0 and kind_sum(600, "game_win") == b0)
    check("партия закрыта", p.get("/api/v2/chess/state").json() == {"active": False})
    p.post("/api/v2/chess/start", {"bet": 100_000, "level": 10, "color": "w"})
    t = time.monotonic(); j = p.post("/api/v2/chess/move", {"move": "d2d4"}).json(); think = time.monotonic() - t
    check(f"10-й уровень думал {think:.1f} с — с часов игрока это не списано (≥ 4:59)", j["state"]["clock_ms"] >= 299_000, j["state"]["clock_ms"])
    p.post("/api/v2/chess/resign")
    p.post("/api/v2/chess/start", {"bet": 100_000, "level": 2, "color": "w"})
    sql("update chess_games set turn_ts=turn_ts-301 where user_id=600")
    j = p.post("/api/v2/chess/timeout").json()
    check("/timeout после конца времени: поражение «время вышло»", j.get("over") and j["reason"] == "time" and j["reason_ru"] == "время вышло", j)
    p.post("/api/v2/chess/start", {"bet": 100_000, "level": 2, "color": "w"})
    sql("update chess_games set turn_ts=turn_ts-200 where user_id=600")
    check("сверка не трогает партию, где время ещё есть", chessgame.sweep() == 0 and p.get("/api/v2/chess/state").json()["active"])
    sql("update chess_games set turn_ts=turn_ts-120 where user_id=600")   # закрыл приложение и пропал
    check("сверка закрыла брошенную партию с вышедшим временем", chessgame.sweep() == 1 and p.get("/api/v2/chess/state").json() == {"active": False})
    rd = sql("select payout, detail from game_rounds where user_id=600 and game='chess' order by id desc limit 1", fetch=True)[0]
    check("в журнале раундов: поражение по времени", rd[0] == 0 and json.loads(rd[1])["reason"] == "time")
    p.post("/api/v2/chess/start", {"bet": 100_000, "level": 2, "color": "b"})
    sql("update chess_games set turn_ts=turn_ts-400, moves='[\"e2e4\",\"e7e5\",\"g1f3\"]' where user_id=600")  # ход чёрных — мой
    p.post("/api/v2/chess/resign")
    journal_ok(600, "часы")

    print("\n== бонусы волны 2 и мгновенная сверка")
    adm.post("/api/v2/w2/admin/mode", {"key": "cashback"})
    wave2._sync_at[0] = 0
    top = p.post("/api/v2/w2/sync", {}).json()["top"]
    wave2.process(); wave2._sync_at[0] = 0
    top = p.post("/api/v2/w2/sync", {"since": top}).json()["top"]
    p.post("/api/v2/chess/start", {"bet": 2_000_000, "level": 5, "color": "w"})
    p.post("/api/v2/chess/resign")
    wave2._sync_at[0] = 0
    r = p.post("/api/v2/w2/sync", {"since": top}).json()
    check("sync сразу начислил «Неделю возврата» 5% от 2 000 000 = 100 000", r["ran"] and sum(x["amount"] for x in r["credits"] if x["kind"] == "w2_week") == 100_000, r)
    check("sync вернул баланс и подпись", r["balance"] == p.bal() and "Неделя возврата" in r["credits"][0]["note"], r["credits"][:1])
    r2 = p.post("/api/v2/w2/sync", {"since": r["top"]}).json()
    check("повторный sync не дублирует начисление и ограничен по частоте", r2["credits"] == [] and not r2["ran"], r2)
    check("урон боссу за шахматы: 30% ставки", boss.dmg_round(2_000_000, 0) == 600_000)
    xp = sql("select xp from w2_mastery where user_id=600 and game='chess'", fetch=True)
    check("мастерство «Шахматы» растёт", xp and xp[0][0] > 0, xp)
    journal_ok(600, "после бонусов")

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
