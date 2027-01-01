"""
extras/newyear.py — 🎁 новогодний подарок всем клиентам: каждому +NEWYEAR_AMOUNT PTS.

Админ-эндпоинт по образцу extras/ptsreset.py:
  * GET  /api/v2/admin/newyear/preview  — статистика: сколько клиентов, общая сумма, слово-подтверждение;
  * POST /api/v2/admin/newyear/grant   — начисление всем +2 000 000 PTS (в этой же транзакции + журнал).

Защита от случайного нажатия: слово-подтверждение (NEWYEAR_CONFIRM).
Защита от двойного выдачи: идемпотентность по ref="newyear:2027" — если уже есть строка с таким ref,
грант отклоняется. Начисление массовое (один UPDATE + один INSERT журнала), не трогает ставки/инвентарь.
kind="newyear_gift" — не попадает в GAME/MATCH-kinds автопроверки verify.py, значит не запустит
автопроверку у всех клиентов.
"""
import logging
import os

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import auth, db, money, now_iso, one, user_lock

log = logging.getLogger("mspbets.newyear")
router = APIRouter(prefix="/api/v2/admin/newyear")

GIFT = int(os.getenv("NEWYEAR_AMOUNT", "2000000"))
REF = os.getenv("NEWYEAR_REF", "newyear:2027")
CONFIRM = os.getenv("NEWYEAR_CONFIRM", "НОВОГОДНИЙ")


def _admin(request):
    user = auth(request)
    uid = int(user["id"])
    if uid not in core.ctx.admin_ids:
        raise HTTPException(403, "Только для админа")
    return uid


def _stats(conn):
    r = one(
        conn,
        "SELECT COUNT(*), COALESCE(SUM(balance),0), COALESCE(MIN(balance),0), COALESCE(MAX(balance),0) FROM users",
    )
    return {
        "users": r[0],
        "total_balance": r[1],
        "min_balance": r[2],
        "max_balance": r[3],
        "gift": GIFT,
        "ref": REF,
        "total_to_grant": r[0] * GIFT,
        "already_granted": one(conn, "SELECT 1 FROM transactions WHERE ref=? LIMIT 1", (REF,)) is not None,
    }


@router.get("/preview")
def preview(request: Request):
    _admin(request)
    with db() as conn:
        return {**_stats(conn), "confirm": CONFIRM}


@router.post("/grant")
def grant(request: Request, body: dict = Body(...)):
    admin = _admin(request)
    if str(body.get("confirm") or "").strip().upper() != CONFIRM:
        raise HTTPException(400, f"Для подтверждения введите слово {CONFIRM}")
    stamp = now_iso()
    note = f"Новый год 2027 — подарок: +{money(GIFT)} PTS"
    with user_lock(-1), db() as conn:
        stats = _stats(conn)
        if stats["already_granted"]:
            raise HTTPException(400, "Подарок по этой акции уже выдан — повторная выдача запрещена")
        if stats["users"] == 0:
            raise HTTPException(400, "Нет клиентов")
        # журнал — вперёд (balance_after = баланс после начисления), потом само начисление
        conn.execute(
            "INSERT INTO transactions (user_id, amount, balance_after, kind, note, ref, created_at) "
            "SELECT user_id, ?, balance+?, 'newyear_gift', ?, ?, ? FROM users",
            (GIFT, GIFT, note, REF, stamp),
        )
        conn.execute("UPDATE users SET balance=balance+?", (GIFT,))
        after = _stats(conn)
    log.warning(
        "Новогодний подарок админом %s: выдано %s клиентам, +%s PTS каждому, общая сумма %s",
        admin, stats["users"], money(GIFT), money(stats["users"] * GIFT),
    )
    return {
        "ok": True,
        "granted": stats["users"],
        "per_user": GIFT,
        "total": stats["users"] * GIFT,
        "total_balance_after": after["total_balance"],
    }
