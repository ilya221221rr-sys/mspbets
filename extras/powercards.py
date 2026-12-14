"""
extras/powercards.py — карты усилений (MSP 4.0).

У игрока инвентарь карт. Карту активируют перед ставкой или игрой:
  * «ставочные» (slot=sport) срабатывают на ПЕРВУЮ ставку на матч, сделанную после активации
    (одинар, экспресс, рынок, экспресс+, live-ставки Dota 2 / CS2, доп. рынки киберспорта; ставки фрибетом не считаются);
  * «игровые» (slot=game) — на ПЕРВЫЙ раунд в любой игре, НАЧАТЫЙ после активации
    (поэтому нельзя активировать «×2» на верхнем этаже Башни и сразу забрать — раунд начат раньше);
  * «на час» (slot=timed) — действуют 60 минут.
Одновременно — одна ставочная, одна игровая и любые разные «часовые» карты.

Карта не меняет код игр и расчёт ставок: бонус платится отдельной записью журнала (вид w2_card)
после того, как ставка рассчитана / раунд сыгран. Проверка — фоновая сверка раз в минуту (wave2.tick).
Если матч отменён (void) — карта возвращается в инвентарь. Выкуп (кэшаут) — карта сгорает без бонуса.

Откуда карты: бесплатная карта дня, случайное выпадение за игру и ставки (не больше 3 в день),
этапы босса недели, уровни мастерства.
"""
import logging
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core, w2base
from .core import RNG, all_, auth, db, money, now_iso, one, touch_user, user_lock

log = logging.getLogger("mspbets.w2cards")
router = APIRouter(prefix="/api/v2/w2/cards")

RARITY = {
    "common": {"name": "Обычная", "w": 60},
    "rare": {"name": "Редкая", "w": 28},
    "epic": {"name": "Эпическая", "w": 10},
    "legendary": {"name": "Легендарная", "w": 2},
}
RORDER = ["common", "rare", "epic", "legendary"]

CARDS = {
    "odds10": {"name": "+0.10 к кэфу", "icon": "📈", "rarity": "common", "slot": "sport", "pct": 10, "cap": 20_000_000,
               "text": "Следующая ставка на матч: если зайдёт — сверху +10% от суммы ставки (как кэф выше на 0.10)"},
    "sins50": {"name": "Страховка ставки", "icon": "🛡", "rarity": "common", "slot": "sport", "pct": 50, "cap": 30_000_000,
               "text": "Следующая ставка на матч: если не зайдёт — вернём 50% суммы"},
    "gins50": {"name": "Страховка раунда", "icon": "🧯", "rarity": "common", "slot": "game", "pct": 50, "cap": 20_000_000,
               "text": "Следующий раунд в любой игре: при проигрыше вернём 50% потерянного"},
    "mast2": {"name": "Мастерство ×2", "icon": "🎓", "rarity": "common", "slot": "timed", "minutes": 60,
              "text": "Час двойного опыта мастерства во всех играх"},
    "odds25": {"name": "+0.25 к кэфу", "icon": "🚀", "rarity": "rare", "slot": "sport", "pct": 25, "cap": 60_000_000,
               "text": "Следующая ставка на матч: если зайдёт — сверху +25% от суммы ставки (как кэф выше на 0.25)"},
    "fire": {"name": "Огненный час", "icon": "🔥", "rarity": "rare", "slot": "timed", "minutes": 60, "pct": 15, "cap": 30_000_000,
             "text": "Час: +15% к чистому выигрышу каждого раунда в играх"},
    "cash": {"name": "Кешбэк-час", "icon": "💸", "rarity": "rare", "slot": "timed", "minutes": 60, "pct": 20, "cap": 60_000_000,
             "text": "Час: по окончании вернём 20% чистого проигрыша в играх"},
    "gx2": {"name": "×2 к выигрышу раунда", "icon": "✨", "rarity": "epic", "slot": "game", "cap": 150_000_000,
            "text": "Следующий раунд в любой игре: чистый выигрыш удваивается"},
    "boss3": {"name": "Удар ×3", "icon": "⚔️", "rarity": "epic", "slot": "timed", "minutes": 60,
              "text": "Час: урон по боссу недели ×3"},
    "sx2": {"name": "×2 к выигрышу ставки", "icon": "👑", "rarity": "legendary", "slot": "sport", "cap": 300_000_000,
            "text": "Следующая ставка на матч: чистый выигрыш удваивается"},
}
# Старые потолки (до 22.11.2026) — для разовой доплаты тем, кто в них упёрся (wave2.compensate_caps)
OLD_CAPS = {"gins50": 300_000}
TIMED = [k for k, c in CARDS.items() if c["slot"] == "timed"]
# раунды, на которые действуют игровые карты (кейсы — нет: их «выигрыш» — предмет, а не баллы)
CARD_GAMES = tuple(g for g in w2base.GAMES if g != "case")

DROP_GAME = float(os.getenv("W2_DROP_GAME", "0.005"))    # шанс карты за раунд от 1 000 PTS
DROP_SPORT = float(os.getenv("W2_DROP_SPORT", "0.03"))   # шанс карты за ставку на матч от 1 000 PTS
DROP_MIN_BET = 1000
DROP_DAY_CAP = int(os.getenv("W2_DROP_DAY_CAP", "3"))   # не больше 3 выпавших карт в день

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS w2_cards (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, type TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'inv', source TEXT, created_at TEXT NOT NULL,
        activated_at TEXT, expires_at TEXT, tx_cursor INTEGER, bind_kind TEXT, bind_id INTEGER,
        bind_game TEXT, bind_at TEXT, stake INTEGER, bonus INTEGER, done_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_w2cards_user ON w2_cards(user_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_w2cards_status ON w2_cards(status)",
]
SOURCES = {"daily": "карта дня", "drop": "выпала за игру", "boss": "босс недели", "mastery": "мастерство", "admin": "подарок админа"}


def card_info(t):
    c = CARDS[t]
    return {"type": t, "name": c["name"], "icon": c["icon"], "rarity": c["rarity"], "rarity_name": RARITY[c["rarity"]]["name"],
            "slot": c["slot"], "text": c["text"], "cap": c.get("cap"), "minutes": c.get("minutes")}


def random_type(rarity=None):
    if not rarity:
        roll, acc = RNG.random() * sum(r["w"] for r in RARITY.values()), 0
        for k in RORDER:
            acc += RARITY[k]["w"]
            if roll < acc:
                rarity = k
                break
        rarity = rarity or "common"
    pool = [k for k, c in CARDS.items() if c["rarity"] == rarity]
    return RNG.choice(pool)


def give(conn, uid, t, source):
    conn.execute("INSERT INTO w2_cards (user_id, type, status, source, created_at) VALUES (?,?,?,?,?)", (uid, t, "inv", source, now_iso()))
    return card_info(t)


def give_many(conn, items):
    """items: [(uid, type, source)] одной вставкой."""
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        now = now_iso()
        conn.execute("INSERT INTO w2_cards (user_id, type, status, source, created_at) VALUES " + ",".join(["(?,?,'inv',?,?)"] * len(chunk)),
                     [v for uid, t, src in chunk for v in (uid, t, src, now)])


def drops_today(conn, uids):
    if not uids:
        return {}
    start = datetime.now(w2base.MSK).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    marks = ",".join("?" * len(uids))
    return {r[0]: r[1] for r in all_(conn, f"SELECT user_id, COUNT(*) FROM w2_cards WHERE source='drop' AND created_at>=? AND user_id IN ({marks}) GROUP BY user_id",
                                       (start, *uids))}


def timed_windows(conn):
    """{uid: [(type, start, end)]} — часовые карты, которые действуют сейчас или кончились недавно
    (фоновая сверка обрабатывает записи с задержкой до минуты)."""
    since = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    marks = ",".join("?" * len(TIMED))
    out = {}
    for uid, t, a, e in all_(conn, f"SELECT user_id, type, activated_at, expires_at FROM w2_cards WHERE type IN ({marks}) "
                                    "AND status IN ('active','used') AND expires_at>?", (*TIMED, since)):
        out.setdefault(uid, []).append((t, a, e))
    return out


def has_timed(windows, uid, t, at):
    return any(tt == t and a <= at <= e for tt, a, e in windows.get(uid, ()))


def state(conn, uid):
    inv = {}
    for t, n in all_(conn, "SELECT type, COUNT(*) FROM w2_cards WHERE user_id=? AND status='inv' GROUP BY type", (uid,)):
        if t in CARDS:
            inv[t] = n
    items = [{**card_info(t), "count": inv[t]} for t in sorted(inv, key=lambda k: (-RORDER.index(CARDS[k]["rarity"]), k))]
    active = []
    now = now_iso()
    for cid, t, st, a, e, bk, bg in all_(conn, "SELECT id, type, status, activated_at, expires_at, bind_kind, bind_game FROM w2_cards "
                                              "WHERE user_id=? AND status IN ('active','bound') ORDER BY id", (uid,)):
        if t not in CARDS or (CARDS[t]["slot"] == "timed" and e and e <= now):
            continue
        wait = "ждёт ставку на матч" if CARDS[t]["slot"] == "sport" else "ждёт следующий раунд" if CARDS[t]["slot"] == "game" else ""
        if st == "bound":
            wait = "ставка сделана — ждём расчёт" if CARDS[t]["slot"] == "sport" else f"раунд идёт: {w2base.GAMES.get(bg, (bg,))[0]}"
        active.append({**card_info(t), "id": cid, "status": st, "activated_at": a, "expires_at": e, "wait": wait,
                       "can_cancel": st == "active" and CARDS[t]["slot"] != "timed"})
    recent = [{**card_info(t), "bonus": b or 0, "at": d} for t, b, d in all_(
        conn, "SELECT type, bonus, done_at FROM w2_cards WHERE user_id=? AND status='used' AND done_at IS NOT NULL ORDER BY done_at DESC LIMIT 8", (uid,)) if t in CARDS]
    return {"items": items, "total": sum(inv.values()), "active": active, "recent": recent}


def daily_count(conn, meta_get):
    from . import weekmode
    return 2 if weekmode.key_for(conn, meta_get) == "cards" else 1


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
@router.get("/catalog")
def catalog():
    return {"cards": [card_info(t) for t in CARDS], "rarity": RARITY}


@router.post("/daily")
def daily(request: Request):
    from . import plus
    user = auth(request)
    uid = int(user["id"])
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        if not w2base.claim(conn, uid, f"daily:{w2base.msk_day()}"):
            raise HTTPException(400, "Карта дня уже получена — приходи завтра")
        got = [give(conn, uid, random_type(), "daily") for _ in range(daily_count(conn, plus.meta_get))]
        st = state(conn, uid)
    return {"ok": True, "cards": got, "state": st}


@router.post("/activate")
def activate(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    t = str(body.get("type") or "")
    if t not in CARDS:
        raise HTTPException(400, "Нет такой карты")
    c = CARDS[t]
    with user_lock(uid), db() as conn:
        row = one(conn, "SELECT id FROM w2_cards WHERE user_id=? AND type=? AND status='inv' ORDER BY id LIMIT 1", (uid, t))
        if not row:
            raise HTTPException(400, "Такой карты нет в инвентаре")
        now = datetime.now(timezone.utc)
        if c["slot"] == "timed":
            busy = one(conn, "SELECT 1 FROM w2_cards WHERE user_id=? AND type=? AND status='active' AND expires_at>?", (uid, t, now.isoformat()))
            if busy:
                raise HTTPException(400, f"«{c['name']}» уже действует — дождись окончания")
        else:
            same = [k for k, v in CARDS.items() if v["slot"] == c["slot"]]
            marks = ",".join("?" * len(same))
            busy = one(conn, f"SELECT type FROM w2_cards WHERE user_id=? AND status IN ('active','bound') AND type IN ({marks}) LIMIT 1", (uid, *same))
            if busy:
                what = "на ставку" if c["slot"] == "sport" else "на игру"
                raise HTTPException(400, f"Уже активна карта {what}: «{CARDS[busy[0]]['name']}». Дождись, пока она сработает, или отмени её")
        cursor = one(conn, "SELECT COALESCE(MAX(id), 0) FROM transactions")[0]
        exp = (now + timedelta(minutes=c["minutes"])).isoformat() if c["slot"] == "timed" else None
        cur = conn.execute("UPDATE w2_cards SET status='active', activated_at=?, expires_at=?, tx_cursor=? WHERE id=? AND status='inv'",
                           (now.isoformat(), exp, cursor, row[0]))
        if core.changed(cur, conn) != 1:
            raise HTTPException(409, "Карта уже использована")
        st = state(conn, uid)
    hint = {"sport": "Сработает на следующую ставку на матч", "game": "Сработает на следующий раунд в любой игре",
            "timed": f"Действует {c.get('minutes', 60)} минут"}[c["slot"]]
    return {"ok": True, "message": f"{c['icon']} «{c['name']}» активирована. {hint}", "state": st}


@router.post("/cancel")
def cancel(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    cid = int(body.get("id") or 0)
    with user_lock(uid), db() as conn:
        cur = conn.execute("UPDATE w2_cards SET status='inv', activated_at=NULL, tx_cursor=NULL WHERE id=? AND user_id=? AND status='active' "
                           "AND expires_at IS NULL", (cid, uid))
        if core.changed(cur, conn) != 1:
            raise HTTPException(400, "Эту карту уже нельзя вернуть")
        st = state(conn, uid)
    return {"ok": True, "state": st}


# --------------------------------------------------------------------------
# Срабатывание карт (фоновая сверка)
# --------------------------------------------------------------------------
# live-ставки и доп. рынки киберспорта: пишут в журнал ref="event:<id>", как одинар; статусы won/lost/refund/cashed
LIVE_TABLES = {"esm": "esm_bets", "dotalive": "dota_live_bets", "cslive": "cs_live_bets"}


def _bet_state(conn, kind, bid):
    """(сумма, статус, выплата) ставки на матч."""
    if kind in LIVE_TABLES:
        r = one(conn, f"SELECT amount, status, payout FROM {LIVE_TABLES[kind]} WHERE id=?", (bid,))
        if not r:
            return None
        status = "void" if r[1] == "refund" else r[1]       # возврат (карта/матч не состоялись) — как отмена матча
        return (r[0], status, int(r[2] or 0) if status == "won" else 0)
    if kind == "single":
        r = one(conn, "SELECT points, locked_odds, status FROM predictions WHERE id=?", (bid,))
        return (r[0], r[2], core.pay(r[0], r[1]) if r[2] == "won" else 0) if r else None
    if kind == "express":
        r = one(conn, "SELECT amount, total_odds, status FROM bets WHERE id=?", (bid,))
        return (r[0], r[2], core.pay(r[0], r[1]) if r[2] == "won" else 0) if r else None
    tbl = {"market": "market_bets", "mx": "mx_bets"}.get(kind)
    if not tbl:
        return None
    r = one(conn, f"SELECT amount, status, payout FROM {tbl} WHERE id=?", (bid,))
    return (r[0], r[1], int(r[2] or 0) if r[1] == "won" else 0) if r else None


def _find_bet(conn, uid, ref, stake, since):
    ref = ref or ""
    if ref.startswith("mx:"):
        return "mx", int(ref[3:])
    if ref.startswith("event:"):
        eid = int(ref[6:])
        r = one(conn, "SELECT id FROM predictions WHERE user_id=? AND event_id=? AND points=? AND created_at>=? ORDER BY id LIMIT 1", (uid, eid, stake, since))
        if r:
            return "single", r[0]
        r = one(conn, "SELECT id FROM market_bets WHERE user_id=? AND event_id=? AND amount=? AND created_at>=? ORDER BY id LIMIT 1", (uid, eid, stake, since))
        if r:
            return "market", r[0]
        for kind, tbl in LIVE_TABLES.items():   # live-ставки Dota 2 / CS2 и доп. рынки киберспорта
            try:
                r = one(conn, f"SELECT id FROM {tbl} WHERE user_id=? AND event_id=? AND amount=? AND created_at>=? ORDER BY id LIMIT 1",
                        (uid, eid, stake, since))
            except Exception:                   # таблицы ещё нет (старая база)
                r = None
            if r:
                return kind, r[0]
        return None
    r = one(conn, "SELECT id FROM bets WHERE user_id=? AND amount=? AND created_at>=? ORDER BY id LIMIT 1", (uid, stake, since))
    return ("express", r[0]) if r else None


def _is_freebet(conn, kind, bid):
    try:
        return bool(one(conn, "SELECT 1 FROM w1_fb_bets WHERE kind=? AND bet_id=?", (kind, bid)))
    except Exception:
        return False


def _done(conn, card, bonus, note):
    cid, uid, t = card[0], card[1], card[2]
    cur = conn.execute("UPDATE w2_cards SET status='used', bonus=?, done_at=? WHERE id=? AND status IN ('active','bound')", (int(bonus), now_iso(), cid))
    if core.changed(cur, conn) != 1:
        return None
    if bonus > 0:
        core.adjust(conn, uid, int(bonus), "w2_card", f"{CARDS[t]['icon']} Карта «{CARDS[t]['name']}»: {note}", ref=f"card:{cid}")
        return (uid, f"🃏 Карта <b>«{CARDS[t]['name']}»</b> сработала: <b>+{money(bonus)} PTS</b>\n{note}")
    return None


def _step_sport(conn, card):
    cid, uid, t, st, act, exp, cursor, bkind, bid = card[:9]
    c = CARDS[t]
    if st == "active":
        txs = all_(conn, "SELECT id, amount, ref FROM transactions WHERE user_id=? AND id>? AND kind='bet' ORDER BY id LIMIT 5", (uid, cursor or 0))
        for tx_id, amount, ref in txs:
            found = _find_bet(conn, uid, ref, -int(amount), act)
            if found and not _is_freebet(conn, *found):
                conn.execute("UPDATE w2_cards SET status='bound', bind_kind=?, bind_id=?, bind_at=?, stake=?, tx_cursor=? WHERE id=? AND status='active'",
                             (found[0], found[1], now_iso(), -int(amount), tx_id, cid))
                bkind, bid, st = found[0], found[1], "bound"
                break
            conn.execute("UPDATE w2_cards SET tx_cursor=? WHERE id=?", (tx_id, cid))
        if st != "bound":
            return None
    s = _bet_state(conn, bkind, bid)
    if not s or s[1] == "pending":
        return None
    stake, status, payout = s
    if status == "void":  # матч отменён — карта возвращается
        conn.execute("UPDATE w2_cards SET status='inv', activated_at=NULL, tx_cursor=NULL, bind_kind=NULL, bind_id=NULL, bind_at=NULL, stake=NULL "
                     "WHERE id=? AND status='bound'", (cid,))
        return (uid, f"🃏 Матч отменён — карта «{c['name']}» вернулась в инвентарь")
    bonus, note = 0, ""
    if status == "won":
        if t in ("odds10", "odds25"):
            bonus, note = min(c["cap"], stake * c["pct"] // 100), f"+{c['pct']}% к ставке {money(stake)}"
        elif t == "sx2":
            bonus, note = min(c["cap"], max(0, payout - stake)), "чистый выигрыш удвоен"
    elif status == "lost" and t == "sins50":
        bonus, note = min(c["cap"], stake * c["pct"] // 100), f"возврат {c['pct']}% проигранной ставки"
    return _done(conn, card, bonus, note)


def _step_game(conn, card):
    cid, uid, t, st, act, exp, cursor, bkind, bid, bgame, bat = card[:11]
    c = CARDS[t]
    if st == "active":
        marks = ",".join("?" * len(CARD_GAMES))
        tx = one(conn, f"SELECT id, ref, created_at FROM transactions WHERE user_id=? AND id>? AND kind='game_bet' AND ref IN ({marks}) ORDER BY id LIMIT 1",
                 (uid, cursor or 0, *CARD_GAMES))
        if not tx:
            return None
        conn.execute("UPDATE w2_cards SET status='bound', bind_kind='game', bind_id=?, bind_game=?, bind_at=?, tx_cursor=? WHERE id=? AND status='active'",
                     (tx[0], tx[1], tx[2], tx[0], cid))
        bgame, bat = tx[1], tx[2]
    rnd = one(conn, "SELECT bet, payout FROM game_rounds WHERE user_id=? AND game=? AND created_at>=? ORDER BY id LIMIT 1", (uid, bgame, bat))
    if not rnd:
        return None  # раунд ещё идёт (Мины, Башня, Блэкджек)
    bet, payout = int(rnd[0]), int(rnd[1])
    name = w2base.GAMES.get(bgame, (bgame,))[0]
    bonus, note = 0, ""
    if t == "gx2" and payout > bet:
        bonus, note = min(c["cap"], payout - bet), f"{name}: чистый выигрыш удвоен"
    elif t == "gins50" and payout < bet:
        bonus, note = min(c["cap"], (bet - payout) * c["pct"] // 100), f"{name}: возврат {c['pct']}% проигрыша"
    conn.execute("UPDATE w2_cards SET stake=? WHERE id=?", (bet, cid))
    return _done(conn, card, bonus, note)


def _step_timed(conn, card):
    cid, uid, t, st, act, exp = card[:6]
    if not exp or exp > now_iso():
        return None
    c = CARDS[t]
    bonus, note = 0, ""
    if t == "cash":
        marks = ",".join("?" * len(CARD_GAMES))
        b, p = one(conn, f"SELECT COALESCE(SUM(bet),0), COALESCE(SUM(payout),0) FROM game_rounds WHERE user_id=? AND created_at>=? AND created_at<=? "
                         f"AND game IN ({marks})", (uid, act, exp, *CARD_GAMES))
        loss = int(b) - int(p)
        if loss > 0:
            bonus, note = min(c["cap"], loss * c["pct"] // 100), f"возврат {c['pct']}% от проигрыша за час ({money(loss)})"
    return _done(conn, card, bonus, note)


def process(limit=300):
    """Проверить активные карты: привязать к ставке/раунду, начислить бонус. Возвращает число сработавших."""
    with db() as conn:
        ids = [r[0] for r in all_(conn, "SELECT id FROM w2_cards WHERE status IN ('active','bound') ORDER BY id LIMIT ?", (limit,))]
    notes = []
    for cid in ids:  # каждая карта — своя короткая транзакция
        try:
            with db() as conn:
                card = one(conn, "SELECT id, user_id, type, status, activated_at, expires_at, tx_cursor, bind_kind, bind_id, bind_game, bind_at "
                                 "FROM w2_cards WHERE id=? AND status IN ('active','bound')", (cid,))
                if not card or card[2] not in CARDS:
                    continue
                slot = CARDS[card[2]]["slot"]
                n = _step_sport(conn, card) if slot == "sport" else _step_game(conn, card) if slot == "game" else _step_timed(conn, card)
                if n:
                    notes.append(n)
                    core.notify_many(conn, [n])
        except Exception as e:  # одна сломанная карта не мешает остальным
            log.warning("w2 card %s: %s", cid, e)
    return len(notes)
