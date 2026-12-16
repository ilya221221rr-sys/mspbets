"""
extras/feed.py — автоматическая загрузка матчей и коэффициентов «как в настоящих БК».

Источники:
  1) ESPN (без ключа): футбол (АПЛ, Ла Лига, Серия A, Бундеслига, Лига 1, ЛЧ, ЛЕ), NBA, NHL.
     Берём РЫНОЧНЫЕ линии (moneyline DraftKings), переводим в десятичные кэфы, убираем
     маржу источника и накладываем собственную (FEED_MARGIN, по умолчанию 6%).
  2) PandaScore (опционально, нужен PANDASCORE_TOKEN): Dota 2 и CS2. Бесплатный тариф не отдаёт
     линии букмекеров, поэтому кэфы считает модель из extras/esports_odds.py (Эло по картам, формат
     bo1/bo3/bo5, ничья в bo2, маржа ESPORTS_MARGIN ≈ 7% как у BetBoom / Winline).

Зима 2026/27: лиг стало больше (~30 вместо 9), окно — 5 суток, лимиты выше, а матчи БЕЗ линий букмекеров больше не отбрасываются —
кэфы для них считает модель по рекордам команд (parse_model_odds, переключатель FEED_MODEL_ODDS=0).
Раньше в ленту попадало ≈35 матчей: за 48 часов в 9 лигах было всего ~34 игры, и у половины ESPN не отдаёт линий.

Что делает:
  * каждые FEED_SYNC_MINUTES добавляет новые матчи (ближайшие FEED_WINDOW_HOURS часов, по умолчанию 120 = 5 суток) и обновляет кэфы
    (рост кэфа → уведомления подписчикам 🔔);
  * закрывает приём ставок в момент начала матча (starts_at);
  * после окончания сам рассчитывает матч (тот же код, что и админский расчёт) и шлёт игрокам
    «ставка сыграла»; отменённые матчи → возврат ставок.
Ничего не удаляет и не трогает матчи, созданные админом вручную.
"""
import asyncio
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests
from fastapi import APIRouter, HTTPException, Request

from . import betting, core, esports_odds
from . import esmarkets  # хук: прематч-кэфы Fonbet поверх модели (extras/esmarkets.py)
from . import resched  # хук: перенос времени матчей и повторное открытие (extras/resched.py)
from .core import all_, auth, db, one

log = logging.getLogger("mspbets.feed")
router = APIRouter(prefix="/api/v2/admin/feed")

ENABLED = os.getenv("FEED_ENABLED", "1") not in ("0", "false", "False", "")
SYNC_MIN = max(5, int(os.getenv("FEED_SYNC_MINUTES", "20")))
# Окно загрузки: берём только матчи, которые начнутся в ближайшие FEED_WINDOW_HOURS часов (по умолчанию 120 = 5 суток).
# (старая переменная FEED_DAYS больше не используется)
WINDOW_H = max(1, int(os.getenv("FEED_WINDOW_HOURS", "120")))
MARGIN = float(os.getenv("FEED_MARGIN", "0.06"))
PER_LEAGUE = int(os.getenv("FEED_PER_LEAGUE", "40"))
MAX_OPEN = int(os.getenv("FEED_MAX_OPEN", "400"))
MODEL_ODDS = os.getenv("FEED_MODEL_ODDS", "1") not in ("0", "false", "False", "")  # кэфы по рекордам, если у ESPN нет линий
BROADCAST = os.getenv("FEED_BROADCAST", "0") in ("1", "true", "True")
PANDA_TOKEN = os.getenv("PANDASCORE_TOKEN", "")
PANDA_PAGES = max(1, min(10, int(os.getenv("ESPORTS_HISTORY_PAGES", "6"))))  # по 100 матчей истории на игру
RATING_TTL = 50 * 60  # рейтинги пересчитываем не чаще раза в ~50 минут (экономим лимит PandaScore)
_rating_cache = {}
ESPN = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard"

# (путь ESPN, вид спорта в приложении, лига, есть ли ничья)
LEAGUES = [
    # футбол — топ-5 и еврокубки
    ("soccer/eng.1", "Футбол", "Англия · АПЛ", True),
    ("soccer/esp.1", "Футбол", "Испания · Ла Лига", True),
    ("soccer/ita.1", "Футбол", "Италия · Серия A", True),
    ("soccer/ger.1", "Футбол", "Германия · Бундеслига", True),
    ("soccer/fra.1", "Футбол", "Франция · Лига 1", True),
    ("soccer/uefa.champions", "Футбол", "Лига чемпионов", True),
    ("soccer/uefa.europa", "Футбол", "Лига Европы", True),
    ("soccer/uefa.europa.conf", "Футбол", "Лига конференций", True),
    # футбол — вторые дивизионы и кубки
    ("soccer/eng.2", "Футбол", "Англия · Чемпионшип", True),
    ("soccer/eng.fa", "Футбол", "Англия · Кубок FA", True),
    ("soccer/eng.league_cup", "Футбол", "Англия · Кубок лиги", True),
    ("soccer/esp.2", "Футбол", "Испания · Сегунда", True),
    ("soccer/esp.copa_del_rey", "Футбол", "Испания · Кубок короля", True),
    ("soccer/ger.2", "Футбол", "Германия · 2. Бундеслига", True),
    ("soccer/ger.dfb_pokal", "Футбол", "Германия · Кубок", True),
    ("soccer/ita.2", "Футбол", "Италия · Серия B", True),
    ("soccer/ita.coppa_italia", "Футбол", "Италия · Кубок", True),
    ("soccer/fra.coupe_de_france", "Футбол", "Франция · Кубок", True),
    # футбол — другие страны
    ("soccer/ned.1", "Футбол", "Нидерланды · Эредивизи", True),
    ("soccer/por.1", "Футбол", "Португалия · Примейра", True),
    ("soccer/tur.1", "Футбол", "Турция · Суперлига", True),
    ("soccer/rus.1", "Футбол", "Россия · РПЛ", True),
    ("soccer/bel.1", "Футбол", "Бельгия · Про-лига", True),
    ("soccer/sco.1", "Футбол", "Шотландия · Премьершип", True),
    ("soccer/usa.1", "Футбол", "США · MLS", True),
    ("soccer/mex.1", "Футбол", "Мексика · Лига MX", True),
    ("soccer/bra.1", "Футбол", "Бразилия · Серия A", True),
    ("soccer/arg.1", "Футбол", "Аргентина · Примера", True),
    ("soccer/conmebol.libertadores", "Футбол", "Кубок Либертадорес", True),
    ("soccer/fifa.friendly", "Футбол", "Товарищеские матчи", True),
    # зимние виды спорта
    ("basketball/nba", "Баскетбол", "NBA", False),
    ("basketball/mens-college-basketball", "Баскетбол", "NCAA · студенческий баскетбол", False),
    ("hockey/nhl", "Хоккей", "NHL", False),
    ("football/nfl", "Американский футбол", "NFL", False),
]
if os.getenv("FEED_LEAGUES"):  # например FEED_LEAGUES="soccer/eng.1,basketball/nba"
    _only = {x.strip() for x in os.getenv("FEED_LEAGUES").split(",")}
    LEAGUES = [l for l in LEAGUES if l[0] in _only]

PANDA_GAMES = [("dota2", "Dota 2"), ("csgo", "CS2")]

status = {"enabled": ENABLED, "panda": bool(PANDA_TOKEN), "last_sync": None, "last_settle": None,
          "last_added": 0, "last_updated": 0, "errors": [], "total_added": 0, "total_settled": 0}

ISO = "%Y-%m-%dT%H:%M:%S+00:00"


def _now():
    return datetime.now(timezone.utc)


def to_decimal(ml):
    """Американский moneyline ('-105', '+265', 'EVEN') → десятичный кэф."""
    try:
        s = str(ml).strip().upper()
        if s in ("EVEN", "EV", "PK"):
            return 2.0
        v = float(s.replace("+", ""))
        return 1 + v / 100 if v > 0 else 1 + 100 / abs(v)
    except Exception:
        return None


def with_margin(decimals):
    """Убираем маржу источника (нормализация) и накладываем свою."""
    if any(d is None or d <= 1 for d in decimals):
        return None
    probs = [1 / d for d in decimals]
    s = sum(probs)
    return [max(1.05, round(1 / ((p / s) * (1 + MARGIN)), 2)) for p in probs]


def _record(team):
    """Рекорд «всего» из ESPN: [W, D, L] (футбол), [W, L, OTL] (NHL) или [W, L] (NBA/NFL)."""
    for r in team.get("records") or []:
        if r.get("type") == "total" or r.get("name") == "overall":
            nums = [int(x) for x in re.findall(r"\d+", r.get("summary") or "")]
            if nums:
                return nums
    return None


def _strength(nums, has_draw):
    """Сглаженная доля набранных очков (0..1) и число сыгранных матчей. Нет данных → 0.5."""
    if not nums:
        return 0.5, 0
    if has_draw and len(nums) >= 3:
        w, d, l = nums[:3]
        g, pts = w + d + l, w + 0.5 * d
    elif len(nums) >= 3:  # NHL: поражение в овертайме — четверть победы
        w, l, otl = nums[:3]
        g, pts = w + l + otl, w + 0.25 * otl
    else:
        w, l = nums[:2]
        g, pts = w + l, w
    prior = 4.0  # «4 воображаемых матча на 50%» — не даёт кэфам улетать после 1–2 игр
    return (pts + prior * 0.5) / (g + prior), g


def parse_model_odds(comp, has_draw):
    """Кэфы по рекордам команд, когда у ESPN нет линий. Log5 + домашнее поле (+ ничья в футболе), своя маржа сверху.
    Если ни у одной команды нет рекорда (кубок, начало сезона) — None: матч без данных не публикуем."""
    teams = {c.get("homeAway"): c for c in comp.get("competitors", [])}
    if "home" not in teams or "away" not in teams:
        return None
    sh, gh = _strength(_record(teams["home"]), has_draw)
    sa, ga = _strength(_record(teams["away"]), has_draw)
    if gh + ga < 4:
        return None
    p = sh * (1 - sa) / (sh * (1 - sa) + sa * (1 - sh))
    k = (1.30 if has_draw else 1.15) * p / (1 - p)  # домашнее поле
    p = k / (1 + k)
    if has_draw:
        d = 0.29 - 0.16 * abs(2 * p - 1)  # чем неравнее соперники, тем реже ничья (13–29%)
        probs = [(1 - d) * p, d, (1 - d) * (1 - p)]
    else:
        probs = [p, 1 - p]
    probs = [min(0.9, max(0.05, x)) for x in probs]
    out = with_margin([1 / x for x in probs])
    if not out:
        return None
    return (out[0], out[1], out[2]) if has_draw else (out[0], None, out[1])


def _pick(d):
    if not isinstance(d, dict):
        return None
    for k in ("close", "open"):
        v = (d.get(k) or {}).get("odds")
        if v not in (None, ""):
            return v
    return None


def parse_espn_odds(comp, has_draw):
    o = (comp.get("odds") or [None])[0]
    if not o:
        return None
    ml = o.get("moneyline") or {}
    home, away = _pick(ml.get("home")), _pick(ml.get("away"))
    if home is None:
        home = (o.get("homeTeamOdds") or {}).get("moneyLine")
    if away is None:
        away = (o.get("awayTeamOdds") or {}).get("moneyLine")
    dec = [to_decimal(home), to_decimal(away)]
    if has_draw:
        draw = (o.get("drawOdds") or {}).get("moneyLine")
        if draw is None:
            draw = _pick(ml.get("draw"))
        dec.insert(1, to_decimal(draw))
    out = with_margin(dec)
    if not out:
        return None
    return (out[0], out[1], out[2]) if has_draw else (out[0], None, out[1])


def _espn_day(path, day):
    r = requests.get(ESPN.format(path=path), params={"dates": f"{day:%Y%m%d}", "limit": 100}, timeout=15,
                     headers={"User-Agent": "Mozilla/5.0 mspbets"})
    if r.status_code == 404:  # лиги нет в ESPN / нет сезона
        return []
    r.raise_for_status()
    return r.json().get("events", [])


def espn_fetch(path, d1, d2):
    """События лиги за дни d1..d2 (ESPN принимает только одиночную дату dates=YYYYMMDD)."""
    from concurrent.futures import ThreadPoolExecutor

    days, d = [], d1.date()
    while d <= d2.date():
        days.append(d)
        d += timedelta(days=1)
    out = {}
    with ThreadPoolExecutor(max_workers=min(6, len(days))) as ex:
        for evs in ex.map(lambda x: _espn_day(path, x), days):
            for e in evs:
                out[str(e["id"])] = e
    return list(out.values())


def _logo(team):
    """Ссылка на логотип команды (ESPN: team.logo / team.logos[0].href; PandaScore: image_url)."""
    url = team.get("logo") or team.get("image_url") or ((team.get("logos") or [{}])[0].get("href"))
    if not url or not isinstance(url, str):
        return None
    return ("https:" + url if url.startswith("//") else url.replace("http://", "https://", 1))[:500]


def parse_event(e, has_draw):
    comp = (e.get("competitions") or [None])[0]
    if not comp:
        return None
    teams = {c.get("homeAway"): c for c in comp.get("competitors", [])}
    if "home" not in teams or "away" not in teams:
        return None
    odds = parse_espn_odds(comp, has_draw)
    if not odds and MODEL_ODDS:
        odds = parse_model_odds(comp, has_draw)
    return {
        "id": str(e["id"]), "home": teams["home"]["team"]["displayName"], "away": teams["away"]["team"]["displayName"],
        "home_logo": _logo(teams["home"]["team"]), "away_logo": _logo(teams["away"]["team"]),
        "start": datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(timezone.utc),
        "state": (e.get("status") or {}).get("type", {}).get("state"),
        "odds": odds, "comp": comp,
    }


# ------------------------------- PandaScore (Эло) -------------------------------
def _panda(path, params=None):
    r = requests.get("https://api.pandascore.co" + path, params=params or {}, timeout=20,
                     headers={"Authorization": f"Bearer {PANDA_TOKEN}"})
    r.raise_for_status()
    return r.json()


def elo_ratings(game):
    """Рейтинги команд (по картам) из последних PANDA_PAGES*100 завершённых матчей. Кэшируется."""
    hit = _rating_cache.get(game)
    if hit and time.time() - hit[0] < RATING_TTL:
        return hit[1]
    past = []
    for page in range(1, PANDA_PAGES + 1):
        chunk = _panda(f"/{game}/matches/past", {"per_page": 100, "page": page, "sort": "-begin_at", "filter[status]": "finished"})
        past.extend(chunk)
        if len(chunk) < 100:
            break
    res = esports_odds.build_ratings(past)
    _rating_cache[game] = (time.time(), res)
    return res


def panda_matches(game, label):
    rating, games = elo_ratings(game)
    out = []
    for m in _panda(f"/{game}/matches/upcoming", {"per_page": 50, "sort": "begin_at"}):
        opp = [o["opponent"] for o in m.get("opponents", []) if o.get("opponent")]
        if len(opp) != 2 or not m.get("begin_at"):
            continue
        o1, ox, o2 = esports_odds.match_odds(rating, games, opp[0]["id"], opp[1]["id"], esports_odds.best_of_of(m))
        o1, ox, o2 = esmarkets.overlay(label, opp[0]["name"], opp[1]["name"], (o1, ox, o2), esports_odds.best_of_of(m), f"ps:{game}:{m['id']}")  # хук esmarkets
        out.append({
            "id": f"ps:{game}:{m['id']}", "home": opp[0]["name"], "away": opp[1]["name"],
            "home_logo": _logo(opp[0]), "away_logo": _logo(opp[1]),
            "start": datetime.fromisoformat(m["begin_at"].replace("Z", "+00:00")).astimezone(timezone.utc),
            "odds": (o1, ox, o2), "sport": label, "league": ((m.get("league") or {}).get("name") or label),
            "path": f"panda/{game}",
        })
    resched.seen(game, out)  # хук extras/resched.py: запомнить новое время начала
    return out


# ------------------------------- синхронизация -------------------------------
def _upsert(conn, source, ext, sport, league, path, home, away, start, odds, stats, notes, logos=(None, None)):
    row = one(conn, "SELECT event_id, home_logo, away_logo FROM feed_events WHERE ext_id=?", (ext,))
    if row:
        if (logos[0] and not row[1]) or (logos[1] and not row[2]):  # догружаем логотипы для уже существующих матчей
            conn.execute("UPDATE feed_events SET home_logo=COALESCE(home_logo, ?), away_logo=COALESCE(away_logo, ?) WHERE event_id=?",
                         (logos[0], logos[1], row[0]))
            stats["logos"] = stats.get("logos", 0) + 1
        ev = one(conn, "SELECT status, odds_1, odds_x, odds_2 FROM events WHERE id=?", (row[0],))
        if ev and ev[0] == "open" and (abs(ev[1] - odds[0]) >= 0.01 or abs((ev[3] or 0) - odds[2]) >= 0.01 or abs((ev[2] or 0) - (odds[1] or 0)) >= 0.01):
            conn.execute("UPDATE events SET odds_1=?, odds_x=?, odds_2=? WHERE id=?", (odds[0], odds[1], odds[2], row[0]))
            conn.execute("UPDATE feed_events SET updated_at=? WHERE event_id=?", (core.now_iso(), row[0]))
            notes.extend(betting.odds_changed(conn, row[0], odds))
            stats["updated"] += 1
        return
    open_cnt = one(conn, "SELECT COUNT(*) FROM feed_events f JOIN events e ON e.id=f.event_id WHERE e.status='open'")[0]
    if open_cnt >= MAX_OPEN:
        return
    eid = conn.execute(
        "INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (sport, f"{home} — {away}", start.strftime(ISO), "open", odds[0], odds[1], odds[2], core.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at, home_logo, away_logo) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (eid, source, ext, league, path, home, away, start.strftime(ISO), core.now_iso(), logos[0], logos[1]),
    )
    stats["new"] += 1
    stats["fresh"].append((sport, league, home, away, odds))


def sync_once():
    stats = {"new": 0, "updated": 0, "fresh": []}
    errors, notes = [], []
    now = _now()
    d1, d2 = now - timedelta(hours=1), now + timedelta(hours=WINDOW_H)
    def _load(item):  # сеть — параллельно (по 4 лиги), запись в БД — потом по очереди
        path, _sport, _league, has_draw = item
        try:
            events = espn_fetch(path, d1, d2)
            parsed = [p for p in (parse_event(e, has_draw) for e in events) if p and p["state"] == "pre" and p["odds"] and now < p["start"] <= d2]
            parsed.sort(key=lambda p: p["start"])
            return item, parsed, None
        except Exception as e:
            return item, [], e

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as ex:
        loaded = list(ex.map(_load, LEAGUES))
    for (path, sport, league, _hd), parsed, err in loaded:
        if err:
            errors.append(f"{path}: {err}")
            log.warning("ESPN %s: %s", path, err)
            continue
        try:
            with db() as conn:
                for p in parsed[:PER_LEAGUE]:
                    _upsert(conn, "espn", f"espn:{path}:{p['id']}", sport, league, path, p["home"], p["away"], p["start"], p["odds"], stats, notes,
                            (p.get("home_logo"), p.get("away_logo")))
                core.notify_many(conn, notes)
                notes.clear()
        except Exception as e:
            errors.append(f"{path}: {e}")
            log.warning("ESPN %s: %s", path, e)
    if PANDA_TOKEN:
        for game, label in PANDA_GAMES:
            try:
                parsed = [p for p in panda_matches(game, label) if now < p["start"] <= d2]
                with db() as conn:
                    for p in parsed[:PER_LEAGUE]:
                        _upsert(conn, "panda", p["id"], p["sport"], p["league"], p["path"], p["home"], p["away"], p["start"], p["odds"], stats, notes,
                                (p.get("home_logo"), p.get("away_logo")))
                    core.notify_many(conn, notes)
                    notes.clear()
            except Exception as e:
                errors.append(f"pandascore/{game}: {e}")
                log.warning("PandaScore %s: %s", game, e)
    status.update(last_sync=now.isoformat(), last_added=stats["new"], last_updated=stats["updated"], errors=errors[-6:])
    status["total_added"] += stats["new"]
    if BROADCAST and stats["fresh"]:
        _broadcast(stats["fresh"][:6])
    return stats


def _broadcast(fresh):
    if not core.ctx.bot:
        return
    text = "🔥 <b>Новые матчи в MSPBETS!</b>\n\n" + "\n\n".join(
        f"🏆 <b>{lg}</b>\n⚔️ {h} — {a}\nП1: <b>{o[0]}</b>" + (f" | X: <b>{o[1]}</b>" if o[1] else "") + f" | П2: <b>{o[2]}</b>"
        for _, lg, h, a, o in fresh
    )
    if core.ctx.webapp_url:
        text += f"\n\n👉 <a href='https://t.me/{core.ctx.bot_username or 'mspbetsbot'}?startapp'>Сделать ставку</a>"  # Mini App: вход автоматический (обычная ссылка открывала сайт без входа)
    with db() as conn:
        users = [(r[0], text) for r in all_(conn, "SELECT user_id FROM users")]
        core.notify_many(conn, users)


def close_started():
    """Приём ставок закрывается в момент начала матча."""
    with db() as conn:
        conn.execute("UPDATE events SET status='closed' WHERE status='open' AND starts_at IS NOT NULL AND starts_at<=?", (_now().strftime(ISO),))


def _result_from_scores(home, away, has_draw):
    if home > away:
        return "1"
    if away > home:
        return "2"
    return "X" if has_draw else "void"


def settle_finished():
    """Рассчитывает завершённые матчи автозагрузки."""
    now = _now()
    cutoff = (now - timedelta(minutes=40)).strftime(ISO)
    with db() as conn:
        rows = all_(
            conn,
            "SELECT f.event_id, f.ext_id, f.sport_path, f.starts_at, f.source FROM feed_events f JOIN events e ON e.id=f.event_id "
            "WHERE e.status IN ('open','closed') AND f.starts_at<=?",
            (cutoff,),
        )
    if not rows:
        status["last_settle"] = now.isoformat()
        return 0
    draw_by_path = {l[0]: l[3] for l in LEAGUES}
    cache = {}
    done = 0
    for event_id, ext, path, starts, source in rows:
        try:
            start = datetime.fromisoformat(starts)
            result = None
            if source == "espn":
                key = (path, start.date())
                if key not in cache:
                    cache[key] = {str(e["id"]): e for e in espn_fetch(path, start - timedelta(days=1), start + timedelta(days=1))}
                e = cache[key].get(ext.rsplit(":", 1)[-1])
                if e:
                    st = (e.get("status") or {}).get("type", {})
                    comp = e["competitions"][0]
                    if st.get("completed"):
                        sc = {c["homeAway"]: float(c.get("score") or 0) for c in comp["competitors"]}
                        result = _result_from_scores(sc["home"], sc["away"], draw_by_path.get(path, False))
                    elif st.get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_CANCELLED"):
                        result = "void"
            elif source == "panda":
                m = _panda(f"/matches/{ext.rsplit(':', 1)[-1]}")
                opp = [o["opponent"]["id"] for o in m.get("opponents", []) if o.get("opponent")]
                if m.get("status") == "finished" and m.get("winner_id") and len(opp) == 2:
                    result = "1" if m["winner_id"] == opp[0] else "2"
                elif m.get("status") == "finished" and len(opp) == 2 and not m.get("winner_id"):
                    sc = {r.get("team_id"): r.get("score") for r in (m.get("results") or [])}
                    if sc.get(opp[0]) is not None and sc.get(opp[0]) == sc.get(opp[1]) and (m.get("draw") or m.get("number_of_games") == 2):
                        result = "X"  # ничья в bo2 (1:1)
                elif m.get("status") in ("canceled", "postponed"):
                    result = "void"
            if result is None and now - start > timedelta(days=5):
                result = "void"  # результат так и не появился — возвращаем ставки
            if result:
                with db() as conn:
                    ev = one(conn, "SELECT status FROM events WHERE id=?", (event_id,))
                    if ev and ev[0] != "settled":
                        core.notify_many(conn, betting.settle_event_core(conn, event_id, result))
                        done += 1
        except Exception as e:
            log.warning("settle %s: %s", ext, e)
    status["last_settle"] = now.isoformat()
    status["total_settled"] += done
    return done


async def scheduler():
    if not ENABLED:
        log.info("Автозагрузка матчей отключена (FEED_ENABLED=0)")
        return
    await asyncio.sleep(15)
    last_sync = last_settle = 0.0
    while True:
        t = time.time()
        try:
            await asyncio.to_thread(close_started)
            if t - last_sync >= SYNC_MIN * 60:
                last_sync = t
                await asyncio.to_thread(sync_once)
            if t - last_settle >= 300:
                last_settle = t
                await asyncio.to_thread(settle_finished)
        except Exception as e:
            log.exception("feed scheduler: %s", e)
        await asyncio.sleep(30)


def _admin(request):
    user = auth(request)
    if int(user["id"]) not in core.ctx.admin_ids:
        raise HTTPException(403, "Только для админа")


@router.get("/status")
def feed_status(request: Request):
    _admin(request)
    with db() as conn:
        n = one(conn, "SELECT COUNT(*) FROM feed_events f JOIN events e ON e.id=f.event_id WHERE e.status='open'")[0]
    return {**status, "open_events": n, "sync_minutes": SYNC_MIN, "margin": MARGIN, "leagues": [l[2] for l in LEAGUES]}


@router.post("/sync")
def feed_sync(request: Request):
    _admin(request)
    close_started()
    s = sync_once()
    settled = settle_finished()
    return {"ok": True, "new": s["new"], "updated": s["updated"], "settled": settled, "errors": status["errors"]}
