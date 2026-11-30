"""
extras/tower.py — игра «Башня»: поднимайся по этажам, на каждом выбирай одну ячейку и не попадай в ловушку.

  * 9 этажей. Сложность задаёт, сколько ячеек на этаже и сколько из них ловушек:
      лёгкая 4/1, средняя 3/1, сложная 2/1, эксперт 3/2, мастер 4/3.
  * Множитель после k этажей = floor(0.97 / p^k, 2 знака), где p — шанс пройти этаж. RTP 97%.
  * Забрать выигрыш можно после любого пройденного этажа; прошёл все 9 — автоматическая выплата.
  * Ловушки расставляются сервером при старте (криптостойкий ГСЧ) и не уходят клиенту до конца партии.
  * Слабый сервер / Turso: каждый ход — один короткий запрос (как в Минах), состояние — одна строка.
"""
import json
import math

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import RNG, auth, db, now_iso, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/tower")

FLOORS = 9
EDGE = 0.97
MAX_BET = core.MAX_BET_GAMES
# ключ: (название, ячеек на этаже, ловушек на этаже)
LEVELS = {
    "easy": ("Лёгкая", 4, 1),
    "medium": ("Средняя", 3, 1),
    "hard": ("Сложная", 2, 1),
    "expert": ("Эксперт", 3, 2),
    "master": ("Мастер", 4, 3),
}

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS tower_games (
        user_id INTEGER PRIMARY KEY, bet INTEGER NOT NULL, level TEXT NOT NULL,
        traps TEXT NOT NULL, picks TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)""",
]


def mult(level, k):
    """Множитель после k пройденных этажей."""
    if k <= 0:
        return 1.0
    _, cells, traps = LEVELS[level]
    p = (cells - traps) / cells
    return math.floor(EDGE / p ** k * 100) / 100


def table(level):
    return [mult(level, k) for k in range(1, FLOORS + 1)]


def _view(bet, level, picks):
    k = len(picks)
    _, cells, traps = LEVELS[level]
    return {"active": True, "bet": bet, "level": level, "cells": cells, "traps": traps, "floor": k, "picks": picks,
            "mult": mult(level, k), "next_mult": mult(level, k + 1) if k < FLOORS else None,
            "cashout": core.pay(bet, mult(level, k)) if k else 0, "table": table(level)}


def _finish(conn, uid, bet, level, picks, payout, extra):
    conn.execute("DELETE FROM tower_games WHERE user_id=?", (uid,))
    core.game_win(conn, uid, payout, "tower", f"Выигрыш: Башня (этаж {len(picks)})")
    core.log_round(conn, uid, "tower", bet, payout, payout / bet if bet else 0, {"level": level, "floor": len(picks), **extra})
    core.game_done(conn, uid, "tower")
    return core.balance_of(conn, uid)


@router.get("/config")
def config(request: Request):
    auth(request)
    return {"floors": FLOORS, "rtp": EDGE * 100, "max_bet": MAX_BET,
            "levels": [{"key": k, "name": v[0], "cells": v[1], "traps": v[2], "table": table(k)} for k, v in LEVELS.items()]}


@router.get("/state")
def state(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        row = one(conn, "SELECT bet, level, picks FROM tower_games WHERE user_id=?", (uid,))
    return _view(row[0], row[1], json.loads(row[2])) if row else {"active": False}


@router.post("/start")
def start(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), 1, MAX_BET)
    level = str(body.get("level") or "easy")
    if level not in LEVELS:
        raise HTTPException(400, "Неизвестная сложность")
    _, cells, traps_n = LEVELS[level]
    traps = [sorted(RNG.sample(range(cells), traps_n)) for _ in range(FLOORS)]
    with user_lock(uid), db() as conn:
        if one(conn, "SELECT 1 FROM tower_games WHERE user_id=?", (uid,)):
            raise HTTPException(400, "Сначала завершите текущую партию")
        touch_user(conn, user)
        core.game_bet(conn, uid, bet, "tower", f"Ставка: Башня ({LEVELS[level][0]})")
        conn.execute("INSERT INTO tower_games (user_id, bet, level, traps, picks, created_at) VALUES (?,?,?,?,?,?)",
                     (uid, bet, level, json.dumps(traps), "[]", now_iso()))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "balance": bal, "state": _view(bet, level, []), "unlocked": core.pop_unlocked()}


@router.post("/pick")
def pick(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    try:
        col = int(body.get("cell"))
    except Exception:
        raise HTTPException(400, "Неверная ячейка")
    with user_lock(uid), db() as conn:
        row = one(conn, "SELECT bet, level, traps, picks FROM tower_games WHERE user_id=?", (uid,))
        if not row:
            raise HTTPException(400, "Нет активной партии")
        bet, level, traps, picks = row[0], row[1], json.loads(row[2]), json.loads(row[3])
        if not (0 <= col < LEVELS[level][1]):
            raise HTTPException(400, "Неверная ячейка")
        floor = len(picks)
        if col in traps[floor]:
            picks.append(col)
            bal = _finish(conn, uid, bet, level, picks, 0, {"trap": True})
            return {"ok": True, "boom": True, "floor": floor, "picks": picks, "traps": traps, "payout": 0, "balance": bal,
                    "unlocked": core.pop_unlocked()}
        picks.append(col)
        if len(picks) == FLOORS:  # вершина — автоматическая выплата
            m = mult(level, FLOORS)
            payout = core.pay(bet, m)
            bal = _finish(conn, uid, bet, level, picks, payout, {"top": True})
            return {"ok": True, "boom": False, "done": True, "picks": picks, "traps": traps, "payout": payout, "mult": m, "balance": bal,
                    "unlocked": core.pop_unlocked()}
        conn.execute("UPDATE tower_games SET picks=? WHERE user_id=?", (json.dumps(picks), uid))
    return {"ok": True, "boom": False, "state": _view(bet, level, picks)}


@router.post("/cashout")
def cashout(request: Request):
    uid = int(auth(request)["id"])
    with user_lock(uid), db() as conn:
        row = one(conn, "SELECT bet, level, traps, picks FROM tower_games WHERE user_id=?", (uid,))
        if not row:
            raise HTTPException(400, "Нет активной партии")
        bet, level, traps, picks = row[0], row[1], json.loads(row[2]), json.loads(row[3])
        if not picks:
            raise HTTPException(400, "Пройдите хотя бы один этаж")
        m = mult(level, len(picks))
        payout = core.pay(bet, m)
        bal = _finish(conn, uid, bet, level, picks, payout, {})
    return {"ok": True, "payout": payout, "mult": m, "picks": picks, "traps": traps, "balance": bal, "unlocked": core.pop_unlocked()}
