"""extras/auctionmodes.py — 🏛 аукцион режима: 3 режима с RTP 99%, торги на право игры.

механика:
  * три новых режима, каждый — игра с вероятностью выигрыша 50% и выплатой ×1.98,
    т.е. RTP = 0.5 × 1.98 = 0.99 (99% — минимальный домоблим);
  * цикл: аукцион на режим → winner забирает режим и играет его в одиночку 3 дня →
    следующий режим, новый аукцион (и так по кругу);
  * ставки на аукционе — токены PTS: минимальная ставка (bid) 500 000. Торги —
    выше текущего максимума. Выигрышная ставка тратится на право режима, остальные
    возвраты возвращаются при завершении аукциона;
  * минимальная ставка на игру в режиме — тоже 500 000 PTS (то же, что мин. ставка аукциона);
  * розыгрыш — криптостойкий core.RNG; результат определяет сервер, клиент только рисует.

Фазы одного цикла (одна строка mode_cycle, id=1):
  * auction — идут торги; ends_at = сколько часа лот длится (AM_AUCTION_HOURS, по умолчанию 24);
  * active   — winner_uid играет режим; ends_at = +AM_ACTIVE_DAYS дней (по умолчанию 3).

Прогрессion проверяется при каждом чтении и фоновым scheduler — поэтому даже если
фоновый тик не успевал (рендерный дрейф/ошибки), фазовый переход всё равно случится
в первом запросе после ends_at.

Эндпоинты:
  GET  /api/v2/am/config    — список режимов + состояние текущего цикла (фаза, остаток, топ-ставку)
  POST /api/v2/am/bid       — сделать ставку на аукцион {"bid": 500000+}
  POST /api/v2/am/play      — сыграть ход в активном режиме (только winner) {"side": "a"|"b"}
  GET  /api/v2/am/history   — история циклов (победители и суммы)

Таблицы: mode_cycle (1 строка), mode_bids (ставки аукциона), mode_history (завершённые циклы).
"""
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import auth, db, money, now_iso, one, touch_user, user_lock

log = core.log
router = APIRouter(prefix="/api/v2/am")

MSK = timezone(timedelta(hours=3))
RTP = 0.99                 # RTP каждого режима
WIN_PAYOUT = 1.98          # выплата при угадывании (0.5 × 1.98 = 0.99)
MIN_BID = int(os.getenv("AM_MIN_BID", "500000"))       # мин ставка на аукцион
MIN_BET = int(os.getenv("AM_MIN_BET", "500000"))       # мин ставка на игру в режиме
AUCTION_HOURS = int(os.getenv("AM_AUCTION_HOURS", "24"))
ACTIVE_DAYS = int(os.getenv("AM_ACTIVE_DAYS", "3"))
TICK = 60

# три новых режима: 50% шанс, ×1.98 → RTP 99%. Просто, честно и одинаково по коэффициенту.
MODES = [
    {"key": "porcelain", "name": "Золотой фарфор", "icon": "🏺",
     "text": "Бросок монеты: Бе́лка или Решка. Выигрыш ×1.98. RTP 99%."},
    {"key": "seven", "name": "Семёрка", "icon": "🎲",
     "text": "Подброс кости: чётное или нечётное. Выигрыш ×1.98. RTP 99%."},
    {"key": "lightshadow", "name": "Свет и Тень", "icon": "🌗",
     "text": "Выбор Света или Тени. Выигрыш ×1.98. RTP 99%."},
]
MODE = {m["key"]: m for m in MODES}
MODE_ORDER = [m["key"] for m in MODES]

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS mode_cycle (
        id INTEGER PRIMARY KEY CHECK (id=1),
        mode_key TEXT NOT NULL, phase TEXT NOT NULL, ends_at TEXT NOT NULL,
        winner_uid INTEGER, winner_bid INTEGER, top_bid INTEGER NOT NULL DEFAULT 0,
        top_bidder INTEGER, cycle INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS mode_bids (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mode_key TEXT NOT NULL, user_id INTEGER NOT NULL,
        bid INTEGER NOT NULL, created_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_mode_bids_mode ON mode_bids (mode_key, id)",
    """CREATE TABLE IF NOT EXISTS mode_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mode_key TEXT NOT NULL, cycle INTEGER NOT NULL,
        winner_uid INTEGER, winner_bid INTEGER, kind TEXT NOT NULL, ends_at TEXT NOT NULL,
        created_at TEXT NOT NULL)""",
]


# --------------------------------------------------------------- цикл и переходы
def _now_utc():
    return datetime.now(timezone.utc)


def _parse_iso(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _row(conn):
    r = one(conn, "SELECT * FROM mode_cycle WHERE id=1")
    if not r:
        return None
    return dict(zip(("id", "mode_key", "phase", "ends_at", "winner_uid", "winner_bid",
                     "top_bid", "top_bidder", "cycle", "updated_at"), r))


def _ensure_cycle(conn):
    """Создаёт цикл, если его нет, и продвигает фазу до текущего времени (может сдвинуть несколько шагов)."""
    row = _row(conn)
    if row is None:
        nxt = MODE_ORDER[0]
        conn.execute(
            "INSERT INTO mode_cycle (id, mode_key, phase, ends_at, top_bid, top_bidder, cycle, updated_at) VALUES (1,?,?,?,0,NULL,0,?)",
            (nxt, "auction", (_now_utc() + timedelta(hours=AUCTION_HOURS)).isoformat(), now_iso()),
        )
        row = _row(conn)
    while _parse_iso(row["ends_at"]) <= _now_utc():
        phase = row["phase"]
        ends = _parse_iso(row["ends_at"])
        if phase == "auction":
            top = int(row["top_bid"])
            bidder = row["top_bidder"]
            if top > 0 and bidder:
                conn.execute("UPDATE mode_cycle SET phase='active', winner_uid=?, winner_bid=?, ends_at=?, updated_at=? WHERE id=1",
                             (bidder, top, (_now_utc() + timedelta(days=ACTIVE_DAYS)).isoformat(), now_iso()))
                _refund_losers(conn, row["mode_key"], bidder)
                conn.execute("INSERT INTO mode_history (mode_key, cycle, winner_uid, winner_bid, kind, ends_at, created_at) VALUES (?,?,?,?,?,?,?)",
                             (row["mode_key"], row["cycle"], bidder, top, "auction_won", ends.isoformat(), now_iso()))
            else:
                # никто не ставка — аукцион перезапускается на тех же условиях
                conn.execute("UPDATE mode_cycle SET top_bid=0, top_bidder=NULL, ends_at=?, updated_at=? WHERE id=1",
                             ((_now_utc() + timedelta(hours=AUCTION_HOURS)).isoformat(), now_iso()))
        else:  # active → следующий режим, новый аукцион
            conn.execute("INSERT INTO mode_history (mode_key, cycle, winner_uid, winner_bid, kind, ends_at, created_at) VALUES (?,?,?,?,?,?,?)",
                         (row["mode_key"], row["cycle"], row["winner_uid"], row["winner_bid"], "active_ended", ends.isoformat(), now_iso()))
            idx = MODE_ORDER.index(row["mode_key"])
            nxt = MODE_ORDER[(idx + 1) % len(MODE_ORDER)]
            conn.execute(
                "UPDATE mode_cycle SET mode_key=?, phase='auction', winner_uid=NULL, winner_bid=NULL, top_bid=0, top_bidder=NULL, "
                "cycle=cycle+1, ends_at=?, updated_at=? WHERE id=1",
                (nxt, (_now_utc() + timedelta(hours=AUCTION_HOURS)).isoformat(), now_iso()),
            )
        row = _row(conn)
    return row


def _refund_losers(conn, mode_key, winner_uid):
    """Возвращает все ставки аукциона, кроме выигравшей (участники, не выигравшие)."""
    rows = core.all_(conn, "SELECT user_id, bid FROM mode_bids WHERE mode_key=? AND user_id!=?", (mode_key, winner_uid))
    for uid, bid in rows:
        core.adjust(conn, uid, int(bid), "mode_bid_refund", "Возврат проигранной ставки аукциона режима", ref=f"mode:{mode_key}")
    if rows:
        log.info("auctionmodes: возврат ставок аукциона %s: %s шт", mode_key, len(rows))


def _view_cycle(conn):
    row = _ensure_cycle(conn)
    now = _now_utc()
    ends = _parse_iso(row["ends_at"])
    rem = max(0, int((ends - now).total_seconds()))
    top_bidder_name = None
    if row["top_bidder"]:
        r = one(conn, "SELECT username, first_name FROM users WHERE user_id=?", (row["top_bidder"],))
        top_bidder_name = core.display_name({"username": r[0], "first_name": r[1]}) if r else None
    return {
        "mode_key": row["mode_key"], "mode": MODE[row["mode_key"]], "phase": row["phase"],
        "cycle": row["cycle"], "ends_at": row["ends_at"], "remaining_seconds": rem,
        "top_bid": int(row["top_bid"]), "top_bidder": row["top_bidder"], "top_bidder_name": top_bidder_name,
        "winner_uid": row["winner_uid"], "winner_bid": row["winner_bid"],
        "modes": MODES, "rtp": RTP, "win_payout": WIN_PAYOUT,
        "min_bid": MIN_BID, "min_bet": MIN_BET, "auction_hours": AUCTION_HOURS, "active_days": ACTIVE_DAYS,
    }


# --------------------------------------------------------------------- роутеры
@router.get("/config")
def config(request: Request):
    user = auth(request)
    with db() as conn:
        touch_user(conn, user)
        return {"ok": True, **_view_cycle(conn)}


@router.post("/bid")
def bid(request: Request, body: dict = Body(...)):
    """Ставка на аукцион режима. Бid строго выше текущего максимума, минимально 500 000."""
    user = auth(request)
    uid = int(user["id"])
    try:
        offer = int(body.get("bid"))
    except Exception:
        raise HTTPException(400, "Неверная ставка")
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.check_self_ban(conn, uid)  # самозапрет блокирует торги
        cyc = _ensure_cycle(conn)
        if cyc["phase"] != "auction":
            raise HTTPException(409, "Сейчас не идёт аукцион — режим уже забран")
        top = int(cyc["top_bid"])
        if offer < MIN_BID:
            raise HTTPException(400, f"Минимальная ставка аукциона — {MIN_BID} PTS")
        if offer <= top:
            raise HTTPException(409, f"Ставка должна быть выше текущей ({top}).")
        if core.balance_of(conn, uid) < offer:
            raise HTTPException(400, "Недостаточно PTS для ставки")
        # списываем — ставка заходит в эйскроу
        core.adjust(conn, uid, -offer, "mode_bid", f"Ставка аукциона {MODE[cyc['mode_key']]['name']}", ref=f"mode:{cyc['mode_key']}")
        conn.execute("INSERT INTO mode_bids (mode_key, user_id, bid, created_at) VALUES (?,?,?,?)",
                     (cyc["mode_key"], uid, offer, now_iso()))
        conn.execute("UPDATE mode_cycle SET top_bid=?, top_bidder=?, updated_at=? WHERE id=1", (offer, uid, now_iso()))
        bal = core.balance_of(conn, uid)
        st = _view_cycle(conn)
    log.info("auctionmodes: uid=%s ставка %s на %s", uid, offer, cyc["mode_key"])
    return {"ok": True, "bid": offer, "balance": bal, **st}


@router.post("/play")
def play(request: Request, body: dict = Body(...)):
    """Ход в активном режиме — только winner. 50% шанс, выплата ×1.98 (RTP 99%)."""
    user = auth(request)
    uid = int(user["id"])
    side = str(body.get("side") or "").strip().lower()
    if side not in ("a", "b"):
        raise HTTPException(400, "Укажите сторону: a или b")
    try:
        bet = int(body.get("bet"))
    except Exception:
        raise HTTPException(400, "Неверная ставка")
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.check_self_ban(conn, uid)
        cyc = _ensure_cycle(conn)
        if cyc["phase"] != "active":
            raise HTTPException(409, "Режим ещё не забран на аукционе — подождите фазу игры")
        if cyc["winner_uid"] != uid:
            raise HTTPException(403, "Этот режим забран другим игроком — аукцион идёт на следующий")
        if bet < MIN_BET:
            raise HTTPException(400, f"Минимальная ставка в режиме — {MIN_BET} PTS")
        if core.balance_of(conn, uid) < bet:
            raise HTTPException(400, "Недостаточно PTS")
        m = MODE[cyc["mode_key"]]
        win = core.RNG.randint(0, 1) == (1 if side == "a" else 0)
        payout = core.pay(bet, WIN_PAYOUT) if win else 0
        core.game_bet(conn, uid, bet, m["key"], f"Ставка: {m['name']}")
        if win:
            core.game_win(conn, uid, payout, m["key"], f"Выигрыш: {m['name']}")
        core.log_op_note(conn, uid, "mode_play", f"{m['name']}: {side} — {'выигрыш' if win else 'проигрыш'}",
                         ref=f"mode:{m['key']}")
        bal = core.balance_of(conn, uid)
        st = _view_cycle(conn)
    return {"ok": True, "mode": m["name"], "side": side, "win": win, "payout": payout,
            "balance": bal, **st}


@router.get("/history")
def history(request: Request, limit: int = 30):
    user = auth(request)
    limit = max(1, min(int(limit), 100))
    with db() as conn:
        touch_user(conn, user)
        _cols = ("mode_key", "cycle", "winner_uid", "winner_bid", "kind", "ends_at", "created_at")
        rows = core.all_(conn,
                         "SELECT mode_key, cycle, winner_uid, winner_bid, kind, ends_at, created_at FROM mode_history "
                         "ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for t in rows:
            r = dict(zip(_cols, t))
            nm = MODE[r["mode_key"]]["name"] if r["mode_key"] in MODE else r["mode_key"]
            out.append({"mode_key": r["mode_key"], "mode": nm, "cycle": r["cycle"],
                        "winner_uid": r["winner_uid"], "winner_bid": r["winner_bid"],
                        "kind": r["kind"], "ends_at": r["ends_at"], "created_at": r["created_at"]})
        return {"ok": True, "history": out}


def init():
    with core.db() as conn:
        for s in SCHEMA:
            conn.execute(s)


async def scheduler():
    """Фоновая проверка цикла: перевести фазу, когда истёк ends_at (даже если нет запросов)."""
    while True:
        t = time.monotonic()
        try:
            await asyncio.to_thread(_tick)
        except Exception as e:
            log.exception("auctionmodes scheduler: %s", e)
        await asyncio.sleep(max(5.0, TICK - (time.monotonic() - t)))


def _tick():
    with core.db() as conn:
        _ensure_cycle(conn)
