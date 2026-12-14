"""
extras/streams.py — 📺 трансляции киберспорта (Dota 2 / CS2) прямо в приложении.

Откуда ссылки:
  1) PandaScore — у матча есть streams_list (официальные эфиры турнира: Twitch / YouTube / Kick / VK, язык, «основной»).
     Матч ленты связан с PandaScore через feed_events.ext_id = «ps:<игра>:<id матча>». Берём два списка на игру:
     идущие (/<игра>/matches/running, кеш STREAMS_RUNNING_TTL = 120 с) и ближайшие (/upcoming, кеш 10 мин).
     Запросы — только когда кто-то открыл ленту (лениво) и в фоне: ответ API не ждёт сети.
     ≈ 2 игры × (30 + 6) запросов в час — в пределах бесплатного лимита PandaScore (1 000/ч).
  2) Админ — ссылка вручную (если у PandaScore эфира нет или нужен другой), из окна эфира в приложении.

Видео идёт напрямую с Twitch / YouTube / Kick / VK к игроку — сервер его не проксирует (на Render нагрузки нет).
Только официальные эфиры площадок со встраиваемым плеером; прочие ссылки — кнопкой «Открыть».
Порядок: русский (основной/официальный выше) → английский → остальные; ручные ссылки админа — первыми.
"""
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import requests
from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, now_iso, one

log = logging.getLogger("mspbets.streams")
router = APIRouter(prefix="/api/v2/stream")

PANDA_TOKEN = os.getenv("PANDASCORE_TOKEN", "")
GAMES = {"dota2": "Dota 2", "csgo": "CS2"}
SPORTS = tuple(GAMES.values())
RUNNING_TTL = int(os.getenv("STREAMS_RUNNING_TTL", "120"))
UPCOMING_TTL = int(os.getenv("STREAMS_UPCOMING_TTL", "600"))
BEFORE_MIN = int(os.getenv("STREAMS_BEFORE_MIN", "60"))     # кнопка появляется за час до начала
AFTER_H = 10                                                 # и держится до расчёта, но не дольше 10 ч от старта
LANG_RANK = {"ru": 0, "en": 1}
LANG_NAME = {"ru": "RU", "en": "EN", "uk": "UA", "es": "ES", "pt": "PT", "de": "DE", "fr": "FR", "zh": "CN", "pl": "PL", "tr": "TR"}
MAX_ADMIN = 6

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS stream_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL, url TEXT NOT NULL, lang TEXT,
        set_by INTEGER, created_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_stream_links_ev ON stream_links(event_id)",
]

_cache = {}            # (игра, "running"|"upcoming") -> (время, {id матча: [сырые эфиры]})
_lock = threading.Lock()
_busy = set()          # что сейчас грузится в фоне


# ------------------------------------------------------------------ разбор ссылок
def _host(u):
    h = (u.hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


_SAFE = re.compile(r"^[A-Za-z0-9_\-.]{1,64}$")


def parse(url, lang=None, official=False, main=False, src="ps"):
    """Ссылка на эфир → {platform, kind, channel|video, url, lang, official, main, src, embed?}. None — не ссылка."""
    url = (url or "").strip()
    if not url or len(url) > 400:
        return None
    if "://" not in url:
        if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:(?!\d)", url):   # javascript:, data:, mailto: … — не ссылка на эфир
            return None
        url = "https://" + url
    try:
        u = urlparse(url)
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname or "." not in u.hostname:
        return None
    url = "https://" + url.split("://", 1)[1]
    h, parts, q = _host(u), [p for p in u.path.split("/") if p], parse_qs(u.query)
    out = {"url": url, "lang": (lang or "").lower()[:5] or None, "official": bool(official), "main": bool(main), "src": src,
           "platform": "other", "embed": None}
    first = parts[0] if parts else ""
    if h in ("twitch.tv", "m.twitch.tv", "player.twitch.tv"):
        ch = (q.get("channel") or [""])[0] if h == "player.twitch.tv" else first
        if ch and _SAFE.match(ch) and ch.lower() not in ("videos", "directory", "p", "settings"):
            out.update(platform="twitch", channel=ch.lower(), url=f"https://www.twitch.tv/{ch.lower()}",
                       embed=f"https://player.twitch.tv/?channel={ch.lower()}&autoplay=true&muted=true")
            # parent=<домен> клиент добавит сам: Twitch пускает плеер только на перечисленных доменах
        return out
    if h in ("youtube.com", "m.youtube.com", "youtu.be", "youtube-nocookie.com"):
        vid = None
        if h == "youtu.be":
            vid = first
        elif first == "watch":
            vid = (q.get("v") or [""])[0]
        elif first in ("live", "embed", "shorts") and len(parts) > 1 and parts[1] != "live_stream":
            vid = parts[1]
        if vid and _SAFE.match(vid):
            out.update(platform="youtube", video=vid, url=f"https://www.youtube.com/watch?v={vid}",
                       embed=f"https://www.youtube.com/embed/{vid}?autoplay=1&mute=1&playsinline=1")
            return out
        chan = (q.get("channel") or [""])[0] if first == "embed" else (parts[1] if first == "channel" and len(parts) > 1 else "")
        if chan.startswith("UC") and _SAFE.match(chan):
            out.update(platform="youtube", channel=chan, url=f"https://www.youtube.com/channel/{chan}/live",
                       embed=f"https://www.youtube.com/embed/live_stream?channel={chan}&autoplay=1&mute=1&playsinline=1")
            return out
        out["platform"] = "youtube"   # @handle — встроить нельзя (нужен ID канала), только «Открыть»
        return out
    if h in ("kick.com", "player.kick.com"):
        if first and _SAFE.match(first):
            out.update(platform="kick", channel=first.lower(), url=f"https://kick.com/{first.lower()}",
                       embed=f"https://player.kick.com/{first.lower()}?autoplay=true&muted=true")
        return out
    if h in ("live.vkvideo.ru", "vkplay.live", "live.vkplay.ru"):
        ch = parts[2] if first == "app" and len(parts) > 2 else first
        if ch and _SAFE.match(ch):
            out.update(platform="vk", channel=ch, url=f"https://live.vkvideo.ru/{ch}",
                       embed=f"https://live.vkvideo.ru/app/embed/{ch}")
        return out
    return out


def _key(s):
    return (s["platform"], s.get("channel") or s.get("video") or s["url"])


def order(streams):
    """Ручные ссылки → русский → английский → остальные; внутри — основной и официальный выше. Без дублей."""
    seen, out = set(), []
    for s in sorted(streams, key=lambda s: (s["src"] != "admin", LANG_RANK.get(s["lang"] or "", 2), not s["main"], not s["official"],
                                            s["embed"] is None)):
        k = _key(s)
        if k not in seen:
            seen.add(k)
            out.append(s)
    for s in out:
        s["lang_label"] = LANG_NAME.get(s["lang"] or "", (s["lang"] or "??").upper()[:2])
    return out


# ------------------------------------------------------------------ PandaScore
def _fetch(game, which):
    """Сырой список матчей PandaScore → {id: streams_list}. Отдельная функция — тесты её подменяют."""
    params = {"per_page": 100}
    if which == "upcoming":
        params["sort"] = "begin_at"
    r = requests.get(f"https://api.pandascore.co/{game}/matches/{which}", params=params, timeout=15,
                     headers={"Authorization": f"Bearer {PANDA_TOKEN}"})
    r.raise_for_status()
    return {int(m["id"]): m.get("streams_list") or [] for m in r.json() if m.get("id")}


def _refresh(game, which):
    try:
        data = _fetch(game, which)
        with _lock:
            _cache[(game, which)] = (time.time(), data)
    except Exception as e:  # сеть / лимит — оставляем старый кеш, повторим не раньше чем через минуту
        log.info("streams %s/%s: %s", game, which, e)
        with _lock:
            t, data = _cache.get((game, which), (0, {}))
            _cache[(game, which)] = (time.time() - (RUNNING_TTL if which == "running" else UPCOMING_TTL) + 60, data)
    finally:
        with _lock:
            _busy.discard((game, which))


def _ensure(games, wait=False):
    """Запустить обновление устаревших списков (в фоне; wait=True — дождаться, для окна одного матча)."""
    if not PANDA_TOKEN:
        return
    threads = []
    for g in games:
        for which, ttl in (("running", RUNNING_TTL), ("upcoming", UPCOMING_TTL)):
            with _lock:
                t = _cache.get((g, which), (0, None))[0]
                if time.time() - t < ttl or (g, which) in _busy:
                    continue
                _busy.add((g, which))
            th = threading.Thread(target=_refresh, args=(g, which), daemon=True)
            th.start()
            threads.append(th)
    if wait:
        for th in threads:
            th.join(12)


def _ps_streams(ext):
    """ext_id «ps:dota2:123» → нормализованные эфиры из кеша (без сети)."""
    m = re.match(r"^ps:([a-z0-9]+):(\d+)$", ext or "")
    if not m:
        return []
    game, mid = m.group(1), int(m.group(2))
    raw = []
    with _lock:
        for which in ("running", "upcoming"):
            got = (_cache.get((game, which)) or (0, {}))[1].get(mid)
            if got:
                raw = got
                break
    out = []
    for s in raw:
        p = parse(s.get("raw_url") or s.get("embed_url"), s.get("language"), s.get("official"), s.get("main"), "ps")
        if p:
            if not p["embed"] and s.get("embed_url"):   # своя ссылка плеера от PandaScore, если нашу не собрали
                e = parse(s["embed_url"], s.get("language"), s.get("official"), s.get("main"), "ps")
                if e and e["embed"]:
                    p = e
            out.append(p)
    return out


# ------------------------------------------------------------------ данные из БД
def _window():
    now = datetime.now(timezone.utc)
    return (now - timedelta(hours=AFTER_H)).strftime("%Y-%m-%dT%H:%M:%S"), (now + timedelta(minutes=BEFORE_MIN)).strftime("%Y-%m-%dT%H:%M:%S")


def _candidates(conn):
    """Матчи Dota 2 / CS2, у которых может быть эфир: за час до начала и до расчёта. → [(id, ext_id, starts_at)]"""
    lo, hi = _window()
    marks = ",".join("?" * len(SPORTS))
    try:
        rows = all_(conn, f"SELECT e.id, COALESCE(f.ext_id, ''), e.starts_at FROM events e LEFT JOIN feed_events f ON f.event_id=e.id "
                          f"WHERE e.sport IN ({marks}) AND e.status<>'settled' AND e.starts_at IS NOT NULL AND e.starts_at>=? AND e.starts_at<=?",
                    (*SPORTS, lo, hi))
    except Exception:   # нет feed_events (лента выключена в старой базе)
        rows = [(r[0], "", r[1]) for r in all_(conn, f"SELECT id, starts_at FROM events WHERE sport IN ({marks}) AND status<>'settled' "
                                                    f"AND starts_at IS NOT NULL AND starts_at>=? AND starts_at<=?", (*SPORTS, lo, hi))]
    return rows


def _admin_links(conn, ids=None):
    if ids is not None and not ids:
        return {}
    q = "SELECT id, event_id, url, lang FROM stream_links"
    args = ()
    if ids is not None:
        q += f" WHERE event_id IN ({','.join('?' * len(ids))})"
        args = tuple(ids)
    out = {}
    for lid, eid, url, lang in all_(conn, q + " ORDER BY id", args):
        p = parse(url, lang, True, True, "admin")
        if p:
            p["id"] = lid
            out.setdefault(int(eid), []).append(p)
    return out


def _started(starts_at):
    try:
        return datetime.fromisoformat(str(starts_at).replace("Z", "+00:00")).replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc)
    except ValueError:
        return False


def is_admin(uid):
    return int(uid) in (core.ctx.admin_ids or set())


# ------------------------------------------------------------------ API
@router.get("/available")
def available(request: Request):
    """Для карточек: {event_id: {n — сколько эфиров, ru — есть ли русский, live — матч начался}}. Админу — все матчи Dota 2 / CS2 окна (n=0 → «добавить»)."""
    uid = int(auth(request)["id"])
    admin = is_admin(uid)
    with db() as conn:
        cands = _candidates(conn)
        links = _admin_links(conn, [c[0] for c in cands])
    games = {m.group(1) for c in cands for m in [re.match(r"^ps:([a-z0-9]+):", c[1])] if m}
    _ensure(games)
    events = {}
    for eid, ext, st in cands:
        streams = order(links.get(int(eid), []) + _ps_streams(ext))
        if streams or admin:
            events[str(eid)] = {"n": len(streams), "ru": any(s["lang"] == "ru" for s in streams), "live": _started(st)}
    return {"events": events, "admin": admin}


@router.get("/event/{eid}")
def event(eid: int, request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        ev = one(conn, "SELECT id, sport, title, starts_at, status FROM events WHERE id=?", (eid,))
        if not ev:
            raise HTTPException(404, "Матч не найден")
        ext = one(conn, "SELECT ext_id FROM feed_events WHERE event_id=?", (eid,)) if _has_feed(conn) else None
        links = _admin_links(conn, [eid]).get(eid, [])
    ext = ext[0] if ext else ""
    m = re.match(r"^ps:([a-z0-9]+):", ext)
    if m:
        _ensure([m.group(1)], wait=True)
    streams = order(links + _ps_streams(ext))
    return {"event_id": eid, "title": ev[2], "sport": ev[1], "live": _started(ev[3]), "status": ev[4],
            "streams": streams, "admin": is_admin(uid)}


def _has_feed(conn):
    return bool(one(conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='feed_events'"))


def _need_admin(request):
    uid = int(auth(request)["id"])
    if not is_admin(uid):
        raise HTTPException(403, "Только для админа")
    return uid


@router.post("/admin/add")
def admin_add(request: Request, body: dict = Body(...)):
    uid = _need_admin(request)
    eid = int(body.get("event_id") or 0)
    lang = str(body.get("lang") or "ru").lower()[:5]
    p = parse(str(body.get("url") or ""), lang, True, True, "admin")
    if not p:
        raise HTTPException(400, "Это не похоже на ссылку. Вставь адрес эфира: twitch.tv/…, youtube.com/watch?v=…, kick.com/…, live.vkvideo.ru/…")
    with db() as conn:
        if not one(conn, "SELECT 1 FROM events WHERE id=?", (eid,)):
            raise HTTPException(404, "Матч не найден")
        if one(conn, "SELECT COUNT(*) FROM stream_links WHERE event_id=?", (eid,))[0] >= MAX_ADMIN:
            raise HTTPException(400, f"Не больше {MAX_ADMIN} ручных ссылок на матч")
        if any(_key(s) == _key(p) for s in _admin_links(conn, [eid]).get(eid, [])):
            raise HTTPException(400, "Эта ссылка уже добавлена")
        conn.execute("INSERT INTO stream_links (event_id, url, lang, set_by, created_at) VALUES (?,?,?,?,?)", (eid, p["url"], lang, uid, now_iso()))
    note = "" if p["embed"] else " Встроить этот адрес нельзя — игроки увидят кнопку «Открыть»."
    return {"ok": True, "message": "📺 Эфир добавлен." + note, "embed": bool(p["embed"])}


@router.post("/admin/del")
def admin_del(request: Request, body: dict = Body(...)):
    _need_admin(request)
    with db() as conn:
        cur = conn.execute("DELETE FROM stream_links WHERE id=?", (int(body.get("id") or 0),))
        if core.changed(cur, conn) != 1:
            raise HTTPException(404, "Ссылка не найдена")
    return {"ok": True}
