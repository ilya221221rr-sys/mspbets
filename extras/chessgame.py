"""
extras/chessgame.py — игра «Шахматы» против бота: 10 уровней сложности, у каждого свой множитель выигрыша.

  * Ставка списывается при старте партии. Победа — ставка × множитель уровня, ничья — ставка возвращается,
    поражение или «Сдаться» — ставка сгорает.
  * Цвет: белые, чёрные или случайно (за чёрных бот ходит первым).
  * Все правила проверяет сервер (python-chess): клиент только присылает ход, бот считает на сервере —
    подменить ход бота или «выиграть» запросом нельзя.
  * Ничья: пат, недостаток материала, троекратное повторение, правило 50 ходов.
  * Слабый сервер / Turso: партия — одна строка (список ходов), бот считает ВНЕ транзакции,
    запись — короткая, с проверкой, что партию не изменили параллельно (по числу ходов).
  * Раунд пишется в game_rounds как "chess" — работают босс недели, мастерство, карты и режим недели.
"""
import json

import chess
from fastapi import APIRouter, Body, HTTPException, Request

from . import chessbot, core
from .core import RNG, all_, auth, db, now_iso, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/chess")

MAX_BET = core.MAX_BET_GAMES
GAME = "chess"
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS chess_games (
        user_id INTEGER PRIMARY KEY, bet INTEGER NOT NULL, level INTEGER NOT NULL, color TEXT NOT NULL,
        moves TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT)""",
]
RESULT_RU = {"win": "Победа", "draw": "Ничья", "loss": "Поражение"}
REASON_RU = {"checkmate": "мат", "stalemate": "пат", "insufficient": "недостаточно материала", "repetition": "троекратное повторение",
             "fifty": "правило 50 ходов", "resign": "сдался"}


def levels():
    return [{"level": i + 1, "name": lv[0], "mult": lv[1]} for i, lv in enumerate(chessbot.LEVELS)]


def mult_of(level):
    return chessbot.LEVELS[int(level) - 1][1]


def _board(moves):
    b = chess.Board()
    sans = []
    for u in moves:
        m = chess.Move.from_uci(u)
        sans.append(b.san(m))
        b.push(m)
    return b, sans


def _outcome(b):
    """None — партия идёт, иначе (победитель: True белые / False чёрные / None ничья, причина)."""
    if b.is_checkmate():
        return (not b.turn, "checkmate")
    if b.is_stalemate():
        return (None, "stalemate")
    if b.is_insufficient_material():
        return (None, "insufficient")
    if b.can_claim_threefold_repetition() or b.is_fivefold_repetition():
        return (None, "repetition")
    if b.can_claim_fifty_moves() or b.is_seventyfive_moves():
        return (None, "fifty")
    return None


def _view(bet, level, color, moves, b=None, sans=None):
    if b is None:
        b, sans = _board(moves)
    me = chess.WHITE if color == "w" else chess.BLACK
    king = b.king(b.turn) if b.is_check() else None
    return {"active": True, "bet": bet, "level": level, "level_name": chessbot.LEVELS[level - 1][0], "mult": mult_of(level),
            "win": core.pay(bet, mult_of(level)), "color": color, "fen": b.fen(), "turn": "w" if b.turn else "b",
            "my_turn": b.turn == me, "moves": sans, "last": moves[-1] if moves else None,
            "check": chess.square_name(king) if king is not None else None,
            "legal": [m.uci() for m in b.legal_moves] if b.turn == me else []}


def _finish(conn, uid, bet, level, color, moves, result, reason):
    """Закрыть партию: выплата, запись раунда. Возвращает (выплата, баланс)."""
    m = mult_of(level)
    payout = core.pay(bet, m) if result == "win" else (bet if result == "draw" else 0)
    name = chessbot.LEVELS[level - 1][0]
    conn.execute("DELETE FROM chess_games WHERE user_id=?", (uid,))
    if result == "win":
        core.game_win(conn, uid, payout, GAME, f"Выигрыш: Шахматы (уровень {level} «{name}», x{m})")
    elif result == "draw":
        core.game_win(conn, uid, payout, GAME, f"Ничья: Шахматы — ставка возвращена ({REASON_RU.get(reason, reason)})")
    core.log_round(conn, uid, GAME, bet, payout, payout / bet if bet else 0,
                   {"level": level, "color": color, "result": result, "reason": reason, "plies": len(moves)})
    core.game_done(conn, uid, GAME)
    return payout, core.balance_of(conn, uid)


def _result_for(color, winner):
    if winner is None:
        return "draw"
    return "win" if (winner == chess.WHITE) == (color == "w") else "loss"


def _over(result, reason, payout, bal, view, bet, level):
    return {"ok": True, "over": True, "result": result, "result_ru": RESULT_RU[result], "reason": reason,
            "reason_ru": REASON_RU.get(reason, reason), "payout": payout, "bet": bet, "level": level, "mult": mult_of(level),
            "balance": bal, "state": view, "unlocked": core.pop_unlocked()}


def _load(conn, uid):
    row = one(conn, "SELECT bet, level, color, moves FROM chess_games WHERE user_id=?", (uid,))
    if not row:
        raise HTTPException(400, "Нет активной партии")
    return int(row[0]), int(row[1]), row[2], json.loads(row[3])


@router.get("/config")
def config(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        recent = all_(conn, "SELECT bet, payout, detail, created_at FROM game_rounds WHERE user_id=? AND game=? ORDER BY id DESC LIMIT 5",
                      (uid, GAME))
    out = []
    for bet, payout, detail, at in recent:
        d = json.loads(detail) if detail else {}
        out.append({"bet": bet, "payout": payout, "level": d.get("level"), "result": d.get("result"),
                    "result_ru": RESULT_RU.get(d.get("result"), ""), "reason_ru": REASON_RU.get(d.get("reason"), ""), "at": at})
    return {"levels": levels(), "max_bet": MAX_BET, "recent": out}


@router.get("/state")
def state(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        row = one(conn, "SELECT bet, level, color, moves FROM chess_games WHERE user_id=?", (uid,))
    return _view(int(row[0]), int(row[1]), row[2], json.loads(row[3])) if row else {"active": False}


@router.post("/start")
def start(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), 1, MAX_BET)
    try:
        level = int(body.get("level") or 1)
    except Exception:
        level = 0
    if not 1 <= level <= len(chessbot.LEVELS):
        raise HTTPException(400, "Неизвестный уровень сложности")
    color = str(body.get("color") or "w")
    if color == "random":
        color = RNG.choice(["w", "b"])
    if color not in ("w", "b"):
        raise HTTPException(400, "Выберите цвет")
    moves = []
    if color == "b":  # бот играет белыми и ходит первым — считаем до записи, вне транзакции
        moves.append(chessbot.best_move(chess.Board(), level).uci())
    with user_lock(uid), db() as conn:
        if one(conn, "SELECT 1 FROM chess_games WHERE user_id=?", (uid,)):
            raise HTTPException(400, "Сначала завершите текущую партию")
        touch_user(conn, user)
        core.game_bet(conn, uid, bet, GAME, f"Ставка: Шахматы (уровень {level} «{chessbot.LEVELS[level - 1][0]}»)")
        conn.execute("INSERT INTO chess_games (user_id, bet, level, color, moves, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                     (uid, bet, level, color, json.dumps(moves), now_iso(), now_iso()))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "balance": bal, "state": _view(bet, level, color, moves), "unlocked": core.pop_unlocked()}


@router.post("/move")
def move(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    uci = str(body.get("move") or "").strip().lower()
    with user_lock(uid):
        with db() as conn:
            bet, level, color, moves = _load(conn, uid)
        b, sans = _board(moves)
        me = chess.WHITE if color == "w" else chess.BLACK
        if b.turn != me:
            raise HTTPException(400, "Сейчас ход бота")
        try:
            m = chess.Move.from_uci(uci)
        except ValueError:
            raise HTTPException(400, "Неверный ход")
        if m not in b.legal_moves:
            # пешка дошла до последней горизонтали без фигуры превращения — по умолчанию ферзь
            m = chess.Move(m.from_square, m.to_square, chess.QUEEN)
            if m not in b.legal_moves:
                raise HTTPException(400, "Так ходить нельзя")
        n0 = len(moves)
        sans.append(b.san(m)); b.push(m); moves.append(m.uci())
        mid = {"fen": b.fen(), "move": m.uci(), "san": sans[-1]}
        end = _outcome(b)
        bot = None
        if not end:
            bm = chessbot.best_move(b, level)   # бот думает вне транзакции
            bot = {"move": bm.uci(), "san": b.san(bm)}
            sans.append(bot["san"]); b.push(bm); moves.append(bm.uci())
            end = _outcome(b)
        with db() as conn:
            row = one(conn, "SELECT moves FROM chess_games WHERE user_id=?", (uid,))
            if not row or len(json.loads(row[0])) != n0:
                raise HTTPException(409, "Партия изменилась — обновите экран")
            if end:
                result, reason = _result_for(color, end[0]), end[1]
                payout, bal = _finish(conn, uid, bet, level, color, moves, result, reason)
                view = _view(bet, level, color, moves, b, sans)
                view.update(active=False, legal=[], my_turn=False)
                return {**_over(result, reason, payout, bal, view, bet, level), "mine": mid, "bot": bot}
            conn.execute("UPDATE chess_games SET moves=?, updated_at=? WHERE user_id=?", (json.dumps(moves), now_iso(), uid))
    return {"ok": True, "over": False, "mine": mid, "bot": bot, "state": _view(bet, level, color, moves, b, sans)}


@router.post("/resign")
def resign(request: Request):
    uid = int(auth(request)["id"])
    with user_lock(uid), db() as conn:
        bet, level, color, moves = _load(conn, uid)
        payout, bal = _finish(conn, uid, bet, level, color, moves, "loss", "resign")
        b, sans = _board(moves)
    view = _view(bet, level, color, moves, b, sans)
    view.update(active=False, legal=[], my_turn=False)
    return _over("loss", "resign", payout, bal, view, bet, level)
