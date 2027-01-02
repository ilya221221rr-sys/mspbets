"""
extras/fonodds.py — live-кэфы Dota 2 и CS2 с линии Fonbet для live-ставок (extras/dotabet.py, extras/cslive.py).

Обе дисциплины ищутся в ОДНОЙ загрузке полной линии: каждый модуль регистрирует свои матчи ленты (update(..., kind=…)),
пары подбираются только внутри своей дисциплины (у Team Spirit, Liquid, NaVi есть составы и в Dota, и в CS2).
Счёт: eventMiscs корня матча — счёт по картам, eventMiscs события карты — раунды (CS2) идущей карты.

Зачем: данные Steam/DotaTV отстают от трансляции на 2–15 минут, и модель по ним зритель стрима обыгрывает наверняка.
Кэфы букмекера меняются по реальной игре, поэтому live-рынки считаются от них (и закрываются вместе с ними).

Как устроено (проверено с Render/Франкфурт, см. extras/oddsprobe.py):
  1. Поиск — полная линия GET {host}/events/listBase?lang=ru&scopeMarket=1600 (~8 МБ, ~7 с). Качается в фоне, только когда
     есть live-матч Dota из нашей ленты без найденной пары, и не чаще раза в DISC_TTL. В линии: sports[] (турниры
     «Dota 2. …»), events[] (level 1 — матч с team1/team2, level 2 — «1-я карта», «2-я карта» с parentId),
     customFactors[] {e, factors:[{f, v}]}, eventBlocks[] {eventId, state[, factors]}, eventMiscs[] {id, score1, score2}.
     Матч Fonbet ↔ матч ленты — по названиям обеих команд (dotalive.same_team).
  2. Опрос — лёгкий снимок одного матча GET {host}/events/event?lang=ru&eventId=…&scopeMarket=1600 не чаще раза в
     POLL_TTL (вызывается из dotalive.refresh, т. е. только пока live-матч смотрят). Формат тот же, что у линии.
     Если карты нет в снимке матча — отдельно запрашивается снимок карты (её id известен из линии).
  Факторы: 921 — победа team1 (П1), 923 — победа team2 (П2); на событии матча — исход матча, на событии карты — карты.
  Блокировки: eventBlocks со state «partial» блокируют перечисленные факторы, любой другой state — событие целиком;
  фактор с b=true тоже заблокирован.

Fonbet не публикует контракт API: адреса и формат могут смениться, а автоматический сбор может нарушать правила сайта.
При любой ошибке или устаревших данных рынки закрываются (кэфы без свежей линии не выдаются).
FONBET_HOSTS — свои адреса линии через запятую.
"""
import gzip
import json
import logging
import os
import re
import threading
import time

import requests

log = logging.getLogger("mspbets.fonodds")

HOSTS = [h.strip().rstrip("/") for h in (os.getenv("FONBET_HOSTS") or
         "https://line-lb51.bk6bba-resources.com,https://line-lb52.bk6bba-resources.com,"
         "https://line54w.bk6bba-resources.com").split(",") if h.strip().startswith("https://")]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
F_T1, F_T2 = 921, 923
DISC_TTL = int(os.getenv("FONBET_DISC_TTL", "600"))     # полная линия — не чаще раза в 10 мин (Render: 5 ГБ/мес)
DISC_RETRY = 60                                         # после ошибки поиска — через минуту
POLL_TTL = float(os.getenv("FONBET_POLL_TTL", "3"))     # снимок матча — не чаще раза в 3 с
STALE_S = float(os.getenv("FONBET_STALE", "20"))        # снимок старше — рынки закрыты
LINE_TIMEOUT, EVENT_TIMEOUT = 25, 5
MAP_RE = re.compile(r"(\d+)\s*-?\s*я?\s*карт", re.I)

_lock = threading.Lock()
_disc = {"t": 0.0, "ok_t": 0.0, "busy": False, "err": None, "found": {}, "tried": set(), "dota_live": 0, "cs_live": 0}
_feeds = {}     # дисциплина ("dota" / "cs") → матчи ленты, для которых нужны пары (регистрирует update)
SPORT_RE = {"dota": re.compile(r"\bdota\s*2", re.I),
            "cs": re.compile(r"counter[-\s]?strike|^\s*cs\s*2\b|\bcs\s*2\s*[.:]", re.I)}
_snap = {}      # fonbet root id → {"t", "ok_t", "err", "events", "factors", "blocks", "miscs"}
_host = {"i": 0}
_last_hdr = {}  # заголовки кеша последнего ответа — для диагностики
_mode = {"bust": os.getenv("FONBET_BUST", "auto")}   # auto: метка времени в адресе, если снимок «застыл»; 1 — всегда; 0 — никогда
HIST = 40       # сколько опросов матча помнить для диагностики
_bo_hint = {}   # событие ленты → формат серии (BO1/3/5) из ленты / PandaScore — чтобы понять, что в счёте матча
_rk = {}        # fonbet root id → {"last": счёт матча, "chg": [время смены], "rounds": True — в счёте матча раунды}
RK_FAST_S = 600 # счёт матча сменился 2 раза за 10 мин — это раунды (карта CS2 длится 30+ мин)
BO_TOUR_RE = re.compile(r"\bbo\s*([1-7])\b", re.I)


# ------------------------------- сеть -------------------------------
def _http_get(path, params, timeout, headers=None):
    """GET по адресам линии с переключением на следующий при ошибке. Возвращает (json, байт).

    headers — дополнительные заголовки (например, If-Modified-Since для conditional-запросов).
    HTTP 304 (не изменилось) возвращает (None, 0) — тело не шло.
    """
    err = None
    for k in range(len(HOSTS)):
        i = (_host["i"] + k) % len(HOSTS)
        try:
            h = {"User-Agent": UA, "Referer": "https://fon.bet/", "Accept": "application/json"}
            if headers:
                h.update(headers)
            r = requests.get(HOSTS[i] + path, params=params, timeout=timeout, headers=h)
            if r.status_code == 304:
                _host["i"] = i
                return None, 0
            r.raise_for_status()
            raw = r.content or b""
            if raw[:2] == b"\x1f\x8b":       # бывает gzip без Content-Encoding
                raw = gzip.decompress(raw)
            _host["i"] = i
            _last_hdr.clear()
            _last_hdr.update({k: r.headers.get(k) for k in ("Age", "Cache-Control", "Last-Modified", "ETag", "X-Cache",
                                                             "CF-Cache-Status", "Date") if r.headers.get(k)})
            return json.loads(raw), len(raw)
        except Exception as e:
            err = e
    raise err or RuntimeError("нет адресов линии")


# ------------------------------- разбор -------------------------------
def _same(a, b):
    from .dotalive import same_team
    return same_team(a, b)


def map_no_of(name):
    n = str(name or "")
    if "показател" in n.lower():
        return None
    m = MAP_RE.search(n)
    return int(m.group(1)) if m else None


def parse_blocks(payload):
    """eventId → None (заблокировано целиком) или множество заблокированных факторов."""
    out = {}
    for b in payload.get("eventBlocks") or []:
        if not isinstance(b, dict) or "eventId" not in b:
            continue
        if b.get("state") == "partial" and isinstance(b.get("factors"), list):
            cur = out.setdefault(b["eventId"], set())
            if cur is not None:
                cur.update(int(x) for x in b["factors"] if isinstance(x, int))
        else:
            out[b["eventId"]] = None
    return out


def parse_factors(payload):
    out = {}
    for c in payload.get("customFactors") or []:
        if isinstance(c, dict) and "e" in c:
            fs = out.setdefault(c["e"], {})
            for f in c.get("factors") or []:
                if isinstance(f, dict) and "f" in f:
                    fs[f["f"]] = (f.get("v"), bool(f.get("b")))
    return out


def parse_params(payload):
    """eventId → {factor: параметр линии pt} (фора/тотал: «-1.5», «2.5»). Нужно доп. рынкам (extras/esmarkets.py)."""
    out = {}
    for c in payload.get("customFactors") or []:
        if isinstance(c, dict) and "e" in c:
            for f in c.get("factors") or []:
                if isinstance(f, dict) and "f" in f and f.get("pt") not in (None, ""):
                    out.setdefault(c["e"], {})[f["f"]] = str(f["pt"])
    return out


def sport_matches(line, kind):
    """Live/предстоящие матчи дисциплины (dota / cs) из полной линии:
    [{fid, t1, t2, live, tour, children: {номер карты: id}}]."""
    rx = SPORT_RE[kind]
    sports = {s.get("id"): s for s in line.get("sports") or [] if isinstance(s, dict)}
    ids = {sid: str(s.get("name") or "") for sid, s in sports.items() if rx.search(str(s.get("name") or ""))}
    if kind == "cs":   # «Dota 2»/«Valorant» в названии CS-турнира не бывает, но и наоборот не берём лишнего
        ids = {sid: n for sid, n in ids.items() if not SPORT_RE["dota"].search(n)}
    roots, kids = {}, {}
    for e in line.get("events") or []:
        if not isinstance(e, dict) or e.get("sportId") not in ids:
            continue
        if e.get("level") == 1 and e.get("team1") and e.get("team2"):
            roots[e["id"]] = {"fid": e["id"], "t1": str(e["team1"]), "t2": str(e["team2"]), "kind": kind,
                              "live": e.get("place") == "live", "start": e.get("startTime"), "children": {},
                              "tour": ids.get(e.get("sportId"))}
        elif e.get("parentId"):
            n = map_no_of(e.get("name"))
            if n:
                kids.setdefault(e["parentId"], {})[n] = e["id"]
    for pid, ch in kids.items():
        if pid in roots:
            roots[pid]["children"] = ch
    return list(roots.values())


def dota_matches(line):
    """Live/предстоящие матчи Dota 2 из полной линии."""
    return sport_matches(line, "dota")


def pair(feed_ev, matches):
    """Матч Fonbet для события ленты: обе команды совпали. Возвращает (матч, team1_это_гость) или (None, None)."""
    for m in matches:
        if _same(m["t1"], feed_ev["home"]) and _same(m["t2"], feed_ev["away"]):
            return m, False
        if _same(m["t1"], feed_ev["away"]) and _same(m["t2"], feed_ev["home"]):
            return m, True
    return None, None


# ------------------------------- поиск в полной линии -------------------------------
def _by_kind(feed_events):
    """Список матчей ленты (как раньше — только Dota) или {дисциплина: список}."""
    return dict(feed_events) if isinstance(feed_events, dict) else {"dota": list(feed_events)}


def discover(feed_events):
    """Скачать полную линию и найти пары для событий ленты (синхронно; вызывается из фонового потока).
    feed_events — список матчей Dota (как раньше) или {"dota": [...], "cs": [...]}: одна загрузка линии на все дисциплины."""
    t0 = time.time()
    feeds = _by_kind(feed_events)
    every = [ev for evs in feeds.values() for ev in evs]
    try:
        from . import fononline
        line = fononline.get_line()          # общий кэш линии (TTL FONLINE_TTL, 304-обход)
        if line is None:                     # линия Fonbet отключена (FONBET_LINE_ENABLED=0)
            log.info("fonodds discover: линия Fonbet отключена — пары не ищем")
            return []
        by_kind = {k: sport_matches(line, k) for k in SPORT_RE}
        del line
        ms = by_kind["dota"]
        found = {}
        for kind, evs in feeds.items():
            for ev in evs:
                m, swap = pair(ev, by_kind.get(kind) or [])
                if m:
                    found[ev["id"]] = {**m, "swap": swap}
        with _lock:
            for eid, m in found.items():
                old = _disc["found"].get(eid)
                if old and old["fid"] == m["fid"]:
                    m["children"] = {**old["children"], **m["children"]}
                _disc["found"][eid] = m
            _disc["tried"] = {ev["id"] for ev in every}
            _disc.update(t=t0, ok_t=time.time(), err=None, dota_live=sum(1 for m in ms if m["live"]),
                         cs_live=sum(1 for m in by_kind["cs"] if m["live"]))
        log.info("fonodds: линия за %.1f с, Dota live %s, CS2 live %s, пар с лентой %s", time.time() - t0, _disc["dota_live"],
                 _disc["cs_live"], len(found))
        return ms
    except Exception as e:
        with _lock:
            _disc.update(t=t0 - DISC_TTL + DISC_RETRY, err=f"{type(e).__name__}: {str(e)[:120]}")
        log.warning("fonodds discover: %s", e)
        return None
    finally:
        _disc["busy"] = False


def _maybe_discover(feed_events, need_maps):
    """Запустить поиск в фоне, если есть непарные события ленты или неизвестные карты и прошёл DISC_TTL."""
    now = time.time()
    feeds = _by_kind(feed_events)
    every = [ev for evs in feeds.values() for ev in evs]
    with _lock:
        if _disc["busy"]:
            return
        missing = [ev for ev in every if ev["id"] not in _disc["found"]]
        new_ev = any(ev["id"] not in _disc["tried"] for ev in missing)
        no_map = any(eid in _disc["found"] and n not in _disc["found"][eid]["children"] for eid, n in need_maps)
        due = now - _disc["t"] >= (DISC_TTL if not new_ev else 20)
        if not ((missing or no_map) and due):
            return
        _disc["busy"] = True
        _disc["t"] = now
    threading.Thread(target=discover, args=(feeds,), daemon=True).start()


# ------------------------------- опрос матча -------------------------------
def _bust_on():
    return _mode["bust"] in ("1", "on", "true") or (_mode["bust"] == "auto" and bool(_mode.get("auto_on")))


def _ev_params(eid):
    q = {"lang": "ru", "eventId": eid, "scopeMarket": 1600}
    if _bust_on():
        q["_"] = int(time.time() * 1000)   # обход кеша CDN: у одинакового адреса снимок может «застыть»
    return q


def _odds_sig(fac, blk, eid):
    fs = fac.get(eid) or {}
    a, b = fs.get(F_T1), fs.get(F_T2)
    return (a and a[0], b and b[0], eid in blk)


def poll(fid, child=None):
    """Снимок матча (и при необходимости — карты) с линии. Ошибка сохраняется в снимке, прежние кэфы устаревают.
    Каждый опрос пишется в историю (версия пакета линии, кэфы, заголовки кеша) — видно в админской проверке.
    Режим auto: если версия пакета (packetVersion) не меняется 3 опроса подряд дольше 8 с — снимок отдаётся из кеша,
    дальше адрес запрашивается с меткой времени."""
    s = _snap.setdefault(fid, {"t": 0.0, "ok_t": 0.0, "err": None, "events": {}, "factors": {}, "blocks": {}, "miscs": {},
                               "pv": None, "pv_t": 0.0, "pv_same": 0, "chg_t": 0.0, "sig": None, "hist": []})
    s["t"] = now = time.time()
    s["busy"] = True
    try:
        bust = _bust_on()
        p, size = _http_get("/events/event", _ev_params(fid), EVENT_TIMEOUT)
        hdr = dict(_last_hdr)
        evs = {e["id"]: e for e in p.get("events") or [] if isinstance(e, dict) and "id" in e}
        fac, blk, prm = parse_factors(p), parse_blocks(p), parse_params(p)
        misc = {m["id"]: m for m in p.get("eventMiscs") or [] if isinstance(m, dict) and "id" in m}
        if child and child not in evs and child not in fac:
            try:
                c, _ = _http_get("/events/event", _ev_params(child), EVENT_TIMEOUT)
                evs.update({e["id"]: e for e in c.get("events") or [] if isinstance(e, dict) and "id" in e})
                fac.update(parse_factors(c))
                blk.update(parse_blocks(c))
                prm.update(parse_params(c))
                misc.update({m["id"]: m for m in c.get("eventMiscs") or [] if isinstance(m, dict) and "id" in m})
            except Exception as e:
                log.info("fonodds child %s: %s", child, e)
        pv = p.get("packetVersion")
        if pv is not None and pv == s["pv"]:
            s["pv_same"] += 1
        else:
            s["pv_same"], s["pv_t"] = 0, now
        s["pv"] = pv
        if (_mode["bust"] == "auto" and not _mode.get("auto_on") and s["pv_same"] >= 3 and now - s["pv_t"] > 8):
            _mode["auto_on"] = time.time()
            log.warning("fonodds: снимок матча %s не меняется (packetVersion %s) — включаю обход кеша", fid, pv)
        sig = (_odds_sig(fac, blk, fid), _odds_sig(fac, blk, child) if child else None)
        if sig != s["sig"]:
            s["chg_t"], s["sig"] = now, sig
        s["hist"].append({"t": round(now, 1), "pv": pv, "bytes": size, "bust": bust, "match": sig[0], "map": sig[1],
                          "age": hdr.get("Age"), "cache": hdr.get("Cache-Control") or hdr.get("X-Cache") or hdr.get("CF-Cache-Status")})
        del s["hist"][:-HIST]
        s.update(ok_t=time.time(), err=None, events=evs, factors=fac, blocks=blk, miscs=misc, params=prm)
    except Exception as e:
        s["err"] = f"{type(e).__name__}: {str(e)[:120]}"
        s["hist"].append({"t": round(now, 1), "err": s["err"]})
        del s["hist"][:-HIST]
        log.info("fonodds poll %s: %s", fid, e)
    finally:
        s["busy"] = False
    return s


def update(feed_events, items, force=False, kind="dota", register=True, idle_ttl=0):
    """items: [(id события ленты, номер текущей карты)] — освежить снимки нужных матчей (параллельно, ≤ ~6 с).
    kind — чьи это матчи ленты (dota / cs): список запоминается (register=False — разовый опрос одного матча, список
    не трогаем), поиск в линии идёт сразу по всем дисциплинам. idle_ttl — матчи, которые у букмекера ещё не в live,
    опрашивать не чаще раза в idle_ttl секунд. Опрос, который ещё идёт, второй раз не запускается."""
    with _lock:
        if register or kind not in _feeds:
            _feeds[kind] = list(feed_events)
        feeds = {k: v for k, v in _feeds.items()}
    _maybe_discover(feeds, items)
    jobs = []
    now = time.time()
    with _lock:
        for eid, n in items:
            m = _disc["found"].get(eid)
            if not m:
                continue
            s = _snap.get(m["fid"])
            if s and s.get("busy") and now - s["t"] < EVENT_TIMEOUT * 6:
                continue                        # прошлый опрос ещё не вернулся
            if s and not force and idle_ttl and s["ok_t"] and now - s["t"] < idle_ttl \
                    and (s["events"].get(m["fid"]) or {}).get("place") != "live":
                continue                        # букмекер ещё не перевёл матч в live
            if force or not s or now - s["t"] >= POLL_TTL:
                jobs.append((m["fid"], m["children"].get(n)))
    th = [threading.Thread(target=poll, args=j, daemon=True) for j in jobs]
    for t in th:
        t.start()
    for t in th:
        t.join(EVENT_TIMEOUT * 2 + 1)
    keep = {m["fid"] for eid, m in _disc["found"].items()}
    for fid in [f for f in _snap if f not in keep]:
        _snap.pop(fid, None)


def adopt(eid, m):
    """Пара «событие ленты ↔ матч Fonbet», найденная прематч-поиском доп. рынков (extras/esmarkets.py): если своей пары
    ещё нет — берём её, чтобы live-опрос (update/quote) работал и без отдельной загрузки полной линии."""
    keys = ("fid", "t1", "t2", "kind", "live", "start", "children", "tour", "swap")
    with _lock:
        if eid in _disc["found"]:
            old = _disc["found"][eid]
            if old["fid"] == m["fid"]:
                old["children"] = {**m.get("children", {}), **old["children"]}
            return False
        _disc["found"][eid] = {k: (dict(m[k]) if k == "children" else m.get(k)) for k in keys if k in m}
        return True


def _score(misc):
    try:
        return (int(misc["score1"]), int(misc["score2"])) if "score1" in misc and "score2" in misc else None
    except (TypeError, ValueError):
        return None


def hint_bo(eid, bo):
    """Формат серии для события ленты (из ленты / PandaScore): помогает понять, что Fonbet пишет в счёте матча."""
    try:
        if eid and int(bo or 0) in (1, 2, 3, 5, 7):
            _bo_hint[eid] = int(bo)
    except (TypeError, ValueError):
        pass


def root_kind(kind, raw, bo, has_maps, fast):
    """Что лежит в счёте корневого события Fonbet у CS2: 'maps' (счёт карт) или 'rounds' (раунды текущей карты).
    У BO1 и у матчей без отдельных событий «N-я карта» Fonbet пишет в счёт матча раунды; счёт больше, чем нужно
    для победы в серии, или быстро растущий счёт — тоже раунды. Dota 2 — всегда карты."""
    if kind != "cs" or not raw:
        return "maps"
    need = (bo + 1) // 2 if bo else 3
    if bo == 1 or max(raw) > need or sum(raw) > (bo or 5) or fast:
        return "rounds"
    if not has_maps and bo not in (2, 3, 5, 7):
        return "rounds"
    return "maps"


def _root_rounds(fid, raw, now):
    """Следим за счётом матча: сумма дважды подряд выросла до нового максимума (s → s+1 → s+2) за RK_FAST_S — раунды
    (запоминаем на этот матч). Мигание счёта (рост, откат, снова рост) нового максимума не даёт и не считается."""
    r = _rk.setdefault(fid, {"last": None, "chg": [], "rounds": False, "max": None})
    if raw is not None and raw != r["last"]:
        if r["max"] is not None and sum(raw) == r["max"] + 1:
            r["chg"] = [t for t in r["chg"] if now - t < RK_FAST_S] + [now]
            if len(r["chg"]) >= 2:
                r["rounds"] = True
        r["last"] = raw
        r["max"] = max(r["max"] if r["max"] is not None else sum(raw), sum(raw))
    return r["rounds"]


def _pick(s, eid):
    """(кэф team1, кэф team2, заблокировано) для события; None — рынка нет."""
    fs = s["factors"].get(eid) or {}
    a, b = fs.get(F_T1), fs.get(F_T2)
    if not a or not b or not a[0] or not b[0]:
        return None
    blk = s["blocks"].get(eid, set()) if eid in s["blocks"] else set()
    blocked = blk is None or F_T1 in blk or F_T2 in blk or a[1] or b[1]
    return float(a[0]), float(b[0]), blocked


def quote(eid, map_no, now=None):
    """Кэфы Fonbet для события ленты: {status: ok|searching|absent|offline, swap, match, map, series, age}."""
    now = now or time.time()
    with _lock:
        m = _disc["found"].get(eid)
        if not m:
            if eid in _disc["tried"] and not _disc["busy"]:
                st = "absent"
            elif _disc["err"] and not _disc["busy"]:
                st = "offline"     # линия не скачалась — повтор через DISC_RETRY
            else:
                st = "searching"
            return {"status": st, "err": _disc["err"]}
        s = _snap.get(m["fid"])
    if not s or not s["ok_t"] or now - s["ok_t"] > STALE_S:
        return {"status": "offline", "err": (s and s["err"]) or (s and s["ok_t"] and "снимок устарел") or None, "fid": m["fid"],
                "last_ok": round(now - s["ok_t"]) if s and s["ok_t"] else None}
    root = s["events"].get(m["fid"])
    if root is None and m["fid"] not in s["factors"]:
        return {"status": "absent", "err": "матч снят с линии", "fid": m["fid"]}
    child = m["children"].get(map_no)
    if child is None:   # карта могла появиться в снимке матча раньше, чем в полной линии
        for e in s["events"].values():
            if e.get("parentId") == m["fid"] and map_no_of(e.get("name")) == map_no:
                child = e["id"]
                with _lock:
                    m["children"][map_no] = child
                break
    misc = s["miscs"].get(m["fid"]) or {}
    series = _score(misc)
    rounds = _score(s["miscs"].get(child) or {}) if child else None
    maps = sorted({n for n in m["children"]} | {map_no_of(e.get("name")) for e in s["events"].values()
                                                if e.get("parentId") == m["fid"] and map_no_of(e.get("name"))})
    score_kind = "maps"
    if m.get("kind") == "cs" and series is not None:
        bo = _bo_hint.get(eid) or 0
        if not bo:
            t = BO_TOUR_RE.search(str(m.get("tour") or ""))
            bo = int(t.group(1)) if t else 0
        score_kind = root_kind("cs", series, bo, bool(maps), _root_rounds(m["fid"], series, now))
        if score_kind == "rounds" and maps:
            _rk[m["fid"]]["rounds"] = True   # раз увидели раунды — до конца матча (следующая карта снова начнётся с 1:0)
        if score_kind == "rounds":
            # в счёте матча раунды: это не счёт карт. BO1 / одна карта без отдельных событий — карты 0:0, раунды — отсюда
            if rounds is None and (bo == 1 or not maps):
                rounds = series
            series = (0, 0) if bo == 1 or (not maps and bo not in (2, 3, 5, 7)) else None
    return {"status": "ok", "swap": m["swap"], "fid": m["fid"], "match": _pick(s, m["fid"]),
            "map": _pick(s, child) if child else None, "series": series, "age": max(0.0, round(now - s["ok_t"], 1)),
            "rounds": rounds, "live": (root or {}).get("place") == "live" if root else m.get("live"), "maps": maps,
            "tour": m.get("tour"), "score_kind": score_kind,
            "pv": s.get("pv"), "chg": round(now - s["chg_t"]) if s.get("chg_t") else None, "bust": _bust_on()}


def status():
    """Для админской проверки: что найдено и как давно обновлялось."""
    now = time.time()
    with _lock:
        found = {str(eid): {"fid": m["fid"], "teams": f"{m['t1']} — {m['t2']}", "swap": m["swap"],
                            "maps": sorted(m["children"])} for eid, m in _disc["found"].items()}
        snaps = {str(f): {"age": round(now - s["ok_t"], 1) if s["ok_t"] else None, "err": s["err"], "pv": s.get("pv"),
                          "odds_changed_s_ago": round(now - s["chg_t"]) if s.get("chg_t") else None,
                          "polls": s.get("hist", [])[-15:]} for f, s in _snap.items()}
        return {"hosts": HOSTS, "line_age": round(now - _disc["ok_t"]) if _disc["ok_t"] else None, "line_err": _disc["err"],
                "dota_live": _disc["dota_live"], "cs_live": _disc["cs_live"], "paired": found, "snapshots": snaps, "bust": _mode["bust"],
                "bust_auto_on": bool(_mode.get("auto_on")), "now": round(now, 1)}


def _probe_round(fid, child, line_pv):
    """Один круг эксперимента: тот же снимок матча обычным адресом, с меткой времени и инкрементальная лента линии."""
    row = {}
    for name, params, path in (("plain", {"lang": "ru", "eventId": fid, "scopeMarket": 1600}, "/events/event"),
                               ("bust", {"lang": "ru", "eventId": fid, "scopeMarket": 1600, "_": int(time.time() * 1000)}, "/events/event"),
                               ("delta", {"lang": "ru", "scopeMarket": 1600, "version": line_pv}, "/events/list")):
        t0 = time.time()
        try:
            p, size = _http_get(path, params, EVENT_TIMEOUT)
            fac, blk = parse_factors(p), parse_blocks(p)
            r = {"ms": round((time.time() - t0) * 1000), "bytes": size, "pv": p.get("packetVersion"), "from": p.get("fromVersion"),
                 "match": _odds_sig(fac, blk, fid), "map": _odds_sig(fac, blk, child) if child else None,
                 "hdr": {k: v for k, v in _last_hdr.items() if k != "Date"}}
            if name == "delta":
                r.update(events=len(p.get("events") or []), factors_for=len(p.get("customFactors") or []),
                         has_match=fid in fac or (child in fac if child else False), blocks=len(p.get("eventBlocks") or []))
            row[name] = r
        except Exception as e:
            row[name] = {"err": f"{type(e).__name__}: {str(e)[:100]}", "ms": round((time.time() - t0) * 1000)}
    return row


def self_check(rounds=3, pause=3.0):
    """Админская проверка всей цепочки: полная линия → первый live-матч Dota → снимок матча → кэфы П1/П2,
    плюс эксперимент «обновляется ли снимок»: несколько кругов через pause секунд (обычный адрес / с меткой времени /
    инкрементальная лента /events/list?version=…) — видно, какой способ отдаёт свежие кэфы."""
    t0 = time.time()
    out = {"name": "Fonbet: линия → матч Dota → кэфы", "url": HOSTS[0] + "/events/event", "ok": False, "status": None,
           "ms": None, "bytes": 0, "type": "application/json", "dota": 0, "snippet": "", "error": None}
    try:
        line, size = _http_get("/events/listBase", {"lang": "ru", "scopeMarket": 1600}, LINE_TIMEOUT)
        line_pv = line.get("packetVersion")
        ms = dota_matches(line)
        del line
        out.update(bytes=size, dota=len(ms), status=200)
        live = [m for m in ms if m["live"]] or ms
        if not live:
            out["note"] = "в линии сейчас нет матчей Dota 2"
            return out
        m = live[0]
        child = max(m["children"].items())[1] if m["children"] else None
        tmp = {"t": 0.0, "ok_t": 0.0, "err": None}
        p, _ = _http_get("/events/event", {"lang": "ru", "eventId": m["fid"], "scopeMarket": 1600}, EVENT_TIMEOUT)
        fac, blk = parse_factors(p), parse_blocks(p)
        tmp.update(factors=fac, blocks=blk)
        mt, mp = _pick(tmp, m["fid"]), (_pick(tmp, child) if child else None)
        out["ok"] = bool(mt or mp)
        rows = []
        for i in range(max(0, rounds)):
            if i:
                time.sleep(pause)
            rows.append(_probe_round(m["fid"], child, line_pv))
        out["snippet"] = json.dumps({"match": f"{m['t1']} — {m['t2']}", "live": m["live"], "fid": m["fid"], "maps": m["children"],
                                     "match_odds": mt, "last_map_odds": mp, "line_pv": line_pv, "event_pv": p.get("packetVersion"),
                                     "events_in_snapshot": len(p.get("events") or []),
                                     "miscs": next((x for x in p.get("eventMiscs") or [] if x.get("id") == m["fid"]), None),
                                     "rounds": rows}, ensure_ascii=False, default=str)[:6000]
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    finally:
        out["ms"] = round((time.time() - t0) * 1000)
    return out


def _reset_for_tests():
    with _lock:
        _disc.update(t=0.0, ok_t=0.0, busy=False, err=None, found={}, tried=set(), dota_live=0, cs_live=0)
        _snap.clear()
        _feeds.clear()
        _rk.clear()
        _bo_hint.clear()
        _mode.pop("auto_on", None)
    try:
        from . import fononline
        fononline.reset()
    except Exception:
        pass
