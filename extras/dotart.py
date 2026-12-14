"""
extras/dotart.py — быстрые данные для экрана «Dota 2 Live»: Steam GetRealtimeStats поверх GetLiveLeagueGames.

Зачем: GetLiveLeagueGames (основной источник extras/dotalive.py) Valve обновляет примерно раз в 20 секунд — сколько ни
спрашивай каждые 5 с, приходит тот же снимок. GetRealtimeStats (данные «живого» просмотра в клиенте Dota) обновляется
чаще: время, счёт убийств, золото, K/D/A, уровни и позиции героев. Нужен server_steam_id игры — он есть в
GetTopLiveGame (топ live-игр, партнёры 0–3), его ищем не чаще раза в минуту и только для игр, которые сейчас смотрят.

Что делается:
  * только для игр, открытых на экране за последние RT_VIEW_S секунд (не больше RT_MAX одновременно) — лимит Steam
    100 000 запросов в сутки не трогаем;
  * снимок realtime накладывается, только если он НЕ старее данных лиги (время игры не меньше);
  * координаты героев в realtime нормированы (примерно −0.5…0.5); перевод в координаты карты подбирается по башням:
    realtime отдаёт башни с координатами, а у нас есть координаты башен текущего патча (web/dotamap.js) — линейная
    подгонка по ним (с проверкой ошибки). Не сошлось — позиции героев остаются из данных лиги.
  * при любой ошибке экран работает как раньше (данные лиги).

DOTALIVE_REALTIME=0 — выключить. Valve не документирует частоту обновления — фактическую видно в подписи экрана
(«данные обновились N с назад») и в админской строке.
"""
import json
import logging
import math
import os
import threading
import time

log = logging.getLogger("mspbets.dotart")

ON = os.getenv("DOTALIVE_REALTIME", "1").strip().lower() not in ("0", "false", "no", "off")
TOP_URL = "https://api.steampowered.com/IDOTA2Match_570/GetTopLiveGame/v1/"
RT_URL = "https://api.steampowered.com/IDOTA2MatchStats_570/GetRealtimeStats/v1/"
RT_VIEW_S = 40
RT_MAX = 3
TOP_TTL = 60
PARTNERS = (0, 1, 2, 3)
FIT_MAX_RMS = 700.0
MAP_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "dotamap.js")

_viewed = {}       # match_id → когда открывали экран матча
_sid = {}          # match_id → server_steam_id
_top = {"t": 0.0, "err": None}
_snap = {}         # match_id → (когда получили, данные realtime)
_busy = set()      # что сейчас грузится в фоне ("top" / match_id) — не запускаем второй раз
_bg = {"wait": False}   # тесты: ждать фоновые загрузки (как раньше, синхронно)
_fit = {}          # match_id → (ax, bx, ay, by) или None
_towers = {"list": None}
_lock = threading.Lock()


def _i(v, d=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return d


def _get(url, params):
    from .dotalive import _get as get
    return get(url, params)


def viewed(mid):
    _viewed[str(mid)] = time.time()


# ------------------------------- координаты -------------------------------
def tower_world():
    """Башни текущего патча в координатах мира: [(команда 'r'/'d', ярус, x, y)] (из web/dotamap.js, проценты → мир)."""
    if _towers["list"] is None:
        out = []
        try:
            with open(MAP_JS, encoding="utf-8") as f:
                txt = f.read()
            data = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
            x0, x1, y0, y1 = data.get("crop") or [-8700, 8700, -8800, 8600]
            for t in data.get("towers") or []:
                lx, ty = t["p"]
                out.append((t["team"], int(t["tier"]), x0 + lx / 100 * (x1 - x0), y1 - ty / 100 * (y1 - y0)))
        except Exception as e:
            log.warning("dotart: башни карты не прочитаны: %s", e)
        _towers["list"] = out
    return _towers["list"]


def _linfit(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    if vx <= 1e-12:
        return None
    a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / vx
    return a, my - a * mx


def fit(buildings, towers=None):
    """Подгонка «нормированные координаты realtime → мир» по башням: (ax, bx, ay, by) или None."""
    towers = towers if towers is not None else tower_world()
    pts = []
    for b in buildings or []:
        if _i(b.get("type"), -1) != 0 or b.get("x") is None or b.get("y") is None:
            continue
        team = {2: "r", 3: "d"}.get(_i(b.get("team")))
        if team:
            pts.append((team, _i(b.get("tier")), float(b["x"]), float(b["y"])))
    if len(pts) < 6 or len(towers) < 6:
        return None
    ax = ay = 16384.0
    bx = by = 0.0
    rms = None
    for _ in range(4):
        pairs = []
        for team, tier, x, y in pts:
            X, Y = ax * x + bx, ay * y + by
            cand = [t for t in towers if t[0] == team and t[1] == tier] or [t for t in towers if t[0] == team]
            best = min(cand, key=lambda t: (t[2] - X) ** 2 + (t[3] - Y) ** 2)
            pairs.append((x, y, best[2], best[3]))
        fx = _linfit([p[0] for p in pairs], [p[2] for p in pairs])
        fy = _linfit([p[1] for p in pairs], [p[3] for p in pairs])
        if not fx or not fy:
            return None
        (ax, bx), (ay, by) = fx, fy
        rms = math.sqrt(sum((ax * p[0] + bx - p[2]) ** 2 + (ay * p[1] + by - p[3]) ** 2 for p in pairs) / len(pairs))
    if rms is None or rms > FIT_MAX_RMS or ax <= 0 or ay <= 0:
        return None
    return ax, bx, ay, by


# ------------------------------- наложение -------------------------------
def apply(g, data, conv=None):
    """Наложить снимок realtime на игру (в общем формате dotalive). True — наложили."""
    m = (data or {}).get("match") or {}
    mid = str(m.get("matchid") or m.get("match_id") or "")
    if mid and mid != str(g["id"]):
        return False
    gt = m.get("game_time")
    if gt is None:
        return False
    gt = _i(gt)
    if gt < (g.get("time") or 0):
        return False                       # данные лиги свежее — realtime не трогаем
    teams = {_i(t.get("team_number")): t for t in data.get("teams") or [] if isinstance(t, dict)}
    if 2 not in teams and 3 not in teams:
        return False
    g["time"] = gt
    for key, num in (("radiant", 2), ("dire", 3)):
        t, side = teams.get(num), g[key]
        if not t:
            continue
        if t.get("score") is not None:
            side["score"] = _i(t["score"])
        by_hero = {p.get("hero"): p for p in side["players"] if p.get("hero")}
        for rp in t.get("players") or []:
            p = by_hero.get(_i(rp.get("heroid")))
            if p is None:
                continue
            for dst, src in (("k", "kill_count"), ("d", "death_count"), ("a", "assists_count"), ("lh", "lh_count"),
                             ("dn", "denies_count"), ("lvl", "level"), ("nw", "net_worth")):
                if rp.get(src) is not None:
                    p[dst] = _i(rp[src])
            if conv and rp.get("x") is not None and rp.get("y") is not None:
                ax, bx, ay, by = conv
                p["x"], p["y"] = round(ax * float(rp["x"]) + bx), round(ay * float(rp["y"]) + by)
            if rp.get("respawn_time") is not None:
                p["respawn"] = max(0, _i(rp["respawn_time"]))
        if side["players"] and all(p.get("nw") is not None for p in side["players"]) and g.get("detailed"):
            side["net_worth"] = sum(p["nw"] for p in side["players"])
    r, d = g["radiant"], g["dire"]
    if r.get("net_worth") is not None and d.get("net_worth") is not None:
        g["lead"] = r["net_worth"] - d["net_worth"]
    g["rt"] = True
    return True


def _lookup():
    """match_id → server_steam_id по GetTopLiveGame (раз в TOP_TTL)."""
    from .dotalive import STEAM_KEY
    if time.time() - _top["t"] < TOP_TTL:
        return
    _top["t"] = time.time()
    err = None
    for p in PARTNERS:
        try:
            d = _get(TOP_URL, {"key": STEAM_KEY, "partner": p})
            for gm in d.get("game_list") or []:
                sid = gm.get("server_steam_id")
                if sid:
                    for k in ("match_id", "lobby_id"):
                        if gm.get(k):
                            _sid[str(gm[k])] = str(sid)
        except Exception as e:
            err = f"{type(e).__name__}"
    _top["err"] = err


def _fetch(mid):
    try:
        from .dotalive import STEAM_KEY
        data = _get(RT_URL, {"key": STEAM_KEY, "server_steam_id": _sid[mid]})
        if isinstance(data, dict) and data.get("match"):
            _snap[mid] = (time.time(), data)
            if _fit.get(mid) is None and data.get("buildings"):
                _fit[mid] = fit(data["buildings"])
    except Exception as e:
        log.info("dotart realtime %s: %s", mid, e)


def _bg_run(key, fn, *args):
    _busy.add(key)
    try:
        fn(*args)
    except Exception as e:
        log.info("dotart %s: %s", key, e)
    finally:
        _busy.discard(key)


def overlay(games, now=None):
    """Для игр, которые сейчас смотрят: подтянуть realtime (параллельно) и наложить. Возвращает число наложенных."""
    from .dotalive import FIXTURE, STEAM_KEY
    now = now or time.time()
    if not ON or FIXTURE or not STEAM_KEY:
        return 0
    want = [g for g in games if now - _viewed.get(str(g["id"]), 0) <= RT_VIEW_S and g.get("source") == "steam"][:RT_MAX]
    if not want:
        return 0
    # Steam отвечает на эти запросы медленно (до 12 с), поэтому грузим В ФОНЕ и не ждём: общий цикл Dota 2 Live
    # (и опрос кэфов Fonbet в нём) не должен стоять. Накладываем то, что уже пришло, — отставание не больше одного цикла.
    th = []
    if any(str(g["id"]) not in _sid for g in want) and "top" not in _busy and time.time() - _top["t"] >= TOP_TTL:
        th.append(threading.Thread(target=_bg_run, args=("top", _lookup), daemon=True))
    for g in want:
        mid = str(g["id"])
        if mid in _sid and mid not in _busy and now - (_snap.get(mid) or (0,))[0] >= 3:
            th.append(threading.Thread(target=_bg_run, args=(mid, _fetch, mid), daemon=True))
    for t in th:
        t.start()
    if _bg["wait"]:
        for t in th:
            t.join(15)
    n = 0
    for g in want:
        s = _snap.get(str(g["id"]))
        if s and now - s[0] < 60 and apply(g, s[1], _fit.get(str(g["id"]))):
            n += 1
    keep = {str(g["id"]) for g in games}
    for d in (_snap, _fit, _viewed):
        for k in [k for k in d if k not in keep and now - (_viewed.get(k) or 0) > 600]:
            d.pop(k, None)
    return n


def status():
    return {"on": ON, "known_sids": len(_sid), "top_err": _top["err"], "snaps": {m: round(time.time() - t) for m, (t, _) in _snap.items()},
            "fit": {m: bool(f) for m, f in _fit.items()}}


def _reset_for_tests():
    _viewed.clear()
    _sid.clear()
    _snap.clear()
    _fit.clear()
    _top.update(t=0.0, err=None)
    _busy.clear()
