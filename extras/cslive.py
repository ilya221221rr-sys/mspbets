"""
extras/cslive.py — 🔴 CS2 live прямо в ленте матчей: счёт (карты + раунды идущей карты) и live-ставки.

Источник — live-линия Fonbet (extras/fonodds.py, та же загрузка линии, что у Dota 2): матч CS2 из нашей ленты
(PandaScore, sport «CS2») ↔ матч Fonbet по названиям обеих команд. В ленте показываются ТОЛЬКО матчи из нашей ленты ставок,
которые букмекер ведёт в live.

Счёт: eventMiscs корня матча — счёт по картам, eventMiscs события «N-я карта» — раунды идущей карты.

Рынки — как у Dota 2 Live: «Победа на карте N» (идущая карта) и «Победа в матче (live)». Кэф = вероятность без маржи
букмекера (П1/П2) + наша маржа 8% (dotabet.qodds). Рынок закрыт, если букмекер его приостановил/снял, линия не отвечает
дольше 20 с или исход почти решён (> 95%). Лимит 10 000 000 PTS (CSBET_MAX), приём в два шага с задержкой 5 с
(CSBET_DELAY): перед приёмом линия запрашивается заново, кэф упал — «Кэф изменился». CSBET_ENABLED=0 — закрыть ставки.

Расчёт — фоновая сверка wave1 раз в минуту (короткие записи):
  * матч — по результату события ленты (его рассчитывает extras/feed.py): «1»/«2», иначе возврат;
  * карта — (1) по счёту карт в линии: счёт вырос у одной команды → она выиграла карту (пишется в cs_map_results;
    пока есть ставки на карту, фон сам опрашивает линию), (2) по PandaScore /matches/{id} → games[].winner,
    (3) не нашли за 24 ч — возврат.
"""
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, money, now_iso, one, touch_user, user_lock

log = logging.getLogger("mspbets.cslive")
router = APIRouter(prefix="/api/v2/cslive")

SPORT = "CS2"
ENABLED = os.getenv("CSBET_ENABLED", "1").strip().lower() in ("1", "true", "yes", "on")
MAX_BET = int(os.getenv("CSBET_MAX", "10000000"))
MIN_BET = 100
DELAY = float(os.getenv("CSBET_DELAY", "5"))
CONFIRM_WINDOW = 30
CLOSE_P = 0.95
TTL = max(3, int(os.getenv("CSLIVE_TTL", "5")))           # кеш ответа (общий для всех) — 5 с
EVENTS_TTL = int(os.getenv("CSLIVE_EVENTS_TTL", "60"))    # матчи ленты из базы — раз в минуту
SOON_S = 10 * 60                                          # опрашиваем линию за 10 мин до начала по ленте
IDLE_POLL = 30                                            # матч ещё не в live у букмекера — опрос раз в 30 с
REFUND_AFTER = 24 * 3600
PANDA_RETRY = 180
# Победа на карте засчитывается, только если новый счёт карт в линии держится CONFIRM_S секунд
# (букмекер иногда на мгновение показывает неверный счёт и тут же исправляет). 0 — сразу, как раньше.
CONFIRM_S = max(0, int(os.getenv("LIVE_MAP_CONFIRM_S", "20")))
CHECK_DAYS = 14          # сверка карт с PandaScore — для матчей, рассчитанных за последние 14 дней
CHECK_GIVEUP_H = 48      # PandaScore так и не дал карты — сверку прекращаем, админу сообщение
ISO = "%Y-%m-%dT%H:%M:%S+00:00"
BO_RE = re.compile(r"\bbo\s*([1-7])\b", re.I)

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS cs_live_bets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, event_id INTEGER NOT NULL, market TEXT NOT NULL,
        pick TEXT NOT NULL, team TEXT NOT NULL, label TEXT NOT NULL, map_no INTEGER NOT NULL DEFAULT 1,
        best_of INTEGER NOT NULL DEFAULT 0, maps_home INTEGER NOT NULL DEFAULT 0, maps_away INTEGER NOT NULL DEFAULT 0,
        rounds_home INTEGER, rounds_away INTEGER, amount INTEGER NOT NULL, odds REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', payout INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, settled_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_clb_status ON cs_live_bets(status, market)",
    "CREATE INDEX IF NOT EXISTS idx_clb_user ON cs_live_bets(user_id, event_id)",
    """CREATE TABLE IF NOT EXISTS cs_map_results (
        event_id INTEGER NOT NULL, map_no INTEGER NOT NULL, winner TEXT NOT NULL, source TEXT NOT NULL,
        created_at TEXT NOT NULL, PRIMARY KEY (event_id, map_no))""",
    # сверка карт с PandaScore после окончания матча (reconcile): одна строка на матч
    """CREATE TABLE IF NOT EXISTS cs_map_checks (
        event_id INTEGER PRIMARY KEY, checked_at TEXT NOT NULL, status TEXT NOT NULL, fixed INTEGER NOT NULL DEFAULT 0, note TEXT)""",
]
COLS = ("id, user_id, event_id, market, pick, team, label, map_no, best_of, maps_home, maps_away, rounds_home, rounds_away, "
        "amount, odds, status, payout, created_at, settled_at")
KEYS = [c.strip() for c in COLS.split(",")]

_state = {"t": 0.0, "games": {}, "order": [], "error": None}
_events = {"t": 0.0, "rows": []}
_lock = threading.Lock()
_map_no = {}       # event_id → номер идущей карты (по последнему счёту в линии)
_prev = {}         # event_id → последний ПОДТВЕРЖДЁННЫЙ счёт карт (хозяин, гость) — кто выиграл карту
_pend = {}         # event_id → (новый счёт, когда впервые увиден) — ждёт подтверждения CONFIRM_S
_pending = {}      # token → заявка на ставку (ждёт подтверждения через DELAY секунд)
_plock = threading.Lock()
_panda_tried = {}  # event_id → когда спрашивали PandaScore
_panda_games = {}  # event_id → {номер карты: 'home' / 'away'}


# ------------------------------- матчи ленты -------------------------------
def _feed_events():
    """Матчи CS2 из нашей ленты, которые могут идти сейчас (не рассчитаны, старт от −8 ч до +30 мин)."""
    now = datetime.now(timezone.utc)
    lo, hi = (now - timedelta(hours=8)).strftime(ISO), (now + timedelta(minutes=30)).strftime(ISO)
    with db() as conn:
        rows = all_(conn, """SELECT e.id, e.title, e.status, e.starts_at, f.league, f.home_logo, f.away_logo, e.odds_1, e.odds_2
                             FROM events e LEFT JOIN feed_events f ON f.event_id=e.id
                             WHERE e.sport=? AND e.status IN ('open', 'closed') AND e.starts_at BETWEEN ? AND ?
                             ORDER BY e.starts_at""", (SPORT, lo, hi))
    out = []
    for eid, title, status, starts, league, hl, al, o1, o2 in rows:
        p = re.split(r"\s+[—–-]\s+", str(title or ""))
        if len(p) == 2:
            out.append({"id": eid, "title": title, "status": status, "starts_at": starts, "league": league, "sport": SPORT,
                        "home": p[0].strip(), "away": p[1].strip(), "home_logo": hl, "away_logo": al, "odds_1": o1, "odds_2": o2})
    return out


def _cached_events():
    c = _events
    if time.time() - c["t"] >= EVENTS_TTL:
        try:
            c["rows"] = _feed_events()
            c["t"] = time.time()
        except Exception as e:
            log.warning("cslive feed: %s", e)
            c["t"] = time.time() - EVENTS_TTL + 10
    return c["rows"]


def _started_soon(ev, now_dt):
    try:
        return datetime.fromisoformat(ev["starts_at"]) <= now_dt + timedelta(seconds=SOON_S)
    except (TypeError, ValueError):
        return False


# ------------------------------- кэфы и счёт -------------------------------
def best_of(q, ev):
    for s in (q.get("tour"), ev.get("league")):
        m = BO_RE.search(str(s or ""))
        if m:
            return int(m.group(1))
    return 0   # неизвестно (в ленте и линии не указано)


def _orient(pair_, swap):
    """(team1, team2) Fonbet → (хозяин, гость) ленты."""
    if not pair_:
        return None
    return (pair_[1], pair_[0]) if swap else (pair_[0], pair_[1])


def market(key, title, quote, swap, reason=None):
    """Рынок по кэфам Fonbet: p — вероятность хозяина без маржи букмекера, кэфы — с нашей маржой (dotabet.qodds)."""
    from .dotabet import qodds
    p, closed = None, reason
    if not closed and not quote:
        closed = "Букмекер снял рынок"
    if quote:
        o_h, o_a = (quote[1], quote[0]) if swap else (quote[0], quote[1])
        p = (1 / o_h) / (1 / o_h + 1 / o_a)
        if not closed and quote[2]:
            closed = "⏸ Приостановлено у букмекера — ждём"
        if not closed and max(p, 1 - p) > CLOSE_P:
            closed = "Исход почти решён"
    return {"key": key, "title": title, "open": not closed, "reason": closed or None,
            "p": round(p, 4) if p is not None else None,
            "odds": {"home": qodds(p), "away": qodds(1 - p)} if p is not None and not closed else None}


def game_from_quote(ev, q):
    """Карточка live-матча для ленты: счёт карт и раундов (хозяин:гость) и рынки."""
    swap = bool(q.get("swap"))
    maps = _orient(q.get("series"), swap) or (0, 0)
    rounds = _orient(q.get("rounds"), swap)
    map_no = maps[0] + maps[1] + 1
    bo = best_of(q, ev)
    need = (bo + 1) // 2 if bo else 0
    decided = bool(need and (maps[0] >= need or maps[1] >= need))
    reason = None if ENABLED else "Live-ставки временно закрыты"
    if not reason and decided:
        reason = "Серия уже решена"
    markets = [market("map", f"Победа на карте {map_no}", q.get("map"), swap, reason)]
    if bo != 1:
        markets.append(market("match", f"Победа в матче{f' (BO{bo})' if bo else ''}, live", q.get("match"), swap, reason))
    return {"event_id": ev["id"], "title": ev["title"], "league": ev.get("league") or q.get("tour"),
            "home": {"name": ev["home"], "logo": ev.get("home_logo")}, "away": {"name": ev["away"], "logo": ev.get("away_logo")},
            "maps": list(maps), "map_no": map_no, "rounds": list(rounds) if rounds else None, "best_of": bo or None,
            "markets": markets, "open": any(m["open"] for m in markets), "age": q.get("age"),
            "max": MAX_BET, "min": MIN_BET, "delay": DELAY}


def _map_winner(prev, cur):
    """Счёт карт вырос ровно на одну у одной команды → (номер сыгранной карты, 'home'/'away')."""
    if not prev or not cur or sum(cur) != sum(prev) + 1:
        return None
    if cur[0] == prev[0] + 1 and cur[1] == prev[1]:
        return sum(prev) + 1, "home"
    if cur[1] == prev[1] + 1 and cur[0] == prev[0]:
        return sum(prev) + 1, "away"
    return None


def track_series(prev_d, pend_d, key, cur, now, confirm_s=None):
    """Счёт карт из линии → (номер сыгранной карты, 'home'/'away'), когда новый счёт продержался confirm_s секунд.
    prev_d — подтверждённые счета, pend_d — ждущие подтверждения. Скачок на две карты / откат — новый счёт принимаем
    без победителя (не выдумываем). Мигнувший и вернувшийся назад счёт ничего не засчитывает."""
    confirm_s = CONFIRM_S if confirm_s is None else confirm_s
    cur = tuple(cur)
    prev = prev_d.get(key)
    if prev is None or cur == prev:
        prev_d[key] = cur
        pend_d.pop(key, None)
        return None
    if confirm_s <= 0:
        prev_d[key] = cur
        return _map_winner(prev, cur)
    p = pend_d.get(key)
    if not p or p[0] != cur:
        pend_d[key] = (cur, now)
        return None
    if now - p[1] < confirm_s:
        return None
    pend_d.pop(key, None)
    prev_d[key] = cur
    return _map_winner(prev, cur)


def _save_results(wins):
    if not wins:
        return
    try:
        with db() as conn:
            for eid, n, side in wins:
                conn.execute("INSERT OR IGNORE INTO cs_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)",
                             (eid, n, side, "fonbet", now_iso()))
    except Exception as e:
        log.warning("cslive map results: %s", e)


def _build(events, cand, now):
    from . import fonodds
    games, order, wins = {}, [], []
    for ev in cand:
        eid = ev["id"]
        q = fonodds.quote(eid, _map_no.get(eid, 1), now)
        if q["status"] != "ok" or not q.get("live"):
            continue
        n = sum(q.get("series") or (0, 0)) + 1
        if n != _map_no.get(eid, 1):          # началась следующая карта — берём её рынок и раунды
            _map_no[eid] = n
            q = fonodds.quote(eid, n, now)
            if q["status"] != "ok":
                continue
        g = game_from_quote(ev, q)
        w = track_series(_prev, _pend, eid, g["maps"], now)
        if w:
            wins.append((eid, w[0], w[1]))
        games[eid] = g
        order.append(eid)
    return games, order, wins


def refresh(force=False):
    """Обновить кеш live-матчей CS2 (не чаще раза в TTL; сеть вне базы; одновременно грузит один поток)."""
    from . import fonodds
    st = _state
    if not force and st["t"] and time.time() - st["t"] < TTL:
        return st
    if not _lock.acquire(blocking=not st["t"]):
        return st
    try:
        if not force and st["t"] and time.time() - st["t"] < TTL:
            return st
        events = _cached_events()
        now, now_dt = time.time(), datetime.now(timezone.utc)
        cand = [ev for ev in events if _started_soon(ev, now_dt)]
        if not cand:
            st.update(t=now, games={}, order=[], error=None)
            return st
        try:
            fonodds.update(cand, [(ev["id"], _map_no.get(ev["id"], 1)) for ev in cand], force=force, kind="cs", idle_ttl=IDLE_POLL)
        except Exception as e:
            log.warning("cslive fonodds: %s", e)
        games, order, wins = _build(events, cand, now)
        _save_results(wins)
        keep = {ev["id"] for ev in events}
        for d in (_map_no, _prev, _pend):
            for k in [k for k in d if k not in keep]:
                d.pop(k, None)
        st.update(t=now, games=games, order=order, error=None)
        return st
    finally:
        _lock.release()


def fresh(eid):
    """Свежий снимок линии для одного матча (перед приёмом ставки / выкупом)."""
    from . import fonodds
    st = refresh()
    ev = next((e for e in _cached_events() if e["id"] == eid), None)
    if not ev:
        return None
    try:
        fonodds.update([ev], [(eid, _map_no.get(eid, 1))], force=True, kind="cs", register=False)
    except Exception as e:
        log.warning("cslive fresh: %s", e)
        return None
    games, _, wins = _build([ev], [ev], time.time())
    _save_results(wins)
    g = games.get(eid)
    if g:
        st["games"][eid] = g
    return g


def _market_of(g, key):
    return next((m for m in g["markets"] if m["key"] == key), None)


# ------------------------------- API -------------------------------
@router.get("/live")
def live(request: Request):
    """Live-матчи CS2 из ленты: счёт и рынки (один ответ для всех, кеш 5 с)."""
    auth(request)
    st = refresh()
    games = [st["games"][e] for e in st["order"] if e in st["games"]]
    return {"games": games, "refresh": TTL, "age": round(time.time() - st["t"]) if st["t"] else None}


@router.post("/bet/start")
def bet_start(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    try:
        eid, key, pick, seen = int(body.get("event_id")), str(body.get("market")), str(body.get("pick")), float(body.get("odds"))
    except Exception:
        raise HTTPException(400, "Неверные данные")
    if key not in ("map", "match") or pick not in ("home", "away"):
        raise HTTPException(400, "Неверные данные")
    amount = core.check_amount(body.get("amount"), MIN_BET, MAX_BET)
    g = refresh()["games"].get(eid)
    if not g:
        raise HTTPException(409, "Live-ставки на этот матч сейчас недоступны")
    m = _market_of(g, key)
    if not m:
        raise HTTPException(400, "Рынок недоступен")
    if not m["open"]:
        raise HTTPException(409, f"Рынок закрыт: {m['reason']}")
    if m["odds"][pick] < seen - 0.004:
        return {"ok": False, "changed": True, "odds": m["odds"][pick]}
    with db() as conn:
        bal = core.balance_of(conn, uid)
    if bal < amount:
        raise HTTPException(400, "Недостаточно PTS")
    token = secrets.token_urlsafe(12)
    with _plock:
        for t in [t for t, p in _pending.items() if p["uid"] == uid or time.time() - p["t"] > CONFIRM_WINDOW * 2]:
            _pending.pop(t, None)
        _pending[token] = {"uid": uid, "eid": eid, "market": key, "pick": pick, "odds": max(seen, m["odds"][pick]),
                           "amount": amount, "map_no": g["map_no"], "t": time.time()}
    return {"ok": True, "token": token, "wait": DELAY}


@router.post("/bet/confirm")
def bet_confirm(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    token = str(body.get("token") or "")
    with _plock:
        p = _pending.get(token)
        if not p or p["uid"] != uid:
            raise HTTPException(409, "Заявка не найдена — сделайте ставку ещё раз")
        age = time.time() - p["t"]
        if age < DELAY - 0.3:
            return {"ok": False, "wait": round(DELAY - age, 1)}
        _pending.pop(token, None)
    if age > CONFIRM_WINDOW:
        raise HTTPException(409, "Время подтверждения вышло — сделайте ставку ещё раз")
    g = fresh(p["eid"])
    if not g:
        raise HTTPException(409, "Live-ставки на этот матч сейчас недоступны")
    if p["market"] == "map" and g["map_no"] != p["map_no"]:
        raise HTTPException(409, f"Карта {p['map_no']} уже закончилась — сделайте ставку ещё раз")
    m = _market_of(g, p["market"])
    if not m or not m["open"]:
        raise HTTPException(409, f"Рынок закрыт: {(m or {}).get('reason') or 'недоступен'}")
    odds = m["odds"][p["pick"]]
    if odds < p["odds"] - 0.004:
        return {"ok": False, "changed": True, "odds": odds, "was": p["odds"]}
    team = g[p["pick"]]["name"]
    what = f"карта {g['map_no']}" if p["market"] == "map" else "матч"
    label = f"{team} — победа ({what})"
    rounds = g["rounds"] or [None, None]
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.adjust(conn, uid, -p["amount"], "bet", f"Live-ставка CS2: {g['title']} — {label} (кф {odds:.2f})", ref=f"event:{g['event_id']}")
        stamp = now_iso()
        conn.execute(
            """INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, best_of, maps_home, maps_away,
               rounds_home, rounds_away, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, g["event_id"], p["market"], p["pick"], team, label, g["map_no"], g["best_of"] or 0, g["maps"][0], g["maps"][1],
             rounds[0], rounds[1], p["amount"], odds, stamp),
        )
        # lastrowid на Turso ненадёжен — читаем id обратно
        row = conn.execute("SELECT id FROM cs_live_bets WHERE user_id=? AND event_id=? AND created_at=? ORDER BY id DESC LIMIT 1",
                           (uid, g["event_id"], stamp)).fetchone()
        bid = row[0] if row else None
        core.on_wager(conn, uid, p["amount"], "match")
        core.quest_event(conn, uid, "match_bet", 1)
        bal = core.balance_of(conn, uid)
    return {"ok": True, "id": bid, "odds": odds, "label": label, "amount": p["amount"], "potential": core.pay(p["amount"], odds),
            "balance": bal, "unlocked": core.pop_unlocked()}


@router.get("/mybets")
def my_bets(request: Request, event_id: int = 0):
    uid = int(auth(request)["id"])
    with db() as conn:
        if event_id:
            rows = all_(conn, f"SELECT {COLS} FROM cs_live_bets WHERE user_id=? AND event_id=? ORDER BY id DESC LIMIT 30", (uid, int(event_id)))
        else:
            rows = all_(conn, f"SELECT {COLS} FROM cs_live_bets WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,))
    out = []
    for r in rows:
        b = dict(zip(KEYS, r))
        b["potential"] = core.pay(b["amount"], b["odds"])
        out.append(b)
    return {"bets": out}


# ------------------------------- расчёт -------------------------------
def _age(b, now):
    try:
        return (now - datetime.fromisoformat(b["created_at"])).total_seconds()
    except (TypeError, ValueError):
        return 0


def panda_maps(ext_id):
    """{номер карты: 'home'/'away'} по PandaScore (первый соперник в матче = хозяин ленты), None — нет данных."""
    from . import feed
    if not feed.PANDA_TOKEN or not str(ext_id or "").startswith("ps:"):
        return None
    m = feed._panda(f"/matches/{str(ext_id).rsplit(':', 1)[-1]}")
    opp = [o["opponent"]["id"] for o in m.get("opponents", []) if o.get("opponent")]
    if len(opp) != 2:
        return None
    out = {}
    for gm in m.get("games") or []:
        w = (gm.get("winner") or {}).get("id")
        if gm.get("status") == "finished" and w in opp and gm.get("position"):
            out[int(gm["position"])] = "home" if w == opp[0] else "away"
    return out


def _map_result(b, ev, res_map, now):
    side = res_map.get((b["event_id"], b["map_no"]))
    if not side:
        pm = _panda_games.get(b["event_id"]) or {}
        side = pm.get(b["map_no"])
    if not side and ev and ev.get("ext") and time.time() - _panda_tried.get(b["event_id"], 0) >= PANDA_RETRY \
            and (ev["status"] == "settled" or _age(b, now) > 1800):
        _panda_tried[b["event_id"]] = time.time()
        try:
            pm = panda_maps(ev["ext"])
        except Exception as e:
            log.warning("cslive panda %s: %s", ev["ext"], e)
            pm = None
        if pm:
            _panda_games[b["event_id"]] = pm
            side = pm.get(b["map_no"])
    if side:
        return "won" if side == b["pick"] else "lost"
    if ev and ev["status"] == "settled" and ev["result"] not in ("1", "2") and _age(b, now) > 3600:
        return "refund"                       # матч отменён, карту не нашли
    if _age(b, now) > REFUND_AFTER:
        return "refund"
    return None


def _match_result(b, ev, now):
    if not ev:
        return "refund" if _age(b, now) > 48 * 3600 else None
    if ev["status"] != "settled":
        return None
    if ev["result"] in ("1", "2"):
        return "won" if (b["pick"] == "home") == (ev["result"] == "1") else "lost"
    return "refund"


def settle(limit=300):
    """Фоновая сверка: рассчитать live-ставки CS2. Чтение отдельно, сеть вне базы, каждая запись — короткая."""
    with db() as conn:
        rows = [dict(zip(KEYS, r)) for r in all_(conn, f"SELECT {COLS} FROM cs_live_bets WHERE status='pending' ORDER BY id LIMIT ?", (limit,))]
        if not rows:
            return 0
        evs = {}
        for eid in {b["event_id"] for b in rows}:
            e = one(conn, "SELECT e.id, e.title, e.status, e.result, f.ext_id FROM events e LEFT JOIN feed_events f ON f.event_id=e.id WHERE e.id=?", (eid,))
            if e:
                evs[eid] = {"id": e[0], "title": e[1], "status": e[2], "result": e[3], "ext": e[4]}
    if any(b["market"] == "map" and (evs.get(b["event_id"]) or {}).get("status") != "settled" for b in rows):
        try:
            refresh()                         # идёт матч со ставками на карту — следим за счётом карт в линии
        except Exception as e:
            log.warning("cslive refresh in settle: %s", e)
    with db() as conn:
        marks = ",".join("?" * len(evs)) or "0"
        res_map = {(r[0], r[1]): r[2] for r in all_(conn, f"SELECT event_id, map_no, winner FROM cs_map_results WHERE event_id IN ({marks})",
                                                     tuple(evs))} if evs else {}
    now = datetime.now(timezone.utc)
    n, notes = 0, []
    for b in rows:
        ev = evs.get(b["event_id"])
        res = _map_result(b, ev, res_map, now) if b["market"] == "map" else _match_result(b, ev, now)
        if not res:
            continue
        pay = core.pay(b["amount"], b["odds"]) if res == "won" else b["amount"] if res == "refund" else 0
        title = (ev or {}).get("title") or "CS2"
        with user_lock(int(b["user_id"])), db() as conn:
            cur = conn.execute("UPDATE cs_live_bets SET status=?, payout=?, settled_at=? WHERE id=? AND status='pending'",
                               (res, pay, now_iso(), b["id"]))
            if core.changed(cur, conn) != 1:
                continue
            if res == "won":
                core.adjust(conn, b["user_id"], pay, "win", f"Выигрыш live-ставки CS2: {title} — {b['label']}", ref=f"clb:{b['id']}")
                notes.append((int(b["user_id"]), f"🔴 <b>Live-ставка CS2 сыграла!</b>\n{title}\n{b['label']} · кф {b['odds']:.2f}\n"
                                                 f"+<b>{money(pay)} PTS</b> на балансе"))
            elif res == "refund":
                core.adjust(conn, b["user_id"], pay, "refund", f"Возврат live-ставки CS2: {title} — {b['label']}", ref=f"clb:{b['id']}")
            n += 1
    if notes:
        try:
            with db() as conn:
                core.notify_many(conn, notes)
        except Exception as e:
            log.warning("cslive notify: %s", e)
    return n


# ------------------------------- сверка карт с PandaScore -------------------------------
def panda_detail(ext_id):
    """Матч PandaScore подробно: {opponents: [{id, name}], status, winner: 'home'/'away'/None, bo, maps: {n: 'home'/'away'},
    games: [{n, status, winner}], complete: карты сходятся с итогом матча}. Первый соперник = хозяин ленты. None — не матч PandaScore."""
    from . import feed
    if not feed.PANDA_TOKEN or not str(ext_id or "").startswith("ps:"):
        return None
    m = feed._panda(f"/matches/{str(ext_id).rsplit(':', 1)[-1]}")
    opp = [o["opponent"] for o in m.get("opponents", []) if o.get("opponent")]
    ids = [o.get("id") for o in opp]
    side = lambda tid: ("home" if tid == ids[0] else "away") if len(ids) == 2 and tid in ids else None
    maps, games = {}, []
    for gm in sorted(m.get("games") or [], key=lambda g: g.get("position") or 0):
        w = side((gm.get("winner") or {}).get("id"))
        games.append({"n": gm.get("position"), "status": gm.get("status"), "winner": w})
        if gm.get("status") == "finished" and w and gm.get("position"):
            maps[int(gm["position"])] = w
    bo = int(m.get("number_of_games") or 0)
    winner = side(m.get("winner_id"))
    need = (bo + 1) // 2 if bo else 0
    won = {s: sum(1 for v in maps.values() if v == s) for s in ("home", "away")}
    complete = bool(m.get("status") == "finished" and winner and need and won[winner] == need and won["home" if winner == "away" else "away"] < need
                    and sorted(maps) == list(range(1, len(maps) + 1)))
    return {"opponents": [{"id": o.get("id"), "name": o.get("name")} for o in opp], "status": m.get("status"), "winner": winner,
            "bo": bo, "maps": maps, "games": games, "complete": complete}


def reconcile(limit=3):
    """После расчёта матча сверяем карты (по скачку счёта в линии Fonbet) с PandaScore.
    Ставка на карту ошибочно проиграна → доплачиваем выигрыш и пишем игроку; ошибочно выиграна → не списываем, пишем админу.
    PandaScore даёт данные, только если они сходятся с итогом матча (complete). Возвращает число исправленных ставок."""
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=CHECK_DAYS)).strftime(ISO)
    with db() as conn:
        rows = all_(conn, """SELECT DISTINCT b.event_id, f.ext_id, e.title, e.starts_at FROM cs_live_bets b JOIN events e ON e.id=b.event_id
                             LEFT JOIN feed_events f ON f.event_id=b.event_id
                             WHERE b.market='map' AND b.status IN ('won','lost') AND e.status='settled' AND e.starts_at>=?
                               AND b.event_id NOT IN (SELECT event_id FROM cs_map_checks) LIMIT ?""", (since, limit * 3))
    fixed, admin_notes, done = 0, [], 0
    for eid, ext, title, starts in rows:
        if done >= limit:
            break
        if time.time() - _panda_tried.get(("chk", eid), 0) < PANDA_RETRY:
            continue
        _panda_tried[("chk", eid)] = time.time()
        done += 1
        try:
            d = panda_detail(ext)
        except Exception as e:
            log.warning("cslive reconcile %s: %s", ext, e)
            continue
        try:
            age_h = (now - datetime.fromisoformat(starts)).total_seconds() / 3600
        except (TypeError, ValueError):
            age_h = 999
        if not d or not d["complete"]:
            if age_h > CHECK_GIVEUP_H:
                with db() as conn:
                    conn.execute("INSERT OR IGNORE INTO cs_map_checks (event_id, checked_at, status, note) VALUES (?,?,?,?)",
                                 (eid, now_iso(), "nodata", "PandaScore не дал карт" if d else "матч не из PandaScore"))
            continue
        f, wrong_won, notes = _apply_check(eid, title, d["maps"])
        fixed += f
        if f or wrong_won:
            admin_notes.append(f"🛠 <b>Сверка карт CS2</b>: {title}\nПо PandaScore: " +
                               ", ".join(f"к{n} — {'хозяин' if s == 'home' else 'гость'}" for n, s in sorted(d["maps"].items())) +
                               (f"\nДоплачено ошибочно проигранных: <b>{f}</b>" if f else "") +
                               (f"\n⚠️ Ошибочно выиграно (не списывали): {wrong_won}" if wrong_won else ""))
        if notes:
            try:
                with db() as conn:
                    core.notify_many(conn, notes)
            except Exception as e:
                log.warning("cslive reconcile notify: %s", e)
    if admin_notes and core.ctx.admin_ids:
        try:
            with db() as conn:
                core.notify_many(conn, [(a, n) for a in core.ctx.admin_ids for n in admin_notes])
        except Exception as e:
            log.warning("cslive reconcile admin: %s", e)
    return fixed


def _apply_check(eid, title, maps):
    """Исправить итоги карт и ставки на карты матча по картам PandaScore. → (доплачено ставок, ошибочно выиграно, уведомления)."""
    fixed, wrong_won, notes = 0, 0, []
    with db() as conn:
        for n, side in maps.items():
            row = one(conn, "SELECT winner FROM cs_map_results WHERE event_id=? AND map_no=?", (eid, n))
            if row and row[0] != side:
                conn.execute("UPDATE cs_map_results SET winner=?, source='pandascore-fix' WHERE event_id=? AND map_no=?", (side, eid, n))
            elif not row:
                conn.execute("INSERT OR IGNORE INTO cs_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)",
                             (eid, n, side, "pandascore", now_iso()))
        bets = [dict(zip(KEYS, r)) for r in all_(conn, f"SELECT {COLS} FROM cs_live_bets WHERE event_id=? AND market='map' AND status IN ('won','lost')", (eid,))]
    for b in bets:
        side = maps.get(int(b["map_no"]))
        if not side:
            continue
        should = "won" if side == b["pick"] else "lost"
        if should == b["status"]:
            continue
        if should == "lost":
            wrong_won += 1
            continue
        pay = core.pay(b["amount"], b["odds"])
        with user_lock(int(b["user_id"])), db() as conn:
            cur = conn.execute("UPDATE cs_live_bets SET status='won', payout=?, settled_at=? WHERE id=? AND status='lost'", (pay, now_iso(), b["id"]))
            if core.changed(cur, conn) != 1:
                continue
            core.adjust(conn, b["user_id"], pay, "win", f"Пересчёт live-ставки CS2 (сверка карт): {title} — {b['label']}", ref=f"clb:{b['id']}")
        fixed += 1
        notes.append((int(b["user_id"]), f"🛠 <b>Ставка пересчитана в твою пользу</b>\n{title}\n{b['label']} · кф {b['odds']:.2f}\n"
                                         f"Карту засчитали неверно — исправили по итогам матча: <b>+{money(pay)} PTS</b>"))
    with db() as conn:
        conn.execute("INSERT OR REPLACE INTO cs_map_checks (event_id, checked_at, status, fixed, note) VALUES (?,?,?,?,?)",
                     (eid, now_iso(), "fixed" if fixed or wrong_won else "ok", fixed, f"ошибочно выиграно: {wrong_won}" if wrong_won else None))
    return fixed, wrong_won, notes


def _reset_for_tests():
    _state.update(t=0.0, games={}, order=[], error=None)
    _events.update(t=0.0, rows=[])
    _map_no.clear()
    _prev.clear()
    _pend.clear()
    _pending.clear()
    _panda_tried.clear()
    _panda_games.clear()
