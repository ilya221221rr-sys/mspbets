"""
extras/dotalive.py — 🔴 «Dota 2 Live»: просмотр идущих профессиональных матчей (счёт, время, золото, герои, предметы, мини-карта).

Источники (выбирается автоматически):
  1) Steam Web API IDOTA2Match_570/GetLiveLeagueGames — если задан STEAM_API_KEY (бесплатный ключ:
     https://steamcommunity.com/dev/apikey). Полный скорборд: K/D/A, добивания, золото, уровень, предметы,
     позиции героев на карте, башни, бараки, таймер Рошана, пики и баны. Задержка трансляции ~2 минуты.
  2) OpenDota /api/live — без ключа (запасной вариант, или если Steam не ответил): счёт, время, разница в золоте,
     герои и ники игроков. Без K/D/A и предметов.

Нагрузка: никаких фоновых задач и записей в базу. Источник опрашивается только когда кто-то смотрит экран,
ответ общий для всех и кешируется (Steam — 15 с, OpenDota — 45 с, у неё дневной лимит запросов).
График преимущества копится в памяти по снимкам; завершённый матч ещё 30 минут виден с итоговым счётом.
Матч связывается с нашим событием в ленте (sport = «Dota 2») по названиям команд.

DOTALIVE_FIXTURE=путь.json — вместо сети читать ответ Steam или OpenDota из файла (для тестов).
"""
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests
from fastapi import APIRouter, HTTPException, Request

from .core import all_, auth, db

log = logging.getLogger("mspbets.dotalive")
router = APIRouter(prefix="/api/v2/dotalive")

STEAM_KEY = os.getenv("STEAM_API_KEY", "").strip()
FIXTURE = os.getenv("DOTALIVE_FIXTURE", "").strip()
STEAM_URL = "https://api.steampowered.com/IDOTA2Match_570/GetLiveLeagueGames/v1/"
OD_LIVE = "https://api.opendota.com/api/live"
OD_LEAGUES = "https://api.opendota.com/api/leagues"
STEAM_TTL = int(os.getenv("DOTALIVE_STEAM_TTL", "15"))
OD_TTL = int(os.getenv("DOTALIVE_OD_TTL", "45"))
KEEP_ENDED = 30 * 60          # сколько держать завершённый матч
MAX_POINTS = 400              # точек на графике преимущества
MAX_LIST = 30
SPORT = "Dota 2"
ISO = "%Y-%m-%dT%H:%M:%S+00:00"

_lock = threading.Lock()
_state = {"t": 0.0, "games": {}, "order": [], "source": None, "error": None, "links": {}}
_ended = {}                   # match_id → (время исчезновения, последний снимок)
_hist = {}                    # match_id → [(секунда игры, преимущество Radiant)]
_leagues = {"t": 0.0, "map": {}, "busy": False}


# ------------------------------- разбор ответов -------------------------------
def _i(v, d=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return d


def _bits(v, mask):
    return bin(_i(v) & mask).count("1")


def _side(name=None, tid=None):
    return {"name": name or None, "id": _i(tid) or None, "score": 0, "series_wins": 0, "towers": None, "barracks": None,
            "players": [], "picks": [], "bans": [], "net_worth": None}


def norm_steam(g):
    """Игра из GetLiveLeagueGames → общий формат."""
    rt, dt = g.get("radiant_team") or {}, g.get("dire_team") or {}
    rad, dire = _side(rt.get("team_name"), rt.get("team_id")), _side(dt.get("team_name"), dt.get("team_id"))
    rad["series_wins"], dire["series_wins"] = _i(g.get("radiant_series_wins")), _i(g.get("dire_series_wins"))
    names, lobby = {}, {0: [], 1: []}
    for p in g.get("players") or []:
        names[_i(p.get("account_id"))] = p.get("name") or ""
        if _i(p.get("team"), -1) in (0, 1):
            lobby[_i(p.get("team"))].append(p)
    sb = g.get("scoreboard") or {}
    detailed = False
    for side, key, team in ((rad, "radiant", 0), (dire, "dire", 1)):
        s = sb.get(key) or {}
        side["score"] = _i(s.get("score"))
        if s.get("tower_state") is not None:
            side["towers"] = _bits(s.get("tower_state"), 0x7FF)
        if s.get("barracks_state") is not None:
            side["barracks"] = _bits(s.get("barracks_state"), 0x3F)
        side["picks"] = [_i(x.get("hero_id")) for x in (s.get("picks") or []) if _i(x.get("hero_id"))]
        side["bans"] = [_i(x.get("hero_id")) for x in (s.get("bans") or []) if _i(x.get("hero_id"))]
        sp = s.get("players") or []
        if sp:
            detailed = True
            for p in sorted(sp, key=lambda x: _i(x.get("player_slot"))):
                aid = _i(p.get("account_id"))
                side["players"].append({
                    "name": names.get(aid) or "", "hero": _i(p.get("hero_id")),
                    "k": _i(p.get("kills")), "d": _i(p.get("death", p.get("deaths"))), "a": _i(p.get("assists")),
                    "lh": _i(p.get("last_hits")), "dn": _i(p.get("denies")), "nw": _i(p.get("net_worth")),
                    "lvl": _i(p.get("level")), "gpm": _i(p.get("gold_per_min")), "xpm": _i(p.get("xp_per_min")),
                    "items": [_i(p.get(f"item{n}")) for n in range(6)], "respawn": _i(p.get("respawn_timer")),
                    "x": p.get("position_x"), "y": p.get("position_y"), "ult": _i(p.get("ultimate_state")),
                })
            side["net_worth"] = sum(p["nw"] for p in side["players"])
        else:
            side["players"] = [{"name": p.get("name") or "", "hero": _i(p.get("hero_id"))} for p in lobby[team]]
    lead = rad["net_worth"] - dire["net_worth"] if rad["net_worth"] is not None and dire["net_worth"] is not None else None
    st = g.get("series_type")
    return {
        "id": str(g.get("match_id") or g.get("lobby_id") or ""), "source": "steam", "detailed": detailed,
        "league_id": _i(g.get("league_id")) or None, "league": None,
        "time": _i(sb.get("duration")), "lead": lead, "roshan": _i(sb.get("roshan_respawn_timer")) if sb else None,
        "best_of": {0: 1, 1: 3, 2: 5}.get(_i(st, -1)) if st is not None else None,
        "spectators": _i(g.get("spectators")), "delay": _i(g.get("stream_delay_s")) or None,
        "radiant": rad, "dire": dire,
    }


def norm_od(g):
    """Игра из OpenDota /api/live → общий формат (без K/D/A и предметов)."""
    rad = _side(g.get("team_name_radiant"), g.get("team_id_radiant"))
    dire = _side(g.get("team_name_dire"), g.get("team_id_dire"))
    rad["score"], dire["score"] = _i(g.get("radiant_score")), _i(g.get("dire_score"))
    rad["series_wins"], dire["series_wins"] = _i(g.get("radiant_series_wins")), _i(g.get("dire_series_wins"))
    pl = [p for p in (g.get("players") or []) if isinstance(p, dict)]
    has_team = any("team" in p for p in pl)
    for n, p in enumerate(pl):
        team = _i(p.get("team"), -1) if has_team else (0 if n < 5 else 1)
        if team in (0, 1):
            (rad if team == 0 else dire)["players"].append({"name": p.get("name") or "", "hero": _i(p.get("hero_id"))})
    lead = g.get("radiant_lead")
    return {
        "id": str(g.get("match_id") or g.get("lobby_id") or ""), "source": "opendota", "detailed": False,
        "league_id": _i(g.get("league_id")) or None, "league": None,
        "time": _i(g.get("game_time")), "lead": _i(lead) if lead is not None else None, "roshan": None, "best_of": None,
        "spectators": _i(g.get("spectators")), "delay": _i(g.get("delay")) or None,
        "radiant": rad, "dire": dire, "_ended": bool(_i(g.get("deactivate_time"))),
    }


def is_pro(g):
    """Только турнирные матчи: есть лига или обе команды с названиями."""
    return bool(g["id"]) and (bool(g["league_id"]) or bool(g["radiant"]["name"] and g["dire"]["name"]))


# ------------------------------- загрузка -------------------------------
def _get(url, params=None):
    r = requests.get(url, params=params or {}, timeout=12, headers={"User-Agent": "MSPBETS/1.0"})
    r.raise_for_status()
    return r.json()


def _parse_any(data):
    if isinstance(data, dict):
        return "steam", [norm_steam(g) for g in ((data.get("result") or {}).get("games") or [])]
    if isinstance(data, list):
        return "opendota", [norm_od(g) for g in data if isinstance(g, dict)]
    return None, []


def fetch():
    """(источник, игры, ошибка). Steam при наличии ключа, иначе / при сбое — OpenDota."""
    if FIXTURE:
        with open(FIXTURE, encoding="utf-8") as f:
            src, games = _parse_any(json.load(f))
        return src, games, None
    err = None
    if STEAM_KEY:
        try:
            src, games = _parse_any(_get(STEAM_URL, {"key": STEAM_KEY}))
            return src, games, None
        except Exception as e:  # Steam часто «моргает» — пробуем OpenDota
            err = f"steam: {type(e).__name__}"
            log.warning("Steam live: %s", e)
    try:
        src, games = _parse_any(_get(OD_LIVE))
        return src, games, err
    except Exception as e:
        log.warning("OpenDota live: %s", e)
        return None, None, (err + "; " if err else "") + f"opendota: {type(e).__name__}"


def _league_names():
    """Названия лиг OpenDota — раз в 12 часов, в фоне (ответ большой)."""
    lg = _leagues
    if FIXTURE or lg["busy"] or time.time() - lg["t"] < 12 * 3600:
        return lg["map"]
    lg["busy"] = True

    def run():
        try:
            lg["map"] = {_i(x.get("leagueid")): x.get("name") for x in _get(OD_LEAGUES) if x.get("name")}
            lg["t"] = time.time()
        except Exception as e:
            lg["t"] = time.time() - 11 * 3600  # повторим через час
            log.warning("OpenDota leagues: %s", e)
        finally:
            lg["busy"] = False

    threading.Thread(target=run, daemon=True).start()
    return lg["map"]


# ------------------------------- связь с лентой -------------------------------
_STRIP = re.compile(r"\b(team|esports?|gaming|club|the)\b")


def norm_team(s):
    s = str(s or "").lower().replace("ё", "е")
    s = _STRIP.sub(" ", s)
    return re.sub(r"[^0-9a-zа-я]+", "", s)


def same_team(a, b):
    a, b = norm_team(a), norm_team(b)
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 3 and (a in b or b in a))


def _feed_events():
    now = datetime.now(timezone.utc)
    lo, hi = (now - timedelta(hours=10)).strftime(ISO), (now + timedelta(hours=1)).strftime(ISO)
    with db() as conn:
        rows = all_(conn, """SELECT e.id, e.title, e.status, e.starts_at, f.league, f.home_logo, f.away_logo
                             FROM events e LEFT JOIN feed_events f ON f.event_id=e.id
                             WHERE e.sport=? AND e.starts_at BETWEEN ? AND ?""", (SPORT, lo, hi))
    out = []
    for eid, title, status, starts, league, hl, al in rows:
        p = re.split(r"\s+[—–-]\s+", str(title or ""))
        if len(p) == 2:
            out.append({"id": eid, "title": title, "status": status, "starts_at": starts, "league": league,
                        "home": p[0].strip(), "away": p[1].strip(), "home_logo": hl, "away_logo": al})
    return out


def link(game, events):
    r, d = game["radiant"]["name"], game["dire"]["name"]
    for e in events:
        if same_team(r, e["home"]) and same_team(d, e["away"]):
            return e, False
        if same_team(r, e["away"]) and same_team(d, e["home"]):
            return e, True
    return None, False


# ------------------------------- кеш -------------------------------
def _push_hist(g):
    if g["lead"] is None or g["time"] <= 0:
        return
    pts = _hist.setdefault(g["id"], [])
    if not pts or g["time"] > pts[-1][0]:
        pts.append((g["time"], g["lead"]))
        if len(pts) > MAX_POINTS:
            del pts[: len(pts) - MAX_POINTS]


def refresh(force=False):
    """Обновить кеш, если устарел. Сеть — вне блокировки базы; одновременно грузит только один поток."""
    st = _state
    ttl = STEAM_TTL if st["source"] == "steam" else OD_TTL
    if not force and st["t"] and time.time() - st["t"] < ttl:
        return st
    if not _lock.acquire(blocking=not st["t"]):
        return st  # кто-то уже обновляет — отдаём прежние данные
    try:
        if not force and st["t"] and time.time() - st["t"] < ttl:
            return st
        src, games, err = fetch()
        now = time.time()
        if games is None:
            st.update(t=now - ttl + 10, error=err)  # ошибка — повтор через 10 с
            return st
        leagues = _league_names()
        try:
            events = _feed_events()
        except Exception as e:
            log.warning("dotalive feed: %s", e)
            events = []
        fresh, order = {}, []
        for g in games:
            if not is_pro(g) or g.pop("_ended", False):
                continue
            ev, swap = link(g, events)
            g["event"] = {"id": ev["id"], "title": ev["title"], "status": ev["status"]} if ev else None
            g["league"] = (ev and ev.get("league")) or leagues.get(g["league_id"]) or None
            if ev:
                g["radiant"]["logo"] = ev["away_logo"] if swap else ev["home_logo"]
                g["dire"]["logo"] = ev["home_logo"] if swap else ev["away_logo"]
            _push_hist(g)
            fresh[g["id"]] = g
            order.append(g["id"])
        for mid, g in st["games"].items():  # пропавшие из выдачи — «матч завершён»
            if mid not in fresh:
                _ended[mid] = (now, g)
        for mid in [m for m, (t, _) in _ended.items() if now - t > KEEP_ENDED or m in fresh]:
            _ended.pop(mid, None)
        for mid in [m for m in _hist if m not in fresh and m not in _ended]:
            _hist.pop(mid, None)
        order.sort(key=lambda m: (fresh[m]["event"] is None, -fresh[m]["spectators"]))
        st.update(t=now, games=fresh, order=order, source=src, error=err)
        return st
    finally:
        _lock.release()


def _brief(g):
    side = lambda s: {"name": s["name"], "score": s["score"], "series_wins": s["series_wins"], "logo": s.get("logo"),
                      "heroes": [p["hero"] for p in s["players"]][:5]}
    return {"id": g["id"], "league": g["league"], "time": g["time"], "lead": g["lead"], "best_of": g["best_of"],
            "spectators": g["spectators"], "detailed": g["detailed"], "event": g["event"],
            "radiant": side(g["radiant"]), "dire": side(g["dire"])}


def _meta(st):
    return {"source": st["source"], "age": round(time.time() - st["t"]) if st["t"] else None,
            "refresh": STEAM_TTL if st["source"] == "steam" else OD_TTL, "error": bool(st["error"]) and not st["games"]}


# ------------------------------- API -------------------------------
@router.get("/list")
def live_list(request: Request):
    auth(request)
    st = refresh()
    return {**_meta(st), "games": [_brief(st["games"][m]) for m in st["order"][:MAX_LIST]], "total": len(st["order"])}


@router.get("/match/{mid}")
def live_match(mid: str, request: Request):
    auth(request)
    mid = str(mid)[:32]
    st = refresh()
    g, ended = st["games"].get(mid), False
    if g is None and mid in _ended:
        g, ended = _ended[mid][1], True
    if g is None:
        raise HTTPException(404, "Матч не найден или уже давно завершён")
    return {**_meta(st), "game": g, "ended": ended, "history": _hist.get(mid, [])}


@router.get("/count")
def live_count(request: Request):
    """Для баннера в ленте: сколько матчей идёт сейчас (без деталей)."""
    auth(request)
    st = refresh()
    return {"total": len(st["order"]), "top": [_brief(st["games"][m]) for m in st["order"][:2]]}


def _reset_for_tests():
    _state.update(t=0.0, games={}, order=[], source=None, error=None)
    _ended.clear()
    _hist.clear()

