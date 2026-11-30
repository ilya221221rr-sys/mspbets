"""
extras/newgames.py — новогодняя волна игр: Кено, «Подарки под ёлкой», Хай-Лоу.

Все игры — на виртуальные баллы PTS, результат определяет сервер (криптостойкий core.RNG), клиент только рисует.
RTP считается из честных вероятностей и показывается игроку:

  * Кено ........ поле 40 чисел, выбираешь 1–10, сервер вытягивает 10. Таблицы выплат строятся из гипергеометрического
                  распределения (RTP ≈ 96%), максимум x10 000.
  * Подарки ..... под ёлкой 3 коробки, открываешь одну. Три режима (тихая ночь / снежный ком / Дед Мороз), RTP 96%.
  * Хай-Лоу ..... карта выше или ниже? Серия угаданных карт растёт множителем, забрать можно после любой угаданной
                  (ничья — в пользу игрока), множитель = 97% / шанс. Потолок x1000 — выплата автоматическая.

Ставки идут через core.game_bet / core.game_win → журнал, XP, задания, турниры и джекпот работают как у остальных игр.
Хай-Лоу хранит партию одной строкой в hilo_games (как «Башня»), состояние не уходит клиенту до конца раунда.
"""
import json
import math

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import RNG, auth, db, now_iso, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/ng")

MAX_BET = core.MAX_BET_GAMES

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS hilo_games (
        user_id INTEGER PRIMARY KEY, bet INTEGER NOT NULL, card INTEGER NOT NULL, suit INTEGER NOT NULL DEFAULT 0,
        mult REAL NOT NULL DEFAULT 1, steps INTEGER NOT NULL DEFAULT 0, history TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL)""",
]


def _finish_round(conn, uid, game, bet, payout, detail, note):
    core.game_win(conn, uid, payout, game, note)
    core.log_round(conn, uid, game, bet, payout, payout / bet if bet else 0, detail)
    core.game_done(conn, uid, game)
    return core.balance_of(conn, uid)


# ==========================================================================
#  КЕНО
# ==========================================================================
KENO_N, KENO_DRAW, KENO_MAX_PICKS = 40, 10, 10
KENO_TARGET, KENO_CAP, KENO_ALPHA = 0.96, 10000, 0.9


def _kp(k, h):
    """Вероятность угадать ровно h из k выбранных (гипергеометрическое распределение)."""
    return math.comb(k, h) * math.comb(KENO_N - k, KENO_DRAW - h) / math.comb(KENO_N, KENO_DRAW)


def keno_table(k):
    """{число угаданных: множитель}. Подбор масштаба c так, чтобы RTP ≈ 96% (с округлением вниз до сотых)."""
    hmin = max(1, math.ceil(k * 0.3)) if k >= 3 else 1
    hs = [h for h in range(hmin, k + 1) if _kp(k, h) > 0]

    def mults(c):
        return {h: min(KENO_CAP, math.floor(100 * c * _kp(k, h) ** -KENO_ALPHA) / 100) for h in hs}

    lo, hi = 1e-6, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2
        rtp = sum(_kp(k, h) * v for h, v in mults(mid).items())
        lo, hi = (lo, mid) if rtp > KENO_TARGET else (mid, hi)
    return mults(lo)


KENO = {k: keno_table(k) for k in range(1, KENO_MAX_PICKS + 1)}
KENO_RTP = {k: sum(_kp(k, h) * v for h, v in t.items()) for k, t in KENO.items()}


@router.get("/keno/config")
def keno_config(request: Request):
    auth(request)
    return {"n": KENO_N, "draw": KENO_DRAW, "max_picks": KENO_MAX_PICKS, "max_bet": MAX_BET,
            "tables": {str(k): {str(h): m for h, m in t.items()} for k, t in KENO.items()},
            "rtp": {str(k): round(v * 100, 2) for k, v in KENO_RTP.items()}}


@router.post("/keno/play")
def keno_play(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), 1, MAX_BET)
    raw = body.get("picks")
    if not isinstance(raw, list):
        raise HTTPException(400, "Выберите числа")
    try:
        picks = sorted({int(x) for x in raw})
    except Exception:
        raise HTTPException(400, "Неверные числа")
    if not (1 <= len(picks) <= KENO_MAX_PICKS) or picks[0] < 1 or picks[-1] > KENO_N:
        raise HTTPException(400, f"Выберите от 1 до {KENO_MAX_PICKS} чисел (1–{KENO_N})")
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.game_bet(conn, uid, bet, "keno", f"Ставка: Кено ({len(picks)} чисел)")
        draw = sorted(RNG.sample(range(1, KENO_N + 1), KENO_DRAW))
        hits = sorted(set(picks) & set(draw))
        mult = KENO[len(picks)].get(len(hits), 0)
        payout = core.pay(bet, mult) if mult else 0
        bal = _finish_round(conn, uid, "keno", bet, payout, {"picks": picks, "draw": draw, "hits": len(hits), "mult": mult},
                            f"Выигрыш: Кено ({len(hits)} из {len(picks)})")
    return {"ok": True, "draw": draw, "hits": hits, "mult": mult, "payout": payout, "win": payout > bet, "balance": bal,
            "unlocked": core.pop_unlocked()}


# ==========================================================================
#  ПОДАРКИ ПОД ЁЛКОЙ
# ==========================================================================
GIFT_BOXES = 3
# режим → (название, подпись, {множитель: вес из 10 000}); остаток до 10 000 — пустая коробка (x0). RTP каждого режима 96%.
GIFT_MODES = {
    "cozy": ("Тихая ночь", "часто что-то находится · до x5", {0.5: 3000, 1.2: 4750, 2: 700, 5: 200}),
    "snow": ("Снежный ком", "золотая середина · до x40", {0.5: 1500, 1.5: 2500, 3: 500, 10: 200, 40: 40}),
    "santa": ("Дед Мороз", "редко, но метко · до x1000", {1.5: 1000, 5: 420, 20: 100, 100: 20, 1000: 2}),
}


def gift_rtp(mode):
    return sum(m * w for m, w in GIFT_MODES[mode][2].items()) / 10000


def gift_roll(mode):
    """Один бросок распределения режима → множитель (0 — пустая коробка)."""
    x = RNG.randrange(10000)
    for m, w in GIFT_MODES[mode][2].items():
        if x < w:
            return m
        x -= w
    return 0


@router.get("/gifts/config")
def gifts_config(request: Request):
    auth(request)
    return {"boxes": GIFT_BOXES, "max_bet": MAX_BET,
            "modes": [{"key": k, "name": v[0], "sub": v[1], "rtp": round(gift_rtp(k) * 100, 2),
                       "prizes": sorted(v[2]), "top": max(v[2])} for k, v in GIFT_MODES.items()]}


@router.post("/gifts/open")
def gifts_open(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), 1, MAX_BET)
    mode = str(body.get("mode") or "cozy")
    if mode not in GIFT_MODES:
        raise HTTPException(400, "Неизвестный режим")
    try:
        box = int(body.get("box"))
    except Exception:
        raise HTTPException(400, "Выберите коробку")
    if not (0 <= box < GIFT_BOXES):
        raise HTTPException(400, "Выберите коробку")
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.game_bet(conn, uid, bet, "gifts", f"Ставка: Подарки ({GIFT_MODES[mode][0]})")
        mult = gift_roll(mode)
        boxes = [gift_roll(mode) for _ in range(GIFT_BOXES)]  # остальные коробки — только для показа после открытия
        boxes[box] = mult
        payout = core.pay(bet, mult) if mult else 0
        bal = _finish_round(conn, uid, "gifts", bet, payout, {"mode": mode, "box": box, "mult": mult},
                            f"Выигрыш: Подарки (x{mult})")
    return {"ok": True, "boxes": boxes, "box": box, "mult": mult, "payout": payout, "win": payout > bet, "balance": bal,
            "unlocked": core.pop_unlocked()}


# ==========================================================================
#  ХАЙ-ЛОУ
# ==========================================================================
HILO_EDGE = 0.97
HILO_CAP = 1000.0  # дошёл до x1000 — выплата автоматически
RANKS = 13  # 1 = туз … 13 = король


def hilo_p(card, direction):
    """Шанс угадать: «выше или такая же» (hi) / «ниже или такая же» (lo). Ничья — в пользу игрока."""
    return ((RANKS - card + 1) if direction == "hi" else card) / RANKS


def hilo_step(mult, card, direction):
    return math.floor(mult * HILO_EDGE / hilo_p(card, direction) * 100) / 100


def _hilo_view(bet, card, suit, mult, steps, history):
    opts = {}
    for d in ("hi", "lo"):
        p = hilo_p(card, d)
        opts[d] = {"p": round(p * 100, 1), "mult": hilo_step(mult, card, d), "ok": p < 1}
    return {"active": True, "bet": bet, "card": card, "suit": suit, "mult": mult, "steps": steps, "history": history,
            "cashout": core.pay(bet, mult) if steps else 0, "options": opts}


def _hilo_end(conn, uid, bet, steps, payout, extra):
    conn.execute("DELETE FROM hilo_games WHERE user_id=?", (uid,))
    return _finish_round(conn, uid, "hilo", bet, payout, {"steps": steps, **extra}, f"Выигрыш: Хай-Лоу ({steps} карт)")


@router.get("/hilo/state")
def hilo_state(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        r = one(conn, "SELECT bet, card, suit, mult, steps, history FROM hilo_games WHERE user_id=?", (uid,))
    if r:
        return _hilo_view(r[0], r[1], r[2], r[3], r[4], json.loads(r[5]))
    return {"active": False, "edge": HILO_EDGE * 100, "cap": HILO_CAP, "max_bet": MAX_BET}


@router.post("/hilo/start")
def hilo_start(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    bet = core.check_amount(body.get("bet"), 1, MAX_BET)
    card, suit = RNG.randint(1, RANKS), RNG.randrange(4)
    with user_lock(uid), db() as conn:
        if one(conn, "SELECT 1 FROM hilo_games WHERE user_id=?", (uid,)):
            raise HTTPException(400, "Сначала завершите текущую партию")
        touch_user(conn, user)
        core.game_bet(conn, uid, bet, "hilo", "Ставка: Хай-Лоу")
        conn.execute("INSERT INTO hilo_games (user_id, bet, card, suit, mult, steps, history, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (uid, bet, card, suit, 1.0, 0, "[]", now_iso()))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "balance": bal, "state": _hilo_view(bet, card, suit, 1.0, 0, []), "unlocked": core.pop_unlocked()}


@router.post("/hilo/guess")
def hilo_guess(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    d = str(body.get("dir"))
    if d not in ("hi", "lo"):
        raise HTTPException(400, "Выберите «Выше» или «Ниже»")
    with user_lock(uid), db() as conn:
        r = one(conn, "SELECT bet, card, suit, mult, steps, history FROM hilo_games WHERE user_id=?", (uid,))
        if not r:
            raise HTTPException(400, "Нет активной партии")
        bet, card, suit, mult, steps, history = r[0], r[1], r[2], r[3], r[4], json.loads(r[5])
        if hilo_p(card, d) >= 1:
            raise HTTPException(400, "Этот выбор выиграет всегда — выберите другой")
        nxt, nsuit = RNG.randint(1, RANKS), RNG.randrange(4)
        win = nxt >= card if d == "hi" else nxt <= card
        history.append({"c": card, "s": suit, "d": d})
        if not win:
            bal = _hilo_end(conn, uid, bet, steps, 0, {"lost_on": [card, d, nxt]})
            return {"ok": True, "win": False, "next": nxt, "next_suit": nsuit, "history": history, "payout": 0, "balance": bal,
                    "unlocked": core.pop_unlocked()}
        new_mult = hilo_step(mult, card, d)
        steps += 1
        if new_mult >= HILO_CAP:
            payout = core.pay(bet, new_mult)
            bal = _hilo_end(conn, uid, bet, steps, payout, {"cap": True})
            return {"ok": True, "win": True, "done": True, "next": nxt, "next_suit": nsuit, "history": history, "mult": new_mult,
                    "payout": payout, "balance": bal, "unlocked": core.pop_unlocked()}
        conn.execute("UPDATE hilo_games SET card=?, suit=?, mult=?, steps=?, history=? WHERE user_id=?",
                     (nxt, nsuit, new_mult, steps, json.dumps(history), uid))
    return {"ok": True, "win": True, "state": _hilo_view(bet, nxt, nsuit, new_mult, steps, history)}


@router.post("/hilo/cashout")
def hilo_cashout(request: Request):
    uid = int(auth(request)["id"])
    with user_lock(uid), db() as conn:
        r = one(conn, "SELECT bet, card, suit, mult, steps FROM hilo_games WHERE user_id=?", (uid,))
        if not r:
            raise HTTPException(400, "Нет активной партии")
        bet, mult, steps = r[0], r[3], r[4]
        if steps < 1:
            raise HTTPException(400, "Угадайте хотя бы одну карту")
        payout = core.pay(bet, mult)
        bal = _hilo_end(conn, uid, bet, steps, payout, {})
    return {"ok": True, "payout": payout, "mult": mult, "balance": bal, "unlocked": core.pop_unlocked()}
