"""
extras/wave1.py — подключение «первой волны» MSP 3.0:

  * accaperks.py  — бонус к экспрессу (+5% … +50%) и страховка экспресса (фрибет, если не зашло одно событие);
  * freebets.py   — фрибеты: ставка без списания баланса, игроку — чистый выигрыш;
  * seasonpass.py — сезонный пропуск: 30 уровней за ставки месяца (1-й — 500 000 PTS, каждый следующий +50 000, премиум 1 млн), бесплатная и премиум-дорожки;
  * comeback.py   — бонус за возвращение (3+ дня без ставок): 100к PTS, с 7 дней + фрибет, с 14 — больше; одно напоминание в Telegram;
  * betcards.py   — ставки на новые рынки в общей «Истории ставок», карточка ставки, «Поделиться» ссылкой;
  * tower.py      — игра «Башня» (9 этажей, 5 сложностей, RTP 97%);
  * newgames.py   — новогодние игры: Кено, «Подарки под ёлкой», Хай-Лоу;
  * xpcurve.py    — разовый переход на новую кривую опыта профиля с сохранением уровней;
  * removed.py    — удалённые игры (Plinko, Кено, Пенальти): возврат незаконченных серий «Пенальти»;
  * vfoot.py      — «Виртуальный футбол»: мгновенный матч реальных клубов с трансляцией;
  * dotalive.py   — 🔴 «Dota 2 Live»: просмотр идущих турнирных матчей (счёт, золото, герои, предметы, карта);
  * cslive.py     — 🔴 CS2 live в ленте: счёт карт и раундов, live-ставки (линия Fonbet), расчёт в фоновой сверке;
  * livebets.py   — live-ставки в истории: карточка и выкуп;
  * esmarkets.py  — 🎮 доп. рынки киберспорта: прематч по линии Fonbet, карты/счёт/тоталы, раунды CS2, статистика Dota;
  * dotabet.py    — 📈 live-ставки на Dota 2 из ленты (кэфы каждые ~5 с, приём с задержкой 5 с, расчёт в фоновой сверке);
  * oddsprobe.py  — 🔧 проверка источников live-кэфов букмекеров с сервера (только админ);
  * deposits.py   — «Вклады»: PTS под процент на 3 / 7 / 14 дней (выплата — в фоновой сверке);
  * askai.py      — «Спросить ИИ» в поддержке: вопросы по выбранному матчу или своей ставке;
  * streams.py    — 📺 трансляции Dota 2 / CS2 в приложении (эфиры PandaScore + ручные ссылки админа);
  * betcheck.py   — 🔎 «Разбор ставки» для админа + новые виды ставок в «Отчёте по ставкам»;
  * resched.py    — перенос времени матчей Dota 2 / CS2 и повторное открытие приёма ставок, если матч отложили;
  * health.py     — 🩺 «Здоровье сервера» для админа: память процесса, долгие транзакции и SQLITE_BUSY;
  * verify.py     — 🛡 проверка аккаунта лицом: крупный выигрыш / крупное начисление / вручную — до проверки операции с баллами закрыты.

Подключается из extras/__init__.py тремя вызовами: wave1.init(), wave1.register(app), wave1.scheduler().
Только новые таблицы w1_* (CREATE TABLE IF NOT EXISTS), старые таблицы и расчёт ставок не меняются.
Фоновая сверка — раз в минуту и только короткими транзакциями (сервер Render free).
Отключается так же, как plus: PLUS_BG=0.
"""
import asyncio
import logging
import time

from fastapi import APIRouter, Request

from . import accaperks, askai, betcards, betcheck, resched, betview, comeback, core, cslive, deposits, dotabet, dotalive, esmarkets, livebets, oddsprobe, freebets, newgames, plus, removed, seasonpass, streams, tower, vfoot, webauth, xpcurve
from . import legal  # 📄 документы: /about, /terms, /rules, /privacy (extras/legal.py)
from . import health, verify  # 🩺 здоровье сервера (память, база) и 🛡 проверка аккаунта (extras/health.py, extras/verify.py)
from .core import auth, db

log = logging.getLogger("mspbets.wave1")
router = APIRouter(prefix="/api/v2/wave1")

ROUTERS = (router, accaperks.router, freebets.router, seasonpass.router, betcards.router, comeback.router, tower.router, newgames.router,
           vfoot.router, deposits.router, dotalive.router, dotabet.router, oddsprobe.router, cslive.router,
           webauth.router, webauth.root_router, askai.router, esmarkets.router, betview.router, streams.router, betcheck.router,
           legal.router, health.router, verify.router)
SCHEMA = [*freebets.SCHEMA, *accaperks.SCHEMA, *seasonpass.SCHEMA, *comeback.SCHEMA, *tower.SCHEMA, *newgames.SCHEMA, *xpcurve.SCHEMA,
          *deposits.SCHEMA, *dotabet.SCHEMA, *cslive.SCHEMA, *webauth.SCHEMA, *esmarkets.SCHEMA, *streams.SCHEMA, *resched.SCHEMA]
TICK = 60
LIVE_HISTORY = livebets   # app.py: live-ставки в истории и их выкуп (extras.livebets)


def init():
    health.install()    # счётчики памяти и транзакций базы — до первых запросов
    with core.db() as conn:
        for s in SCHEMA:
            conn.execute(s)
    with core.db() as conn:
        accaperks.init(conn, plus.meta_get, plus.meta_set)
    verify.init()       # 🛡 таблица проверок, список игроков на проверке, хуки в core.adjust
    removed.cleanup()   # удалённые игры: возврат незаконченных серий «Пенальти» (extras/removed.py)
    try:  # разовый переход на новую кривую опыта с сохранением уровней (extras/xpcurve.py)
        xpcurve.migrate(plus.meta_get, plus.meta_set)
    except Exception as e:
        log.exception("xpcurve: %s", e)  # не роняем запуск — продолжим при следующем старте


def register(app):
    for r in ROUTERS:
        app.include_router(r)
    app.add_middleware(verify.ActingUser)   # кто делает запрос — для блока операций на время проверки


@router.get("/summary")
def summary(request: Request):
    """Одним запросом для фронта: правила бонуса/страховки, активные фрибеты, короткий статус пропуска."""
    uid = int(auth(request)["id"])
    with db() as conn:
        fbs = freebets.active(conn, uid)
        s, pts, lvl, prem, claimed = seasonpass._state(conn, uid)
        cb = comeback.offer(conn, uid)
    cb.pop("last_bet", None)
    return {"rules": accaperks.rules(), "freebets": fbs, "comeback": cb,
            "pass": {"title": s["title"], "level": lvl, "max_level": seasonpass.MAX_LEVEL, "points": pts["points"],
                     "level_points": seasonpass.progress(pts["points"], lvl)[1], "into_level": seasonpass.progress(pts["points"], lvl)[0], "premium": prem, "ends_at": s["end"],
                     "claimable": len(seasonpass._claimable(lvl, prem, claimed))}}


def tick():
    n = 0
    try:
        n += freebets.reconcile()
    except Exception as e:
        log.warning("wave1 freebets: %s", e)
    try:
        n += accaperks.process(plus.meta_get)
    except Exception as e:
        log.warning("wave1 perks: %s", e)
    try:
        n += comeback.remind(plus.meta_get, plus.meta_set)
    except Exception as e:
        log.warning("wave1 comeback: %s", e)
    try:
        n += deposits.payout_due()
    except Exception as e:
        log.warning("wave1 deposits: %s", e)
    try:
        n += dotabet.settle()
    except Exception as e:
        log.warning("wave1 dotabet: %s", e)
    try:
        n += cslive.settle()
    except Exception as e:
        log.warning("wave1 cslive: %s", e)
    try:
        n += esmarkets.tick()
    except Exception as e:
        log.warning("wave1 esmarkets: %s", e)
    try:
        n += resched.tick()      # матч отложили — новое время / снова открыть приём ставок
    except Exception as e:
        log.warning("wave1 resched: %s", e)
    return n


async def scheduler():
    if not plus.BG:
        log.info("Фоновые задачи wave1 отключены (PLUS_BG=0)")
        return
    await asyncio.sleep(20)
    while True:
        t = time.monotonic()
        try:
            await asyncio.to_thread(tick)
        except Exception as e:
            log.exception("wave1 scheduler: %s", e)
        await asyncio.sleep(max(5.0, TICK - (time.monotonic() - t)))
