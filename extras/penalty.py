"""
extras/penalty.py — ⚽ «Пенальти»: серия из 5 ударов против вратаря-бота.

Ворота — 6 зон: верх 0 1 2, низ 3 4 5 (лево / центр / право).

  * «Бьёшь ты» (striker): выбираешь зону. Вратарь прыгает заранее (решение принято сервером при старте):
      «Обычный» — закрывает 2 зоны из 6 (столбец), шанс гола 2/3;
      «Звезда»  — закрывает 3 зоны из 6, шанс гола 1/2.
    Гол — множитель растёт: floor(0.97 / p^k, 2 знака) (как в «Башне»), забрать можно после любого гола.
    Сейв — ставка сгорела. Забил все 5 — выплата автоматически.
  * «Ты вратарь» (keeper): бот бьёт 5 раз в случайные зоны, ты прыгаешь в столбец (лево / центр / право,
    закрывает 2 зоны) — шанс сейва 1/3. Выплата по числу сейвов: 2 → ×1, 3 → ×2,2, 4 → ×5, 5 → ×18 (RTP ≈ 97,1%).
  * Все решения бота (прыжки вратаря / удары) — криптостойкий ГСЧ при старте, клиенту не уходят до удара.
  * Слабый сервер / Turso: каждый удар — один короткий запрос, партия — одна строка.
"""
import json
import math

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import RNG, auth, db, now_iso, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/penalty")

SHOTS = 5
EDGE = 0.97
MAX_BET = core.MAX_BET_GAMES
GAME = "penalty"
# прыжки вратаря: каждая зона закрыта с одинаковой вероятностью → шанс гола не зависит от выбора зоны
DIVES = {
    "normal": [[0, 3], [1, 4], [2, 5]],                     # столбец: 2 зоны из 6 → гол 2/3
    "star": [[0, 1, 3], [2, 4, 5], [0, 3, 4], [1, 2, 5]],   # 3 зоны из 6 (пары дополняют друг друга) → гол 1/2
}
LEVELS = {"normal": ("Обычный", 2 / 3), "star": ("Звезда", 1 / 2)}
COLS = [[0, 3], [1, 4], [2, 5]]                             # прыжок игрока-вратаря
KEEPER_PAY = [0, 0, 1.0, 2.2, 5.0, 18.0]                    # выплата по числу сейвов (0…5)

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS penalty_games (
        user_id INTEGER PRIMARY KEY, bet INTEGER NOT NULL, mode TEXT NOT NULL, level TEXT NOT NULL,
        plan TEXT NOT NULL, shots TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)""",
]


def mult(level, k):
    """«Бьёшь ты»: множитель после k голов."""
    if k <= 0:
        return 1.0
    return math.floor(EDGE / LEVELS[level][1] ** k * 100) / 100


def table(level):
    return [mult(level, k) for k in range(1, SHOTS + 1)]


def _saves(shots):
    return sum(1 for s in shots if s["save"])


def _view(bet, mode, level, shots):
    k = len(shots)
    out = {"active": True, "bet": bet, "mode": mode, "level": level, "shot": k, "shots": shots}
    if mode == "striker":
        goals = k  # в режиме удара серия идёт только пока забиваешь
        out.update({"mult": mult(level, goals), "next_mult": mult(level, goals + 1) if goals < SHOTS else None,
                    "cashout": core.pay(bet, mult(level, goals)) if goals else 0, "table": table(level)})
    else:
        sv = _saves(shots)
        out.update({"saves": sv, "pay_table": KEEPER_PAY, "now_pay": core.pay(bet, KEEPER_PAY[sv])})
    return out


def _finish(conn, uid, bet, mode, level, shots, payout, extra):
    conn.execute("DELETE FROM penalty_games WHERE user_id=?", (uid,))
    name = "Пенальти (вратарь)" if mode == "keeper" else f"Пенальти ({LEVELS[level][0].lower()})"
    core.game_win(conn, uid, payout, GAME, f"Выигрыш: {name}")
    core.log_round(conn, uid, GAME, bet, payout, payout / bet if bet else 0, {"mode": mode, "level": level, "shots": len(shots), **extra})
    core.game_done(conn, uid, GAME)
    return core.balance_of(conn, uid)


@router.get("/config")
def config(request: Request):
    auth(request)
    return {"shots": SHOTS, "rtp": EDGE * 100, "max_bet": MAX_BET, "keeper_pay": KEEPER_PAY,
            "levels": [{"key": k, "name": v[0], "chance": round(v[1], 4), "table": table(k)} for k, v in LEVELS.items()]}


@router.get("/state")
def state(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        row = one(conn, "SELECT bet, mode, level, shots FROM penalty_games WHERE user_id=?", (uid,))
    return _view(row[0], row[1], row[2], json.loads(row[3])) if row else {"active": False}


@router.post("/start")
def start(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), 1, MAX_BET)
    mode = str(body.get("mode") or "striker")
    level = str(body.get("level") or "normal")
    if mode not in ("striker", "keeper"):
        raise HTTPException(400, "Неизвестный режим")
    if level not in LEVELS:
        raise HTTPException(400, "Неизвестная сложность")
    if mode == "keeper":
        level = "normal"
        plan = [RNG.randrange(6) for _ in range(SHOTS)]            # куда бьёт бот
    else:
        plan = [RNG.choice(DIVES[level]) for _ in range(SHOTS)]    # куда прыгает вратарь
    with user_lock(uid), db() as conn:
        if one(conn, "SELECT 1 FROM penalty_games WHERE user_id=?", (uid,)):
            raise HTTPException(400, "Сначала завершите текущую серию")
        touch_user(conn, user)
        what = "вратарь" if mode == "keeper" else LEVELS[level][0].lower()
        core.game_bet(conn, uid, bet, GAME, f"Ставка: Пенальти ({what})")
        conn.execute("INSERT INTO penalty_games (user_id, bet, mode, level, plan, shots, created_at) VALUES (?,?,?,?,?,?,?)",
                     (uid, bet, mode, level, json.dumps(plan), "[]", now_iso()))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "balance": bal, "state": _view(bet, mode, level, []), "unlocked": core.pop_unlocked()}


@router.post("/kick")
def kick(request: Request, body: dict = Body(...)):
    """«Бьёшь ты»: choice = зона 0…5. «Ты вратарь»: choice = столбец 0…2."""
    uid = int(auth(request)["id"])
    try:
        ch = int(body.get("choice"))
    except Exception:
        raise HTTPException(400, "Неверный выбор")
    with user_lock(uid), db() as conn:
        row = one(conn, "SELECT bet, mode, level, plan, shots FROM penalty_games WHERE user_id=?", (uid,))
        if not row:
            raise HTTPException(400, "Нет активной серии")
        bet, mode, level, plan, shots = row[0], row[1], row[2], json.loads(row[3]), json.loads(row[4])
        n = len(shots)
        if mode == "striker":
            if not (0 <= ch < 6):
                raise HTTPException(400, "Неверная зона")
            dive = plan[n]
            goal = ch not in dive
            shot = {"zone": ch, "dive": dive, "goal": goal, "save": not goal}
            shots.append(shot)
            if not goal:
                bal = _finish(conn, uid, bet, mode, level, shots, 0, {"saved": True})
                return {"ok": True, "shot": shot, "over": True, "payout": 0, "balance": bal, "shots": shots, "unlocked": core.pop_unlocked()}
            if len(shots) == SHOTS:
                m = mult(level, SHOTS)
                payout = core.pay(bet, m)
                bal = _finish(conn, uid, bet, mode, level, shots, payout, {"perfect": True})
                return {"ok": True, "shot": shot, "over": True, "payout": payout, "mult": m, "balance": bal, "shots": shots,
                        "unlocked": core.pop_unlocked()}
        else:
            if not (0 <= ch < 3):
                raise HTTPException(400, "Неверный прыжок")
            zone = plan[n]
            save = zone in COLS[ch]
            shot = {"zone": zone, "dive": COLS[ch], "goal": not save, "save": save}
            shots.append(shot)
            if len(shots) == SHOTS:
                sv = _saves(shots)
                m = KEEPER_PAY[sv]
                payout = core.pay(bet, m)
                bal = _finish(conn, uid, bet, mode, level, shots, payout, {"saves": sv})
                return {"ok": True, "shot": shot, "over": True, "payout": payout, "mult": m, "saves": sv, "balance": bal, "shots": shots,
                        "unlocked": core.pop_unlocked()}
        conn.execute("UPDATE penalty_games SET shots=? WHERE user_id=?", (json.dumps(shots), uid))
    return {"ok": True, "shot": shot, "over": False, "state": _view(bet, mode, level, shots)}


@router.post("/cashout")
def cashout(request: Request):
    uid = int(auth(request)["id"])
    with user_lock(uid), db() as conn:
        row = one(conn, "SELECT bet, mode, level, shots FROM penalty_games WHERE user_id=?", (uid,))
        if not row:
            raise HTTPException(400, "Нет активной серии")
        bet, mode, level, shots = row[0], row[1], row[2], json.loads(row[3])
        if mode != "striker":
            raise HTTPException(400, "Вратарь стоит до конца серии")
        if not shots:
            raise HTTPException(400, "Забей хотя бы один мяч")
        m = mult(level, len(shots))
        payout = core.pay(bet, m)
        bal = _finish(conn, uid, bet, mode, level, shots, payout, {"cashout": True})
    return {"ok": True, "payout": payout, "mult": m, "shots": shots, "balance": bal, "unlocked": core.pop_unlocked()}
