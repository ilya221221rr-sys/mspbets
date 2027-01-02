"""
extras/esmarkets.py — 🎮 доп. рынки на киберспорт (Dota 2 и CS2) из ленты: прематч и live.

1. Прематч-кэфы П1/П2 по линии Fonbet. Раз в ESM_DISC_TTL (15 мин) фон берёт полную линию из общего кэша (extras/fononline.py,
   одна загрузка на fonodds+esmarkets), находит пары
   «матч ленты ↔ матч Fonbet» по названиям команд (fonodds.pair) и для ближайших матчей — полный снимок события
   (/events/event). Кэфы букмекера → вероятности без его маржи → наша маржа 8% (esports_odds.apply_margin) → в events.
   Нет матча в линии / рынок закрыт — остаются кэфы модели Эло (extras/esports_odds.py не трогаем). Хук в feed.panda_matches
   (overlay) отдаёт ту же цифру при каждой синхронизации ленты, чтобы модель не перетирала линию. Источник кэфов виден на карточке.

2. Рынки серии и карт (BO2/BO3/BO5):
     * «Победа на карте N»;
     * «Точный счёт серии» (2:0, 2:1, …; в BO2 не нужен — это и есть П1/X/П2);
     * «Выиграет хотя бы одну карту» = фора +1.5 (BO2/BO3) / +2.5 (BO5), на обе команды;
     * «Тотал карт»: BO3 — 2.5, BO5 — 3.5 и 4.5.
   Кэфы: строки Fonbet (форы 927/928 и тоталы 930/931 с параметром pt — ESM_F_HCP / ESM_F_TOT), а где их нет — из силы на
   одну карту p, обратной к вероятности матча (BO3: хоть одна карта = 1−(1−p)², больше 2.5 = 2p(1−p)).
   Live (после старта, по live-линии Fonbet): после каждой карты пересчёт от счёта серии; p идущей карты — кэф букмекера на
   карту, p будущих карт подобрана так, чтобы совпала его вероятность матча. Решённые исходы закрываются.

3. CS2 — тотал и фора раундов по каждой карте: строки Fonbet на событии «N-я карта», иначе модель (раунды MR12 +
   овертаймы MR3, вероятность раунда подобрана под вероятность карты). В live — от текущего счёта раундов.
   Расчёт — по финальному счёту раундов карты, который фон ловит в live-линии. Не поймали — возврат.

4. Dota 2 (прематч, по картам): тотал убийств, длительность, первая кровь, первый Рошан, первая башня. Модель (средние —
   ESM_DOTA_*). Расчёт — OpenDota: /api/proMatches (карта N серии, убийства, длительность), /api/matches/{id} (objectives).
   Нет данных за 48 ч — возврат.

Расчёт серии: счёт по картам из live-линии Fonbet (esm_maps + cs_map_results/dota_map_results) сверяется с PandaScore
(/matches/{id}: results, games[].winner) и итогом события ленты. Расхождение или нет счёта — возврат + сообщение админу.
Лимит ставки 10 000 000 PTS (ESM_MAX), live — приём в два шага с задержкой 5 с (ESM_DELAY), маржа 8% (ESM_MARGIN).
ESM_ENABLED=0 — закрыть рынки, ESM_OVERLAY=0 — не подменять прематч-кэфы ленты.
"""
import logging
import math
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import requests
from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, money, now_iso, one, touch_user, user_lock

log = logging.getLogger("mspbets.esmarkets")
router = APIRouter(prefix="/api/v2/esm")


def _on(name, default="1"):
    return (os.getenv(name, default) or "").strip().lower() in ("1", "true", "yes", "on")


def _floats(name, default):
    try:
        return [float(x) for x in (os.getenv(name) or default).split(",") if x.strip()]
    except ValueError:
        return [float(x) for x in default.split(",")]


def _pairs_env(name, default):
    out = []
    for part in (os.getenv(name) or default).split(","):
        a, _, b = part.partition(":")
        if a.strip().isdigit() and b.strip().isdigit():
            out.append((int(a), int(b)))
    return out


ENABLED = _on("ESM_ENABLED")
OVERLAY = _on("ESM_OVERLAY")
KINDS = {"Dota 2": "dota", "CS2": "cs"}
MARGIN = 1 + float(os.getenv("ESM_MARGIN", "0.08"))           # доп. рынки: сумма вероятностей 108%
MAIN_MARGIN = float(os.getenv("ESM_MAIN_MARGIN", "0.08"))     # П1/П2 по линии Fonbet: наша маржа 8%
MAX_BET = int(os.getenv("ESM_MAX", "10000000"))
MIN_BET = 100
DELAY = float(os.getenv("ESM_DELAY", "5"))
CONFIRM_WINDOW = 30
CLOSE_P = 0.95                  # live: исход почти решён — рынок закрыт
HIDE_P = 0.03                   # исходы с вероятностью < 3% (или > 97%) не показываем
DISC_TTL = int(os.getenv("ESM_DISC_TTL", "900"))              # полная линия для прематча — раз в 15 мин (Render: 5 ГБ/мес)
DISC_RETRY = 120
SNAP_TTL = int(os.getenv("ESM_SNAP_TTL", "600"))              # полный снимок матча — раз в 10 мин
SNAP_PER_RUN = 12
SNAP_HORIZON = 36 * 3600        # полные снимки — только для матчей в ближайшие 36 ч
LINE_FRESH = 45 * 60            # линия старше — прематч-кэфы Fonbet не используем
LIVE_WINDOW = 8 * 3600
WINDOW_H = max(1, int(os.getenv("FEED_WINDOW_HOURS", "120")))
WATCH_S, WATCH_FAST_S = 20, 4   # фон следит за счётом live-матчей со ставками (раунды CS2 — чаще)
PANDA_RETRY = 180
OD_PRO_TTL = 300
OD_RETRY = 600
REFUND_AFTER = 48 * 3600
CASHOUT_MARGIN = 0.07
VIEW_TTL, LIVE_TTL = 20, 3
OD_PRO = "https://api.opendota.com/api/proMatches"
OD_MATCH = "https://api.opendota.com/api/matches/{}"
ISO = "%Y-%m-%dT%H:%M:%S+00:00"

HCP_PAIRS = _pairs_env("ESM_F_HCP", "927:928")
TOT_PAIRS = _pairs_env("ESM_F_TOT", "930:931,1696:1697,1727:1728,1730:1731,1733:1734,1736:1737")
F_T1, F_X, F_T2 = 921, 922, 923

DOTA_KILLS = float(os.getenv("ESM_DOTA_KILLS", "52"))        # средний тотал убийств на карте
DOTA_KILLS_SD = float(os.getenv("ESM_DOTA_KILLS_SD", "13"))
DOTA_KILLS_LINES = _floats("ESM_DOTA_KILLS_LINES", "45.5,52.5,59.5")
DOTA_DUR = float(os.getenv("ESM_DOTA_DUR", "38"))            # средняя длительность карты, мин
DOTA_DUR_SD = float(os.getenv("ESM_DOTA_DUR_SD", "8.5"))
DOTA_DUR_LINES = _floats("ESM_DOTA_DUR_LINES", "33.5,38.5,43.5")
DOTA_K = {"fb": 0.45, "rosh": 0.75, "tower": 0.6}           # доля силы команды в «первом» событии

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS esm_bets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, event_id INTEGER NOT NULL, sport TEXT NOT NULL,
        phase TEXT NOT NULL, market TEXT NOT NULL, pick TEXT NOT NULL, label TEXT NOT NULL, map_no INTEGER NOT NULL DEFAULT 0,
        best_of INTEGER NOT NULL DEFAULT 0, maps_home INTEGER NOT NULL DEFAULT 0, maps_away INTEGER NOT NULL DEFAULT 0,
        src TEXT, amount INTEGER NOT NULL, odds REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
        payout INTEGER NOT NULL DEFAULT 0, note TEXT, created_at TEXT NOT NULL, settled_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_esmb_status ON esm_bets(status, event_id)",
    "CREATE INDEX IF NOT EXISTS idx_esmb_user ON esm_bets(user_id, event_id)",
    # формат серии и источник прематч-кэфов П1/П2 (fonbet / model)
    """CREATE TABLE IF NOT EXISTS esm_events (
        event_id INTEGER PRIMARY KEY, bo INTEGER, src TEXT, fid INTEGER, o1 REAL, ox REAL, o2 REAL, updated_at TEXT)""",
    # итог карты по live-линии: победитель (home/away ленты) и финальный счёт раундов CS2
    """CREATE TABLE IF NOT EXISTS esm_maps (
        event_id INTEGER NOT NULL, map_no INTEGER NOT NULL, winner TEXT, r_home INTEGER, r_away INTEGER,
        source TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (event_id, map_no))""",
    "CREATE TABLE IF NOT EXISTS esm_flags (event_id INTEGER PRIMARY KEY, note TEXT, created_at TEXT)",
]
COLS = ("id, user_id, event_id, sport, phase, market, pick, label, map_no, best_of, maps_home, maps_away, src, amount, odds, "
        "status, payout, note, created_at, settled_at")
KEYS = [c.strip() for c in COLS.split(",")]

_lock = threading.Lock()
_pre = {"t": 0.0, "ok_t": 0.0, "busy": False, "err": None, "matches": {"dota": [], "cs": []}, "n": {}}
_pairs = {}       # event_id → {"m": матч Fonbet, "swap": team1 — это гость ленты, "kind"}
_facs = {}        # id события Fonbet → {factor: (кэф, pt, заблокирован)} — из полной линии
_snapf = {}       # id матча Fonbet → (время, {id события: {factor: …}}) — полные снимки
_bo_ext = {}      # ext_id ленты → формат серии (из feed.panda_matches)
_trk = {}         # event_id → {"series": (h, a), "map_no": n, "rounds": {n: (h, a)}} — live-слежение
_panda = {}       # event_id → {"t": время, "data": итог PandaScore}
_od = {"pro_t": 0.0, "pro": [], "match": {}, "match_t": {}}
_vcache = {}      # event_id → (время, вид рынков)
_avail = {"t": 0.0, "data": {}}
_pending = {}     # token → live-заявка (ждёт DELAY секунд)
_plock = threading.Lock()
_watch = {"on": False, "targets": [], "t": 0.0}
_flagged = set()


# ====================================================================== математика
def qodds(p):
    """Кэф с маржой 8%, шаги: до 2 — 0.02, до 3 — 0.05, до 5 — 0.1, дальше 0.25 (как у live-ставок)."""
    o = 1 / max(1e-6, p * MARGIN)
    step = 0.02 if o < 2 else 0.05 if o < 3 else 0.1 if o < 5 else 0.25
    o = math.floor(o / step + 1e-9) * step
    return round(min(30.0, max(1.02, o)), 2)


def devig(a, b):
    a, b = float(a), float(b)
    return (1 / a) / (1 / a + 1 / b)


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def need_of(bo):
    return (bo + 1) // 2 if bo and bo != 2 else 0


def series_p(need_a, need_b, p):
    if need_a <= 0:
        return 1.0
    if need_b <= 0:
        return 0.0
    return p * series_p(need_a - 1, need_b, p) + (1 - p) * series_p(need_a, need_b - 1, p)


def map_p_from_series(ps, bo):
    """Сила на одну карту по вероятности выиграть серию (бисекция)."""
    need = need_of(bo)
    if need <= 1:
        return ps
    lo, hi = 0.001, 0.999
    for _ in range(40):
        mid = (lo + hi) / 2
        if series_p(need, need, mid) < ps:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def base_p(o1, ox, o2, bo):
    """p карты хозяина по кэфам матча (уже с линией Fonbet, если она есть)."""
    try:
        if bo == 2 and ox:
            p1, p2 = 1 / float(o1), 1 / float(o2)
            r = math.sqrt(p1 / p2)
            p = r / (1 + r)
        else:
            p = map_p_from_series(devig(o1, o2), bo or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        p = 0.5
    return min(0.95, max(0.05, p))


def series_dist(bo, plist, h=0, a=0):
    """Распределение итогового счёта серии {(H, A): вероятность} от счёта (h, a); plist[n-1] — p хозяина на карте n."""
    need, out = need_of(bo), {}

    def rec(x, y, pr):
        if pr < 1e-12:
            return
        if (bo == 2 and x + y >= 2) or (need and max(x, y) >= need) or x + y >= len(plist):
            out[(x, y)] = out.get((x, y), 0.0) + pr
            return
        p = plist[x + y]
        rec(x + 1, y, pr * p)
        rec(x, y + 1, pr * (1 - p))
    rec(h, a, 1.0)
    return out


def solve_future(bo, h, a, p_cur, p_match):
    """p будущих карт, при которой вероятность серии (идущая карта — p_cur) совпадает с вероятностью матча букмекера."""
    n = h + a

    def f(pf):
        pl = [pf] * max(bo, 1)
        pl[n] = p_cur
        need = need_of(bo)
        return sum(pr for (x, y), pr in series_dist(bo, pl, h, a).items() if x >= need)
    lo, hi = 0.02, 0.98
    if f(lo) >= p_match:
        return lo
    if f(hi) <= p_match:
        return hi
    for _ in range(30):
        mid = (lo + hi) / 2
        if f(mid) < p_match:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def cs_ended(x, y):
    """Конец карты CS2: 13 раундов при сопернике ≤ 11 (MR12) или овертайм MR3 (первым до base+4, где base = 12, 15, 18…)."""
    hi, lo = max(x, y), min(x, y)
    if hi == 13 and lo <= 11:
        return True
    if lo >= 12:
        return hi == 12 + 3 * ((lo - 12) // 3) + 4
    return False


def cs_final_ok(rh, ra, side):
    """Счёт раундов — законченная карта, и выиграл её side."""
    if rh is None or ra is None:
        return False
    w, l = (rh, ra) if side == "home" else (ra, rh)
    return w > l and cs_ended(w, l)


@lru_cache(maxsize=4096)
def _cs_dist(r, rh, ra, cap=66):
    if cs_ended(rh, ra):
        return ((rh, ra, 1.0),)
    cur, out = {(rh, ra): 1.0}, {}
    while cur:
        nxt = {}
        for (x, y), pr in cur.items():
            for nx, ny, q in ((x + 1, y, r), (x, y + 1, 1 - r)):
                v = pr * q
                if v < 1e-10:
                    continue
                if cs_ended(nx, ny):
                    out[(nx, ny)] = out.get((nx, ny), 0.0) + v
                elif nx + ny >= cap:
                    continue                    # бесконечные овертаймы — отбрасываем (масса ничтожна), ниже нормировка
                else:
                    nxt[(nx, ny)] = nxt.get((nx, ny), 0.0) + v
        cur = nxt
    s = sum(out.values()) or 1.0
    return tuple((x, y, v / s) for (x, y), v in out.items())


@lru_cache(maxsize=4096)
def _cs_r(p, rh, ra):
    lo, hi = 0.05, 0.95
    for _ in range(26):
        mid = round((lo + hi) / 2, 5)
        if sum(v for x, y, v in _cs_dist(mid, rh, ra) if x > y) < p:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 3)


def cs_rounds_dist(p, rh=0, ra=0):
    """Распределение финального счёта раундов карты при вероятности хозяина выиграть карту p (от счёта rh:ra).
    Вероятность раунда — подбором под p, плюс разброс ±0.035 (раунды на деле не независимы)."""
    p = round(min(0.97, max(0.03, p)), 3)
    r = _cs_r(p, rh, ra)
    out = {}
    for dr, w in ((-0.035, 0.25), (0.0, 0.5), (0.035, 0.25)):
        for x, y, v in _cs_dist(round(min(0.95, max(0.05, r + dr)), 3), rh, ra):
            out[(x, y)] = out.get((x, y), 0.0) + v * w
    return out


def pick_lines(prob_of, cands, n=3, spread=2):
    """Линия, где вероятность ближе всего к 50%, и соседние ±spread (если они не слишком перекошены)."""
    scored = [(abs(prob_of(L) - 0.5), L) for L in cands]
    if not scored:
        return []
    best = min(scored)[1]
    out = [best]
    for L in (best - spread, best + spread):
        if L in cands and 0.15 <= prob_of(L) <= 0.85:
            out.append(L)
    return sorted(out)[:n]


def fmt_line(x, sign=False):
    s = f"{x:+.1f}" if sign else f"{x:.1f}"
    return s.replace("-", "−")


def _num(pt):
    try:
        return float(str(pt).replace(",", ".").replace("+", "").strip())
    except (TypeError, ValueError):
        return None


def _half(x):
    return x is not None and abs((x * 2) % 2 - 1) < 1e-9          # только половинчатые линии: без возвратов


def fon_lines(fs, swap):
    """Факторы события Fonbet {f: (кэф, pt, закрыт)} → {"win": (хозяин, гость), "hcp": {линия хозяина: (кэф хозяина, гостя)},
    "tot": {линия: (больше, меньше)}} в ориентации ленты."""
    out = {"win": None, "hcp": {}, "tot": {}}
    if not fs:
        return out
    a, b = fs.get(F_T1), fs.get(F_T2)
    if a and b and not a[2] and not b[2] and a[0] > 1 and b[0] > 1:
        out["win"] = (b[0], a[0]) if swap else (a[0], b[0])
    for fa, fb in HCP_PAIRS:
        x, y = fs.get(fa), fs.get(fb)
        if not x or not y or x[2] or y[2] or x[0] <= 1 or y[0] <= 1:
            continue
        l1 = _num(x[1])
        if not _half(l1):
            continue
        if swap:
            out["hcp"][-l1] = (y[0], x[0])
        else:
            out["hcp"][l1] = (x[0], y[0])
    for fo, fu in TOT_PAIRS:
        x, y = fs.get(fo), fs.get(fu)
        if not x or not y or x[2] or y[2] or x[0] <= 1 or y[0] <= 1:
            continue
        L = _num(x[1])
        if _half(L) and L > 0:
            out["tot"][L] = (x[0], y[0])
    return out


# ====================================================================== рынки
def _item(market, pick, label, p, src="model"):
    if p is None or p < HIDE_P or p > 1 - HIDE_P:
        return None
    return {"market": market, "pick": pick, "label": label, "p": round(p, 4), "odds": qodds(p), "src": src}


def _group(out, key, tab, title, items, cols=2):
    items = [i for i in items if i]
    if items:
        out.append({"key": key, "tab": tab, "title": title, "items": items, "cols": cols})


def series_groups(bo, dist, home, away, fl=None, h=0, a=0):
    """Рынки серии: точный счёт, «хотя бы одна карта», тотал карт. fl — строки Fonbet (только прематч)."""
    out = []
    if bo < 2:
        return out
    if bo >= 3:
        need = need_of(bo)
        order = sorted(dist, key=lambda s: (-(s[0] - s[1]), -s[0]))
        _group(out, "cs", "series", "Точный счёт серии",
               [_item("cs", f"{x}:{y}", f"{x}:{y}", dist[(x, y)]) for x, y in order if max(x, y) == need], 2 if bo == 3 else 3)
    k = 1.5 if bo <= 3 else 2.5
    items = []
    for side, name, already in (("home", home, h >= 1), ("away", away, a >= 1)):
        if already:
            continue
        p = sum(pr for (x, y), pr in dist.items() if (x if side == "home" else y) >= 1)
        src = "model"
        line = (fl or {}).get("hcp", {}).get(k if side == "home" else -k)
        if line:
            p = devig(*line) if side == "home" else 1 - devig(*line)
            src = "fonbet"
        items.append(_item("one", side, f"{name} (+{k})", p, src))
    _group(out, "one", "series", "Выиграет хотя бы одну карту", items)
    for L in ([2.5] if bo == 3 else [3.5, 4.5] if bo == 5 else []):
        if h + a > L:
            continue
        p = sum(pr for (x, y), pr in dist.items() if x + y > L)
        src = "model"
        line = (fl or {}).get("tot", {}).get(L)
        if line:
            p, src = devig(*line), "fonbet"
        _group(out, f"tot:{L}", "series", f"Тотал карт {fmt_line(L)}",
               [_item(f"tot:{L}", "over", f"Больше {fmt_line(L)}", p, src), _item(f"tot:{L}", "under", f"Меньше {fmt_line(L)}", 1 - p, src)])
    return out


def cs_round_groups(n, p, home, away, fl=None, rh=0, ra=0, live=False):
    """Тотал и фора раундов карты n. Строки Fonbet события карты, иначе модель раундов."""
    out = []
    tab = f"map{n}"
    dist = cs_rounds_dist(p, rh, ra)
    tl = (fl or {}).get("tot") or {}
    hl = (fl or {}).get("hcp") or {}
    if tl:
        lines = sorted(tl, key=lambda L: abs(devig(*tl[L]) - 0.5))[:3]
        for L in sorted(lines):
            if rh + ra > L:
                continue
            q = devig(*tl[L])
            _group(out, f"rtot:{n}:{L}", tab, f"Карта {n} · тотал раундов {fmt_line(L)}",
                   [_item(f"rtot:{n}:{L}", "over", f"Больше {fmt_line(L)}", q, "fonbet"),
                    _item(f"rtot:{n}:{L}", "under", f"Меньше {fmt_line(L)}", 1 - q, "fonbet")])
    else:
        def p_over(L):
            return sum(v for (x, y), v in dist.items() if x + y > L)
        cands = [L + 0.5 for L in range(max(17, rh + ra), 31)]
        for L in pick_lines(p_over, cands):
            q = p_over(L)
            _group(out, f"rtot:{n}:{L}", tab, f"Карта {n} · тотал раундов {fmt_line(L)}",
                   [_item(f"rtot:{n}:{L}", "over", f"Больше {fmt_line(L)}", q), _item(f"rtot:{n}:{L}", "under", f"Меньше {fmt_line(L)}", 1 - q)])
    if hl:
        lines = sorted(hl, key=lambda L: abs(devig(*hl[L]) - 0.5))[:3]
        for L in sorted(lines):
            q = devig(*hl[L])
            _group(out, f"rhcp:{n}:{L}", tab, f"Карта {n} · фора по раундам",
                   [_item(f"rhcp:{n}:{L}", "home", f"{home} ({fmt_line(L, True)})", q, "fonbet"),
                    _item(f"rhcp:{n}:{L}", "away", f"{away} ({fmt_line(-L, True)})", 1 - q, "fonbet")])
    else:
        def p_home(L):
            return sum(v for (x, y), v in dist.items() if x - y + L > 0)
        cands = [L + 0.5 for L in range(-9, 9)]
        for L in pick_lines(p_home, cands, n=2 if not live else 1, spread=3):
            q = p_home(L)
            _group(out, f"rhcp:{n}:{L}", tab, f"Карта {n} · фора по раундам",
                   [_item(f"rhcp:{n}:{L}", "home", f"{home} ({fmt_line(L, True)})", q),
                    _item(f"rhcp:{n}:{L}", "away", f"{away} ({fmt_line(-L, True)})", 1 - q)])
    return out


def dota_map_groups(n, p, home, away):
    """Dota 2, карта n (прематч): тотал убийств, длительность, первая кровь / Рошан / башня."""
    out, tab = [], f"map{n}"
    gap = abs(2 * p - 1)
    km, dm = DOTA_KILLS - 4 * gap, DOTA_DUR - 5 * gap          # неравные команды — карта короче и «тише»
    for L in DOTA_KILLS_LINES:
        q = 1 - ncdf((L - km) / DOTA_KILLS_SD)
        _group(out, f"kills:{n}:{L}", tab, f"Карта {n} · тотал убийств {fmt_line(L)}",
               [_item(f"kills:{n}:{L}", "over", f"Больше {fmt_line(L)}", q), _item(f"kills:{n}:{L}", "under", f"Меньше {fmt_line(L)}", 1 - q)])
    for L in DOTA_DUR_LINES:
        q = 1 - ncdf((L - dm) / DOTA_DUR_SD)
        _group(out, f"dur:{n}:{L}", tab, f"Карта {n} · длительность {fmt_line(L)} мин",
               [_item(f"dur:{n}:{L}", "over", f"Дольше {fmt_line(L)} мин", q), _item(f"dur:{n}:{L}", "under", f"Короче {fmt_line(L)} мин", 1 - q)])
    for key, title in (("fb", "первая кровь"), ("rosh", "первый Рошан"), ("tower", "первая башня")):
        q = 0.5 + (p - 0.5) * DOTA_K[key]
        _group(out, f"{key}:{n}", tab, f"Карта {n} · {title}", [_item(f"{key}:{n}", "home", home, q), _item(f"{key}:{n}", "away", away, 1 - q)])
    return out


def tabs_of(groups):
    seen, tabs = [], []
    for g in groups:
        if g["tab"] not in seen:
            seen.append(g["tab"])
    for t in sorted(seen, key=lambda t: (t != "series", t)):
        tabs.append({"key": t, "title": "Серия" if t == "series" else f"Карта {t[3:]}"})
    return tabs


def build_pre(ev, bo, fon=None):
    """Прематч-рынки события. fon = (матч Fonbet, swap) или None."""
    home, away = ev["home"], ev["away"]
    p0 = base_p(ev["o1"], ev["ox"], ev["o2"], bo)
    m, swap = fon or (None, False)
    root = fon_lines(_fac(m["fid"]), swap) if m else None
    nmaps = max(bo, 1)
    plist, child_lines = [], {}
    for n in range(1, nmaps + 1):
        fl = fon_lines(_fac(m["children"].get(n)), swap) if m and m["children"].get(n) else None
        child_lines[n] = fl
        plist.append(devig(*fl["win"]) if fl and fl["win"] else p0)
    groups = []
    if bo >= 2:
        groups += series_groups(bo, series_dist(bo, plist), home, away, root)
    for n in range(1, nmaps + 1):
        if bo >= 2:
            src = "fonbet" if child_lines[n] and child_lines[n]["win"] else "model"
            _group(groups, f"map:{n}", f"map{n}", f"Победа на карте {n}",
                   [_item(f"map:{n}", "home", home, plist[n - 1], src), _item(f"map:{n}", "away", away, 1 - plist[n - 1], src)])
        if ev["kind"] == "cs":
            groups += cs_round_groups(n, plist[n - 1], home, away, child_lines[n])
        else:
            groups += dota_map_groups(n, plist[n - 1], home, away)
    return groups


def build_live(ev, bo, q, fsnap=None):
    """Live-рынки по снимку live-линии: (группы, счёт серии, номер карты, раунды, причина закрытия)."""
    swap = bool(q.get("swap"))
    ser = q.get("series") or (0, 0)
    h, a = (ser[1], ser[0]) if swap else (ser[0], ser[1])
    n = h + a + 1
    r = q.get("rounds")
    rounds = ((r[1], r[0]) if swap else (r[0], r[1])) if r else None
    need = need_of(bo)
    if (need and max(h, a) >= need) or (bo == 2 and h + a >= 2) or (bo and n > bo):
        return [], (h, a), n, rounds, "Серия уже решена"
    mt = q.get("match")
    if mt and mt[2]:
        return [], (h, a), n, rounds, "⏸ Приостановлено у букмекера — ждём"
    mp = q.get("map")
    p0 = base_p(ev["o1"], ev["ox"], ev["o2"], bo)
    p_cur = None
    if mp and not mp[2]:
        p_cur = devig(mp[1], mp[0]) if swap else devig(mp[0], mp[1])
    pm = None
    if mt:
        pm = devig(mt[1], mt[0]) if swap else devig(mt[0], mt[1])
    if bo >= 3 and pm is not None:
        pf = solve_future(bo, h, a, p_cur if p_cur is not None else p0, pm)
    else:
        pf = p0
    pc = p_cur if p_cur is not None else pf
    home, away = ev["home"], ev["away"]
    groups = []
    if bo >= 2:
        plist = [pf] * bo
        plist[n - 1] = pc
        dist = series_dist(bo, plist, h, a)
        for g in series_groups(bo, dist, home, away, None, h, a):
            g["items"] = [i for i in g["items"] if max(i["p"], 1 - i["p"]) <= CLOSE_P or g["key"] == "cs"]
            if g["items"]:
                groups.append(g)
        for k in range(n + 1, bo + 1):
            _group(groups, f"map:{k}", f"map{k}", f"Победа на карте {k}",
                   [_item(f"map:{k}", "home", home, pf), _item(f"map:{k}", "away", away, 1 - pf)])
    if ev["kind"] == "cs" and rounds and p_cur is not None and not cs_ended(*rounds) and max(p_cur, 1 - p_cur) <= CLOSE_P:
        child_fs = None
        if fsnap:
            child_fs = fsnap.get("child")
        fl = fon_lines(child_fs, swap) if child_fs else None
        for g in cs_round_groups(n, p_cur, home, away, fl, rounds[0], rounds[1], live=True):
            groups.append(g)
    for g in groups:
        g["live"] = True
    return groups, (h, a), n, rounds, None


# ====================================================================== линия Fonbet (прематч)
def _fac(eid):
    """Факторы события Fonbet с параметрами: из свежего полного снимка, иначе из полной линии."""
    if not eid:
        return {}
    with _lock:
        for fid, (t, evs) in _snapf.items():
            if eid in evs and time.time() - t < SNAP_TTL * 2:
                return evs[eid]
        return _facs.get(eid) or {}


def facs_of(payload, ids=None):
    """customFactors + eventBlocks → {id события: {factor: (кэф, pt, заблокирован)}}."""
    from . import fonodds
    blocks = fonodds.parse_blocks(payload)
    out = {}
    for c in payload.get("customFactors") or []:
        if not isinstance(c, dict) or "e" not in c or (ids is not None and c["e"] not in ids):
            continue
        blk = blocks.get(c["e"], set()) if c["e"] in blocks else set()
        fs = out.setdefault(c["e"], {})
        for f in c.get("factors") or []:
            if not isinstance(f, dict) or "f" not in f:
                continue
            try:
                v = float(f.get("v") or 0)
            except (TypeError, ValueError):
                continue
            pt = f.get("pt")
            fs[f["f"]] = (v, None if pt in (None, "") else str(pt), bool(f.get("b")) or blk is None or f["f"] in blk)
    return out


def _split(title):
    p = re.split(r"\s+[—–-]\s+", str(title or ""))
    return (p[0].strip(), p[1].strip()) if len(p) == 2 else (None, None)


def _feed_events(conn=None):
    """Киберспорт из ленты: ещё не начались (до окна ленты) или идут (начались ≤ 8 ч назад, не рассчитаны)."""
    now = datetime.now(timezone.utc)
    lo, hi = (now - timedelta(seconds=LIVE_WINDOW)).strftime(ISO), (now + timedelta(hours=WINDOW_H)).strftime(ISO)
    sql = """SELECT e.id, e.title, e.sport, e.status, e.starts_at, e.odds_1, e.odds_x, e.odds_2, f.ext_id, f.league, m.bo, m.src
             FROM events e JOIN feed_events f ON f.event_id=e.id LEFT JOIN esm_events m ON m.event_id=e.id
             WHERE e.sport IN ('Dota 2', 'CS2') AND e.status IN ('open', 'closed') AND e.starts_at BETWEEN ? AND ?
             ORDER BY e.starts_at"""
    if conn is None:
        with db() as c:
            rows = all_(c, sql, (lo, hi))
    else:
        rows = all_(conn, sql, (lo, hi))
    out = []
    for eid, title, sport, status, starts, o1, ox, o2, ext, league, bo, src in rows:
        home, away = _split(title)
        if home:
            out.append({"id": eid, "title": title, "sport": sport, "kind": KINDS[sport], "status": status, "starts_at": starts,
                        "home": home, "away": away, "o1": o1, "ox": ox, "o2": o2, "ext": ext, "league": league,
                        "bo": bo or _bo_ext.get(ext) or 0, "bo_db": bo, "src": src})
    return out


def fon_main(m, swap, draw):
    """П1/(X)/П2 по линии Fonbet с нашей маржой или None (рынка нет / закрыт)."""
    from . import esports_odds
    fs = _fac(m["fid"])
    a, x, b = fs.get(F_T1), fs.get(F_X), fs.get(F_T2)
    if not a or not b or a[2] or b[2] or a[0] <= 1 or b[0] <= 1:
        return None
    if swap:
        a, b = b, a
    if draw:
        if not x or x[2] or x[0] <= 1:
            return None
        o1, ox, o2 = esports_odds.apply_margin([1 / a[0], 1 / x[0], 1 / b[0]], MAIN_MARGIN)
        return o1, ox, o2
    if x and not x[2] and x[0] > 1:
        return None                     # у букмекера ничья, а у нас серия без ничьей — не смешиваем
    o1, o2 = esports_odds.apply_margin([1 / a[0], 1 / b[0]], MAIN_MARGIN)
    return o1, None, o2


def overlay(label, home, away, odds, bo=None, ext=None):
    """Хук extras/feed.panda_matches: кэфы матча по линии Fonbet поверх модели Эло (нет в линии — модель как есть)."""
    try:
        if ext and bo:
            _bo_ext[ext] = int(bo)
        kind = KINDS.get(label)
        if not kind or not (ENABLED and OVERLAY):
            return odds
        from . import fonodds
        with _lock:
            fresh = _pre["ok_t"] and time.time() - _pre["ok_t"] < LINE_FRESH
            ms = list(_pre["matches"].get(kind) or [])
        if not fresh:
            return odds
        m, swap = fonodds.pair({"home": home, "away": away}, ms)
        if not m or m.get("live"):
            return odds
        return fon_main(m, swap, odds[1] is not None) or odds
    except Exception as e:
        log.warning("esm overlay: %s", e)
        return odds


def _snapshot(fid):
    from . import fonodds
    p, _ = fonodds._http_get("/events/event", {"lang": "ru", "eventId": fid, "scopeMarket": 1600}, fonodds.EVENT_TIMEOUT)
    evs = {e["id"]: e for e in p.get("events") or [] if isinstance(e, dict) and "id" in e}
    return facs_of(p), evs


def discover():
    """Полная линия → пары с лентой → полные снимки ближайших матчей → прематч-кэфы П1/П2 в ленту (фоновый поток)."""
    from . import fonodds
    t0 = time.time()
    try:
        evs = _feed_events()
        from . import fononline
        line = fononline.get_line()          # общий кэш линии (TTL FONLINE_TTL, 304-обход)
        if line is None:                     # линия Fonbet отключена (FONBET_LINE_ENABLED=0)
            log.info("esm discover: линия Fonbet отключена — доп. рынки не грузятся")
            return 0
        by = {k: fonodds.sport_matches(line, k) for k in ("dota", "cs")}
        ids = {m["fid"] for ms in by.values() for m in ms} | {c for ms in by.values() for m in ms for c in m["children"].values()}
        facs = facs_of(line, ids)
        del line
        pairs = {}
        for ev in evs:
            m, swap = fonodds.pair(ev, by[ev["kind"]])
            if m:
                pairs[ev["id"]] = {"m": m, "swap": swap, "kind": ev["kind"]}
        with _lock:
            _facs.clear()
            _facs.update(facs)
            _pairs.clear()
            _pairs.update(pairs)
            _pre.update(matches=by, ok_t=time.time(), err=None, n={k: len(v) for k, v in by.items()})
        for eid, p in pairs.items():
            fonodds.adopt(eid, {**p["m"], "swap": p["swap"]})
        _snapshots(evs, pairs)
        _apply(evs, pairs)
        log.info("esm: линия за %.1f с, Dota %s, CS2 %s, пар с лентой %s", time.time() - t0, len(by["dota"]), len(by["cs"]), len(pairs))
        return len(pairs)
    except Exception as e:
        with _lock:
            _pre.update(t=t0 - DISC_TTL + DISC_RETRY, err=f"{type(e).__name__}: {str(e)[:120]}")
        log.warning("esm discover: %s", e)
        return None
    finally:
        _pre["busy"] = False


def _snapshots(evs, pairs):
    now = time.time()
    soon = []
    for ev in evs:
        p = pairs.get(ev["id"])
        if not p or p["m"].get("live") or ev["status"] != "open":
            continue
        try:
            dt = (datetime.fromisoformat(ev["starts_at"]) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):
            continue
        t = (_snapf.get(p["m"]["fid"]) or (0, None))[0]
        if dt <= SNAP_HORIZON and now - t >= SNAP_TTL:
            soon.append((dt, p["m"]))
    for _, m in sorted(soon, key=lambda x: x[0])[:SNAP_PER_RUN]:
        try:
            fs, evmap = _snapshot(m["fid"])
            from . import fonodds
            for e in evmap.values():
                n = fonodds.map_no_of(e.get("name")) if e.get("parentId") == m["fid"] else None
                if n:
                    m["children"].setdefault(n, e["id"])
            with _lock:
                _snapf[m["fid"]] = (time.time(), fs)
        except Exception as e:
            log.info("esm snapshot %s: %s", m["fid"], e)
    with _lock:
        keep = {p["m"]["fid"] for p in pairs.values()}
        for fid in [f for f in _snapf if f not in keep]:
            _snapf.pop(fid, None)


def _apply(evs, pairs):
    """Записать прематч-кэфы Fonbet в события ленты (короткая запись) и формат серии."""
    from . import betting
    notes, stamp = [], now_iso()
    with db() as conn:
        for ev in evs:
            if ev["status"] != "open":
                continue
            bo = ev["bo"] or _bo_ext.get(ev["ext"]) or 0
            p = pairs.get(ev["id"])
            res = fon_main(p["m"], p["swap"], ev["ox"] is not None) if p and ENABLED and OVERLAY and not p["m"].get("live") else None
            src = "fonbet" if res else "model"
            if res and (abs((ev["o1"] or 0) - res[0]) >= 0.01 or abs((ev["o2"] or 0) - res[2]) >= 0.01
                        or abs((ev["ox"] or 0) - (res[1] or 0)) >= 0.01):
                conn.execute("UPDATE events SET odds_1=?, odds_x=?, odds_2=? WHERE id=? AND status='open'", (res[0], res[1], res[2], ev["id"]))
                conn.execute("UPDATE feed_events SET updated_at=? WHERE event_id=?", (stamp, ev["id"]))
                notes.extend(betting.odds_changed(conn, ev["id"], res))
            if ev["src"] != src or (bo and ev.get("bo_db") != bo) or res:
                conn.execute("""INSERT INTO esm_events (event_id, bo, src, fid, o1, ox, o2, updated_at) VALUES (?,?,?,?,?,?,?,?)
                                ON CONFLICT(event_id) DO UPDATE SET bo=COALESCE(excluded.bo, esm_events.bo), src=excluded.src,
                                fid=excluded.fid, o1=excluded.o1, ox=excluded.ox, o2=excluded.o2, updated_at=excluded.updated_at""",
                             (ev["id"], bo or None, src, p["m"]["fid"] if p else None, *(res or (None, None, None)), stamp))
        if notes:
            core.notify_many(conn, notes)
    _vcache.clear()
    _avail["t"] = 0.0
    _fill_bo([ev for ev in evs if not (ev["bo"] or _bo_ext.get(ev["ext"]))][:10])


def _fill_bo(evs):
    """Формат серии из PandaScore для матчей, которых не было в последней синхронизации ленты (после перезапуска)."""
    from . import feed
    if not evs or not feed.PANDA_TOKEN:
        return
    got = []
    for ev in evs:
        ext = str(ev.get("ext") or "")
        if not ext.startswith("ps:"):
            continue
        try:
            m = feed._panda(f"/matches/{ext.rsplit(':', 1)[-1]}")
            n = m.get("number_of_games")
            if isinstance(n, int) and 1 <= n <= 7:
                _bo_ext[ext] = n
                got.append((ev["id"], n))
        except Exception as e:
            log.info("esm bo %s: %s", ext, e)
    if got:
        with db() as conn:
            for eid, n in got:
                conn.execute("""INSERT INTO esm_events (event_id, bo, updated_at) VALUES (?,?,?)
                                ON CONFLICT(event_id) DO UPDATE SET bo=excluded.bo""", (eid, n, now_iso()))


def maybe_discover(force=False):
    now = time.time()
    with _lock:
        if _pre["busy"] or not ENABLED:
            return False
        if not force and now - _pre["t"] < DISC_TTL:
            return False
        _pre.update(busy=True, t=now)
    threading.Thread(target=discover, daemon=True).start()
    return True


# ====================================================================== live
def _fev(ev):
    return {"id": ev["id"], "home": ev["home"], "away": ev["away"], "title": ev["title"], "starts_at": ev["starts_at"]}


def live_quote(ev, force=False):
    """Снимок live-линии Fonbet для события (через fonodds: тот же опрос, что у CS2/Dota live) + слежение за счётом."""
    from . import fonodds
    eid = ev["id"]
    p = _pairs.get(eid)
    if p:
        fonodds.adopt(eid, {**p["m"], "swap": p["swap"]})
    t = _trk.get(eid) or {}
    n = t.get("map_no") or 1
    fonodds.hint_bo(eid, guess_bo(ev))       # BO1 — в счёте матча у Fonbet раунды, а не карты
    fonodds.update([_fev(ev)], [(eid, n)], force=force, kind=ev["kind"], register=False)
    q = fonodds.quote(eid, n)
    if q.get("status") == "ok" and q.get("series"):
        n2 = sum(q["series"]) + 1
        if n2 != n:
            _trk.setdefault(eid, {"series": None, "map_no": n2, "rounds": {}})["map_no"] = n2
            fonodds.update([_fev(ev)], [(eid, n2)], force=True, kind=ev["kind"], register=False)
            q = fonodds.quote(eid, n2)
            n = n2
    if q.get("status") == "absent" and not p:
        maybe_discover(force=time.time() - _pre["t"] > 60)
    track(ev, q, n)
    return q


def _snap_child(q, n):
    """Факторы события идущей карты из live-снимка fonodds (с параметрами линий)."""
    from . import fonodds
    fid = q.get("fid")
    s = fonodds._snap.get(fid) if fid else None
    if not s:
        return None
    child = None
    with fonodds._lock:
        for eid, m in fonodds._disc["found"].items():
            if m.get("fid") == fid:
                child = m["children"].get(n)
                break
    if not child:
        return None
    fs = {}
    blk = s["blocks"].get(child, set()) if child in s["blocks"] else set()
    prm = (s.get("params") or {}).get(child) or {}
    for f, (v, b) in (s["factors"].get(child) or {}).items():
        try:
            fs[f] = (float(v or 0), prm.get(f), bool(b) or blk is None or f in blk)
        except (TypeError, ValueError):
            continue
    return {"child": fs}


def _save_map(eid, n, winner, rounds, source):
    rh, ra = rounds if rounds else (None, None)
    try:
        with db() as conn:
            conn.execute("INSERT OR IGNORE INTO esm_maps (event_id, map_no, winner, r_home, r_away, source, created_at) VALUES (?,?,?,?,?,?,?)",
                         (eid, n, winner, rh, ra, source, now_iso()))
            if rounds:
                conn.execute("UPDATE esm_maps SET r_home=?, r_away=? WHERE event_id=? AND map_no=? AND r_home IS NULL AND winner=?",
                             (rh, ra, eid, n, winner))
    except Exception as e:
        log.warning("esm map result: %s", e)


def track(ev, q, n):
    """Слежение за live-матчем: счёт карт вырос у одной команды → она выиграла карту; у CS2 — финальный счёт раундов.
    Законченный счёт раундов (13:x или овертайм) пишется сразу, победитель карты — по скачку счёта серии."""
    if not q or q.get("status") != "ok" or not q.get("series"):
        return None
    from .cslive import _map_winner
    eid, swap = ev["id"], bool(q.get("swap"))
    s1, s2 = q["series"]
    cur = (s2, s1) if swap else (s1, s2)
    t = _trk.setdefault(eid, {"series": None, "map_no": sum(cur) + 1, "rounds": {}})
    r = q.get("rounds")
    if r and ev["kind"] == "cs" and n == sum(cur) + 1:
        rr = (r[1], r[0]) if swap else (r[0], r[1])
        if t["rounds"].get(n) != rr:
            t["rounds"][n] = rr
            if cs_ended(*rr):
                _save_map(eid, n, "home" if rr[0] > rr[1] else "away", rr, "fonbet-rounds")
    prev = t["series"]
    t["series"], t["map_no"] = cur, sum(cur) + 1
    w = _map_winner(prev, cur)
    if not w:
        return None
    rr = t["rounds"].get(w[0])
    if ev["kind"] == "cs":
        from .cslive import map_could_end
        if not map_could_end(rr):
            return None                      # «счёт карт» вырос, а на карте сыграно < 12 раундов — это раунды, не карта
    _save_map(eid, w[0], w[1], rr if rr and cs_final_ok(rr[0], rr[1], w[1]) else None, "fonbet")
    return w


def _watch_targets():
    now = datetime.now(timezone.utc)
    with db() as conn:
        rows = all_(conn, """SELECT b.event_id, MAX(CASE WHEN b.market LIKE 'rtot:%' OR b.market LIKE 'rhcp:%' THEN 1 ELSE 0 END)
                             FROM esm_bets b JOIN events e ON e.id=b.event_id
                             WHERE b.status='pending' AND e.status IN ('open', 'closed') AND e.starts_at BETWEEN ? AND ?
                             GROUP BY b.event_id""",
                    ((now - timedelta(seconds=LIVE_WINDOW)).strftime(ISO), (now + timedelta(minutes=2)).strftime(ISO)))
        evs = {ev["id"]: ev for ev in _feed_events(conn)}
    return [(evs[eid], bool(fast)) for eid, fast in rows if eid in evs]


def _watch_loop():
    try:
        while True:
            if time.time() - _watch["t"] > 60:
                _watch["targets"], _watch["t"] = _watch_targets(), time.time()
            if not _watch["targets"]:
                break
            for ev, _ in _watch["targets"]:
                try:
                    live_quote(ev)
                except Exception as e:
                    log.info("esm watch %s: %s", ev["id"], e)
            time.sleep(WATCH_FAST_S if any(f for _, f in _watch["targets"]) else WATCH_S)
    except Exception as e:
        log.warning("esm watch: %s", e)
    finally:
        _watch["on"] = False


def ensure_watch():
    if _watch["on"]:
        return False
    try:
        _watch["targets"], _watch["t"] = _watch_targets(), time.time()
    except Exception as e:
        log.info("esm watch targets: %s", e)
        return False
    if not _watch["targets"]:
        return False
    _watch["on"] = True
    threading.Thread(target=_watch_loop, daemon=True).start()
    return True


# ====================================================================== вид рынков события
def load_event(conn, eid):
    r = one(conn, """SELECT e.id, e.title, e.sport, e.status, e.result, e.starts_at, e.odds_1, e.odds_x, e.odds_2, f.ext_id, f.league,
                            f.home_logo, f.away_logo, m.bo, m.src
                     FROM events e LEFT JOIN feed_events f ON f.event_id=e.id LEFT JOIN esm_events m ON m.event_id=e.id WHERE e.id=?""",
            (int(eid),))
    if not r or r[2] not in KINDS:
        return None
    home, away = _split(r[1])
    if not home:
        return None
    return {"id": r[0], "title": r[1], "sport": r[2], "kind": KINDS[r[2]], "status": r[3], "result": r[4], "starts_at": r[5],
            "o1": r[6], "ox": r[7], "o2": r[8], "ext": r[9], "league": r[10], "home_logo": r[11], "away_logo": r[12],
            "bo": r[13] or _bo_ext.get(r[9]) or 0, "src": r[14], "home": home, "away": away}


def guess_bo(ev):
    if ev.get("bo"):
        return int(ev["bo"])
    m = re.search(r"\bbo\s*([1-7])\b", str(ev.get("league") or ""), re.I)
    if m:
        return int(m.group(1))
    p = _pairs.get(ev["id"])
    if p and p["m"]["children"]:
        n = max(p["m"]["children"])
        if n in (2, 3, 5):
            return n
    return 0


def _started(ev, now=None):
    try:
        return datetime.fromisoformat(ev["starts_at"]) <= (now or datetime.now(timezone.utc))
    except (TypeError, ValueError):
        return False


def phase_of(ev):
    if ev["status"] == "open" and not _started(ev):
        return "pre"
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(ev["starts_at"])).total_seconds()
    except (TypeError, ValueError):
        age = 1e9
    if ev["status"] in ("open", "closed") and age < LIVE_WINDOW:
        return "live"
    return "closed"


def view(ev, fresh=False):
    """Все доп. рынки события: {phase, reason, bo, groups, tabs, score, map_no, rounds, src}."""
    eid = ev["id"]
    ph = phase_of(ev)
    c = _vcache.get(eid)
    if c and not fresh and time.time() - c[0] < (LIVE_TTL if ph == "live" else VIEW_TTL) and c[1]["phase"] == ph:
        return c[1]
    bo = guess_bo(ev)
    out = {"event_id": eid, "title": ev["title"], "sport": ev["sport"], "league": ev.get("league"), "home": ev["home"], "away": ev["away"],
           "home_logo": ev.get("home_logo"), "away_logo": ev.get("away_logo"), "phase": ph, "bo": bo or None,
           "src": ev.get("src") or "model", "groups": [], "tabs": [], "reason": None, "score": None, "map_no": None, "rounds": None,
           "max": MAX_BET, "min": MIN_BET, "delay": DELAY if ph == "live" else 0, "margin": round((MARGIN - 1) * 100, 1)}
    if not ENABLED:
        out["reason"] = "Доп. рынки временно закрыты"
    elif ph == "closed":
        out["reason"] = "Приём ставок на матч закрыт"
    elif not bo:
        out["reason"] = "Формат серии ещё неизвестен — рынки появятся чуть позже"
    elif ph == "pre":
        p = _pairs.get(eid)
        out["groups"] = build_pre(ev, bo, (p["m"], p["swap"]) if p and not p["m"].get("live") else None)
        out["fonbet"] = bool(p)
    else:
        try:
            q = live_quote(ev, force=fresh)
        except Exception as e:
            log.info("esm live %s: %s", eid, e)
            q = {"status": "offline"}
        if q.get("status") != "ok":
            out["reason"] = {"absent": "Матча нет в live-линии букмекера", "searching": "Ищем матч в live-линии…"}.get(
                q.get("status"), "Live-линия букмекера не отвечает — рынки закрыты")
        elif not q.get("live"):
            out["reason"] = "Букмекер ещё не перевёл матч в live"
        elif q.get("series") is None and q.get("score_kind") == "rounds":
            out["reason"] = "Букмекер не даёт счёт карт — рынки закрыты"
        else:
            n0 = sum(q.get("series") or (0, 0)) + 1
            groups, score, n, rounds, reason = build_live(ev, bo, q, _snap_child(q, n0))
            out.update(groups=groups, score=list(score), map_no=n, rounds=list(rounds) if rounds else None, reason=reason,
                       src="fonbet", age=q.get("age"))
    if not out["groups"] and not out["reason"]:
        out["reason"] = "Рынков сейчас нет"
    out["tabs"] = tabs_of(out["groups"])
    out["open"] = bool(out["groups"])
    _vcache[eid] = (time.time(), out)
    return out


def find_item(v, market, pick):
    for g in v["groups"]:
        for it in g["items"]:
            if it["market"] == market and it["pick"] == pick:
                return g, it
    return None, None


# ====================================================================== API
def _ev_or_404(eid):
    with db() as conn:
        ev = load_event(conn, eid)
    if not ev:
        raise HTTPException(404, "Матч не найден")
    return ev


@router.get("/available")
def available(request: Request):
    """Для карточек ленты: {event_id: {n — сколько доп. исходов, src — откуда П1/П2, bo, live}} (кеш 30 с)."""
    auth(request)
    if time.time() - _avail["t"] < 30:
        return {"events": _avail["data"], "enabled": ENABLED}
    if _pre["t"] == 0:
        maybe_discover()
    data = {}
    if ENABLED:
        for ev in _feed_events():
            if ev["status"] != "open" or _started(ev):
                continue
            ev.update(home_logo=None, away_logo=None)
            try:
                v = view(ev)
            except Exception as e:
                log.info("esm view %s: %s", ev["id"], e)
                continue
            n = sum(len(g["items"]) for g in v["groups"])
            data[str(ev["id"])] = {"n": n, "src": ev["src"] or "model", "bo": v["bo"]}
    _avail.update(t=time.time(), data=data)
    return {"events": data, "enabled": ENABLED}


@router.get("/event/{eid}")
def event(eid: int, request: Request):
    uid = int(auth(request)["id"])
    ev = _ev_or_404(eid)
    v = dict(view(ev))
    with db() as conn:
        v["my_bets"] = [bet_view(dict(zip(KEYS, r))) for r in all_(
            conn, f"SELECT {COLS} FROM esm_bets WHERE user_id=? AND event_id=? ORDER BY id DESC LIMIT 30", (uid, int(eid)))]
    v["admin"] = uid in (core.ctx.admin_ids or set())
    return v


def _insert(user, uid, ev, v, g, it, amount, odds, phase):
    label = f"{g['title']}: {it['label']}"
    mk = it["market"].split(":")
    map_no = int(mk[1]) if len(mk) > 1 and mk[0] != "tot" else 0
    score = v.get("score") or [0, 0]
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        core.check_self_ban(conn, uid)
        core.adjust(conn, uid, -amount, "bet", f"Ставка {ev['sport']}: {ev['title']} — {label} (кф {odds:.2f})", ref=f"event:{ev['id']}")
        stamp = now_iso()
        conn.execute("""INSERT INTO esm_bets (user_id, event_id, sport, phase, market, pick, label, map_no, best_of, maps_home, maps_away,
                         src, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (uid, ev["id"], ev["sport"], phase, it["market"], it["pick"], label, map_no, v["bo"] or 0, score[0], score[1],
                      it.get("src"), amount, odds, stamp))
        row = conn.execute("SELECT id FROM esm_bets WHERE user_id=? AND event_id=? AND created_at=? ORDER BY id DESC LIMIT 1",
                           (uid, ev["id"], stamp)).fetchone()
        core.on_wager(conn, uid, amount, "match")
        core.quest_event(conn, uid, "match_bet", 1)
        bal = core.balance_of(conn, uid)
    _vcache.pop(ev["id"], None)
    return {"ok": True, "id": row[0] if row else None, "odds": odds, "label": label, "amount": amount,
            "potential": core.pay(amount, odds), "balance": bal, "unlocked": core.pop_unlocked()}


@router.post("/bet")
def bet(request: Request, body: dict = Body(...)):
    """Прематч — ставка сразу; live — заявка (token), подтверждение через ESM_DELAY секунд на /bet/confirm."""
    user = auth(request)
    uid = int(user["id"])
    try:
        eid, market, pick, seen = int(body.get("event_id")), str(body.get("market")), str(body.get("pick")), float(body.get("odds"))
    except Exception:
        raise HTTPException(400, "Неверные данные")
    amount = core.check_amount(body.get("amount"), MIN_BET, MAX_BET)
    ev = _ev_or_404(eid)
    v = view(ev, fresh=phase_of(ev) == "live")
    if not v["groups"]:
        raise HTTPException(409, v.get("reason") or "Рынки закрыты")
    g, it = find_item(v, market, pick)
    if not it:
        raise HTTPException(409, "Рынок закрыт или линия изменилась — обновите рынки")
    if it["odds"] < seen - 0.004:
        return {"ok": False, "changed": True, "odds": it["odds"]}
    with db() as conn:
        if core.balance_of(conn, uid) < amount:
            raise HTTPException(400, "Недостаточно PTS")
    if v["phase"] == "pre":
        return _insert(user, uid, ev, v, g, it, amount, it["odds"], "pre")
    token = secrets.token_urlsafe(12)
    with _plock:
        for t in [t for t, p in _pending.items() if p["uid"] == uid or time.time() - p["t"] > CONFIRM_WINDOW * 2]:
            _pending.pop(t, None)
        _pending[token] = {"uid": uid, "eid": eid, "market": market, "pick": pick, "odds": it["odds"], "amount": amount,
                           "score": v.get("score"), "t": time.time()}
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
    ev = _ev_or_404(p["eid"])
    v = view(ev, fresh=True)
    if v["phase"] != "live" or not v["groups"]:
        raise HTTPException(409, f"Рынок закрыт: {v.get('reason') or 'недоступен'}")
    if v.get("score") != p["score"]:
        raise HTTPException(409, "Счёт серии изменился — сделайте ставку ещё раз")
    g, it = find_item(v, p["market"], p["pick"])
    if not it:
        raise HTTPException(409, "Рынок закрыт — сделайте ставку ещё раз")
    if it["odds"] < p["odds"] - 0.004:
        return {"ok": False, "changed": True, "odds": it["odds"], "was": p["odds"]}
    return _insert(user, uid, ev, v, g, it, p["amount"], it["odds"], "live")


@router.get("/mybets")
def my_bets(request: Request, event_id: int = 0):
    uid = int(auth(request)["id"])
    with db() as conn:
        if event_id:
            rows = all_(conn, f"SELECT {COLS} FROM esm_bets WHERE user_id=? AND event_id=? ORDER BY id DESC LIMIT 30", (uid, int(event_id)))
        else:
            rows = all_(conn, f"SELECT {COLS} FROM esm_bets WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,))
    return {"bets": [bet_view(dict(zip(KEYS, r))) for r in rows]}


def bet_view(b):
    b = dict(b)
    b["potential"] = core.pay(b["amount"], b["odds"])
    return b


# ====================================================================== выкуп и история
def _offer_p(b, fresh=False):
    """Текущая честная вероятность исхода ставки (по тем же рынкам, что сейчас в приёме) или (None, причина)."""
    with db() as conn:
        ev = load_event(conn, b["event_id"])
    if not ev:
        return None, "Матч не найден"
    v = view(ev, fresh=fresh)
    g, it = find_item(v, b["market"], b["pick"])
    if not it:
        return None, v.get("reason") or "Рынок закрыт"
    return it["p"], None


def offer_cached(b):
    """Цена выкупа по уже посчитанным рынкам (без сети и базы) — для списка истории; None — нет в кеше или рынок закрыт."""
    if b["status"] != "pending":
        return None
    c = _vcache.get(b["event_id"])
    if not c or time.time() - c[0] > 120:
        return None
    _, it = find_item(c[1], b["market"], b["pick"])
    if not it:
        return None
    offer = int(int(b["amount"]) * float(b["odds"]) * float(it["p"]) * (1 - CASHOUT_MARGIN))
    return offer if offer >= 1 else None


def warm(uid):
    """Перед историей: посчитать рынки матчей, где у игрока есть ставки в ожидании (сеть — вне базы)."""
    try:
        with db() as conn:
            ids = [r[0] for r in all_(conn, "SELECT DISTINCT event_id FROM esm_bets WHERE user_id=? AND status='pending' LIMIT 8", (uid,))]
            evs = [e for e in (load_event(conn, i) for i in ids) if e]
        for ev in evs:
            view(ev)
    except Exception as e:
        log.info("esm warm: %s", e)


def offer_for(b, fresh=False):
    if b["status"] != "pending":
        return None
    p, _ = _offer_p(b, fresh)
    if p is None:
        return None
    offer = int(int(b["amount"]) * float(b["odds"]) * float(p) * (1 - CASHOUT_MARGIN))
    return offer if offer >= 1 else None


def load_bet(conn, uid, bet_id):
    r = one(conn, f"SELECT {COLS} FROM esm_bets WHERE id=? AND user_id=?", (int(bet_id), uid))
    if not r:
        raise HTTPException(404, "Ставка не найдена")
    return dict(zip(KEYS, r))


def cashout(uid, bet_id, expected=None):
    with db() as conn:
        b = load_bet(conn, uid, bet_id)
    if b["status"] != "pending":
        raise HTTPException(400, "Ставка уже рассчитана или выкуплена")
    p, why = _offer_p(b, fresh=True)
    price = int(int(b["amount"]) * float(b["odds"]) * float(p) * (1 - CASHOUT_MARGIN)) if p is not None else 0
    if price < 1:
        raise HTTPException(400, f"Выкуп сейчас недоступен: {why or 'рынок закрыт'}")
    if expected is not None and price < int(expected):
        raise HTTPException(409, f"Цена выкупа изменилась: теперь {money(price)} PTS. Откройте ставку заново.")
    with user_lock(uid), db() as conn:
        cur = conn.execute("UPDATE esm_bets SET status='cashed', payout=?, settled_at=? WHERE id=? AND user_id=? AND status='pending'",
                           (price, now_iso(), int(bet_id), uid))
        if core.changed(cur, conn) != 1:
            raise HTTPException(400, "Ставка уже рассчитана или выкуплена")
        bal = core.adjust(conn, uid, price, "cashout", f"Выкуп ставки: {b['label']}", ref=f"esm:{bet_id}")
    return {"amount": price, "balance": bal}


STATUS = {"won": "won", "lost": "lost", "refund": "void", "cashed": "cashed", "pending": "pending"}


def history_rows(conn, uid, limit):
    rows = all_(conn, f"""SELECT {', '.join('b.' + k for k in KEYS)}, e.title FROM esm_bets b LEFT JOIN events e ON e.id=b.event_id
                          WHERE b.user_id=? ORDER BY b.id DESC LIMIT ?""", (uid, limit))
    out = []
    for r in rows:
        b = dict(zip(KEYS, r[:len(KEYS)]))
        b["title"] = r[len(KEYS)]
        out.append(b)
    return out


def history_item(b, with_offer=True):
    sport = f"{b['sport']} · {'Live' if b['phase'] == 'live' else 'Доп. рынок'}"
    status = STATUS.get(b["status"], "pending")
    choice = f"{'📈 Live: ' if b['phase'] == 'live' else '🎮 '}{b['label']}"
    result = None if status == "pending" else ("void" if status == "void" else None)
    leg = {"title": b.get("title") or sport, "sport": sport, "choice": choice, "label": choice, "odds": b["odds"], "result": result,
           "status": status}
    return {"id": b["id"], "kind": "esm", "choice": choice, "points": b["amount"], "locked_odds": b["odds"], "status": status,
            "created_at": b["created_at"], "title": b.get("title") or sport, "sport": sport, "result": result, "legs": [leg],
            "cashout": b["payout"] if b["status"] == "cashed" else None,
            "cashout_offer": (offer_cached(b) if with_offer else None) if b["status"] == "pending" else None,
            "live": b["phase"] == "live", "label": choice, "payout": b["payout"]}


# ====================================================================== расчёт
def _age(b, now):
    try:
        return (now - datetime.fromisoformat(b["created_at"])).total_seconds()
    except (TypeError, ValueError):
        return 0


def panda_result(ext):
    """PandaScore /matches/{id}: {status, maps: {карта: home/away}, final: (H, A) | None} (первый соперник = хозяин ленты)."""
    from . import feed
    if not feed.PANDA_TOKEN or not str(ext or "").startswith("ps:"):
        return None
    m = feed._panda(f"/matches/{str(ext).rsplit(':', 1)[-1]}")
    opp = [o["opponent"]["id"] for o in m.get("opponents", []) if o.get("opponent")]
    if len(opp) != 2:
        return None
    maps = {}
    for gm in m.get("games") or []:
        w = (gm.get("winner") or {}).get("id")
        if gm.get("status") == "finished" and w in opp and gm.get("position"):
            maps[int(gm["position"])] = "home" if w == opp[0] else "away"
    final = None
    if m.get("status") == "finished":
        sc = {r.get("team_id"): r.get("score") for r in (m.get("results") or [])}
        if isinstance(sc.get(opp[0]), int) and isinstance(sc.get(opp[1]), int):
            final = (sc[opp[0]], sc[opp[1]])
    return {"status": m.get("status"), "maps": maps, "final": final}


def _panda_cached(ev, want):
    c = _panda.get(ev["id"])
    if c and (c["data"] and c["data"].get("status") in ("finished", "canceled") or time.time() - c["t"] < PANDA_RETRY):
        return c["data"]
    if not want:
        return c["data"] if c else None
    try:
        data = panda_result(ev["ext"])
    except Exception as e:
        log.info("esm panda %s: %s", ev["ext"], e)
        data = c["data"] if c else None
    _panda[ev["id"]] = {"t": time.time(), "data": data}
    return data


def _od_get(url, params=None):
    r = requests.get(url, params=params or {}, timeout=15, headers={"User-Agent": "MSPBETS/1.0"})
    if r.status_code != 200:
        return None
    return r.json()


def _od_pro():
    if time.time() - _od["pro_t"] < OD_PRO_TTL:
        return _od["pro"]
    _od["pro_t"] = time.time()
    rows = []
    try:
        page = _od_get(OD_PRO) or []
        rows += page
        if page and len(page) >= 100:
            more = _od_get(OD_PRO, {"less_than_match_id": min(int(x["match_id"]) for x in page)}) or []
            rows += more
    except Exception as e:
        log.info("esm opendota pro: %s", e)
        return _od["pro"]
    _od["pro"] = rows
    return rows


def dota_series(ev, pro):
    """Карты серии по OpenDota proMatches: {номер: {match_id, kills, dur, home_radiant, winner}}."""
    from .dotalive import same_team
    try:
        t0 = datetime.fromisoformat(ev["starts_at"]).timestamp()
    except (TypeError, ValueError):
        return {}
    games = []
    for g in pro or []:
        rn, dn, st = g.get("radiant_name"), g.get("dire_name"), g.get("start_time") or 0
        if not rn or not dn or not (t0 - 2 * 3600 <= st <= t0 + 10 * 3600):
            continue
        if same_team(rn, ev["home"]) and same_team(dn, ev["away"]):
            games.append((g, True))
        elif same_team(rn, ev["away"]) and same_team(dn, ev["home"]):
            games.append((g, False))
    if not games:
        return {}
    by = {}
    for g, hr in games:
        by.setdefault(g.get("series_id") or 0, []).append((g, hr))
    best = max(by.values(), key=len)
    out = {}
    for i, (g, hr) in enumerate(sorted(best, key=lambda x: x[0].get("start_time") or 0), 1):
        rw = g.get("radiant_win")
        out[i] = {"match_id": g.get("match_id"), "kills": (g.get("radiant_score") or 0) + (g.get("dire_score") or 0),
                  "dur": (g.get("duration") or 0) / 60.0, "home_radiant": hr,
                  "winner": None if rw is None else ("home" if bool(rw) == hr else "away")}
    return out


def od_objectives(m, home_radiant):
    """Первая кровь / Рошан / башня по objectives OpenDota: home / away / 'none' (не было) или None (матч не разобран)."""
    objs = m.get("objectives") if m else None
    if not objs:
        return None
    res = {"fb": None, "rosh": None, "tower": None}
    for o in sorted(objs, key=lambda x: x.get("time") or 0):
        t = o.get("type")
        if t == "CHAT_MESSAGE_FIRSTBLOOD" and res["fb"] is None:
            slot = o.get("player_slot", o.get("slot"))
            if isinstance(slot, int):
                rad = slot < 128 if o.get("player_slot") is not None else slot < 5
                res["fb"] = "home" if rad == home_radiant else "away"
        elif t == "CHAT_MESSAGE_ROSHAN_KILL" and res["rosh"] is None and o.get("team") in (2, 3):
            res["rosh"] = "home" if (o["team"] == 2) == home_radiant else "away"
        elif t == "building_kill" and res["tower"] is None and "tower" in str(o.get("key") or ""):
            rad_lost = "goodguys" in str(o.get("key"))
            res["tower"] = "home" if (not rad_lost) == home_radiant else "away"
    for k in ("rosh", "tower"):
        if res[k] is None:
            res[k] = "none"
    if res["fb"] is None:
        res["fb"] = "none"
    return res


def _od_match(mid):
    c = _od["match"].get(mid)
    if c is not None:
        return c
    if time.time() - _od["match_t"].get(mid, 0) < OD_RETRY:
        return None
    _od["match_t"][mid] = time.time()
    try:
        m = _od_get(OD_MATCH.format(int(mid)))
    except Exception as e:
        log.info("esm opendota match %s: %s", mid, e)
        return None
    if m and m.get("objectives"):
        _od["match"][mid] = m
    return m


def results(ev, bets, now):
    """Всё, что известно об итогах матча: {void, settled, final, maps, rounds, conflict_maps, conflict, dota, played}."""
    eid = ev["id"]
    with db() as conn:
        rows = all_(conn, "SELECT map_no, winner, r_home, r_away FROM esm_maps WHERE event_id=?", (eid,))
        other = []
        for tbl in ("cs_map_results", "dota_map_results"):
            try:
                other += all_(conn, f"SELECT map_no, winner FROM {tbl} WHERE event_id=?", (eid,))
            except Exception:
                pass
    fon, rounds, conflict_maps = {}, {}, set()
    for n, w, rh, ra in rows:
        if w:
            fon[n] = w
        if rh is not None and ra is not None and w and cs_final_ok(rh, ra, w):
            rounds[n] = (rh, ra)
    for n, w in other:
        if n in fon and fon[n] != w:
            conflict_maps.add(n)
        fon.setdefault(n, w)
    settled = ev["status"] == "settled"
    started_long = _started(ev, now - timedelta(minutes=30))
    panda = _panda_cached(ev, want=settled or started_long)
    pmaps = (panda or {}).get("maps") or {}
    maps = dict(fon)
    for n, w in pmaps.items():
        if n in maps and maps[n] != w:
            conflict_maps.add(n)
        maps.setdefault(n, w)
    for n in conflict_maps:
        maps.pop(n, None)
        rounds.pop(n, None)
    bo = max([b["best_of"] for b in bets] + [guess_bo(ev)])
    need = need_of(bo)
    fon_final = None
    k, h, a = 1, 0, 0
    while k in fon and k not in conflict_maps:
        h, a = h + (fon[k] == "home"), a + (fon[k] == "away")
        k += 1
        if (need and max(h, a) >= need) or (bo == 2 and h + a == 2):
            fon_final = (h, a)
            break
    pfinal = (panda or {}).get("final")
    conflict = None
    if pfinal and fon_final and tuple(pfinal) != fon_final:
        conflict = f"счёт серии: Fonbet {fon_final[0]}:{fon_final[1]}, PandaScore {pfinal[0]}:{pfinal[1]}"
    final = tuple(pfinal) if pfinal else (fon_final if settled else None)
    if final and settled and ev["result"] in ("1", "2", "X"):
        want = "1" if final[0] > final[1] else "2" if final[1] > final[0] else "X"
        if want != ev["result"]:
            conflict = conflict or f"счёт {final[0]}:{final[1]} не совпал с итогом ленты «{ev['result']}»"
    if conflict_maps:
        conflict = conflict or f"победитель карт {sorted(conflict_maps)} у источников разный"
    void = settled and ev["result"] not in ("1", "2", "X")
    if (panda or {}).get("status") == "canceled":
        void = True
    dota = {}
    if ev["kind"] == "dota" and any(b["market"].split(":")[0] in ("kills", "dur", "fb", "rosh", "tower") for b in bets) and started_long:
        try:
            dota = dota_series(ev, _od_pro())
            if any(b["market"].split(":")[0] in ("fb", "rosh", "tower") for b in bets):
                for n, g in dota.items():
                    if any(b["map_no"] == n and b["market"].split(":")[0] in ("fb", "rosh", "tower") for b in bets) and g.get("match_id"):
                        g["obj"] = od_objectives(_od_match(g["match_id"]), g["home_radiant"])
        except Exception as e:
            log.info("esm dota stats %s: %s", eid, e)
    return {"void": void, "settled": settled, "final": final if not conflict else None, "maps": maps, "rounds": rounds,
            "conflict_maps": conflict_maps, "conflict": conflict, "dota": dota, "bo": bo,
            "played": sum(final) if final and not conflict else None}


def grade(market, pick, R):
    """won / lost / refund по итогам R, None — ещё неизвестно."""
    if R["void"]:
        return "refund"
    parts = market.split(":")
    kind = parts[0]
    final, played, maps = R["final"], R["played"], R["maps"]
    if kind == "cs":
        if R["conflict"]:
            return "refund"
        return None if not final else ("won" if pick == f"{final[0]}:{final[1]}" else "lost")
    if kind == "one":
        if any(w == pick for w in maps.values()):
            return "won"
        if R["conflict"]:
            return "refund"
        if not final:
            return None
        return "won" if (final[0] if pick == "home" else final[1]) >= 1 else "lost"
    if kind == "tot":
        L = float(parts[1])
        known, k = 0, 1
        while k in maps:
            known, k = known + 1, k + 1
        if known > L:
            return "won" if pick == "over" else "lost"
        if R["conflict"]:
            return "refund"
        if not final:
            return None
        return "won" if (sum(final) > L) == (pick == "over") else "lost"
    n = int(parts[1])
    if n in R["conflict_maps"]:
        return "refund"
    if played is not None and n > played:
        return "refund"                              # карта не сыграна
    if kind == "map":
        w = maps.get(n)
        return None if not w else ("won" if w == pick else "lost")
    if kind in ("rtot", "rhcp"):
        rr = R["rounds"].get(n)
        if rr:
            L = float(parts[2])
            if kind == "rtot":
                return "won" if (sum(rr) > L) == (pick == "over") else "lost"
            home_cover = rr[0] - rr[1] + L > 0
            return "won" if home_cover == (pick == "home") else "lost"
        if R["settled"] or R["conflict"]:
            return "refund"                          # финальный счёт раундов не поймали
        return None
    if kind in ("kills", "dur"):
        g = R["dota"].get(n)
        if not g:
            return None
        L = float(parts[2])
        val = g["kills"] if kind == "kills" else g["dur"]
        return "won" if (val > L) == (pick == "over") else "lost"
    if kind in ("fb", "rosh", "tower"):
        g = R["dota"].get(n)
        obj = (g or {}).get("obj")
        if not obj:
            return None
        w = obj.get(kind)
        if w == "none":
            return "refund"
        return None if not w else ("won" if w == pick else "lost")
    return "refund"


def _flag(eid, title, note):
    if eid in _flagged:
        return
    _flagged.add(eid)
    try:
        with db() as conn:
            cur = conn.execute("INSERT OR IGNORE INTO esm_flags (event_id, note, created_at) VALUES (?,?,?)", (eid, note[:300], now_iso()))
            if core.changed(cur, conn) == 1 and core.ctx.admin_ids:
                core.notify_many(conn, [(a, f"⚠️ <b>Доп. рынки киберспорта: возврат</b>\n{title}\n{note}") for a in core.ctx.admin_ids])
    except Exception as e:
        log.warning("esm flag: %s", e)


def settle(limit=400):
    """Фоновая сверка (wave1, раз в минуту): рассчитать доп. рынки. Чтение отдельно, сеть вне базы, записи короткие."""
    with db() as conn:
        rows = [dict(zip(KEYS, r)) for r in all_(conn, f"SELECT {COLS} FROM esm_bets WHERE status='pending' ORDER BY id LIMIT ?", (limit,))]
        if not rows:
            return 0
        evs = {}
        for eid in {b["event_id"] for b in rows}:
            ev = load_event(conn, eid)
            if ev:
                evs[eid] = ev
    now = datetime.now(timezone.utc)
    by = {}
    for b in rows:
        by.setdefault(b["event_id"], []).append(b)
    n, notes = 0, []
    for eid, bets in by.items():
        ev = evs.get(eid)
        if ev and not _started(ev, now):
            continue
        try:
            R = results(ev, bets, now) if ev else None
        except Exception as e:
            log.warning("esm results %s: %s", eid, e)
            continue
        if R and R["conflict"]:
            _flag(eid, ev["title"], R["conflict"])
        for b in bets:
            res = grade(b["market"], b["pick"], R) if R else None
            if res is None and _age(b, now) > REFUND_AFTER:
                res = "refund"
            if not res:
                continue
            pay = core.pay(b["amount"], b["odds"]) if res == "won" else b["amount"] if res == "refund" else 0
            title = (ev or {}).get("title") or b["sport"]
            with user_lock(int(b["user_id"])), db() as conn:
                cur = conn.execute("UPDATE esm_bets SET status=?, payout=?, settled_at=? WHERE id=? AND status='pending'",
                                   (res, pay, now_iso(), b["id"]))
                if core.changed(cur, conn) != 1:
                    continue
                if res == "won":
                    core.adjust(conn, b["user_id"], pay, "win", f"Выигрыш: {title} — {b['label']}", ref=f"esm:{b['id']}")
                    notes.append((int(b["user_id"]), f"🎮 <b>Ставка сыграла!</b>\n{title}\n{b['label']} · кф {b['odds']:.2f}\n"
                                                     f"+<b>{money(pay)} PTS</b> на балансе"))
                elif res == "refund":
                    core.adjust(conn, b["user_id"], pay, "refund", f"Возврат: {title} — {b['label']}", ref=f"esm:{b['id']}")
                n += 1
    if notes:
        try:
            with db() as conn:
                core.notify_many(conn, notes)
        except Exception as e:
            log.warning("esm notify: %s", e)
    return n


def tick():
    """Раз в минуту из wave1: поиск в линии (не чаще DISC_TTL), слежение за live-матчами со ставками, расчёт."""
    n = 0
    try:
        with db() as conn:
            has = one(conn, "SELECT COUNT(*) FROM events WHERE sport IN ('Dota 2', 'CS2') AND status IN ('open', 'closed')")
        if has and has[0]:
            maybe_discover()
    except Exception as e:
        log.info("esm tick discover: %s", e)
    try:
        ensure_watch()
    except Exception as e:
        log.info("esm tick watch: %s", e)
    n += settle()
    return n


# ====================================================================== админ: факторы Fonbet
def _admin(request):
    user = auth(request)
    if int(user["id"]) not in (core.ctx.admin_ids or set()):
        raise HTTPException(403, "Только для админа")
    return user


@router.get("/admin/status")
def admin_status(request: Request):
    _admin(request)
    now = time.time()
    with _lock:
        pairs = {str(e): {"fid": p["m"]["fid"], "teams": f"{p['m']['t1']} — {p['m']['t2']}", "swap": p["swap"], "kind": p["kind"],
                          "maps": sorted(p["m"]["children"]), "live": p["m"].get("live")} for e, p in _pairs.items()}
        return {"enabled": ENABLED, "overlay": OVERLAY, "line_age": round(now - _pre["ok_t"]) if _pre["ok_t"] else None,
                "line_err": _pre["err"], "in_line": _pre["n"], "pairs": pairs, "snapshots": len(_snapf),
                "watch": {"on": _watch["on"], "events": [ev["id"] for ev, _ in _watch["targets"]]},
                "tracking": {str(k): {"series": v["series"], "map_no": v["map_no"], "rounds": {str(n): r for n, r in v["rounds"].items()}}
                             for k, v in _trk.items()},
                "hcp_pairs": HCP_PAIRS, "tot_pairs": TOT_PAIRS}


@router.get("/admin/factors")
def admin_factors(request: Request, event_id: int = 0, q: str = "", kind: str = ""):
    """Проба с сервера: все факторы одного матча Fonbet (события матча и карт, кэф, параметр pt, блок) — чтобы сверить
    номера факторов фор/тоталов карт и раундов. event_id — матч из ленты; иначе q — часть названия команды, kind — dota / cs."""
    _admin(request)
    from . import fonodds
    t0 = time.time()
    m = None
    if event_id and event_id in _pairs:
        m = _pairs[event_id]["m"]
    else:
        line, _ = fonodds._http_get("/events/listBase", {"lang": "ru", "scopeMarket": 1600}, fonodds.LINE_TIMEOUT)
        kinds = [kind] if kind in ("dota", "cs") else ["cs", "dota"]
        ms = [x for k in kinds for x in fonodds.sport_matches(line, k)]
        del line
        ql = q.strip().casefold()
        cand = [x for x in ms if not ql or ql in x["t1"].casefold() or ql in x["t2"].casefold()]
        cand.sort(key=lambda x: (not x["children"], x["live"]))
        m = cand[0] if cand else None
    if not m:
        return {"ok": False, "note": "матч не найден в линии", "ms": round((time.time() - t0) * 1000)}
    p, size = fonodds._http_get("/events/event", {"lang": "ru", "eventId": m["fid"], "scopeMarket": 1600}, fonodds.EVENT_TIMEOUT)
    evs = [{"id": e.get("id"), "name": e.get("name"), "parentId": e.get("parentId"), "level": e.get("level"), "place": e.get("place"),
            "kind": e.get("kind"), "rootKind": e.get("rootKind")} for e in p.get("events") or [] if isinstance(e, dict)]
    facs = {}
    for c in p.get("customFactors") or []:
        if isinstance(c, dict) and "e" in c:
            facs[str(c["e"])] = [{k: f.get(k) for k in ("f", "v", "pt", "p", "b") if k in f} for f in c.get("factors") or [] if isinstance(f, dict)]
    return {"ok": True, "match": f"{m['t1']} — {m['t2']}", "fid": m["fid"], "live": m.get("live"), "tour": m.get("tour"), "bytes": size,
            "events": evs, "factors": facs, "blocks": p.get("eventBlocks"), "miscs": p.get("eventMiscs"),
            "known": {"921/923": "П1/П2", "922": "ничья", "927/928": "фора 1/2 (pt — линия команды 1)", "930/931": "тотал больше/меньше"},
            "ms": round((time.time() - t0) * 1000)}


def _reset_for_tests():
    with _lock:
        _pre.update(t=0.0, ok_t=0.0, busy=False, err=None, matches={"dota": [], "cs": []}, n={})
        _pairs.clear()
        _facs.clear()
        _snapf.clear()
    for d in (_bo_ext, _trk, _panda, _vcache, _pending):
        d.clear()
    _od.update(pro_t=0.0, pro=[], match={}, match_t={})
    _avail.update(t=0.0, data={})
    _watch.update(on=False, targets=[], t=0.0)
    _flagged.clear()
    try:
        from . import fononline
        fononline.reset()
    except Exception:
        pass
