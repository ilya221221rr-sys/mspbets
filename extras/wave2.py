"""
extras/wave2.py — подключение «второй волны» (MSP 4.0):

  * powercards.py — 🃏 карты усилений (карта дня, выпадение за игру, активация на ставку / раунд / час);
  * boss.py       — 👹 личный босс недели (5 этапов, урон = ставки + выигрыши);
  * weekmode.py   — 📅 режим недели (Неделя Башни, экспрессов, ничьих, мастеров, охоты, карт, возврата);
  * mastery.py    — 🎓 мастерство в каждой игре (20 уровней, награды и звания);
  * ptsreset.py   — 🛠 админ: «всем по 1 000 000» и выбор режима недели;
  * chessgame.py  — ♟️ шахматы против бота (10 уровней, свой множитель у каждого; бот — chessbot.py);
  * chesspvp.py   — 👥 шахматы с другом на PTS (блиц / рапид / по переписке);
  * favteams.py   — ⭐ «Мои команды»: любимые клубы, фильтр в ленте, уведомление за час до матча.

Подключается из extras/__init__.py тремя вызовами: wave2.init(), wave2.register(app), wave2.scheduler().
Только новые таблицы w2_* (CREATE TABLE IF NOT EXISTS), старые таблицы, игры и расчёт ставок не меняются:
фоновая сверка раз в минуту читает НОВЫЕ записи журнала (transactions: bet / win) и раунды игр
(game_rounds) после своих курсоров (plus_meta: w2_tx, w2_rd) и по ним начисляет урон боссу, опыт
мастерства, бонусы режима недели и «Огненного часа», выпадение карт. Урон = сумма ставки, выигрыш —
ещё +50% ставки (extras/boss.py). Сначала все чтения, потом
одна короткая транзакция записи (сервер Render free / Turso). Отключается так же, как plus: PLUS_BG=0.
"""
import asyncio
import logging
import threading
import time
from collections import defaultdict

from fastapi import APIRouter, Request

from . import boss, chessgame, chesspvp, core, favteams, mastery, plus, powercards, ptsreset, w2base, weekmode
from .core import RNG, all_, auth, db, money, one

log = logging.getLogger("mspbets.wave2")
router = APIRouter(prefix="/api/v2/w2")

ROUTERS = (router, powercards.router, boss.router, mastery.router, ptsreset.router, chessgame.router, chesspvp.router, favteams.router)
SCHEMA = [*w2base.SCHEMA, *powercards.SCHEMA, *boss.SCHEMA, *mastery.SCHEMA, *chessgame.SCHEMA, *chesspvp.SCHEMA, *favteams.SCHEMA]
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


_sync_lock = threading.Lock()
_sync_at = [0.0]
SYNC_GAP = 3.0  # не чаще раза в 3 секунды на весь сервер


@router.post("/sync")
def sync(request: Request, body: dict = None):
    """Сразу после раунда: досчитать бонусы (Неделя возврата 5%, карты, урон боссу), не дожидаясь фоновой сверки
    (на Render free она может запуститься с задержкой). Возвращает новые начисления игрока после since.
    Без since — только текущую верхнюю границу журнала (точка отсчёта для клиента)."""
    uid = int(auth(request)["id"])
    since = (body or {}).get("since")
    ran = False
    if since is not None and time.monotonic() - _sync_at[0] >= SYNC_GAP and _sync_lock.acquire(blocking=False):
        ran = True
        try:
            _sync_at[0] = time.monotonic()
            for fn in (process, powercards.process):
                try:
                    fn()
                except plus.CursorMoved:
                    pass
                except Exception as e:
                    log.warning("wave2 sync: %s", e)
        finally:
            _sync_lock.release()
    with db() as conn:
        top = int(one(conn, "SELECT COALESCE(MAX(id),0) FROM transactions")[0])
        if since is None:
            return {"top": top, "credits": []}
        rows = all_(conn, "SELECT id, amount, kind, note FROM transactions WHERE user_id=? AND id>? AND kind IN ('w2_week','w2_card') "
                          "ORDER BY id LIMIT 20", (uid, int(since)))
        bal = core.balance_of(conn, uid)
    return {"top": max([top] + [r[0] for r in rows]), "balance": bal, "ran": ran,
            "credits": [{"id": r[0], "amount": int(r[1]), "kind": r[2], "note": r[3]} for r in rows]}


# --------------------------------------------------------------------------
# Фоновая сверка
# --------------------------------------------------------------------------
_STAKE_SQL = (("pred:", "SELECT points FROM predictions WHERE id=?"), ("bet:", "SELECT amount FROM bets WHERE id=?"),
              ("mbet:", "SELECT amount FROM market_bets WHERE id=?"), ("mx:", "SELECT amount FROM mx_bets WHERE id=?"),
              # live-ставки Dota 2 / CS2 и доп. рынки киберспорта
              ("dlb:", "SELECT amount FROM dota_live_bets WHERE id=?"), ("clb:", "SELECT amount FROM cs_live_bets WHERE id=?"),
              ("esm:", "SELECT amount FROM esm_bets WHERE id=?"))


def _win_stake(conn, ref):
    """Сумма ставки по ссылке записи «выигрыш» (одинар, старый экспресс, рынок, экспресс+, live, доп. рынки киберспорта)."""
    for pre, q in _STAKE_SQL:
        if ref.startswith(pre):
            try:
                r = one(conn, q, (int(ref[len(pre):]),))
            except ValueError:
                return None
            return int(r[0]) if r else None
    return None


def _damage(conn, rds, txs, mode, win, out):
    """Урон по боссу из раундов игр и записей журнала (bet / win) → out[(uid, неделя)].
    Возвращает {id записи win: сумма ставки} — чтобы не искать ставку второй раз."""
    boss_mult = 2 if mode == "boss" else 1
    for rid, uid, game, bet, payout, detail, at in rds:
        if game not in w2base.GAMES:
            continue  # дуэли, апгрейдер — не считаются
        k = 3 if powercards.has_timed(win, uid, "boss3", at) else 1
        out[(uid, w2base.week_key(w2base.parse(at)))] += boss.dmg_round(bet, payout) * boss_mult * k
    stakes = {}
    for tid, uid, amount, kind, ref, at in txs:
        if ref.startswith("duel:"):
            continue
        k = boss_mult * (3 if powercards.has_timed(win, uid, "boss3", at) else 1)
        week = w2base.week_key(w2base.parse(at))
        if kind == "bet":
            if -int(amount) > 0:
                out[(uid, week)] += boss.dmg_bet(-int(amount)) * k
        else:
            stake = stakes[tid] = _win_stake(conn, ref)
            if stake and int(amount) > stake:
                out[(uid, week)] += boss.dmg_win(stake) * k
    return stakes


def recompute_week():
    """Разовый пересчёт урона ТЕКУЩЕЙ недели по исправленной формуле (ставка, выигрыш +50% ставки).
    Раньше урон = ставка + вся выплата и при больших множителях улетал в десятки миллионов.
    Считаем те же записи, что уже обработала сверка (до её курсоров). Если wave2 запущена
    на этой же неделе — с момента первой активности wave2 (раньше урон не начислялся)."""
    with db() as conn:
        if plus.meta_get(conn, "w2_dmg_v3"):
            return 0
        week = w2base.week_key()
        ws = w2base.week_bounds()[0].isoformat()
        started_before = one(conn, "SELECT 1 FROM w2_boss WHERE week<? LIMIT 1", (week,)) or \
            one(conn, "SELECT 1 FROM w2_claims WHERE created_at<? LIMIT 1", (ws,))
        since = ws
        if not started_before:
            first = [r[0] for r in (one(conn, "SELECT MIN(created_at) FROM w2_claims"), one(conn, "SELECT MIN(created_at) FROM w2_cards")) if r and r[0]]
            since = max(ws, min(first)) if first else None
        c_tx = int(plus.meta_get(conn, "w2_tx") or 0)
        c_rd = int(plus.meta_get(conn, "w2_rd") or 0)
        new = defaultdict(int)
        if since:
            rds = all_(conn, "SELECT id, user_id, game, bet, payout, detail, created_at FROM game_rounds WHERE id<=? AND created_at>=?", (c_rd, since))
            txs = all_(conn, "SELECT id, user_id, amount, kind, COALESCE(ref,''), created_at FROM transactions "
                             "WHERE id<=? AND kind IN ('bet','win') AND created_at>=?", (c_tx, since))
            win = {}
            for uid, t, a, e in all_(conn, "SELECT user_id, type, activated_at, expires_at FROM w2_cards WHERE type='boss3' AND activated_at>=?", (since,)):
                win.setdefault(uid, []).append((t, a, e))
            _damage(conn, rds, txs, weekmode.key_for(conn, plus.meta_get), win, new)
        old = {u: d for u, d in all_(conn, "SELECT user_id, dmg FROM w2_boss WHERE week=?", (week,))}
        # ---- запись ----
        plus.meta_set(conn, "w2_dmg_v3", week)
        if since:
            conn.execute("DELETE FROM w2_boss WHERE week=?", (week,))
            boss.add_damage(conn, {k: v for k, v in new.items() if k[1] == week})
    log.info("wave2: урон недели %s пересчитан по новой формуле: %s игроков, было %s, стало %s", week, len(old),
             sum(old.values()), sum(v for k, v in new.items() if k[1] == week))
    return len(old)


def compensate_caps():
    """Разовая доплата по «Страховке раунда»: потолок был 300 000, стал 20 000 000.
    Кто упёрся в старый потолок — получает разницу до нового (50% проигрыша, но не больше нового потолка)."""
    with db() as conn:
        if plus.meta_get(conn, "w2_cap_v2"):
            return 0
        pay = []
        for t, old_cap in powercards.OLD_CAPS.items():
            c = powercards.CARDS[t]
            for cid, uid, game, at, bonus in all_(conn, "SELECT id, user_id, bind_game, bind_at, bonus FROM w2_cards "
                                                        "WHERE type=? AND status='used' AND bonus=?", (t, old_cap)):
                r = one(conn, "SELECT bet, payout FROM game_rounds WHERE user_id=? AND game=? AND created_at>=? ORDER BY id LIMIT 1",
                        (uid, game, at))
                if not r:
                    continue
                full = min(c["cap"], max(0, int(r[0]) - int(r[1])) * c["pct"] // 100)
                if full > int(bonus):
                    pay.append((cid, uid, t, full, full - int(bonus), w2base.GAMES.get(game, (game,))[0]))
        # ---- запись ----
        plus.meta_set(conn, "w2_cap_v2", "1")
        notes = []
        for cid, uid, t, full, extra, name in pay:
            c = powercards.CARDS[t]
            conn.execute("UPDATE w2_cards SET bonus=? WHERE id=?", (full, cid))
            core.adjust(conn, uid, extra, "w2_card", f"{c['icon']} Карта «{c['name']}»: доплата до нового потолка ({name})",
                        ref=f"card:{cid}:capfix")
            notes.append((uid, f"🃏 Карта <b>«{c['name']}»</b>: потолок поднят до {money(c['cap'])} PTS — "
                               f"доплатили <b>+{money(extra)} PTS</b> за прошлое срабатывание"))
        core.notify_many(conn, notes)
    if pay:
        log.info("wave2: доплата по старому потолку карт: %s карт, %s PTS", len(pay), sum(x[4] for x in pay))
    return len(pay)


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
        stakes = _damage(conn, rds, txs, mode, win, dmg)

        for rid, uid, game, bet, payout, detail, at in rds:
            if game not in w2base.GAMES:
                continue  # дуэли, апгрейдер — не считаются
            bet, payout = int(bet), int(payout)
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
            if kind == "bet":
                if -int(amount) >= powercards.DROP_MIN_BET:
                    drops.append((uid, powercards.DROP_SPORT))
            else:  # win
                payout = int(amount)
                express = ref.startswith("bet:") or ref.startswith("mx:")
                if mode == "express" and express:
                    stake = stakes.get(tid)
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
    for name, fn in (("recompute", recompute_week), ("capfix", compensate_caps), ("chess", chessgame.sweep), ("chesspvp", chesspvp.sweep), ("fav", favteams.notify_due), ("events", process), ("cards", powercards.process)):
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
