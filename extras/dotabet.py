"""
extras/dotabet.py — 📈 Live-ставки на матчи Dota 2 из ленты (экран «Dota 2 Live», extras/dotalive.py).

Рынки (только когда источник — Steam с полным скорбордом; на запасном OpenDota live-ставок нет):
  * «Победа на текущей карте» — кто выиграет идущую карту;
  * «Победа в матче (live)»   — кто выиграет всю серию (BO1/BO3/BO5).

Источник кэфов (DOTABET_SOURCE): по умолчанию «fonbet» — кэфы П1/П2 live-линии Fonbet (extras/fonodds.py) на матч и на
текущую карту: вероятности без маржи букмекера + наша маржа 8%. Рынок закрыт, если букмекер его приостановил/снял, линия
не отвечает дольше 20 с, матча нет в линии или у букмекера уже следующая карта (трансляция Steam отстала). Перед приёмом
ставки линия запрашивается заново. «auto» — Fonbet, а без его линии — модель ниже; «model» — только модель.

Модель (DOTABET_SOURCE=model/auto) пересчитывается на каждом обновлении Steam (~5 с, тот же кеш — новых запросов нет):
  вероятность карты = логистическая модель от силы команд по прематч-кэфам ленты, разницы в золоте (с поправкой на минуту),
  живых башен по ярусам, бараков (мега-крипы), убийств и Аегиса; вероятность матча = текущая карта + счёт серии + будущие
  карты по прематч-силе. Маржа 8%, кэфы округляются по шагам (меньше «дрожания»). Коэффициенты модели подобраны вручную.

ВАЖНО: задержка DotaTV на турнирах 5–15 минут, официальный стрим её не имеет — поэтому по умолчанию кэфы с линии
букмекера, а не модель. DOTABET_ENABLED=0 — закрыть все live-ставки; DOTABET_MAX_DELAY=120 — для модели закрывать матчи,
где Steam сообщает задержку больше 2 мин.

Приём ставки — в два шага с задержкой 5 с (DOTABET_DELAY): /bet/start запоминает кэф, /bet/confirm через 5 с проверяет
свежие данные: кэф тот же или выше → ставка принята по текущему кэфу; ниже → «Кэф изменился», нужно подтвердить заново.
Модель приостанавливает рынок на 15 с после резкого события (большой скачок золота, драка 3+ убийства, пал барак или T3/T4,
убит Рошан) и закрывается, когда исход почти решён (> 95%), обе башни трона пали, данные не обновлялись 30 с (пауза,
сбой) или карта закончилась. Максимум одной ставки — 10 000 000 PTS (DOTABET_MAX).

Расчёт — фоновая сверка wave1 раз в минуту (короткие записи):
  * матч — по результату события ленты (его и так рассчитывает extras/feed.py): «1»/«2», иначе возврат;
  * карта — (1) по следующей карте серии, увиденной в Steam (у кого прибавилась победа), (2) по итогу матча, если карта была
    решающей для проигравшего, (3) по OpenDota /api/matches/{id} (radiant_win), (4) не нашли за 24 ч — возврат.
"""
import logging
import math
import os
import secrets
import threading
import time
from datetime import datetime, timezone

import requests
from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, money, now_iso, one, touch_user, user_lock

log = logging.getLogger("mspbets.dotabet")
router = APIRouter(prefix="/api/v2/dotalive")

# Выключатель: данные Steam приходят с задержкой DotaTV, которую ставит организатор (на турнирах 5–15 минут), а официальная
# трансляция идёт почти без задержки — по такой модели зритель стрима может выигрывать наверняка. По решению владельца
# live-ставки пока открыты (DOTABET_ENABLED=0 — закрыть все). DOTABET_MAX_DELAY > 0 — закрывать матчи, где Steam сообщает
# задержку больше этого числа секунд (0 — не ограничивать, по умолчанию).
ENABLED = os.getenv("DOTABET_ENABLED", "1").strip().lower() in ("1", "true", "yes", "on")
MAX_DELAY = int(os.getenv("DOTABET_MAX_DELAY", "0") or 0)
# Источник кэфов: fonbet — только по live-линии Fonbet (extras/fonodds.py; нет линии — рынок закрыт), auto — Fonbet,
# а без его линии — своя модель по данным Steam, model — только своя модель (как было до подключения Fonbet).
SOURCE = (os.getenv("DOTABET_SOURCE") or "fonbet").strip().lower()
MAX_BET = int(os.getenv("DOTABET_MAX", "10000000"))
MIN_BET = 100
DELAY = float(os.getenv("DOTABET_DELAY", "5"))
CONFIRM_WINDOW = 30            # подтвердить нужно не позже чем через 30 с после старта
MARGIN = 1.08                  # сумма вероятностей с маржой 8%
CLOSE_P = 0.95                 # исход почти решён — рынок закрыт
STALE_S = 30                   # время игры не менялось столько секунд — пауза/сбой, рынок закрыт
SUSPEND_S = 15                 # приостановка после резкого события
REFUND_AFTER = 24 * 3600       # карту так и не удалось рассчитать — возврат
OD_MATCH = "https://api.opendota.com/api/matches/{}"
OD_RETRY = 180
AEGIS = 117                    # id предмета «Aegis of the Immortal»
TIER_W = {1: 0.06, 2: 0.10, 3: 0.18, 4: 0.25}   # вес живой башни по ярусу

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS dota_live_bets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, event_id INTEGER NOT NULL, match_id TEXT NOT NULL,
        market TEXT NOT NULL, pick TEXT NOT NULL, side TEXT NOT NULL, team TEXT NOT NULL, label TEXT NOT NULL,
        map_no INTEGER NOT NULL DEFAULT 1, best_of INTEGER NOT NULL DEFAULT 3, wins_home INTEGER NOT NULL DEFAULT 0,
        wins_away INTEGER NOT NULL DEFAULT 0, game_time INTEGER NOT NULL DEFAULT 0, amount INTEGER NOT NULL, odds REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', payout INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, settled_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_dlb_status ON dota_live_bets(status, market)",
    "CREATE INDEX IF NOT EXISTS idx_dlb_user ON dota_live_bets(user_id, event_id)",
    # победитель карты по счёту карт в live-линии букмекера (без задержки DotaTV): winner — home / away ленты
    """CREATE TABLE IF NOT EXISTS dota_map_results (
        event_id INTEGER NOT NULL, map_no INTEGER NOT NULL, winner TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (event_id, map_no))""",
]
COLS = ("id, user_id, event_id, match_id, market, pick, side, team, label, map_no, best_of, wins_home, wins_away, game_time, "
        "amount, odds, status, payout, created_at, settled_at")
KEYS = [c.strip() for c in COLS.split(",")]

_mem = {}          # match_id → прошлый снимок {lead, kills, rax, towers, rosh, time, tchange, susp, why}
_evs = {}          # match_id → (событие ленты, swap) — пересчёт кэфов по свежей линии перед подтверждением
_pending = {}      # token → заявка на ставку (ждёт подтверждения через DELAY секунд)
_plock = threading.Lock()
_od_tried = {}     # match_id → когда последний раз спрашивали OpenDota
_od_side = {}      # match_id → 'r' / 'd': кто выиграл карту по OpenDota
_fon_series = {}   # событие ленты → (карты хозяина, карты гостя) — последний счёт карт в линии букмекера
FRESH_S = 30       # расчёт: данные Dota 2 Live старше — освежить (если на экране никто не смотрит, кеш не обновляется)


# ------------------------------- модель -------------------------------
def sig(z):
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def logit(p):
    p = min(0.999, max(0.001, p))
    return math.log(p / (1 - p))


def series_p(need_a, need_b, p):
    """Вероятность, что команда A первой наберёт need_a побед раньше, чем B — need_b (каждая карта A с вероятностью p)."""
    if need_a <= 0:
        return 1.0
    if need_b <= 0:
        return 0.0
    memo = {}

    def f(a, b):
        if a <= 0:
            return 1.0
        if b <= 0:
            return 0.0
        if (a, b) not in memo:
            memo[(a, b)] = p * f(a - 1, b) + (1 - p) * f(a, b - 1)
        return memo[(a, b)]
    return f(need_a, need_b)


def map_p_from_match(p_match, best_of):
    """Сила на одну карту по вероятности выиграть матч (обратная к series_p, бисекция)."""
    need = (best_of + 1) // 2
    if need <= 1:
        return p_match
    lo, hi = 0.001, 0.999
    for _ in range(40):
        mid = (lo + hi) / 2
        if series_p(need, need, mid) < p_match:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def prematch_p(o1, o2):
    """Вероятность победы хозяина (первая команда в названии) по прематч-кэфам ленты, без маржи."""
    try:
        a, b = 1 / float(o1), 1 / float(o2)
        return min(0.9, max(0.1, a / (a + b)))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.5


def _bits(mask, n):
    return [bool((int(mask) >> i) & 1) for i in range(n)]


def tower_score(mask):
    """Сумма весов живых башен (11 бит Steam tower_state)."""
    if mask is None:
        return 0.0
    alive = _bits(mask, 11)
    tiers = [1, 2, 3, 1, 2, 3, 1, 2, 3, 4, 4]
    return sum(TIER_W[t] for t, a in zip(tiers, alive) if a)


def has_aegis(side):
    return any(AEGIS in (p.get("items") or []) for p in side.get("players") or [])


def map_logit(g, base_r):
    """Логит победы Radiant на текущей карте."""
    t = max(0, int(g.get("time") or 0))
    m = t / 60
    z = base_r * (1 - 0.5 * min(1.0, t / 2400)) + 0.08   # сила по прематчу (к поздней игре весит меньше) + сторона Radiant
    if t <= 0:
        return z
    r, d = g["radiant"], g["dire"]
    z += (g.get("lead") or 0) / (4000 + 150 * m)
    z += 1.0 * (tower_score(r.get("tower_mask")) - tower_score(d.get("tower_mask")))
    if r.get("barracks") is not None and d.get("barracks") is not None:
        z += 0.30 * (r["barracks"] - d["barracks"])
        z += (-1.2 if r["barracks"] == 0 else 0) + (1.2 if d["barracks"] == 0 else 0)   # мега-крипы
    z += 0.015 * ((r.get("score") or 0) - (d.get("score") or 0))
    if has_aegis(r):
        z += 0.4
    if has_aegis(d):
        z -= 0.4
    return max(-6.0, min(6.0, z))


def qodds(p):
    """Кэф с маржой, округлённый по шагам: до 2 — 0.02, до 3 — 0.05, до 5 — 0.1, дальше 0.25."""
    o = 1 / max(1e-6, p * MARGIN)
    step = 0.02 if o < 2 else 0.05 if o < 3 else 0.1 if o < 5 else 0.25
    o = math.floor(o / step + 1e-9) * step
    return round(min(30.0, max(1.02, o)), 2)


def _t4_dead(side):
    m = side.get("tower_mask")
    return m is not None and not ((int(m) >> 9) & 1) and not ((int(m) >> 10) & 1)


def observe(g, now=None):
    """Запомнить снимок игры и решить, не приостановить ли приём (резкое событие с прошлого обновления)."""
    now = now or time.time()
    r, d = g["radiant"], g["dire"]
    cur = {"lead": g.get("lead") or 0, "kills": (r.get("score") or 0) + (d.get("score") or 0),
           "rax": (r.get("barracks"), d.get("barracks")), "rosh": (g.get("roshan") or 0) > 0,
           "hi": ((r.get("tower_mask") or 0) & 0x7E4, (d.get("tower_mask") or 0) & 0x7E4),  # T3 и T4
           "time": g.get("time") or 0}
    prev = _mem.get(g["id"])
    if prev is None:
        cur.update(tchange=now, susp=0.0, why=None)
    else:
        why = None
        if abs(cur["lead"] - prev["lead"]) >= 2500:
            why = "резкий скачок золота"
        elif cur["kills"] - prev["kills"] >= 3:
            why = "идёт драка"
        elif cur["rax"] != prev["rax"]:
            why = "пал барак"
        elif cur["hi"] != prev["hi"]:
            why = "пала башня T3/T4"
        elif cur["rosh"] and not prev["rosh"]:
            why = "убит Рошан"
        cur["tchange"] = now if cur["time"] != prev["time"] else prev["tchange"]
        cur["susp"], cur["why"] = (now + SUSPEND_S, why) if why else (prev["susp"], prev["why"])
    _mem[g["id"]] = cur
    return cur


def forget(keep_ids):
    for mid in [m for m in _mem if m not in keep_ids]:
        _mem.pop(mid, None)
    for mid in [m for m in _evs if m not in keep_ids]:
        _evs.pop(mid, None)


def price(g, ev, swap, now=None):
    """Live-рынки игры. ev — событие ленты (odds_1/odds_2 хозяина/гостя), swap — хозяин играет за Dire.
    Возвращает {open, reason, suspended, markets: [...]} — кэфы для Radiant ('r') и Dire ('d')."""
    now = now or time.time()
    st = _mem.get(g["id"]) or observe(g, now)
    bo = g.get("best_of") or 3
    need = (bo + 1) // 2
    p_home = prematch_p(ev.get("odds_1"), ev.get("odds_2"))
    pm_home = map_p_from_match(p_home, bo)
    pf_r = 1 - pm_home if swap else pm_home                  # сила Radiant-команды на одну карту (без стороны)
    base_r = logit(pf_r)
    p_map = sig(map_logit(g, base_r))
    wr, wd = g["radiant"].get("series_wins") or 0, g["dire"].get("series_wins") or 0
    p_match = None
    if bo > 1 and wr < need and wd < need:
        p_match = p_map * series_p(need - wr - 1, need - wd, pf_r) + (1 - p_map) * series_p(need - wr, need - wd - 1, pf_r)

    _evs[g["id"]] = (ev, swap)
    if SOURCE in ("fonbet", "auto"):
        from . import fonodds, fononline
        if fononline.ENABLED:                     # линия Fonbet отключена — сразу на модель (auto-поведение)
            q = fonodds.quote(ev.get("id"), wr + wd + 1, now)
            track_fon_series(ev.get("id"), q)
            if q["status"] == "ok" or SOURCE == "fonbet":
                return _price_fonbet(g, q, swap, bo, need, wr, wd)

    reason = None
    delay = int(g.get("delay") or 0)
    if not ENABLED:
        reason = "Live-ставки временно закрыты: данные отстают от трансляции"
    elif g.get("source") != "steam" or not g.get("detailed"):
        reason = "Live-ставки — только при полных данных Steam"
    elif MAX_DELAY > 0 and delay > MAX_DELAY:
        reason = f"Данные отстают от трансляции на {round(delay / 60)} мин — live-ставки закрыты"
    elif g.get("time", 0) > 0 and now - st["tchange"] > STALE_S:
        reason = "Пауза в игре или данные не обновляются"
    elif _t4_dead(g["radiant"]) or _t4_dead(g["dire"]):
        reason = "Атакуют трон — исход решается"
    elif wr >= need or wd >= need:
        reason = "Серия уже решена"
    suspended = bool(not reason and st["susp"] > now)

    def mk(key, title, p):
        closed = reason or (p is not None and max(p, 1 - p) > CLOSE_P and "Исход почти решён")
        return {"key": key, "title": title, "open": not closed, "reason": closed or None,
                "p": round(p, 4) if p is not None else None,
                "odds": {"r": qodds(p), "d": qodds(1 - p)} if p is not None and not closed else None}

    markets = [mk("map", f"Победа на карте {wr + wd + 1}", p_map)]
    if p_match is not None:
        markets.append(mk("match", f"Победа в матче (BO{bo}, live)", p_match))
    return {"open": not reason, "reason": reason, "suspended": suspended,
            "susp_left": max(0, round(st["susp"] - now)) if suspended else 0, "why": st["why"] if suspended else None,
            "markets": markets, "max": MAX_BET, "min": MIN_BET, "delay": DELAY,
            "map_no": wr + wd + 1, "best_of": bo, "swap": swap, "source": "model"}


FON_REASON = {"searching": "Ищем этот матч в live-линии букмекера…",
              "absent": "Букмекер не ведёт live по этому матчу — ставки закрыты",
              "offline": "Нет связи с линией букмекера — ставки закрыты"}


def _price_fonbet(g, q, swap, bo, need, wr, wd):
    """Рынки по кэфам Fonbet: вероятность — из П1/П2 без маржи букмекера, наш кэф — с нашей маржой 8% (qodds).
    Приостановка/снятие рынка у букмекера — рынок закрыт у нас. Карта Steam (с задержкой) должна совпадать с картой
    букмекера: иначе трансляция уже ушла вперёд и рынок «на карту N» закрыт."""
    map_no = wr + wd + 1
    reason = None
    if not ENABLED:
        reason = "Live-ставки временно закрыты"
    elif q["status"] != "ok":
        reason = FON_REASON.get(q["status"], "Нет кэфов букмекера")
    elif g.get("source") != "steam" or not g.get("detailed"):
        reason = "Live-ставки — только при полных данных Steam"
    elif wr >= need or wd >= need:
        reason = "Серия уже решена"
    r_is_t1 = q.get("swap") == swap   # обе отметки — «первая команда/Radiant — это гость ленты»

    def mk(key, title, quote, extra=None):
        p = None
        closed = reason or extra
        if not closed and not quote:
            closed = "Букмекер снял рынок"
        if quote:
            o_r, o_d = (quote[0], quote[1]) if r_is_t1 else (quote[1], quote[0])
            p = (1 / o_r) / (1 / o_r + 1 / o_d)
            if not closed and quote[2]:
                closed = "⏸ Приостановлено у букмекера — ждём"
            if not closed and max(p, 1 - p) > CLOSE_P:
                closed = "Исход почти решён"
        return {"key": key, "title": title, "open": not closed, "reason": closed or None,
                "p": round(p, 4) if p is not None else None,
                "odds": {"r": qodds(p), "d": qodds(1 - p)} if p is not None and not closed else None}

    lag = None
    if q.get("series") and sum(q["series"]) + 1 != map_no:
        lag = f"Трансляция отстаёт: у букмекера уже карта {sum(q['series']) + 1}"
    map_q = q.get("map")
    if map_q is None and bo == 1 and map_no == 1:
        map_q = q.get("match")     # BO1: у Fonbet нет события «1-я карта» — победа на карте = победа в матче (П1/П2)
    markets = [mk("map", f"Победа на карте {map_no}", map_q, lag)]
    if bo > 1 and wr < need and wd < need:
        markets.append(mk("match", f"Победа в матче (BO{bo}, live)", q.get("match")))
    return {"open": not reason, "reason": reason, "suspended": False, "susp_left": 0, "why": None,
            "markets": markets, "max": MAX_BET, "min": MIN_BET, "delay": DELAY,
            "map_no": map_no, "best_of": bo, "swap": swap, "source": "fonbet", "fon_age": q.get("age"),
            "fon_pv": q.get("pv"), "fon_chg": q.get("chg"), "fon_bust": q.get("bust"),
            "fon_status": q.get("status"), "fon_err": q.get("err"), "fon_last_ok": q.get("last_ok")}


# ------------------------------- приём ставки -------------------------------
def _live_game(mid):
    """Текущая игра из кеша dotalive (тот же кеш, что у экрана: Steam не дёргаем чаще раза в 5 с)."""
    from . import dotalive
    st = dotalive.refresh()
    g = st["games"].get(str(mid))
    if not g or not g.get("live"):
        return None, None
    return g, g["live"]


def _fresh_fonbet(g):
    from . import dotalive, fonodds
    ev, swap = _evs.get(g["id"], (None, None))
    if not ev:
        return None
    wr, wd = g["radiant"].get("series_wins") or 0, g["dire"].get("series_wins") or 0
    fonodds.update(dotalive._cached_events(), [(ev["id"], wr + wd + 1)], force=True)
    g["live"] = price(g, ev, swap)   # и в общий кеш: экран и следующая заявка видят тот же свежий кэф
    return g["live"]


def _market(live, key):
    for m in live["markets"]:
        if m["key"] == key:
            return m
    return None


def _check_open(live, key):
    m = _market(live, key)
    if not m:
        raise HTTPException(400, "Рынок недоступен")
    if live["suspended"]:
        raise HTTPException(409, f"Приём приостановлен: {live['why'] or 'резкое событие'} — подождите несколько секунд")
    if not m["open"]:
        raise HTTPException(409, f"Рынок закрыт: {m['reason']}")
    return m


@router.post("/bet/start")
def bet_start(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    try:
        mid, key, pick, seen = str(body.get("mid"))[:32], str(body.get("market")), str(body.get("pick")), float(body.get("odds"))
    except Exception:
        raise HTTPException(400, "Неверные данные")
    if key not in ("map", "match") or pick not in ("r", "d"):
        raise HTTPException(400, "Неверные данные")
    amount = core.check_amount(body.get("amount"), MIN_BET, MAX_BET)
    g, live = _live_game(mid)
    if not g:
        raise HTTPException(409, "Live-ставки на этот матч сейчас недоступны")
    m = _check_open(live, key)
    if abs(m["odds"][pick] - seen) > 0.004 and m["odds"][pick] < seen:
        return {"ok": False, "changed": True, "odds": m["odds"][pick]}
    with db() as conn:
        bal = core.balance_of(conn, uid)
    if bal < amount:
        raise HTTPException(400, "Недостаточно PTS")
    token = secrets.token_urlsafe(12)
    with _plock:
        for t in [t for t, p in _pending.items() if p["uid"] == uid or time.time() - p["t"] > CONFIRM_WINDOW * 2]:
            _pending.pop(t, None)   # одна заявка на игрока: новая заменяет прежнюю
        _pending[token] = {"uid": uid, "mid": mid, "market": key, "pick": pick, "odds": max(seen, m["odds"][pick]),
                           "amount": amount, "t": time.time()}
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
    g, live = _live_game(p["mid"])
    if not g:
        raise HTTPException(409, "Live-ставки на этот матч сейчас недоступны")
    if live.get("source") == "fonbet":   # перед приёмом — свежий снимок линии букмекера, а не кеш до 5 с
        live = _fresh_fonbet(g) or live
    m = _check_open(live, p["market"])
    odds = m["odds"][p["pick"]]
    if odds < p["odds"] - 0.004:
        return {"ok": False, "changed": True, "odds": odds, "was": p["odds"]}
    ev = g["event"]
    side = g["radiant"] if p["pick"] == "r" else g["dire"]
    team = side.get("name") or ("Radiant" if p["pick"] == "r" else "Dire")
    swap = live["swap"]
    is_home = (p["pick"] == "r") != swap
    wins_home = g["dire"]["series_wins"] if swap else g["radiant"]["series_wins"]
    wins_away = g["radiant"]["series_wins"] if swap else g["dire"]["series_wins"]
    what = f"карта {live['map_no']}" if p["market"] == "map" else "матч"
    label = f"{team} — победа ({what})"
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.check_self_ban(conn, uid)
        core.adjust(conn, uid, -p["amount"], "bet", f"Live-ставка Dota 2: {ev['title']} — {label} (кф {odds:.2f})", ref=f"event:{ev['id']}")
        bid = conn.execute(
            """INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, best_of, wins_home,
               wins_away, game_time, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, ev["id"], g["id"], p["market"], "home" if is_home else "away", p["pick"], team, label, live["map_no"],
             live["best_of"], wins_home, wins_away, int(g.get("time") or 0), p["amount"], odds, now_iso()),
        ).lastrowid
        core.on_wager(conn, uid, p["amount"], "match")
        core.quest_event(conn, uid, "match_bet", 1)
        bal = core.balance_of(conn, uid)
    return {"ok": True, "id": bid, "odds": odds, "label": label, "amount": p["amount"], "potential": core.pay(p["amount"], odds),
            "balance": bal, "unlocked": core.pop_unlocked()}


def _view(b):
    b = dict(b)
    b["potential"] = core.pay(b["amount"], b["odds"])
    return b


@router.get("/mybets")
def my_bets(request: Request, event_id: int = 0):
    """Мои live-ставки (на событие или последние 20)."""
    uid = int(auth(request)["id"])
    with db() as conn:
        if event_id:
            rows = all_(conn, f"SELECT {COLS} FROM dota_live_bets WHERE user_id=? AND event_id=? ORDER BY id DESC LIMIT 30", (uid, int(event_id)))
        else:
            rows = all_(conn, f"SELECT {COLS} FROM dota_live_bets WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,))
    return {"bets": [_view(dict(zip(KEYS, r))) for r in rows]}


# ------------------------------- расчёт -------------------------------
def track_fon_series(eid, q):
    """Счёт карт в линии вырос ровно на одну у одной команды → она выиграла эту карту (пишем в dota_map_results).
    Линия букмекера идёт без задержки DotaTV, поэтому карта рассчитывается сразу после её окончания, а не когда
    в Steam появится следующая карта серии (перерыв + задержка трансляции — 10–20 мин; у последней карты — никогда)."""
    if not eid or not q or q.get("status") != "ok" or not q.get("series"):
        return None
    from .cslive import _map_winner
    s1, s2 = q["series"]
    cur = (s2, s1) if q.get("swap") else (s1, s2)           # (хозяин ленты, гость ленты)
    prev = _fon_series.get(eid)
    _fon_series[eid] = cur
    w = _map_winner(prev, cur)
    if not w:
        return None
    try:
        with db() as conn:
            conn.execute("INSERT OR IGNORE INTO dota_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)",
                         (eid, w[0], w[1], "fonbet", now_iso()))
        log.info("dotabet: карта %s матча %s — победа %s (счёт карт в линии %s → %s)", w[0], eid, w[1], prev, cur)
    except Exception as e:
        log.warning("dotabet map result: %s", e)
    return w


def od_map_winner(match_id):
    """'r' / 'd' — кто выиграл карту по OpenDota, None — ещё нет данных."""
    r = requests.get(OD_MATCH.format(int(match_id)), timeout=12, headers={"User-Agent": "MSPBETS/1.0"})
    if r.status_code != 200:
        return None
    rw = (r.json() or {}).get("radiant_win")
    return None if rw is None else ("r" if rw else "d")


def _age(b, now):
    try:
        return (now - datetime.fromisoformat(b["created_at"])).total_seconds()
    except (TypeError, ValueError):
        return 0


def _map_result(b, ev, now, live_ids, map_wins, res_map=None):
    """'won' / 'lost' / 'refund' / None (пока неизвестно) для ставки на карту."""
    from . import dotalive
    fw = (res_map or {}).get((b["event_id"], int(b["map_no"])))
    if fw in ("home", "away"):                 # (0) счёт карт в линии букмекера — сразу после окончания карты
        return "won" if fw == b["pick"] else "lost"
    w = map_wins.get(b["match_id"])           # (1) следующая карта серии в Steam: у кого прибавилась победа
    if w:
        return "won" if dotalive.same_team(w, b["team"]) else "lost"
    if ev and ev["status"] == "settled":      # (2) карта была решающей для проигравшего матч → её выиграл победитель матча
        if ev["result"] in ("1", "2"):
            need = (int(b["best_of"]) + 1) // 2
            win_home = ev["result"] == "1"
            loser_wins = b["wins_away"] if win_home else b["wins_home"]
            if need <= 1 or loser_wins == need - 1:
                return "won" if (b["pick"] == "home") == win_home else "lost"
        elif ev["result"] in ("void", "X"):
            pass                              # матч отменён — карту всё равно попробуем по OpenDota
    if b["match_id"] in _od_side:
        return "won" if _od_side[b["match_id"]] == b["side"] else "lost"
    if b["match_id"] not in live_ids and _age(b, now) > 300:   # (3) карта ушла из эфира — спросим OpenDota
        last = _od_tried.get(b["match_id"], 0)
        if time.time() - last >= OD_RETRY:
            _od_tried[b["match_id"]] = time.time()
            try:
                side = od_map_winner(b["match_id"])
            except Exception as e:
                log.warning("OpenDota match %s: %s", b["match_id"], e)
                side = None
            if side:
                _od_side[b["match_id"]] = side
                return "won" if side == b["side"] else "lost"
    if _age(b, now) > REFUND_AFTER:           # (4) так и не нашли — возврат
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
    """Фоновая сверка: рассчитать live-ставки. Чтение отдельно, сеть вне базы, каждая запись — короткая."""
    from . import dotalive
    with db() as conn:
        rows = [dict(zip(KEYS, r)) for r in all_(conn, f"SELECT {COLS} FROM dota_live_bets WHERE status='pending' ORDER BY id LIMIT ?", (limit,))]
        evs = {}
        for eid in {b["event_id"] for b in rows}:
            e = one(conn, "SELECT id, title, status, result FROM events WHERE id=?", (eid,))
            if e:
                evs[eid] = {"id": e[0], "title": e[1], "status": e[2], "result": e[3]}
    if not rows:
        return 0
    # Идёт карта со ставками, а Dota 2 Live никто не открывал — кеш устарел: без этого не видно ни счёта карт
    # в линии, ни следующей карты в Steam, а «живой» список игр застывает (и до OpenDota очередь не доходит).
    need = {(b["event_id"], int(b["map_no"])) for b in rows
            if b["market"] == "map" and (evs.get(b["event_id"]) or {}).get("status") != "settled"}
    if need and time.time() - (dotalive._state.get("t") or 0) > FRESH_S:
        try:
            dotalive.refresh()
        except Exception as e:
            log.warning("dotabet refresh in settle: %s", e)
    if need and SOURCE != "model":   # счёт карт в линии — и когда игра уже ушла из Steam (маленькая задержка DotaTV)
        try:
            from . import fonodds
            fonodds.update(dotalive._cached_events(), sorted(need))
            for eid, n in sorted(need):
                track_fon_series(eid, fonodds.quote(eid, n))
        except Exception as e:
            log.warning("dotabet fonbet in settle: %s", e)
    with db() as conn:
        marks = ",".join("?" * len(evs)) or "0"
        res_map = {(r[0], r[1]): r[2] for r in all_(conn, f"SELECT event_id, map_no, winner FROM dota_map_results WHERE event_id IN ({marks})",
                                                     tuple(evs))} if evs else {}
    now = datetime.now(timezone.utc)
    live_ids = set(dotalive._state["games"])
    map_wins = dotalive.map_winners()
    n, notes = 0, []
    for b in rows:
        ev = evs.get(b["event_id"])
        res = _map_result(b, ev, now, live_ids, map_wins, res_map) if b["market"] == "map" else _match_result(b, ev, now)
        if not res:
            continue
        pay = core.pay(b["amount"], b["odds"]) if res == "won" else b["amount"] if res == "refund" else 0
        title = (ev or {}).get("title") or "Dota 2"
        with user_lock(int(b["user_id"])), db() as conn:
            cur = conn.execute("UPDATE dota_live_bets SET status=?, payout=?, settled_at=? WHERE id=? AND status='pending'",
                               (res, pay, now_iso(), b["id"]))
            if core.changed(cur, conn) != 1:
                continue
            if res == "won":
                core.adjust(conn, b["user_id"], pay, "win", f"Выигрыш live-ставки: {title} — {b['label']}", ref=f"dlb:{b['id']}")
                notes.append((int(b["user_id"]), f"📈 <b>Live-ставка сыграла!</b>\n{title}\n{b['label']} · кф {b['odds']:.2f}\n"
                                                 f"+<b>{money(pay)} PTS</b> на балансе"))
            elif res == "refund":
                core.adjust(conn, b["user_id"], pay, "refund", f"Возврат live-ставки: {title} — {b['label']}", ref=f"dlb:{b['id']}")
            n += 1
    if notes:
        try:
            with db() as conn:
                core.notify_many(conn, notes)
        except Exception as e:
            log.warning("dotabet notify: %s", e)
    return n


def _reset_for_tests():
    _fon_series.clear()
    _evs.clear()
    _mem.clear()
    _pending.clear()
    _od_tried.clear()
    _od_side.clear()
