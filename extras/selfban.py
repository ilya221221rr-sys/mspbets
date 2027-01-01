"""extras/selfban.py — 🔒 самозапрет игрока («самозапрет на любое время»).

Игрок сам блокирует себя от ставок и игр на любой срок: от часа до года.
Пока self_ban_until в будущем — любые ставки (матчевые, live, экспрессы, фрибеты,
дуэли, шахматы с другом) и игры (краш, рулетка, башня, кейсы и др.) отдают 403.
Не блокируется: просмотр, ежедневный бонус, задания, вклады, выкуп уже сделанных
ставок и начисления (возврат, выигрыш) — это не новые ставки.

Как это работает:
  * колонка profiles.self_ban_until (ISO-время с поясом; NULL = нет запрета);
  * блокировка ставок встроена в core.check_self_ban и ставится на всех входах:
    core.game_bet, betting.place_single/place_express, markets.place_market_bet,
    esmarkets._insert, dotabet/cslive подтверждение, mexpress.place, duels, chesspvp;
  * снять самозапрет можно самим игроком (/cancel) или по окончании срока
    (истёкшие значения очищаются при проверке).

Эндпоинты:
  GET  /api/v2/selfban        — текущее состояние (активен/до какого времени/осталось)
  POST /api/v2/selfban        — установить: {"hours": 24} или {"until": "2027-01-10T12:00:00+03:00"}
  POST /api/v2/selfban/cancel — снять досрочно

Ограничения: минимум 1 час, максимум 365 дней (AM_SELF_BAN_MAX_DAYS). Всё проверяется
на стороне сервера — клиент не может проставить отрицательное или прошлое время.
"""
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import auth, db, now_iso, touch_user, user_lock

log = core.log
router = APIRouter(prefix="/api/v2/selfban")

MSK = timezone(timedelta(hours=3))
MIN_HOURS = 1
MAX_DAYS = int(os.getenv("AM_SELF_BAN_MAX_DAYS", "365"))


def _parse_iso(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        raise HTTPException(400, "Неверное время: ожидается ISO, например 2027-01-10T12:00:00+03:00")
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _state(conn, uid):
    until = core.self_ban_until_of(conn, uid)
    if until is None:
        return {"active": False, "until": None, "remaining_seconds": 0}
    rem = int((until - datetime.now(timezone.utc)).total_seconds())
    return {"active": True, "until": until.isoformat(), "remaining_seconds": max(0, rem),
            "remaining_hours": round(max(0, rem) / 3600.0, 1)}


@router.get("")
def get_state(request: Request):
    user = auth(request)
    uid = int(user["id"])
    with db() as conn:
        touch_user(conn, user)
        return {"ok": True, "min_hours": MIN_HOURS, "max_days": MAX_DAYS, **_state(conn, uid)}


@router.post("")
def set_ban(request: Request, body: dict = Body(...)):
    """Установить самозапрет: либо hours (число часов), либо until (ISO-время в будущем)."""
    user = auth(request)
    uid = int(user["id"])
    now = datetime.now(timezone.utc)
    until = None
    if "until" in body and body.get("until"):
        until = _parse_iso(body["until"])
    elif body.get("hours") is not None:
        try:
            hours = int(body["hours"])
        except Exception:
            raise HTTPException(400, "Неверное количество часов")
        if hours < MIN_HOURS:
            raise HTTPException(400, f"Минимум {MIN_HOURS} час")
        if hours > MAX_DAYS * 24:
            raise HTTPException(400, f"Максимум {MAX_DAYS} дней")
        until = now + timedelta(hours=hours)
    else:
        raise HTTPException(400, "Укажите hours (часы) или until (время до)")
    if until <= now:
        raise HTTPException(400, "Самозапрет можно ставить только в будущее")
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.set_self_ban(conn, uid, until.isoformat())
        core.log_op_note(conn, uid, "self_ban", "Самозапрет: ставки и игры заблокированы до "
                          f"{until.astimezone(MSK).strftime('%d.%m.%Y %H:%M')} (MSK)")
        st = _state(conn, uid)
    log.info("selfban: uid=%s до %s", uid, st["until"])
    return {"ok": True, "set_at": now_iso(), **st}


@router.post("/cancel")
def cancel(request: Request):
    """Самозапрет снимается ТОЛЬКО через поддержку: после прохождения проверки аккаунта.

    Игрок не может снять самозапрет сам. Этот эндпоинт только объясняет, как снять через поддержку
    (включая возможность, что ИИ-помощник поддержки назначит проверку)."""
    user = auth(request)
    uid = int(user["id"])
    with db() as conn:
        touch_user(conn, user)
        st = _state(conn, uid)
    msg = "Снять самозапрет можно только через поддержку: напишите в «Поддержку» («снять самозапрет»). "
    msg += "Для снятия назначается проверка аккаунта (лицо в приложении, минута); после её прохождения самозапрет снимется автоматически."
    return {"ok": False, "cancelled": False, "message": msg, **st}
