"""
extras/vfoot.py — 📺 «Виртуальный футбол»: мгновенный матч реальных клубов с текстовой трансляцией.

  * Каждые 3 минуты — новый тур из 6 матчей (3 РПЛ + 3 еврокубки). Пары тура одинаковы для всех и считаются
    из номера тура (без записей в базу). Ставить можно на текущий тур и предыдущий (запас на открытый экран).
  * Сила клуба: атака и оборона. Ожидаемые голы: λ_дом = 1,30 · атака_дом · оборона_гостей · 1,10,
    λ_гости = 1,30 · атака_гостей · оборона_дом. Голы — распределение Пуассона.
  * Коэффициенты считаются ТОЧНО из той же модели: floor(0.96 / p, 2 знака) → RTP 96% на любом исходе.
    Рынки: П1 / Х / П2, тотал больше / меньше 2,5, обе забьют, гол на последних 10 минутах. До 3 исходов на один матч.
  * Матч играется на сервере сразу (криптостойкий ГСЧ) для каждой ставки отдельно — общего «живого» матча нет,
    онлайн не нужен. Клиент показывает трансляцию 90 минут за ~20 секунд, выигрыш уже зачислен.
"""
import math
import random
import time

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import RNG, auth, db, touch_user, user_lock

router = APIRouter(prefix="/api/v2/vfoot")

GAME = "vfoot"
RTP = 0.96
TOUR_SEC = 180
MATCHES = 6
MAX_PICKS = 3
MAX_BET = core.MAX_BET_GAMES
BASE, HOME = 1.30, 1.10
# клуб: (атака, оборона — чем меньше, тем надёжнее)
RPL = {
    "Зенит": (1.25, 0.80), "Краснодар": (1.15, 0.88), "Спартак": (1.12, 0.92), "ЦСКА": (1.08, 0.90),
    "Локомотив": (1.05, 0.95), "Динамо": (1.05, 0.97), "Ростов": (0.95, 1.02), "Рубин": (0.88, 1.00),
    "Ахмат": (0.85, 1.05), "Крылья Советов": (0.90, 1.05),
}
EURO = {
    "Реал Мадрид": (1.45, 0.75), "Барселона": (1.45, 0.82), "Манчестер Сити": (1.45, 0.75), "Ливерпуль": (1.40, 0.80),
    "Арсенал": (1.35, 0.75), "Бавария": (1.50, 0.85), "ПСЖ": (1.40, 0.85), "Интер": (1.30, 0.75),
    "Милан": (1.20, 0.90), "Ювентус": (1.15, 0.82), "Атлетико": (1.15, 0.78), "Боруссия Д": (1.25, 0.95),
    "Челси": (1.20, 0.92), "Манчестер Юнайтед": (1.10, 0.98), "Наполи": (1.20, 0.88), "Тоттенхэм": (1.20, 1.00),
}
TEAMS = {**RPL, **EURO}
MARKETS = {"1": "П1", "X": "Ничья", "2": "П2", "over": "Тотал больше 2,5", "under": "Тотал меньше 2,5",
           "btts_yes": "Обе забьют — да", "btts_no": "Обе забьют — нет",
           "late_yes": "Гол на 81–90' — да", "late_no": "Гол на 81–90' — нет"}
LATE = 10 / 90  # доля голов, приходящихся на последние 10 минут (минута гола равномерна на 1…90)


def tour_no(t=None):
    return int((t or time.time()) // TOUR_SEC)


def _pairs(tour):
    r = random.Random(f"msp-vfoot:{tour}")  # одинаково для всех и при каждом запросе
    out = []
    for pool, n in ((list(RPL), 3), (list(EURO), 3)):
        r.shuffle(pool)
        out += [(pool[2 * i], pool[2 * i + 1]) for i in range(n)]
    return out


def lambdas(home, away):
    ah, dh = TEAMS[home]
    aa, da = TEAMS[away]
    return BASE * ah * da * HOME, BASE * aa * dh


def _pmf(lam, k):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def probs(lh, la, top=12):
    ph = [_pmf(lh, k) for k in range(top)]
    pa = [_pmf(la, k) for k in range(top)]
    p = dict.fromkeys(MARKETS, 0.0)
    for i in range(top):
        for j in range(top):
            q = ph[i] * pa[j]
            p["1" if i > j else "X" if i == j else "2"] += q
            p["over" if i + j > 2 else "under"] += q
            p["btts_yes" if i and j else "btts_no"] += q
    for g in (("1", "X", "2"), ("over", "under"), ("btts_yes", "btts_no")):  # нормируем хвост за 11+ голов
        s = sum(p[k] for k in g)
        for k in g:
            p[k] /= s
    # голы — пуассоновский поток; голы на 81–90' — его прореживание: Пуассон(λ·10/90)
    p["late_no"] = math.exp(-(lh + la) * LATE)
    p["late_yes"] = 1 - p["late_no"]
    return p


def odds_of(p):
    return max(1.01, min(50.0, math.floor(RTP / p * 100) / 100)) if p > 0 else 50.0


def match(tour, idx):
    home, away = _pairs(tour)[idx]
    lh, la = lambdas(home, away)
    pr = probs(lh, la)
    return {"idx": idx, "home": home, "away": away, "league": "РПЛ" if home in RPL else "Еврокубки",
            "odds": {k: odds_of(v) for k, v in pr.items()}}


def tour_view(tour):
    return {"tour": tour, "ends_in": int((tour + 1) * TOUR_SEC - time.time()), "matches": [match(tour, i) for i in range(MATCHES)]}


# ------------------------------------------------------------------ симуляция
def _poisson(lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= RNG.random()
        if p <= L:
            return k
        k += 1


FILL = [("shot", "{t}: удар мимо ворот"), ("save", "Вратарь спасает! Удар {t}"), ("corner", "Угловой у ворот соперника — {t}"),
        ("yellow", "Жёлтая карточка — {t}"), ("post", "Штанга! {t} в сантиметре от гола"), ("attack", "Опасная атака {t}"),
        ("offside", "{t}: гол отменён — офсайд")]


def simulate(home, away):
    """Голы — Пуассон (та же модель, что в коэффициентах), минуты и «фон» матча — для трансляции."""
    lh, la = lambdas(home, away)
    gh, ga = _poisson(lh), _poisson(la)
    mins = sorted(RNG.randint(1, 90) for _ in range(gh + ga))
    sides = ["h"] * gh + ["a"] * ga
    RNG.shuffle(sides)
    events = [{"min": m, "type": "goal", "side": s} for m, s in zip(mins, sides)]
    for _ in range(RNG.randint(7, 11)):
        kind, text = RNG.choice(FILL)
        side = "h" if RNG.random() < lh / (lh + la) else "a"
        events.append({"min": RNG.randint(1, 90), "type": kind, "side": side, "text": text.format(t=home if side == "h" else away)})
    events.sort(key=lambda e: (e["min"], e["type"] == "goal"))
    late = any(e["type"] == "goal" and e["min"] > 80 for e in events)
    sh = sa = 0
    ht = None
    for e in events:
        if ht is None and e["min"] > 45:
            ht = [sh, sa]
        if e["type"] == "goal":
            sh, sa = sh + (e["side"] == "h"), sa + (e["side"] == "a")
            e["score"] = [sh, sa]
            e["text"] = f"ГОЛ! {home if e['side'] == 'h' else away}"
    return {"score": [gh, ga], "ht": ht or [gh, ga], "late": late, "events": events}


def wins(market, gh, ga, late=False):
    return {"late_yes": late, "late_no": not late, "1": gh > ga, "X": gh == ga, "2": gh < ga, "over": gh + ga > 2, "under": gh + ga <= 2,
            "btts_yes": gh > 0 and ga > 0, "btts_no": not (gh > 0 and ga > 0)}[market]


# ------------------------------------------------------------------ API
@router.get("/tour")
def get_tour(request: Request):
    auth(request)
    t = tour_no()
    return {**tour_view(t), "tour_sec": TOUR_SEC, "max_picks": MAX_PICKS, "rtp": RTP * 100, "markets": MARKETS, "max_bet": MAX_BET}


@router.post("/play")
def play(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    try:
        tour, idx = int(body.get("tour")), int(body.get("idx"))
    except Exception:
        raise HTTPException(400, "Неверный матч")
    now = tour_no()
    if tour not in (now, now - 1):
        raise HTTPException(400, "Тур уже закончился — обновите список матчей")
    if not (0 <= idx < MATCHES):
        raise HTTPException(400, "Неверный матч")
    picks = body.get("picks") or []
    if not isinstance(picks, list) or not picks:
        raise HTTPException(400, "Выберите исход")
    if len(picks) > MAX_PICKS:
        raise HTTPException(400, f"Не больше {MAX_PICKS} исходов на матч")
    m = match(tour, idx)
    clean, seen = [], set()
    for p in picks:
        mk = str((p or {}).get("market") or "")
        if mk not in MARKETS or mk in seen:
            raise HTTPException(400, "Неверный исход")
        seen.add(mk)
        clean.append({"market": mk, "name": MARKETS[mk], "bet": core.check_amount((p or {}).get("bet"), 1, MAX_BET), "odds": m["odds"][mk]})
    total = sum(p["bet"] for p in clean)
    if total > MAX_BET:
        raise HTTPException(400, "Слишком большая сумма")
    sim = simulate(m["home"], m["away"])
    gh, ga = sim["score"]
    payout = 0
    for p in clean:
        p["win"] = wins(p["market"], gh, ga, sim["late"])
        p["payout"] = core.pay(p["bet"], p["odds"]) if p["win"] else 0
        payout += p["payout"]
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        title = f"{m['home']} — {m['away']}"
        core.game_bet(conn, uid, total, GAME, f"Ставка: Виртуальный футбол ({title})")
        core.game_win(conn, uid, payout, GAME, f"Выигрыш: Виртуальный футбол ({title} {gh}:{ga})")
        core.log_round(conn, uid, GAME, total, payout, payout / total if total else 0,
                       {"match": title, "score": [gh, ga], "picks": [{k: p[k] for k in ("market", "bet", "odds", "win")} for p in clean]})
        core.game_done(conn, uid, GAME)
        bal = core.balance_of(conn, uid)
    return {"ok": True, "match": m, "sim": sim, "picks": clean, "bet": total, "payout": payout, "balance": bal, "unlocked": core.pop_unlocked()}


@router.post("/watched")
def watched(request: Request):
    """Трансляция досмотрена — клиент после этого просит сверку бонусов (кэшбэк/карты), чтобы не выдать счёт раньше."""
    auth(request)
    return {"ok": True}
