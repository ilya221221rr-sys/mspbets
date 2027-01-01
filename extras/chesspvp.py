"""
extras/chesspvp.py — 👥 шахматы с другом на PTS.

  * Вызов: ставка, цвет (белые / чёрные / случайно) и контроль времени:
      «Блиц 5 мин» и «Рапид 15 мин» — у каждого свой запас времени на партию;
      «1 день на ход» — по переписке: на каждый ход до 24 часов, играть можно когда удобно.
  * Пригласить: ссылкой t.me/<бот>?startapp=chess_КОД (кнопка «Отправить другу») или по @username —
    тогда другу придёт сообщение от бота. Ставка создателя замораживается сразу, друга — при принятии.
  * Победитель забирает банк (2 ставки) минус комиссия CHESS_PVP_FEE (5%, как в дуэлях).
    Ничья (пат, повторение, 50 ходов, мало материала, по согласию) — обе ставки возвращаются.
  * Время ведёт сервер. Кончилось время у того, чей ход, — он проиграл (кнопка «Время вышло» у соперника,
    /timeout, или фоновая сверка). В блице и рапиде часы игрока пошли после его первого хода; если кто-то
    не сделал первый ход за 30 минут — партия отменяется, ставки возвращаются.
  * Непринятый вызов через 24 часа сгорает, ставка возвращается. Отменить свой вызов можно, пока его не приняли.
  * Слабый сервер / Turso: партия — одна строка, без вебсокетов: клиент опрашивает партию раз в 2,5 с (блиц)
    или 20 с (по переписке), только пока экран партии открыт. Запись — короткая, с проверкой числа ходов.
  * Раунды пишутся в game_rounds как "chess_pvp" — в бонусы волны 2 (босс, кешбэк, карты) НЕ входят,
    чтобы нельзя было «фармить» их, проигрывая другу нарочно.
"""
import html
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

import chess
from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import RNG, all_, auth, db, money, now_iso, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/chess/pvp")

FEE = float(os.getenv("CHESS_PVP_FEE", "0.05"))
MIN_BET = 10
MAX_BET = core.MAX_BET_GAMES
MAX_OPEN = 5
TTL_H = 24
FIRST_MOVE_MS = 30 * 60 * 1000
GRACE_MS = 15_000  # запас для фоновой сверки (у клиента своя кнопка «Время вышло»)
GAME = "chess_pvp"
# ключ: (название, режим: bank — запас на партию / move — лимит на ход, миллисекунды)
TC = {
    "5m": ("Блиц 5 мин", "bank", 5 * 60_000),
    "15m": ("Рапид 15 мин", "bank", 15 * 60_000),
    "1d": ("1 день на ход", "move", 24 * 3600_000),
}
CODE_ABC = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
REASON_RU = {"checkmate": "мат", "stalemate": "пат", "insufficient": "мало материала", "repetition": "троекратное повторение",
             "fifty": "правило 50 ходов", "resign": "сдался", "time": "время вышло", "agreed": "по согласию",
             "aborted": "не сделан первый ход"}

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS chess_pvp (
        id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL, bet INTEGER NOT NULL, tc TEXT NOT NULL,
        creator_id INTEGER NOT NULL, creator_name TEXT, creator_color TEXT NOT NULL,
        opponent_id INTEGER, opponent_name TEXT, invited_id INTEGER,
        white_id INTEGER, black_id INTEGER, status TEXT NOT NULL DEFAULT 'open',
        moves TEXT NOT NULL DEFAULT '[]', w_ms INTEGER NOT NULL DEFAULT 0, b_ms INTEGER NOT NULL DEFAULT 0,
        turn_ts REAL NOT NULL DEFAULT 0, draw_offer TEXT, result TEXT, reason TEXT, prize INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_cpvp_code ON chess_pvp(code)",
    "CREATE INDEX IF NOT EXISTS idx_cpvp_status ON chess_pvp(status, id)",
    "CREATE INDEX IF NOT EXISTS idx_cpvp_white ON chess_pvp(white_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_cpvp_black ON chess_pvp(black_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_cpvp_creator ON chess_pvp(creator_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_cpvp_invited ON chess_pvp(invited_id, status)",
]
COLS = ("id, code, bet, tc, creator_id, creator_name, creator_color, opponent_id, opponent_name, invited_id, white_id, black_id, "
        "status, moves, w_ms, b_ms, turn_ts, draw_offer, result, reason, prize, created_at, started_at, finished_at")
KEYS = [c.strip() for c in COLS.split(",")]


def _row(conn, where, args):
    r = one(conn, f"SELECT {COLS} FROM chess_pvp WHERE {where}", args)
    if not r:
        return None
    g = dict(zip(KEYS, r))
    g["moves"] = json.loads(g["moves"] or "[]")
    return g


def _rows(conn, where, args):
    out = []
    for r in all_(conn, f"SELECT {COLS} FROM chess_pvp WHERE {where}", args):
        g = dict(zip(KEYS, r))
        g["moves"] = json.loads(g["moves"] or "[]")
        out.append(g)
    return out


def _bot():
    return core.ctx.bot_username or "mspbetsbot"


def link(code):
    return f"https://t.me/{_bot()}?startapp=chess_{code}"


def prize_of(bet):
    return core.pay(2 * int(bet), 1 - FEE)


def _name(user):
    n = (user.get("first_name") or "").strip() or (user.get("username") or "").strip() or f"Игрок {user.get('id')}"
    return n[:40]


def _board(moves):
    b = chess.Board()
    sans = []
    for u in moves:
        m = chess.Move.from_uci(u)
        sans.append(b.san(m))
        b.push(m)
    return b, sans


def _outcome(b):
    if b.is_checkmate():
        return ("b" if b.turn else "w", "checkmate")  # ходить некому — победил тот, кто поставил мат
    if b.is_stalemate():
        return ("draw", "stalemate")
    if b.is_insufficient_material():
        return ("draw", "insufficient")
    if b.can_claim_threefold_repetition() or b.is_fivefold_repetition():
        return ("draw", "repetition")
    if b.can_claim_fifty_moves() or b.is_seventyfive_moves():
        return ("draw", "fifty")
    return None


def side_to_move(g):
    return "w" if len(g["moves"]) % 2 == 0 else "b"


def clocks(g, now=None):
    """(осталось у белых, у чёрных, чьи часы идут, срок первого хода) — в мс; считает «вживую»."""
    now = now or time.time()
    w, b = int(g["w_ms"]), int(g["b_ms"])
    if g["status"] != "active":
        return w, b, None, None
    s = side_to_move(g)
    el = int((now - float(g["turn_ts"])) * 1000)
    mode = TC[g["tc"]][1]
    if mode == "bank" and len(g["moves"]) < 2:  # первый ход каждой стороны — без часов, но не дольше 30 минут
        return w, b, None, int(float(g["turn_ts"]) * 1000) + FIRST_MOVE_MS
    if s == "w":
        w -= el
    else:
        b -= el
    return w, b, s, None


def _who(g, uid):
    return "w" if g["white_id"] == uid else ("b" if g["black_id"] == uid else None)


def view(g, uid):
    me = _who(g, uid) if g["status"] in ("active", "done", "aborted") else None
    out = {"id": g["id"], "code": g["code"], "status": g["status"], "tc": g["tc"], "tc_name": TC[g["tc"]][0], "bet": g["bet"],
           "prize": prize_of(g["bet"]), "fee_pct": round(FEE * 100, 1), "creator_id": g["creator_id"], "creator_name": g["creator_name"],
           "opponent_name": g["opponent_name"], "creator_color": g["creator_color"], "invited": bool(g["invited_id"]),
           "mine": g["creator_id"] == uid, "link": link(g["code"]), "created_at": g["created_at"]}
    if g["status"] == "open":
        return out
    b, sans = _board(g["moves"])
    w_ms, b_ms, running, deadline = clocks(g)
    names = {g["creator_id"]: g["creator_name"], g["opponent_id"]: g["opponent_name"]}
    s = side_to_move(g)
    king = b.king(b.turn) if b.is_check() else None
    out.update({
        "me": me, "white": {"id": g["white_id"], "name": names.get(g["white_id"])}, "black": {"id": g["black_id"], "name": names.get(g["black_id"])},
        "fen": b.fen(), "moves": sans, "last": g["moves"][-1] if g["moves"] else None, "turn": s,
        "my_turn": g["status"] == "active" and me == s, "check": chess.square_name(king) if king is not None else None,
        "legal": [m.uci() for m in b.legal_moves] if g["status"] == "active" and me == s else [],
        "w_ms": max(0, w_ms), "b_ms": max(0, b_ms), "running": running, "first_move_deadline": deadline,
        "flagged": running is not None and min(w_ms, b_ms) <= 0, "draw_offer": g["draw_offer"],
        "result": g["result"], "reason": g["reason"], "reason_ru": REASON_RU.get(g["reason"] or "", ""),
        "outcome": (None if not g["result"] else "draw" if g["result"] in ("draw", "aborted") else ("win" if g["result"] == me else "loss")),
        "payout": (g["prize"] if g["result"] == me else (g["bet"] if g["result"] in ("draw", "aborted") else 0)) if g["result"] else 0,
    })
    return out


def _finish(conn, g, result, reason):
    """result: 'w' / 'b' — победитель, 'draw' — ничья, 'aborted' — отмена (ставки назад). Возвращает уведомления."""
    gid, bet = g["id"], int(g["bet"])
    cur = conn.execute("UPDATE chess_pvp SET status=?, result=?, reason=?, prize=?, finished_at=?, draw_offer=NULL WHERE id=? AND status='active'",
                       ("aborted" if result == "aborted" else "done", result, reason, prize_of(bet) if result in ("w", "b") else 0, now_iso(), gid))
    if core.changed(cur, conn) != 1:
        return []
    players = [g["white_id"], g["black_id"]]
    names = {g["creator_id"]: g["creator_name"], g["opponent_id"]: g["opponent_name"]}
    why = REASON_RU.get(reason, reason)
    notes = []
    if result in ("w", "b"):
        win = g["white_id"] if result == "w" else g["black_id"]
        lose = g["black_id"] if result == "w" else g["white_id"]
        prize = prize_of(bet)
        core.adjust(conn, win, prize, "game_win", f"Шахматы с другом #{gid}: победа ({why})", ref=f"chesspvp:{gid}")
        core.set_max(conn, win, "biggest_win", prize)
        for p in players:
            core.on_wager(conn, p, bet, "duel")
            core.log_round(conn, p, GAME, bet, prize if p == win else 0, (prize / bet) if p == win else 0,
                           {"id": gid, "result": "win" if p == win else "loss", "reason": reason, "plies": len(g["moves"])})
        notes += [(win, f"♟️ <b>Победа!</b> Партия с {html.escape(names.get(lose) or 'другом')} ({why}).\n+{money(prize)} PTS"),
                  (lose, f"♟️ Поражение в партии с {html.escape(names.get(win) or 'другом')} ({why}). Ставка {money(bet)} PTS ушла сопернику.\n"
                         f"👉 <a href='{link(g['code'])}'>Посмотреть партию</a>")]
    else:
        for p in players:
            core.adjust(conn, p, bet, "refund", f"Шахматы с другом #{gid}: {'ничья' if result == 'draw' else 'партия отменена'} ({why})",
                        ref=f"chesspvp:{gid}")
            if result == "draw":
                core.on_wager(conn, p, bet, "duel")
                core.log_round(conn, p, GAME, bet, bet, 1.0, {"id": gid, "result": "draw", "reason": reason, "plies": len(g["moves"])})
            notes.append((p, f"♟️ Партия #{gid}: {'ничья' if result == 'draw' else 'отменена'} ({why}). Ставка {money(bet)} PTS возвращена."))
    return notes


def _lock(gid):
    return user_lock(("cpvp", int(gid)))


def _gen_code(conn):
    for _ in range(20):
        c = "".join(RNG.choice(CODE_ABC) for _ in range(6))
        if not one(conn, "SELECT 1 FROM chess_pvp WHERE code=?", (c,)):
            return c
    return secrets.token_hex(4).upper()


# ------------------------------------------------------------------ API
@router.get("/list")
def my_list(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        active = _rows(conn, "status='active' AND (white_id=? OR black_id=?) ORDER BY id DESC LIMIT 20", (uid, uid))
        mine = _rows(conn, "status='open' AND creator_id=? ORDER BY id DESC LIMIT 10", (uid,))
        invites = _rows(conn, "status='open' AND invited_id=? ORDER BY id DESC LIMIT 10", (uid,))
        done = _rows(conn, "status IN ('done','aborted') AND (white_id=? OR black_id=?) ORDER BY id DESC LIMIT 5", (uid, uid))
    act = [view(g, uid) for g in active]
    act.sort(key=lambda v: (not v["my_turn"], -v["id"]))
    return {"active": act, "mine": [view(g, uid) for g in mine], "invites": [view(g, uid) for g in invites],
            "done": [view(g, uid) for g in done], "bot": _bot(), "fee_pct": round(FEE * 100, 1), "max_bet": MAX_BET,
            "tc": [{"key": k, "name": v[0]} for k, v in TC.items()], "my_turn": sum(1 for v in act if v["my_turn"])}


@router.post("/create")
def create(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), MIN_BET, MAX_BET)
    tc = str(body.get("tc") or "15m")
    if tc not in TC:
        raise HTTPException(400, "Неизвестный контроль времени")
    color = str(body.get("color") or "random")
    if color not in ("w", "b", "random"):
        raise HTTPException(400, "Выберите цвет")
    uname = str(body.get("username") or "").strip().lstrip("@").lower()
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        invited = None
        if uname:
            r = one(conn, "SELECT user_id, first_name FROM users WHERE LOWER(username)=?", (uname,))
            if not r:
                raise HTTPException(400, f"Игрок @{uname} не найден — пусть хоть раз откроет MSPBETS")
            if int(r[0]) == uid:
                raise HTTPException(400, "Нельзя вызвать самого себя")
            invited = int(r[0])
        n = one(conn, "SELECT COUNT(*) FROM chess_pvp WHERE creator_id=? AND status='open'", (uid,))[0]
        if n >= MAX_OPEN:
            raise HTTPException(400, f"Не больше {MAX_OPEN} открытых вызовов")
        code = _gen_code(conn)
        conn.execute("INSERT INTO chess_pvp (code, bet, tc, creator_id, creator_name, creator_color, invited_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (code, bet, tc, uid, _name(user), color, invited, now_iso()))
        g = _row(conn, "code=?", (code,))
        core.check_self_ban(conn, uid)
        core.adjust(conn, uid, -bet, "game_bet", f"Шахматы с другом #{g['id']}: ставка (вызов)", ref=f"chesspvp:{g['id']}")
        if invited:
            col = {"w": "чёрными", "b": "белыми", "random": "случайным цветом"}[color]
            core.notify_many(conn, [(invited, f"♟️ <b>{html.escape(_name(user))}</b> вызывает тебя на шахматы!\n"
                                              f"Ставка {money(bet)} PTS, {TC[tc][0]}, ты играешь {col}. Победитель забирает {money(prize_of(bet))} PTS.\n"
                                              f"👉 <a href='{link(code)}'>Принять вызов</a>")])
        bal = core.balance_of(conn, uid)
    return {"ok": True, "game": view(g, uid), "balance": bal}


@router.get("/code/{code}")
def by_code(request: Request, code: str):
    uid = int(auth(request)["id"])
    with db() as conn:
        g = _row(conn, "code=?", (code.strip().upper(),))
    if not g:
        raise HTTPException(404, "Вызов не найден — проверь код")
    if g["status"] != "open" and _who(g, uid) is None:
        raise HTTPException(400, "Этот вызов уже принят другим игроком или закрыт")
    return view(g, uid)


@router.post("/accept")
def accept(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    code = str(body.get("code") or "").strip().upper()
    with db() as conn:
        g0 = _row(conn, "code=?", (code,))
    if not g0:
        raise HTTPException(404, "Вызов не найден")
    with _lock(g0["id"]), user_lock(uid), db() as conn:
        g = _row(conn, "id=?", (g0["id"],))
        if g["status"] != "open":
            raise HTTPException(400, "Вызов уже принят или закрыт")
        if g["creator_id"] == uid:
            raise HTTPException(400, "Это твой вызов — отправь ссылку другу")
        if g["invited_id"] and g["invited_id"] != uid:
            raise HTTPException(403, "Этот вызов отправлен другому игроку")
        touch_user(conn, user)
        cc = g["creator_color"] if g["creator_color"] != "random" else RNG.choice(["w", "b"])
        white, black = (g["creator_id"], uid) if cc == "w" else (uid, g["creator_id"])
        bank = TC[g["tc"]][2]
        cur = conn.execute("UPDATE chess_pvp SET status='active', opponent_id=?, opponent_name=?, white_id=?, black_id=?, w_ms=?, b_ms=?, "
                           "turn_ts=?, started_at=? WHERE id=? AND status='open'",
                           (uid, _name(user), white, black, bank, bank, time.time(), now_iso(), g["id"]))
        if core.changed(cur, conn) != 1:
            raise HTTPException(409, "Вызов только что приняли")
        core.check_self_ban(conn, uid)
        core.adjust(conn, uid, -int(g["bet"]), "game_bet", f"Шахматы с другом #{g['id']}: ставка", ref=f"chesspvp:{g['id']}")
        g = _row(conn, "id=?", (g["id"],))
        first = "Твой ход — ты играешь белыми." if white == g["creator_id"] else "Ты играешь чёрными, первым ходит соперник."
        core.notify_many(conn, [(g["creator_id"], f"♟️ <b>{html.escape(_name(user))}</b> принял вызов — партия началась! {first}\n"
                                                  f"{TC[g['tc']][0]}, банк {money(prize_of(g['bet']))} PTS.\n👉 <a href='{link(g['code'])}'>Открыть партию</a>")])
        bal = core.balance_of(conn, uid)
    return {"ok": True, "game": view(g, uid), "balance": bal}


@router.post("/decline")
def decline(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    code = str(body.get("code") or "").strip().upper()
    with db() as conn:
        g0 = _row(conn, "code=?", (code,))
    if not g0:
        raise HTTPException(400, "Нечего отклонять")
    with _lock(g0["id"]), db() as conn:
        g = _row(conn, "id=?", (g0["id"],))
        if not g or g["status"] != "open" or g["invited_id"] != uid:
            raise HTTPException(400, "Нечего отклонять")
        cur = conn.execute("UPDATE chess_pvp SET status='cancelled', finished_at=? WHERE id=? AND status='open'", (now_iso(), g["id"]))
        if core.changed(cur, conn) == 1:
            core.adjust(conn, g["creator_id"], int(g["bet"]), "refund", f"Шахматы с другом #{g['id']}: вызов отклонён", ref=f"chesspvp:{g['id']}")
            core.notify_many(conn, [(g["creator_id"], f"♟️ Вызов на шахматы отклонён. Ставка {money(g['bet'])} PTS возвращена.")])
    return {"ok": True}


@router.post("/cancel")
def cancel(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    gid = int(body.get("id") or 0)
    with _lock(gid), db() as conn:
        g = _row(conn, "id=? AND creator_id=?", (gid, uid))
        if not g or g["status"] != "open":
            raise HTTPException(400, "Вызов уже принят или закрыт")
        cur = conn.execute("UPDATE chess_pvp SET status='cancelled', finished_at=? WHERE id=? AND status='open'", (now_iso(), gid))
        if core.changed(cur, conn) != 1:
            raise HTTPException(409, "Вызов только что приняли")
        bal = core.adjust(conn, uid, int(g["bet"]), "refund", f"Шахматы с другом #{gid}: вызов отменён", ref=f"chesspvp:{gid}")
    return {"ok": True, "balance": bal}


@router.get("/game/{gid}")
def game(request: Request, gid: int):
    uid = int(auth(request)["id"])
    with db() as conn:
        g = _row(conn, "id=?", (gid,))
    if not g or (_who(g, uid) is None and g["creator_id"] != uid):
        raise HTTPException(404, "Партия не найдена")
    return view(g, uid)


def _timed_out(g, now):
    """Если у стороны, которая ходит, кончилось время (или не сделан первый ход) — (результат, причина)."""
    w, b, running, deadline = clocks(g, now)
    if deadline is not None and now * 1000 > deadline:
        return ("aborted", "aborted")
    if running == "w" and w <= 0:
        return ("b", "time")
    if running == "b" and b <= 0:
        return ("w", "time")
    return None


@router.post("/move")
def move(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    gid = int(body.get("id") or 0)
    uci = str(body.get("move") or "").strip().lower()
    arrived = time.time()
    notes = []
    with _lock(gid), db() as conn:
        g = _row(conn, "id=?", (gid,))
        if not g or g["status"] != "active":
            raise HTTPException(400, "Партия не идёт")
        me = _who(g, uid)
        if not me:
            raise HTTPException(403, "Это не твоя партия")
        if side_to_move(g) != me:
            raise HTTPException(400, "Сейчас ход соперника")
        to = _timed_out(g, arrived)
        if to:
            notes = _finish(conn, g, *to)
            core.notify_many(conn, notes)
            return {"ok": True, "game": view(_row(conn, "id=?", (gid,)), uid)}
        b, _ = _board(g["moves"])
        try:
            m = chess.Move.from_uci(uci)
        except ValueError:
            raise HTTPException(400, "Неверный ход")
        if m not in b.legal_moves:
            m = chess.Move(m.from_square, m.to_square, chess.QUEEN)
            if m not in b.legal_moves:
                raise HTTPException(400, "Так ходить нельзя")
        san = b.san(m)
        b.push(m)
        w_ms, b_ms, running, _ = clocks(g, arrived)
        mode, limit = TC[g["tc"]][1], TC[g["tc"]][2]
        if mode == "move":  # по переписке: следующий ход снова до 24 часов
            w_ms, b_ms = limit, limit
        n0 = len(g["moves"])
        moves = g["moves"] + [m.uci()]
        # предложение ничьей снимается ходом того, кому его сделали; своё — остаётся до ответа
        offer = g["draw_offer"] if g["draw_offer"] == me else None
        cur = conn.execute("UPDATE chess_pvp SET moves=?, w_ms=?, b_ms=?, turn_ts=?, draw_offer=? WHERE id=? AND status='active' "
                           "AND json_array_length(moves)=?", (json.dumps(moves), int(w_ms), int(b_ms), time.time(), offer, gid, n0))
        if core.changed(cur, conn) != 1:
            raise HTTPException(409, "Партия изменилась — обновите экран")
        g = _row(conn, "id=?", (gid,))
        end = _outcome(b)
        if end:
            notes = _finish(conn, g, *end)
            g = _row(conn, "id=?", (gid,))
        elif mode == "move":
            opp = g["black_id"] if me == "w" else g["white_id"]
            notes = [(opp, f"♟️ Соперник сходил <b>{html.escape(san)}</b> — твой ход!\nНа ответ — до 24 часов.\n"
                           f"👉 <a href='{link(g['code'])}'>Открыть партию</a>")]
        core.notify_many(conn, notes)
    return {"ok": True, "san": san, "game": view(g, uid)}


@router.post("/timeout")
def timeout(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    gid = int(body.get("id") or 0)
    with _lock(gid), db() as conn:
        g = _row(conn, "id=?", (gid,))
        if not g or _who(g, uid) is None:
            raise HTTPException(404, "Партия не найдена")
        if g["status"] == "active":
            to = _timed_out(g, time.time())
            if to:
                core.notify_many(conn, _finish(conn, g, *to))
                g = _row(conn, "id=?", (gid,))
    return {"ok": True, "game": view(g, uid)}


@router.post("/resign")
def resign(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    gid = int(body.get("id") or 0)
    with _lock(gid), db() as conn:
        g = _row(conn, "id=?", (gid,))
        if not g or g["status"] != "active" or _who(g, uid) is None:
            raise HTTPException(400, "Партия не идёт")
        core.notify_many(conn, _finish(conn, g, "b" if _who(g, uid) == "w" else "w", "resign"))
        g = _row(conn, "id=?", (gid,))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "game": view(g, uid), "balance": bal}


@router.post("/draw")
def draw(request: Request, body: dict = Body(...)):
    """action: offer — предложить ничью, accept — принять предложение соперника, decline — отклонить."""
    uid = int(auth(request)["id"])
    gid = int(body.get("id") or 0)
    action = str(body.get("action") or "")
    with _lock(gid), db() as conn:
        g = _row(conn, "id=?", (gid,))
        me = _who(g, uid) if g else None
        if not g or g["status"] != "active" or not me:
            raise HTTPException(400, "Партия не идёт")
        opp_side = "b" if me == "w" else "w"
        opp = g["black_id"] if me == "w" else g["white_id"]
        if action == "offer":
            if g["draw_offer"] == me:
                raise HTTPException(400, "Ты уже предложил ничью — ждём ответа")
            if g["draw_offer"] == opp_side:
                action = "accept"  # встречное предложение = согласие
            else:
                conn.execute("UPDATE chess_pvp SET draw_offer=? WHERE id=?", (me, gid))
                core.notify_many(conn, [(opp, f"♟️ Соперник предлагает ничью в партии #{gid}.\n👉 <a href='{link(g['code'])}'>Ответить</a>")])
        if action == "accept":
            if g["draw_offer"] != opp_side:
                raise HTTPException(400, "Соперник не предлагал ничью")
            core.notify_many(conn, _finish(conn, g, "draw", "agreed"))
        elif action == "decline":
            if g["draw_offer"] != opp_side:
                raise HTTPException(400, "Нечего отклонять")
            conn.execute("UPDATE chess_pvp SET draw_offer=NULL WHERE id=?", (gid,))
        elif action != "offer":
            raise HTTPException(400, "Неизвестное действие")
        g = _row(conn, "id=?", (gid,))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "game": view(g, uid), "balance": bal}


def sweep():
    """Фоновая сверка: сгоревшие вызовы (24 ч) и партии, где кончилось время / не сделан первый ход."""
    now = time.time()
    old = (datetime.now(timezone.utc) - timedelta(hours=TTL_H)).strftime("%Y-%m-%dT%H:%M:%S")
    with db() as conn:
        stale = _rows(conn, "status='open' AND created_at<? LIMIT 50", (old,))
        active = _rows(conn, "status='active' AND turn_ts<? LIMIT 200", (now - 60,))
    late = []
    for g in active:
        to = _timed_out(g, now - GRACE_MS / 1000)
        if to:
            late.append((g["id"], to))
    n = 0
    for g in stale:
        with _lock(g["id"]), db() as conn:
            cur = conn.execute("UPDATE chess_pvp SET status='expired', finished_at=? WHERE id=? AND status='open'", (now_iso(), g["id"]))
            if core.changed(cur, conn) == 1:
                core.adjust(conn, g["creator_id"], int(g["bet"]), "refund", f"Шахматы с другом #{g['id']}: вызов никто не принял",
                            ref=f"chesspvp:{g['id']}")
                core.notify_many(conn, [(g["creator_id"], f"♟️ Вызов на шахматы никто не принял за {TTL_H} ч — ставка {money(g['bet'])} PTS возвращена.")])
                n += 1
    for gid, to in late:
        with _lock(gid), db() as conn:
            g = _row(conn, "id=?", (gid,))
            if g and g["status"] == "active" and _timed_out(g, now - GRACE_MS / 1000) == to:
                core.notify_many(conn, _finish(conn, g, *to))
                n += 1
    core.pop_unlocked()
    return n
