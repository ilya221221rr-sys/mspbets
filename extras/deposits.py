"""
extras/deposits.py — 🏦 «Вклады»: положи PTS на 3, 7 или 14 дней под процент.

  * Тарифы: 3 дня +2%, 7 дней +6%, 14 дней +15% (процент — за весь срок, без сложных процентов).
  * Не больше 3 вкладов одновременно и не больше 100 000 000 PTS во вкладах всего (DEPOSIT_MAX_TOTAL).
    Минимум 10 000 PTS.
  * Срок вышел — сумма с процентами возвращается на баланс сама (фоновая сверка раз в минуту, сообщение в бота).
    Кнопка «Забрать» в приложении тоже работает, если сверка ещё не успела.
  * Досрочно забрать можно, но без процентов и со штрафом 3% от суммы.
  * Вклад — не ставка: не даёт опыта, урона боссу и бонусов недели.
"""
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, money, now_iso, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/deposit")

# ключ: (название, дней, процент в базисных пунктах)
PLANS = {"3d": ("3 дня", 3, 200), "7d": ("7 дней", 7, 600), "14d": ("14 дней", 14, 1500)}
MIN_AMOUNT = 10_000
MAX_ACTIVE = 3
MAX_TOTAL = int(os.getenv("DEPOSIT_MAX_TOTAL", "100000000"))
EARLY_FEE_BP = 300

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS deposits (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount INTEGER NOT NULL, plan TEXT NOT NULL,
        rate_bp INTEGER NOT NULL, created_at TEXT NOT NULL, ends_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
        payout INTEGER NOT NULL DEFAULT 0, closed_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_dep_user ON deposits(user_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_dep_due ON deposits(status, ends_at)",
]
COLS = "id, user_id, amount, plan, rate_bp, created_at, ends_at, status, payout, closed_at"
KEYS = [c.strip() for c in COLS.split(",")]
ISO = "%Y-%m-%dT%H:%M:%S+00:00"


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime(ISO)


def interest(amount, rate_bp):
    return int(amount) * int(rate_bp) // 10_000


def _view(d, now=None):
    now = now or _iso(datetime.now(timezone.utc))
    d = dict(d)
    d["interest"] = interest(d["amount"], d["rate_bp"])
    d["plan_name"] = PLANS.get(d["plan"], (d["plan"],))[0]
    d["rate_pct"] = d["rate_bp"] / 100
    d["ready"] = d["status"] == "open" and d["ends_at"] <= now
    d["early_back"] = int(d["amount"]) - interest(d["amount"], EARLY_FEE_BP)
    return d


def _rows(conn, where, args):
    return [dict(zip(KEYS, r)) for r in all_(conn, f"SELECT {COLS} FROM deposits WHERE {where}", args)]


def _state(conn, uid):
    act = _rows(conn, "user_id=? AND status='open' ORDER BY ends_at", (uid,))
    hist = _rows(conn, "user_id=? AND status!='open' ORDER BY id DESC LIMIT 10", (uid,))
    now = _iso(datetime.now(timezone.utc))
    earned = one(conn, "SELECT COALESCE(SUM(payout - amount), 0) FROM deposits WHERE user_id=? AND status='paid'", (uid,))[0]
    return {"active": [_view(d, now) for d in act], "history": [_view(d, now) for d in hist], "earned": int(earned),
            "in_deposits": sum(int(d["amount"]) for d in act), "balance": core.balance_of(conn, uid),
            "plans": [{"key": k, "name": v[0], "days": v[1], "rate_pct": v[2] / 100} for k, v in PLANS.items()],
            "min": MIN_AMOUNT, "max_active": MAX_ACTIVE, "max_total": MAX_TOTAL, "early_fee_pct": EARLY_FEE_BP / 100}


def _pay(conn, d):
    """Выплата созревшего вклада (сумма + проценты). Возвращает выплату или 0, если уже выплачен."""
    pay = int(d["amount"]) + interest(d["amount"], d["rate_bp"])
    cur = conn.execute("UPDATE deposits SET status='paid', payout=?, closed_at=? WHERE id=? AND status='open'", (pay, now_iso(), d["id"]))
    if core.changed(cur, conn) != 1:
        return 0
    core.adjust(conn, d["user_id"], int(d["amount"]), "deposit_back", f"Вклад на {PLANS.get(d['plan'], ('',))[0]}: возврат суммы", ref=f"dep:{d['id']}")
    core.adjust(conn, d["user_id"], pay - int(d["amount"]), "deposit_interest",
                f"Вклад на {PLANS.get(d['plan'], ('',))[0]}: проценты +{d['rate_bp'] / 100:g}%", ref=f"dep:{d['id']}")
    return pay


@router.get("")
def get_state(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        return _state(conn, uid)


@router.post("/open")
def open_deposit(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    plan = str(body.get("plan") or "")
    if plan not in PLANS:
        raise HTTPException(400, "Выберите срок вклада")
    try:
        amount = int(body.get("amount"))
    except Exception:
        raise HTTPException(400, "Неверная сумма")
    if amount < MIN_AMOUNT:
        raise HTTPException(400, f"Минимальный вклад {money(MIN_AMOUNT)} PTS")
    name, days, rate = PLANS[plan]
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        n, total = one(conn, "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM deposits WHERE user_id=? AND status='open'", (uid,))
        if n >= MAX_ACTIVE:
            raise HTTPException(400, f"Не больше {MAX_ACTIVE} вкладов одновременно")
        if int(total) + amount > MAX_TOTAL:
            raise HTTPException(400, f"Во вкладах можно держать не больше {money(MAX_TOTAL)} PTS (сейчас {money(total)})")
        now = datetime.now(timezone.utc)
        conn.execute("INSERT INTO deposits (user_id, amount, plan, rate_bp, created_at, ends_at) VALUES (?,?,?,?,?,?)",
                     (uid, amount, plan, rate, _iso(now), _iso(now + timedelta(days=days))))
        did = one(conn, "SELECT MAX(id) FROM deposits WHERE user_id=?", (uid,))[0]
        core.adjust(conn, uid, -amount, "deposit", f"Вклад на {name} под {rate / 100:g}%", ref=f"dep:{did}")
        st = _state(conn, uid)
    return {"ok": True, "state": st, "balance": st["balance"]}


@router.post("/claim")
def claim(request: Request, body: dict = Body(...)):
    """Забрать созревший вклад (если фоновая сверка ещё не успела)."""
    uid = int(auth(request)["id"])
    did = int(body.get("id") or 0)
    with user_lock(uid), db() as conn:
        rows = _rows(conn, "id=? AND user_id=?", (did, uid))
        if not rows or rows[0]["status"] != "open":
            raise HTTPException(400, "Вклад уже закрыт")
        d = rows[0]
        if d["ends_at"] > _iso(datetime.now(timezone.utc)):
            raise HTTPException(400, "Срок ещё не вышел — можно забрать досрочно, без процентов")
        pay = _pay(conn, d)
        st = _state(conn, uid)
    return {"ok": True, "payout": pay, "state": st, "balance": st["balance"]}


@router.post("/close")
def close_early(request: Request, body: dict = Body(...)):
    """Досрочно: сумма минус штраф 3%, без процентов."""
    uid = int(auth(request)["id"])
    did = int(body.get("id") or 0)
    with user_lock(uid), db() as conn:
        rows = _rows(conn, "id=? AND user_id=?", (did, uid))
        if not rows or rows[0]["status"] != "open":
            raise HTTPException(400, "Вклад уже закрыт")
        d = rows[0]
        if d["ends_at"] <= _iso(datetime.now(timezone.utc)):
            pay = _pay(conn, d)  # срок уже вышел — честная выплата с процентами
        else:
            pay = int(d["amount"]) - interest(d["amount"], EARLY_FEE_BP)
            cur = conn.execute("UPDATE deposits SET status='closed', payout=?, closed_at=? WHERE id=? AND status='open'", (pay, now_iso(), did))
            if core.changed(cur, conn) != 1:
                raise HTTPException(400, "Вклад уже закрыт")
            core.adjust(conn, uid, pay, "deposit_back", f"Вклад на {PLANS.get(d['plan'], ('',))[0]}: досрочно (штраф {EARLY_FEE_BP / 100:g}%)",
                        ref=f"dep:{did}")
        st = _state(conn, uid)
    return {"ok": True, "payout": pay, "state": st, "balance": st["balance"]}


def payout_due(limit=200):
    """Фоновая сверка: выплатить созревшие вклады и написать в бота. Чтение отдельно, запись короткая."""
    now = _iso(datetime.now(timezone.utc))
    with db() as conn:
        due = _rows(conn, "status='open' AND ends_at<=? ORDER BY ends_at LIMIT ?", (now, limit))
    n = 0
    for d in due:
        with user_lock(int(d["user_id"])), db() as conn:
            pay = _pay(conn, d)
            if pay:
                n += 1
                core.notify_many(conn, [(int(d["user_id"]), f"🏦 <b>Вклад созрел!</b>\nНа {PLANS.get(d['plan'], ('',))[0]}: {money(d['amount'])} + "
                                                            f"{money(pay - int(d['amount']))} PTS процентов = <b>{money(pay)} PTS</b> уже на балансе.")])
    return n
