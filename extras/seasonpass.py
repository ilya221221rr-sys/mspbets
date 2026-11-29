"""
extras/seasonpass.py — сезонный пропуск (Battle Pass).

  * Сезон = календарный месяц (UTC). 30 уровней, награды на каждом уровне.
  * Прогресс = сумма ставок этого сезона в PTS: ставки на матчи засчитываются полностью
    (ставки фрибетом не считаются), ставки в играх казино — на 1/GAME_DIV (25%).
  * Уровень 1 стоит LEVEL_BASE (500 000) PTS ставок, каждый следующий дороже на LEVEL_STEP (50 000):
    500 000, 550 000, 600 000 … 1 950 000 за 30-й (всего 36 750 000 PTS за весь пропуск).
    (Ноябрь 2026: экономика баллов выросла — требования и награды ×10, премиум 1 000 000.)
    Прогресс считается по журналу операций при открытии пропуска (никаких фоновых задач и записей
    при каждой ставке — бережём слабый сервер).
  * Бесплатная дорожка — у всех. Премиум-дорожка покупается за PREMIUM_PRICE PTS один раз на сезон;
    награды премиума за уже пройденные уровни можно забрать сразу после покупки.
  * Награды: баллы (вид «pass_reward» в журнале) и фрибеты (freebets.py, срок PASS_FB_DAYS).
"""
import logging
import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from . import core, freebets
from .core import all_, auth, db, money, now_iso, one, touch_user, user_lock

log = logging.getLogger("mspbets.seasonpass")
router = APIRouter(prefix="/api/v2/pass")

MAX_LEVEL = 30
LEVEL_BASE = int(os.getenv("PASS_LEVEL_BASE", "500000"))  # стоимость 1-го уровня в PTS ставок
LEVEL_STEP = int(os.getenv("PASS_LEVEL_STEP", "50000"))  # каждый следующий уровень дороже на столько
GAME_DIV = int(os.getenv("PASS_GAME_DIV", "4"))  # ставки в играх засчитываются на 1/GAME_DIV
PREMIUM_PRICE = int(os.getenv("PASS_PREMIUM_PRICE", "1000000"))
REWARD_MULT = int(os.getenv("PASS_REWARD_MULT", "10"))  # награды ×10 к прежним
PASS_FB_DAYS = 14
MONTHS = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS w1_pass_premium (
        user_id INTEGER NOT NULL, season TEXT NOT NULL, price INTEGER NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, season))""",
    """CREATE TABLE IF NOT EXISTS w1_pass_claims (
        user_id INTEGER NOT NULL, season TEXT NOT NULL, level INTEGER NOT NULL, track TEXT NOT NULL,
        kind TEXT NOT NULL, amount INTEGER NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, season, level, track))""",
]


def _base_reward(level, track):
    if track == "free":
        if level % 5 == 0:
            return {"type": "freebet", "amount": level * 1000}  # ×10 → 50к … 300к
        return {"type": "pts", "amount": 1000 + level * 200}  # ×10 → 12к … 68к
    if level == MAX_LEVEL:
        return {"type": "pts", "amount": 250_000}  # ×10 → 2,5 млн
    if level % 3 == 0:
        return {"type": "freebet", "amount": level * 2000}  # ×10 → 60к … 540к
    return {"type": "pts", "amount": 3000 + level * 700}  # ×10 → 37к … 233к


def reward(level, track):
    """Награда уровня: {'type': 'pts'|'freebet', 'amount': N}."""
    r = _base_reward(level, track)
    return {"type": r["type"], "amount": r["amount"] * REWARD_MULT}


def totals():
    out = {}
    for tr in ("free", "premium"):
        s = {"pts": 0, "freebet": 0}
        for lv in range(1, MAX_LEVEL + 1):
            r = reward(lv, tr)
            s[r["type"]] += r["amount"]
        out[tr] = s
    return out


def season_now(now=None):
    now = now or datetime.now(timezone.utc)
    start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    end = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=timezone.utc)
    return {"key": start.strftime("%Y-%m"), "title": f"{MONTHS[now.month - 1]} {now.year}",
            "start": start.isoformat(), "end": end.isoformat()}


_cache = {}  # (uid, season) -> (ts, points)
_txid = {}  # season -> id последней операции ДО начала сезона (id в журнале растут вместе со временем)


def season_txid(conn, season):
    """Граница сезона в журнале: бинарный поиск по PRIMARY KEY (≈20 быстрых запросов раз на процесс),
    чтобы подсчёт очков читал только операции сезона, а не всю историю игрока."""
    k = season["key"]
    if k in _txid:
        return _txid[k]
    hi = one(conn, "SELECT COALESCE(MAX(id), 0) FROM transactions")[0]
    lo = 0
    while lo < hi:  # первый id с created_at >= start
        mid = (lo + hi + 1) // 2
        r = one(conn, "SELECT created_at FROM transactions WHERE id<=? ORDER BY id DESC LIMIT 1", (mid,))
        if r and r[0] >= season["start"]:
            hi = mid - 1
        else:
            lo = mid
    _txid[k] = lo
    return lo


def points(conn, uid, season, fresh=False):
    k = (uid, season["key"])
    hit = _cache.get(k)
    if hit and not fresh and time.monotonic() - hit[0] < 15:
        return hit[1]
    r = one(conn, """SELECT COALESCE(SUM(CASE WHEN kind='bet' THEN -amount ELSE 0 END), 0),
                            COALESCE(SUM(CASE WHEN kind='game_bet' THEN -amount ELSE 0 END), 0),
                            COALESCE(SUM(CASE WHEN kind='freebet' THEN amount ELSE 0 END), 0)
                     FROM transactions WHERE user_id=? AND id>? AND created_at>=? AND created_at<? AND kind IN ('bet', 'game_bet', 'freebet')""",
            (uid, season_txid(conn, season), season["start"], season["end"]))
    sport, game, fb = (int(x or 0) for x in r)
    sport = max(0, sport - fb)
    pts = {"sport": sport, "game": game, "points": sport + game // GAME_DIV}
    if len(_cache) > 5000:
        _cache.clear()
    _cache[k] = (time.monotonic(), pts)
    return pts


def level_cost(n):
    """Сколько PTS ставок стоит уровень n (1-й — 500 000, затем +50 000 за каждый)."""
    return LEVEL_BASE + LEVEL_STEP * (n - 1)


def level_need(n):
    """Сколько PTS ставок нужно всего, чтобы получить уровень n."""
    return n * LEVEL_BASE + LEVEL_STEP * n * (n - 1) // 2


def level_of(p):
    lv = 0
    while lv < MAX_LEVEL and p >= level_need(lv + 1):
        lv += 1
    return lv


def progress(p, lvl):
    """(набрано в текущем уровне, стоимость следующего уровня)."""
    if lvl >= MAX_LEVEL:
        return level_cost(MAX_LEVEL), level_cost(MAX_LEVEL)
    return p - level_need(lvl), level_cost(lvl + 1)


def _state(conn, uid, fresh=False):
    s = season_now()
    pts = points(conn, uid, s, fresh)
    lvl = level_of(pts["points"])
    prem = bool(one(conn, "SELECT 1 FROM w1_pass_premium WHERE user_id=? AND season=?", (uid, s["key"])))
    claimed = {(lv, tr) for lv, tr in all_(conn, "SELECT level, track FROM w1_pass_claims WHERE user_id=? AND season=?", (uid, s["key"]))}
    return s, pts, lvl, prem, claimed


def _claimable(lvl, prem, claimed):
    out = []
    for lv in range(1, lvl + 1):
        for tr in ("free", "premium") if prem else ("free",):
            if (lv, tr) not in claimed:
                out.append((lv, tr))
    return out


@router.get("")
def get_pass(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        s, pts, lvl, prem, claimed = _state(conn, uid)
    levels = [{"level": lv, "cost": level_cost(lv), "need": level_need(lv), "free": reward(lv, "free"), "premium": reward(lv, "premium"),
               "free_claimed": (lv, "free") in claimed, "premium_claimed": (lv, "premium") in claimed} for lv in range(1, MAX_LEVEL + 1)]
    p = pts["points"]
    into, cost = progress(p, lvl)
    return {"season": s["key"], "title": s["title"], "ends_at": s["end"], "points": p, "level": lvl, "max_level": MAX_LEVEL,
            "level_points": cost, "into_level": into, "level_base": LEVEL_BASE, "level_step": LEVEL_STEP,
            "total_need": level_need(MAX_LEVEL), "game_share": round(100 / GAME_DIV),
            "sport_wager": pts["sport"], "game_wager": pts["game"],
            "premium": prem, "price": PREMIUM_PRICE, "levels": levels, "claimable": len(_claimable(lvl, prem, claimed)),
            "totals": totals(), "fb_days": PASS_FB_DAYS}


@router.get("/brief")
def brief(request: Request):
    """Коротко для баннера в «Бонусах»: уровень и сколько наград можно забрать."""
    uid = int(auth(request)["id"])
    with db() as conn:
        s, pts, lvl, prem, claimed = _state(conn, uid)
    into, cost = progress(pts["points"], lvl)
    return {"title": s["title"], "level": lvl, "max_level": MAX_LEVEL, "points": pts["points"], "level_points": cost, "into_level": into,
            "premium": prem, "claimable": len(_claimable(lvl, prem, claimed)), "ends_at": s["end"]}


@router.post("/buy")
def buy(request: Request):
    user = auth(request)
    uid = int(user["id"])
    s = season_now()
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        if one(conn, "SELECT 1 FROM w1_pass_premium WHERE user_id=? AND season=?", (uid, s["key"])):
            raise HTTPException(400, "Премиум уже куплен в этом сезоне")
        core.adjust(conn, uid, -PREMIUM_PRICE, "pass_buy", f"Премиум-пропуск: {s['title']}", ref=f"pass:{s['key']}")
        conn.execute("INSERT INTO w1_pass_premium (user_id, season, price, created_at) VALUES (?,?,?,?)", (uid, s["key"], PREMIUM_PRICE, now_iso()))
        bal = core.balance_of(conn, uid)
    return {"ok": True, "balance": bal}


@router.post("/claim")
def claim(request: Request):
    """Забрать все доступные награды (бесплатные и премиум, если куплен).

    Turso: сначала все чтения (граница сезона, очки, что уже забрано), потом одна короткая транзакция
    из 3–4 запросов на любое число наград — иначе длинная транзакция откатывается
    («stream was idle for too long»)."""
    user = auth(request)
    uid = int(user["id"])
    with db() as conn:  # прогрев границы сезона (до 20 запросов) — вне блокировки и без записи
        season_txid(conn, season_now())
    with user_lock(uid), db() as conn:
        s, pts, lvl, prem, claimed = _state(conn, uid, fresh=True)  # только чтения
        todo = [(lv, tr, reward(lv, tr)) for lv, tr in _claimable(lvl, prem, claimed)]
        if not todo:
            raise HTTPException(400, "Пока нечего забирать — делай ставки, чтобы пройти уровень")
        touch_user(conn, user)  # отсюда начинается запись
        fb_items = [(r["amount"], f"Пропуск {s['title']}: уровень {lv}") for lv, tr, r in todo if r["type"] == "freebet"]
        fb_ids = freebets.issue_many(conn, uid, fb_items, "pass", PASS_FB_DAYS) if fb_items else []
        fb_left = len(fb_ids)
        got, skipped = [], 0
        for lv, tr, r in todo:
            if r["type"] == "freebet":
                if fb_left <= 0:  # не влез в лимит активных фрибетов — заберёт позже
                    skipped += 1
                    continue
                fb_left -= 1
            got.append((lv, tr, r))
        if got:
            now = now_iso()
            cur = conn.execute("INSERT OR IGNORE INTO w1_pass_claims (user_id, season, level, track, kind, amount, created_at) VALUES "
                               + ",".join(["(?,?,?,?,?,?,?)"] * len(got)),
                               [x for lv, tr, r in got for x in (uid, s["key"], lv, tr, r["type"], r["amount"], now)])
            if core.changed(cur, conn) != len(got):
                raise HTTPException(409, "Награда уже получена")  # откат всей транзакции
        pts_sum = sum(r["amount"] for _, _, r in got if r["type"] == "pts")
        fb_sum = sum(r["amount"] for _, _, r in got if r["type"] == "freebet")
        if pts_sum:
            core.adjust(conn, uid, pts_sum, "pass_reward", f"Сезонный пропуск {s['title']}: награды ({len(got)})", ref=f"pass:{s['key']}")
        bal = core.balance_of(conn, uid)
    msg = []
    if pts_sum:
        msg.append(f"+{money(pts_sum)} PTS")
    if fb_sum:
        msg.append(f"фрибеты на {money(fb_sum)} PTS")
    return {"ok": True, "rewards": [{"level": lv, "track": tr, **r} for lv, tr, r in got], "pts": pts_sum, "freebets": fb_sum,
            "skipped": skipped, "balance": bal,
            "message": "Получено: " + ", ".join(msg) if msg else "Слишком много активных фрибетов — используй их и забери позже"}
