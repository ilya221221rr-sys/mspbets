"""
extras/ptsreset.py — админ: «всем по 1 000 000» (борьба с лишними PTS) и выбор режима недели.

Сброс ставит КАЖДОМУ игроку баланс ровно RESET_TO (у кого больше — срезается, у кого меньше — поднимается).
Меняется только баланс: открытые ставки, фрибеты, инвентарь, карты не трогаются (решение владельца).
Каждому, у кого баланс изменился, пишется запись журнала (вид admin_reset) на разницу — журнал
продолжает сходиться с балансом. Всё — двумя запросами в одной короткой транзакции.
Защита от случайного нажатия: нужно ввести слово «МИЛЛИОН».
"""
import logging
import os

from fastapi import APIRouter, Body, HTTPException, Request

from . import core, w2base, weekmode
from .core import auth, db, money, now_iso, one, user_lock

log = logging.getLogger("mspbets.w2reset")
router = APIRouter(prefix="/api/v2/w2/admin")

RESET_TO = int(os.getenv("W2_RESET_TO", "1000000"))
CONFIRM = "МИЛЛИОН"


def _admin(request):
    user = auth(request)
    uid = int(user["id"])
    if uid not in core.ctx.admin_ids:
        raise HTTPException(403, "Только для админа")
    return uid


def _stats(conn):
    r = one(conn, "SELECT COUNT(*), COALESCE(SUM(balance),0), COALESCE(SUM(CASE WHEN balance>? THEN 1 ELSE 0 END),0), "
                  "COALESCE(SUM(CASE WHEN balance<? THEN 1 ELSE 0 END),0), COALESCE(MAX(balance),0) FROM users", (RESET_TO, RESET_TO))
    return {"users": r[0], "total": r[1], "above": r[2], "below": r[3], "max": r[4], "target": RESET_TO, "after_total": r[0] * RESET_TO}


@router.get("/reset/preview")
def preview(request: Request):
    _admin(request)
    with db() as conn:
        return {**_stats(conn), "confirm": CONFIRM}


@router.post("/reset")
def reset(request: Request, body: dict = Body(...)):
    admin = _admin(request)
    if str(body.get("confirm") or "").strip().upper() != CONFIRM:
        raise HTTPException(400, f"Для подтверждения введите слово {CONFIRM}")
    stamp = now_iso()
    with user_lock(-1), db() as conn:
        before = _stats(conn)
        conn.execute("INSERT INTO transactions (user_id, amount, balance_after, kind, note, ref, created_at) "
                     "SELECT user_id, ? - balance, ?, 'admin_reset', ?, ?, ? FROM users WHERE balance != ?",
                     (RESET_TO, RESET_TO, f"Сброс балансов: всем {money(RESET_TO)} PTS", f"reset:{stamp[:19]}", stamp, RESET_TO))
        conn.execute("UPDATE users SET balance=? WHERE balance != ?", (RESET_TO, RESET_TO))
        after = _stats(conn)
    changed = before["above"] + before["below"]
    log.warning("Сброс балансов админом %s: %s игроков изменено, сумма %s → %s", admin, changed, before["total"], after["total"])
    return {"ok": True, "changed": changed, "before": before, "after": after,
            "message": f"Готово: баланс {money(RESET_TO)} у всех {after['users']} игроков (изменено {changed}). "
                       f"Сумма PTS: {money(before['total'])} → {money(after['total'])}"}


@router.get("/mode")
def mode_get(request: Request):
    from . import plus
    _admin(request)
    with db() as conn:
        cur = weekmode.key_for(conn, plus.meta_get)
        auto = weekmode.MODES[w2base.week_num() % len(weekmode.MODES)]["key"]
    return {"current": cur, "auto": auto, "week": w2base.week_key(), "modes": weekmode.MODES, "forced_env": bool(os.getenv("W2_MODE"))}


@router.post("/mode")
def mode_set(request: Request, body: dict = Body(...)):
    from . import plus
    _admin(request)
    k = str(body.get("key") or "")
    if k and k not in weekmode.MODE:
        raise HTTPException(400, "Нет такого режима")
    with db() as conn:
        week = w2base.week_key()
        if k:
            plus.meta_set(conn, f"w2_mode:{week}", k)
        else:  # «авто» — по кругу
            conn.execute("DELETE FROM plus_meta WHERE key=?", (f"w2_mode:{week}",))
        cur = weekmode.key_for(conn, plus.meta_get)
    return {"ok": True, "current": cur, "message": f"Режим недели: {weekmode.MODE[cur]['icon']} {weekmode.MODE[cur]['name']}"}
