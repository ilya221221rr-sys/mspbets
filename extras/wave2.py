"""
extras/wave2.py — подключение «второй волны» (MSP 4.0):

  * powercards.py — 🃏 карты усилений (карта дня, выпадение за игру, активация на ставку / раунд / час);
  * boss.py       — 👹 личный босс недели (5 этапов, урон = ставки + выигрыши);
  * weekmode.py   — 📅 режим недели (Неделя Башни, экспрессов, ничьих, мастеров, охоты, карт, возврата);
  * mastery.py    — 🎓 мастерство в каждой игре (20 уровней, награды и звания);
  * ptsreset.py   — 🛠 админ: «всем по 1 000 000» и выбор режима недели.

Подключается из extras/__init__.py тремя вызовами: wave2.init(), wave2.register(app), wave2.scheduler().
Только новые таблицы w2_* (CREATE TABLE IF NOT EXISTS), старые таблицы, игры и расчёт ставок не меняются:
фоновая сверка раз в минуту читает НОВЫЕ записи журнала (transactions: bet / win) и раунды игр
(game_rounds) после своих курсоров (plus_meta: w2_tx, w2_rd) и по ним начисляет урон боссу, опыт
мастерства, бонусы режима недели и «Огненного часа», выпадение карт. Сначала все чтения, потом
одна короткая транзакция записи (сервер Render free / Turso). Отключается так же, как plus: PLUS_BG=0.
"""
import asyncio
import json
import logging
import time
from collections import defaultdict

from fastapi import APIRouter, Request

from . import boss, core, mastery, plus, powercards, ptsreset, w2base, weekmode
from .core import RNG, all_, auth, db, money, one

log = logging.getLogger("mspbets.wave2")
router = APIRouter(prefix="/api/v2/w2")

ROUTERS = (router, powercards.router, boss.router, mastery.router, ptsreset.router)
SCHEMA = [*w2base.SCHEMA, *powercards.SCHEMA, *boss.SCHEMA, *mastery.SCHEMA]
TICK = 60
BATCH = 1000


def init():
    with core.db() as conn:
        for s in SCHEMA:
            conn.execute(s)
    with core.db() as conn:  # старт с текущего момента — без начислений за старые ставки
        if plus.meta_get(conn, "w2_tx") is None:
            plus.meta_set(conn, "w2_tx", one(conn, "SELECT COALESCE(MAX(id), 0) FROM transactions")[0])
        if plus.meta_get(conn, "w2_rd") is None:
            plus.meta_set(conn, "w2_rd", one(conn, "SELECT COALESCE(MAX(id), 0) FROM game_rounds")[0])


def register(app):
    for r in ROUTERS:
        app.include_router(r)


@router.get("/summary")
def summary(request: Request):
    """Всё для фронта одним запросом: режим недели, босс, карты, мастерство."""
    uid = int(auth(request)["id"])
    with db() as conn:
        mode = weekmode.info(conn, plus.meta_get)
        b = boss.state(conn, uid)
        cards = powercards.state(conn, uid)
        m = mastery.state(conn, uid)
        daily_left = not one(conn, "SELECT 1 FROM w2_claims WHERE user_id=? AND key=?", (uid, f"daily:{w2base.msk_day()}"))
        daily_n = powercards.daily_count(conn, plus.meta_get)
    return {"mode": mode, "boss": b, "cards": {**cards, "daily_ready": daily_left, "daily_count": daily_n},
            "mastery": m, "catalog": [powercards.card_info(t) for t in powercards.CARDS],
            "badge": int(daily_left) + b["ready"] + len(b["prev"]["stages"]) + (1 if m["ready"] else 0)}


# --------------------------------------------------------------------------
# Фоновая сверка
# --------------------------------------------------------------------------
def _floor(detail):
    try:
        return int((json.loads(detail) or {}).get("floor") or 0)
    except Exception:
        return 0


def _stake_of(conn, ref):
    if ref.startswith("bet:"):
        r = one(conn, "SELECT amount FROM bets WHERE id=?", (int(ref[4:]),))
    elif ref.startswith("mx:"):
        r = one(conn, "SELECT amount FROM mx_bets WHERE id=?", (int(ref[3:]),))
    else:
        r = None
    return int(r[0]) if r else None


def _batch(conn, key, sql_rows, sql_top, limit):
    """Новые строки после курсора. Если строк меньше лимита — курсор сдвигается до верха таблицы."""
    cur = int(plus.meta_get(conn, key) or 0)
    top = int(one(conn, sql_top)[0])
    rows = all_(conn, sql_rows, (cur, top, limit)) if top > cur else []
    new = rows[-1][0] if len(rows) >= limit else top
    return cur, new, rows


def process(limit=BATCH):
    """Одна порция: урон боссу, мастерство, бонусы недели и «Огненного часа», выпадение карт."""
    notes = []
    with db() as conn:
        c_tx, n_tx, txs = _batch(conn, "w2_tx", "SELECT id, user_id, amount, kind, COALESCE(ref,''), created_at FROM transactions "
                                                "WHERE id>? AND id<=? AND kind IN ('bet','win') ORDER BY id LIMIT ?",
                                 "SELECT COALESCE(MAX(id),0) FROM transactions", limit)
        c_rd, n_rd, rds = _batch(conn, "w2_rd", "SELECT id, user_id, game, bet, payout, detail, created_at FROM game_rounds "
                                                "WHERE id>? AND id<=? ORDER BY id LIMIT ?",
                                 "SELECT COALESCE(MAX(id),0) FROM game_rounds", limit)
        if n_tx == c_tx and n_rd == c_rd:
            return 0
        mode = weekmode.key_for(conn, plus.meta_get)
        win = powercards.timed_windows(conn)
        dmg, mxp = defaultdict(int), defaultdict(int)
        bon = defaultdict(int)  # (uid, подпись) → сумма
        drops = []
        boss_mult = 2 if mode == "boss" else 1

        for rid, uid, game, bet, payout, detail, at in rds:
            if game not in w2base.GAMES:
                continue  # дуэли, апгрейдер — не считаются
            bet, payout = int(bet), int(payout)
            week = w2base.week_key(w2base.parse(at))
            d = bet + payout
            if game == "tower" and payout > bet and _floor(detail) >= 6:
                d *= 2
            dmg[(uid, week)] += d * boss_mult * (3 if powercards.has_timed(win, uid, "boss3", at) else 1)
            if bet >= mastery.MIN_BET:
                x = 2 if payout > bet else 1
                if mode == "mastery" or (mode == "tower" and game == "tower"):
                    x *= 2
                if powercards.has_timed(win, uid, "mast2", at):
                    x *= 2
                mxp[(uid, game)] += x
            if game in powercards.CARD_GAMES:
                profit = payout - bet
                if mode == "tower" and game == "tower" and profit > 0:
                    bon[(uid, "🗼 Неделя Башни: +25% к выигрышу")] += weekmode.bonus(weekmode.TOWER_PCT, profit)
                if mode == "cashback" and profit < 0:
                    bon[(uid, "💸 Неделя возврата: 5% проигрыша")] += weekmode.bonus(weekmode.CASHBACK_PCT, -profit)
                if profit > 0 and powercards.has_timed(win, uid, "fire", at):
                    c = powercards.CARDS["fire"]
                    bon[(uid, "🔥 Огненный час: +15% к выигрышу")] += min(c["cap"], profit * c["pct"] // 100)
            if bet >= powercards.DROP_MIN_BET:
                drops.append((uid, powercards.DROP_GAME))

        for tid, uid, amount, kind, ref, at in txs:
            if ref.startswith("duel:"):
                continue
            week = w2base.week_key(w2base.parse(at))
            mult = boss_mult * (3 if powercards.has_timed(win, uid, "boss3", at) else 1)
            if kind == "bet":
                stake = -int(amount)
                if stake <= 0:
                    continue
                express = ref == "" or ref.startswith("mx:")  # старый экспресс пишется без ref
                dmg[(uid, week)] += stake * (2 if express else 1) * mult
                if stake >= powercards.DROP_MIN_BET:
                    drops.append((uid, powercards.DROP_SPORT))
            else:  # win
                payout = int(amount)
                express = ref.startswith("bet:") or ref.startswith("mx:")
                dmg[(uid, week)] += payout * (2 if express else 1) * mult
                if mode == "express" and express:
                    stake = _stake_of(conn, ref)
                    if stake is not None and payout > stake:
                        bon[(uid, "🔥 Неделя экспрессов: +25% к выигрышу")] += weekmode.bonus(weekmode.EXPRESS_PCT, payout - stake)
                elif mode == "draw" and ref.startswith("pred:"):
                    r = one(conn, "SELECT choice, points FROM predictions WHERE id=?", (int(ref[5:]),))
                    if r and r[0] == "X" and payout > int(r[1]):
                        bon[(uid, "🤝 Неделя ничьих: +50% к выигрышу")] += weekmode.bonus(weekmode.DRAW_PCT, payout - int(r[1]))

        # выпадение карт: не больше DROP_DAY_CAP в день на игрока
        k = 2 if mode == "cards" else 1
        hit = [uid for uid, ch in drops if RNG.random() < ch * k]
        give = []
        if hit:
            today = powercards.drops_today(conn, list(set(hit)))
            for uid in hit:
                if today.get(uid, 0) < powercards.DROP_DAY_CAP:
                    today[uid] = today.get(uid, 0) + 1
                    give.append((uid, powercards.random_type(), "drop"))
        cur_week = w2base.week_key()
        dmg_before = boss.damage_map(conn, [k_ for k_ in dmg if k_[1] == cur_week])
        xp_before = mastery.xp_map(conn, list(mxp))

        # ---- запись: сначала курсоры (защита от двойной обработки), потом всё остальное ----
        plus.meta_set(conn, "w2_tx", n_tx, expect=str(c_tx))
        plus.meta_set(conn, "w2_rd", n_rd, expect=str(c_rd))
        boss.add_damage(conn, dmg)
        mastery.add_xp(conn, mxp)
        if give:
            powercards.give_many(conn, give)
        for (uid, label), amount in bon.items():
            if amount > 0:
                core.adjust(conn, uid, amount, "w2_week" if "Неделя" in label else "w2_card", label, ref=f"w2:{mode}")

        # ---- уведомления ----
        for (uid, week), d in dmg.items():
            if week != cur_week:
                continue
            was = dmg_before.get((uid, week), 0)
            s0, s1 = boss.stage_of(was), boss.stage_of(was + d)
            if s1 > s0:
                b = boss.boss_for(week)
                notes.append((uid, f"{b['icon']} <b>{b['name']}</b>: этап {s1}/{len(boss.STAGES)} пройден!\n"
                                   f"Забери награду: +{money(boss.STAGES[s1 - 1][1])} PTS и карту — «Игры» → «Босс недели»"))
        for (uid, game), x in mxp.items():
            was = xp_before.get((uid, game), 0)
            l0, l1 = mastery.level_for(was), mastery.level_for(was + x)
            if l1 > l0:
                name, icon = w2base.GAMES[game]
                notes.append((uid, f"🎓 Мастерство «{name}» {icon}: уровень <b>{l1}</b>!\nНаграда {money(mastery.reward_for(l1))} PTS ждёт в «Мастерстве»"))
        for uid, t, _ in give:
            c = powercards.CARDS[t]
            notes.append((uid, f"🃏 Тебе выпала карта: {c['icon']} <b>{c['name']}</b> ({powercards.RARITY[c['rarity']]['name'].lower()})"))
        core.notify_many(conn, notes)
    return len(rds) + len(txs)


def tick():
    n = 0
    for name, fn in (("events", process), ("cards", powercards.process)):
        try:
            n += fn() or 0
        except plus.CursorMoved:
            pass  # параллельная обработка уже сдвинула курсор — следующая порция в следующий раз
        except Exception as e:
            log.warning("wave2 %s: %s", name, e)
    return n


async def scheduler():
    if not plus.BG:
        log.info("Фоновые задачи wave2 отключены (PLUS_BG=0)")
        return
    await asyncio.sleep(25)
    while True:
        t = time.monotonic()
        try:
            await asyncio.to_thread(tick)
        except Exception as e:
            log.exception("wave2 scheduler: %s", e)
        await asyncio.sleep(max(5.0, TICK - (time.monotonic() - t)))
