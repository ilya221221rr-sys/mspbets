"""
extras/dotalive.py — 🔴 «Dota 2 Live»: просмотр идущих профессиональных матчей (счёт, время, золото, герои, предметы, мини-карта).

Источники (выбирается автоматически):
  1) Steam Web API IDOTA2Match_570/GetLiveLeagueGames — если задан STEAM_API_KEY (бесплатный ключ:
     https://steamcommunity.com/dev/apikey). Полный скорборд: K/D/A, добивания, золото, уровень, предметы,
     позиции героев на карте, башни, бараки, таймер Рошана, пики и баны. Задержка трансляции ~2 минуты.
  2) OpenDota /api/live — без ключа (запасной вариант, или если Steam не ответил): счёт, время, разница в золоте,
     герои и ники игроков. Без K/D/A и предметов.

Нагрузка: никаких фоновых задач и записей в базу. Источник опрашивается только когда кто-то смотрит экран,
ответ общий для всех и кешируется (Steam — 5 с, OpenDota — 45 с, у неё дневной лимит запросов; DOTALIVE_STEAM_TTL /
DOTALIVE_OD_TTL). Матчи ленты читаются из базы раз в минуту. Телефон берёт частоту опроса из ответа сервера (refresh).
График преимущества копится в памяти по снимкам; завершённая карта ещё 30 минут видна с итоговым счётом.
Показываются ТОЛЬКО матчи из нашей ленты ставок (sport = «Dota 2»): игра связывается с событием по названиям команд,
остальные турнирные игры отбрасываются. Если в ленте нет идущих матчей, источник вообще не опрашивается.
Между картами серии игра пропадает из выдачи Steam — матч остаётся в списке как «перерыв» с итогом карты.

Live-ставки (рынки, кэфы, приём, расчёт) — extras/dotabet.py; кэфы считаются здесь же, при каждом обновлении кеша (g["live"]).
Мини-карта — картинка и координаты объектов текущего патча: web/dotamap.js (tools/gen_dota_map.py).
Быстрые данные: GetLiveLeagueGames Valve обновляет ~раз в 20 с; для открытых на экране игр поверх него накладывается
GetRealtimeStats (extras/dotart.py) — время, счёт, золото, K/D/A и позиции героев обновляются чаще. g["data_age"] —
сколько секунд назад данные игры реально менялись (видно в подписи экрана).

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

from . import dotabet, dotart, fonodds
from .core import all_, auth, db

log = logging.getLogger("mspbets.dotalive")
router = APIRouter(prefix="/api/v2/dotalive")

STEAM_KEY = os.getenv("STEAM_API_KEY", "").strip()
FIXTURE = os.getenv("DOTALIVE_FIXTURE", "").strip()
STEAM_URL = "https://api.steampowered.com/IDOTA2Match_570/GetLiveLeagueGames/v1/"
OD_LIVE = "https://api.opendota.com/api/live"
OD_LEAGUES = "https://api.opendota.com/api/leagues"
STEAM_TTL = max(3, int(os.getenv("DOTALIVE_STEAM_TTL", "5")))   # Steam: лимит 100 000 запросов/сутки — 5 с хватает с запасом
OD_TTL = max(30, int(os.getenv("DOTALIVE_OD_TTL", "45")))       # OpenDota без ключа: ~2 000/сутки — чаще нельзя
EVENTS_TTL = int(os.getenv("DOTALIVE_EVENTS_TTL", "60"))        # список матчей ленты из базы — не чаще раза в минуту
KEEP_ENDED = 30 * 60          # сколько держать завершённый матч
MAX_POINTS = 400              # точек на графике преимущества
MAX_LIST = 30
SPORT = "Dota 2"
ISO = "%Y-%m-%dT%H:%M:%S+00:00"

_lock = threading.Lock()
_state = {"t": 0.0, "games": {}, "order": [], "events": [], "source": None, "error": None}
_ended = {}                   # match_id → (время исчезновения, последний снимок)
_linked = []                  # [(игра, событие ленты, swap)] последнего удачного опроса Steam — для пересчёта кэфов
_hist = {}                    # match_id → [(секунда игры, преимущество Radiant)]
_events = {"t": 0.0, "rows": []}  # кеш матчей Dota 2 из ленты (запрос в базу раз в EVENTS_TTL)
_seen = {}                    # event_id → когда по матчу ленты последний раз были live-данные
_leagues = {"t": 0.0, "map": {}, "busy": False}
_series = {}                  # event_id → {match_id: (сумма побед в серии на старте карты, {команда: (побед, имя)}, время)}
_map_wins = {}                # match_id → (имя команды-победителя карты, когда узнали) — для расчёта live-ставок на карту
_chg = {}                     # match_id → (снимок «время, счёт, золото», когда он последний раз изменился)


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
            "tower_mask": None, "barracks_mask": None, "players": [], "picks": [], "bans": [], "net_worth": None}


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
        if s.get("tower_state") is not None:  # биты: верх T1–T3, центр T1–T3, низ T1–T3, две T4 у трона
            side["towers"] = _bits(s.get("tower_state"), 0x7FF)
            side["tower_mask"] = _i(s.get("tower_state")) & 0x7FF
        if s.get("barracks_state") is not None:  # биты: верх ближ./дальн., центр, низ
            side["barracks"] = _bits(s.get("barracks_state"), 0x3F)
            side["barracks_mask"] = _i(s.get("barracks_state")) & 0x3F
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


# Остаток названия, по которому это ДРУГОЙ состав той же организации: «WBT» ≠ «WBT Academy», «NAVI» ≠ «NAVI Junior»,
# «Vitality» ≠ «Vitality.Bee», «MOUZ» ≠ «MOUZ NXT», «Spirit» ≠ «Spirit 2», женские составы (fe / female / women).
_SQUAD = re.compile(r"^(?:academy|academ|akademiya|akademia|академия|акад|junior|juniors|jr|j|youth|young|youngsters|next|nxt|rising|talent|"
                    r"bee|fe|fem|female|women|w|ladies|girls|a|b|ii|iii|\d+)$|academy|академ|junior|youth|female|women")


def same_team(a, b):
    a, b = norm_team(a), norm_team(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) < 3 or short not in long_:
        return False
    rest = long_.replace(short, "", 1)
    return not _SQUAD.search(rest)   # «Team Spirit» ~ «Spirit», но академия / второй / женский состав — другая команда


def _feed_events():
    """События Dota 2 из нашей ленты ставок, которые могут идти сейчас (не рассчитаны, старт от −8 ч до +30 мин)."""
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
            out.append({"id": eid, "title": title, "status": status, "starts_at": starts, "league": league,
                        "home": p[0].strip(), "away": p[1].strip(), "home_logo": hl, "away_logo": al, "odds_1": o1, "odds_2": o2})
    return out


def _cached_events():
    """Матчи ленты из базы не чаще раза в EVENTS_TTL секунд (лишние запросы к Turso при опросе раз в 5 с не нужны)."""
    c = _events
    if time.time() - c["t"] >= EVENTS_TTL:
        try:
            c["rows"] = _feed_events()
            c["t"] = time.time()
        except Exception as e:
            log.warning("dotalive feed: %s", e)
            c["t"] = time.time() - EVENTS_TTL + 10  # повтор через 10 с, пока — прежний список
    return c["rows"]


def link(game, events):
    """Событие ленты для игры: обе команды совпали; иначе — одна команда совпала точно и других кандидатов с ней нет
    (команда не может играть два матча сразу). Возвращает (событие, порядок_обратный)."""
    r, d = game["radiant"]["name"], game["dire"]["name"]
    for e in events:
        if same_team(r, e["home"]) and same_team(d, e["away"]):
            return e, False
        if same_team(r, e["away"]) and same_team(d, e["home"]):
            return e, True
    nr, nd = norm_team(r), norm_team(d)
    for name, is_r in ((nr, True), (nd, False)):
        if len(name) < 3:
            continue
        cand = [(e, norm_team(e["home"]) == name) for e in events if name in (norm_team(e["home"]), norm_team(e["away"]))]
        if len(cand) == 1:
            e, at_home = cand[0]
            return e, (at_home != is_r)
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
    """Обновить кеш, если устарел. Сеть — вне блокировки базы; одновременно грузит только один поток.
    В кеш попадают ТОЛЬКО игры, связанные с матчами Dota 2 из нашей ленты ставок."""
    st = _state
    ttl = STEAM_TTL if st["source"] == "steam" else OD_TTL
    if not force and st["t"] and time.time() - st["t"] < ttl:
        return st
    if not _lock.acquire(blocking=not st["t"]):
        return st  # кто-то уже обновляет — отдаём прежние данные
    try:
        if not force and st["t"] and time.time() - st["t"] < ttl:
            return st
        events = _cached_events()
        now = time.time()
        if not events:  # в ленте нет идущих матчей Dota 2 — источник даже не дёргаем
            for mid, g in st["games"].items():
                _ended[mid] = (now, g)
            st.update(t=now, games={}, order=[], events=[], source=st["source"], error=None)
            _linked.clear()
            _cleanup(now, {})
            return st
        src, games, err = fetch()
        if games is None:
            # Steam не ответил: игры остаются прежними, но кэфы букмекера всё равно освежаем — иначе они «застывают».
            # Повтор — не позже чем через 10 с (у Steam TTL 5 с — через 5 с).
            live_ids = {str(g["id"]) for g in st["games"].values()}
            _reprice(events, [x for x in _linked if str(x[0]["id"]) in live_ids], now)
            st.update(t=now - max(0, ttl - 10), error=err, events=events)
            return st
        leagues = _league_names()
        fresh, order, linked = {}, [], []
        for g in games:
            if not is_pro(g) or g.pop("_ended", False):
                continue
            ev, swap = link(g, events)
            if not ev:
                continue  # матча нет в ленте ставок — не показываем
            g["event"] = {"id": ev["id"], "title": ev["title"], "status": ev["status"], "swap": bool(swap)}
            g["league"] = ev.get("league") or leagues.get(g["league_id"]) or None
            g["radiant"]["logo"] = ev["away_logo"] if swap else ev["home_logo"]
            g["dire"]["logo"] = ev["home_logo"] if swap else ev["away_logo"]
            _track_series(ev["id"], g, now)
            linked.append((g, ev, swap))
            _seen[ev["id"]] = now
            fresh[g["id"]] = g
            order.append(g["id"])
        try:   # быстрые данные Steam (GetRealtimeStats) для игр, которые сейчас смотрят (extras/dotart.py)
            dotart.overlay([g for g, _, _ in linked], now)
        except Exception as e:
            log.warning("dotart: %s", e)
        for g, _, _ in linked:
            _push_hist(g)
            dotabet.observe(g, now)
            sig = (g["time"], g["radiant"]["score"], g["dire"]["score"], g["lead"])
            if _chg.get(g["id"], (None,))[0] != sig:
                _chg[g["id"]] = (sig, now)
            g["data_age"] = round(now - _chg[g["id"]][1])
        _reprice(events, linked, now)
        _linked[:] = linked
        for mid, g in st["games"].items():  # пропавшие из выдачи — карта завершена
            if mid not in fresh:
                _ended[mid] = (now, g)
        _cleanup(now, fresh)
        dotabet.forget(set(fresh))
        order.sort(key=lambda m: -fresh[m]["spectators"])
        st.update(t=now, games=fresh, order=order, events=events, source=src, error=err)
        return st
    finally:
        _lock.release()


def _reprice(events, linked, now):
    """Освежить снимки live-линии букмекера для идущих матчей (сеть, вне базы) и пересчитать рынки."""
    if linked and dotabet.SOURCE != "model":
        try:
            fonodds.update(events, [(ev["id"], (g["radiant"].get("series_wins") or 0) + (g["dire"].get("series_wins") or 0) + 1)
                                    for g, ev, _ in linked])
        except Exception as e:
            log.warning("fonodds update: %s", e)
    for g, ev, swap in linked:
        try:
            g["live"] = dotabet.price(g, ev, swap, now)
        except Exception as e:  # кэфы не должны ломать просмотр
            log.warning("dotabet price: %s", e)
            g["live"] = None


def _track_series(eid, g, now):
    """Победитель прошлой карты серии: появилась новая игра того же матча, у одной из команд стало на победу больше."""
    r, d = g["radiant"], g["dire"]
    total = (r["series_wins"] or 0) + (d["series_wins"] or 0)
    rec = _series.setdefault(eid, {})
    if g["id"] in rec:
        return
    names = {norm_team(s["name"]): (s["series_wins"] or 0, s["name"]) for s in (r, d) if s["name"]}
    for pmid, (ptotal, pnames, _) in rec.items():
        if ptotal == total - 1 and pmid not in _map_wins:
            for key, (wins, name) in names.items():
                if key in pnames and wins == pnames[key][0] + 1:
                    _map_wins[pmid] = (name, now)
    rec[g["id"]] = (total, names, now)


_win = {}         # match_id → {side, name, src} — кто выиграл завершённую карту (для экрана)
_win_try = {}     # match_id → время последнего запроса к OpenDota
WIN_OD_AFTER = 45       # OpenDota спрашиваем не раньше чем через 45 с после конца карты…
WIN_OD_RETRY = 60       # …и не чаще раза в минуту на карту


def map_winner(mid, g, allow_net=False):
    """Кто выиграл завершённую карту: {"side": "r"/"d", "name", "src"} или None (ещё не известно).
    Источники по скорости: счёт серии в Steam (началась следующая карта), счёт карт в live-линии букмекера
    (dota_map_results), итог карты по OpenDota (кеш расчёта ставок, затем — запрос, только с экрана матча)."""
    mid = str(mid)
    if mid in _win:
        return _win[mid]
    r, d = g.get("radiant") or {}, g.get("dire") or {}

    def done(side, src):
        s = r if side == "r" else d
        _win[mid] = {"side": side, "name": s.get("name") or ("Radiant" if side == "r" else "Dire"), "src": src}
        return _win[mid]

    name = (_map_wins.get(mid) or _map_wins.get(g.get("id")) or (None,))[0]
    if name:
        if r.get("name") and same_team(name, r["name"]):
            return done("r", "steam")
        if d.get("name") and same_team(name, d["name"]):
            return done("d", "steam")
    ev = g.get("event") or {}
    if ev.get("id"):
        map_no = (r.get("series_wins") or 0) + (d.get("series_wins") or 0) + 1
        try:
            with db() as conn:
                row = all_(conn, "SELECT winner FROM dota_map_results WHERE event_id=? AND map_no=?", (ev["id"], map_no))
        except Exception as e:
            log.info("dotalive winner db: %s", e)
            row = []
        if row and row[0][0] in ("home", "away"):
            home_r = not ev.get("swap")
            return done("r" if (row[0][0] == "home") == home_r else "d", "line")
    side = dotabet._od_side.get(mid) or (dotabet._od_side.get(int(mid)) if mid.isdigit() else None)
    if side in ("r", "d"):
        return done(side, "opendota")
    t_end = (_ended.get(mid) or (None,))[0]
    if allow_net and mid.isdigit() and t_end and time.time() - t_end >= WIN_OD_AFTER and time.time() - _win_try.get(mid, 0) >= WIN_OD_RETRY:
        _win_try[mid] = time.time()
        try:
            resp = requests.get(dotabet.OD_MATCH.format(int(mid)), timeout=4, headers={"User-Agent": "MSPBETS/1.0"})
            rw = (resp.json() or {}).get("radiant_win") if resp.status_code == 200 else None
            if rw is not None:
                return done("r" if rw else "d", "opendota")
        except Exception as e:
            log.info("dotalive winner opendota %s: %s", mid, e)
    return None


def map_winners():
    """match_id → имя команды, выигравшей карту (что удалось вывести из эфира)."""
    return {m: name for m, (name, _) in _map_wins.items()}


def _cleanup(now, fresh):
    for mid in [m for m, (t, _) in _ended.items() if now - t > KEEP_ENDED or m in fresh]:
        _ended.pop(mid, None)
    for mid in [m for m in _hist if m not in fresh and m not in _ended]:
        _hist.pop(mid, None)
    for eid in [e for e, t in _seen.items() if now - t > 12 * 3600]:
        _seen.pop(eid, None)
    for eid in [e for e, rec in _series.items() if rec and now - max(t for _, _, t in rec.values()) > 24 * 3600]:
        _series.pop(eid, None)
    for mid in [m for m in list(_win) if m not in _ended and m not in fresh]:
        _win.pop(mid, None)
        _win_try.pop(mid, None)
    for mid in [m for m, (_, t) in _map_wins.items() if now - t > 48 * 3600]:
        _map_wins.pop(mid, None)
    for mid in [m for m in _chg if m not in fresh]:
        _chg.pop(mid, None)


def _side_brief(s):
    return {"name": s["name"], "score": s["score"], "series_wins": s["series_wins"], "logo": s.get("logo"),
            "heroes": [p["hero"] for p in s["players"]][:5]}


def _brief(g, state="live"):
    return {"id": g["id"], "state": state, "league": g["league"], "time": g["time"], "lead": g["lead"], "best_of": g["best_of"],
            "spectators": g["spectators"], "detailed": g["detailed"], "event": g["event"],
            "live_bet": bool(state == "live" and g.get("live") and any(m["open"] for m in g["live"]["markets"])),
            "radiant": _side_brief(g["radiant"]), "dire": _side_brief(g["dire"])}


def items(st):
    """Список экрана: только матчи Dota 2 из ленты ставок.
    live — карта идёт; break — карта закончилась, ждём следующую / итог (до 30 мин); soon — начало по ленте, трансляции ещё нет."""
    now = datetime.now(timezone.utc)
    live = {g["event"]["id"]: g for g in (st["games"][m] for m in st["order"])}
    ended = {}
    for mid, (t, g) in _ended.items():
        eid = (g.get("event") or {}).get("id")
        if eid and (eid not in ended or t > ended[eid][0]):
            ended[eid] = (t, g)
    out = []
    for ev in st.get("events") or []:
        if ev["id"] in live:
            out.append(_brief(live[ev["id"]], "live"))
        elif ev["id"] in ended:
            gb = ended[ev["id"]][1]
            out.append({**_brief(gb, "break"), "winner": map_winner(gb["id"], gb)})
        else:
            try:
                start = datetime.fromisoformat(ev["starts_at"])
            except (TypeError, ValueError):
                continue
            if ev["id"] in _seen:
                continue  # карты уже были, новой нет больше 30 минут — матч, скорее всего, закончился
            if timedelta(minutes=-15) <= now - start <= timedelta(minutes=60):  # вот-вот начнётся / задерживается
                side = lambda n, logo: {"name": n, "score": 0, "series_wins": 0, "logo": logo, "heroes": []}
                out.append({"id": None, "state": "soon", "league": ev.get("league"), "time": 0, "lead": None, "best_of": None,
                            "spectators": 0, "detailed": False, "starts_at": ev["starts_at"],
                            "event": {"id": ev["id"], "title": ev["title"], "status": ev["status"]},
                            "radiant": side(ev["home"], ev["home_logo"]), "dire": side(ev["away"], ev["away_logo"])})
    rank = {"live": 0, "break": 1, "soon": 2}
    out.sort(key=lambda x: (rank[x["state"]], -x["spectators"]))
    return out[:MAX_LIST]


def _meta(st):
    return {"source": st["source"], "age": round(time.time() - st["t"]) if st["t"] else None,
            "refresh": STEAM_TTL if st["source"] == "steam" else OD_TTL, "error": bool(st["error"]) and not st["games"]}


# ------------------------------- API -------------------------------
@router.get("/list")
def live_list(request: Request):
    auth(request)
    st = refresh()
    games = items(st)
    return {**_meta(st), "games": games, "total": len(games), "live": sum(1 for g in games if g["state"] == "live")}


@router.get("/match/{mid}")
def live_match(mid: str, request: Request):
    auth(request)
    mid = str(mid)[:32]
    dotart.viewed(mid)   # экран матча открыт — для него подтягиваются быстрые данные Steam
    st = refresh()
    g, ended = st["games"].get(mid), False
    if g is None and mid in _ended:
        g, ended = _ended[mid][1], True
    if g is None:
        raise HTTPException(404, "Матч не найден или уже давно завершён")
    if ended and g.get("live"):  # карта закончилась — live-рынки закрыты
        g = {**g, "live": {**g["live"], "open": False, "reason": "Карта завершена", "suspended": False,
                           "markets": [{**m, "open": False, "odds": None, "reason": "Карта завершена"} for m in g["live"]["markets"]]}}
    return {**_meta(st), "game": g, "ended": ended, "history": _hist.get(mid, []),
            "winner": map_winner(mid, g, allow_net=True) if ended else None}


@router.get("/count")
def live_count(request: Request):
    """Для баннера в ленте: сколько матчей из ленты идёт сейчас."""
    auth(request)
    games = items(refresh())
    return {"total": len(games), "live": sum(1 for g in games if g["state"] == "live"), "top": games[:2]}


def _reset_for_tests():
    _state.update(t=0.0, games={}, order=[], events=[], source=None, error=None)
    _ended.clear()
    _hist.clear()
    _seen.clear()
    _events.update(t=0.0, rows=[])
    _series.clear()
    _map_wins.clear()
    _chg.clear()
    _linked.clear()
    dotart._reset_for_tests()
    dotabet._reset_for_tests()

