"""
extras/fonraw.py — 🔧 «сырые» данные линии Fonbet по матчам Dota 2 (для админской проверки, extras/oddsprobe.py).

Вопрос: отдаёт ли Fonbet что-то про драфт (пики/баны) раньше, чем публичный Steam API (там задержка DotaTV 2–5 мин).
Что снимается с нашего сервера (Fonbet из песочницы разработки недоступен — проверка только так):
  1) полный снимок матча /events/event: ВСЕ поля событий (корень и дочерние — карты, «показатели»), eventMiscs,
     liveEventInfos, верхние ключи ответа, номера рынков (factor id) — вдруг там есть рынки «герой N»;
  2) матч-центр (как у Pari, та же платформа): /sportscast/actrans — список трансляций (fon_code, команды, код,
     вид спорта); если наш матч там есть — /sportscast/events?foncode=…&code=…&needextra=1 (поток событий матча);
  3) поиск по всем строкам ответа: имена героев (web/dotaconst.js) и слова «пик/бан/драфт/герой».
Ничего не пишет в базу, ставок не касается. Результат — в файле проверки, который бот присылает админу.
"""
import json
import logging
import re
import time

from . import fonodds

log = logging.getLogger("mspbets.fonraw")

WORDS = re.compile(r"(?<![a-zа-яё])(pick|ban|draft|hero|пик|бан|драфт|герой|героя|героев)(?![a-zа-яё])", re.I)
SC_LIST = ("/sportscast/actrans", "/ma/sportscast/actrans")
SC_EVENTS = ("/sportscast/events", "/ma/sportscast/events")
MAX_MATCHES = 3
MAX_STR = 4000          # ограничение на одну строку в файле
_heroes = {"names": None}


def heroes():
    """Имена героев из web/dotaconst.js (английские) — для поиска в строках ответа."""
    if _heroes["names"] is None:
        names = set()
        try:
            raw = open("web/dotaconst.js", encoding="utf-8").read()
            data = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
            names = {str(v[0]) for v in (data.get("heroes") or {}).values() if v and len(str(v[0])) >= 3}
        except Exception as e:
            log.info("fonraw heroes: %s", e)
        _heroes["names"] = names
    return _heroes["names"]


def _strings(v, path="", out=None, depth=0):
    """Все строки ответа с путём (для поиска героев/слов)."""
    out = [] if out is None else out
    if depth > 12 or len(out) > 20000:
        return out
    if isinstance(v, dict):
        for k, x in v.items():
            _strings(x, f"{path}.{k}", out, depth + 1)
    elif isinstance(v, list):
        for i, x in enumerate(v[:500]):
            _strings(x, f"{path}[{i}]", out, depth + 1)
    elif isinstance(v, str) and v.strip():
        out.append((path, v))
    return out


def find_hints(payload):
    """Совпадения: имя героя (целым словом) или «пик/бан/драфт/герой». [{path, text, hit}] — не больше 40."""
    names = heroes()
    rx = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![A-Za-z])") if names else None
    hits = []
    for path, s in _strings(payload):
        m = (rx.search(s) if rx else None) or WORDS.search(s)
        if m:
            hits.append({"path": path[:160], "text": s[:300], "hit": m.group(0)})
            if len(hits) >= 40:
                break
    return hits


def _cut(v, depth=0):
    """Копия ответа без гигантских строк/списков (файл должен оставаться читаемым)."""
    if depth > 14:
        return "…"
    if isinstance(v, dict):
        return {k: _cut(x, depth + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [_cut(x, depth + 1) for x in v[:300]] + ([f"… ещё {len(v) - 300}"] if len(v) > 300 else [])
    if isinstance(v, str) and len(v) > MAX_STR:
        return v[:MAX_STR] + f"… ({len(v)} симв.)"
    return v


def _get(paths, params, timeout):
    """Первый ответивший путь из списка: (путь, json, байт) или (None, None, ошибка)."""
    err = None
    for p in paths:
        try:
            data, size = fonodds._http_get(p, params, timeout)
            return p, data, size
        except Exception as e:
            err = f"{p}: {type(e).__name__}: {str(e)[:120]}"
    return None, None, err


def snapshot(m):
    """Полный снимок одного матча Fonbet (корень + текущая карта) с разбором по разделам."""
    fid = m["fid"]
    row = {"fid": fid, "match": f"{m.get('t1')} — {m.get('t2')}", "kind": m.get("kind"), "live": m.get("live"),
           "tour": m.get("tour"), "maps": m.get("children")}
    try:
        p, size = fonodds._http_get("/events/event", {"lang": "ru", "eventId": fid, "scopeMarket": 1600}, fonodds.EVENT_TIMEOUT)
    except Exception as e:
        row["error"] = f"{type(e).__name__}: {str(e)[:160]}"
        return row, None
    evs = [e for e in p.get("events") or [] if isinstance(e, dict)]
    facs = {}
    for cf in p.get("customFactors") or []:
        if isinstance(cf, dict):
            facs[cf.get("e")] = sorted({f.get("f") for f in cf.get("factors") or [] if isinstance(f, dict)} - {None})
    row.update(bytes=size, top_keys=sorted(p.keys()), packetVersion=p.get("packetVersion"),
               event_keys=sorted({k for e in evs for k in e.keys()}),
               events=[_cut(e) for e in evs[:60]],
               misc_keys=sorted({k for x in p.get("eventMiscs") or [] if isinstance(x, dict) for k in x.keys()}),
               eventMiscs=_cut(p.get("eventMiscs")),
               liveEventInfos=_cut(p.get("liveEventInfos")),
               factor_ids={str(k): v for k, v in facs.items()},
               other={k: _cut(v) for k, v in p.items() if k not in ("events", "eventMiscs", "liveEventInfos", "customFactors", "eventBlocks")})
    row["hints"] = find_hints(p)
    return row, p


def sportscast(fids, names):
    """Матч-центр: список трансляций и (если наш матч есть) поток его событий."""
    out = {"list_path": None, "items": 0, "by_sport": {}, "ours": [], "esport_samples": [], "events": None, "error": None}
    path, data, size = _get(SC_LIST, {"lang": "multi"}, 8)
    if not path:
        out["error"] = size
        return out
    items = data.get("items") if isinstance(data, dict) else None
    out.update(list_path=path, bytes=size, top_keys=sorted(data.keys()) if isinstance(data, dict) else None)
    if not isinstance(items, list):
        out["error"] = "нет items"
        out["raw"] = _cut(data)
        return out
    out["items"] = len(items)
    out["item_keys"] = sorted({k for it in items if isinstance(it, dict) for k in it.keys()})
    for it in items:
        if not isinstance(it, dict):
            continue
        sc = str(it.get("sport_code"))
        out["by_sport"][sc] = out["by_sport"].get(sc, 0) + 1
        cap = " ".join(str(it.get(k) or "") for k in ("caption", "fon_team1", "fon_team2", "sport", "tournament"))
        if str(it.get("fon_code")) in fids:
            out["ours"].append(_cut(it))
        elif re.search(r"dota|дота|counter|cs ?2|esport|кибер", cap, re.I) and len(out["esport_samples"]) < 5:
            out["esport_samples"].append(_cut(it))
        elif any(n and n.lower() in cap.lower() for n in names) and len(out["esport_samples"]) < 5:
            out["esport_samples"].append(_cut(it))
    target = next((it for it in out["ours"] if it.get("code")), None)
    if target:
        params = {"foncode": target.get("fon_code"), "code": target.get("code"), "needextra": 1}
        p2, ev, sz = _get(SC_EVENTS, params, 8)
        if p2:
            rows = ev.get("events") if isinstance(ev, dict) else None
            types = {}
            for r in rows or []:
                if isinstance(r, dict):
                    types[str(r.get("type"))] = types.get(str(r.get("type")), 0) + 1
            out["events"] = {"path": p2, "params": params, "bytes": sz, "top_keys": sorted(ev.keys()) if isinstance(ev, dict) else None,
                             "extraInfo": _cut((ev or {}).get("extraInfo")), "types": types,
                             "sample": _cut((rows or [])[:80]), "hints": find_hints(ev)}
        else:
            out["events"] = {"error": sz, "params": params}
    return out


def raw_dump():
    """Сырые данные: до 3 матчей Dota (сначала live; если Dota нет — CS2) + матч-центр + поиск драфта."""
    t0 = time.time()
    out = {"name": "Fonbet: сырые данные матча (есть ли драфт?)", "ok": False, "matches": [], "sportscast": None,
           "verdict": None, "error": None}
    try:
        line, size = fonodds._http_get("/events/listBase", {"lang": "ru", "scopeMarket": 1600}, fonodds.LINE_TIMEOUT)
        dota, cs = fonodds.sport_matches(line, "dota"), fonodds.sport_matches(line, "cs")
        del line
        out.update(line_bytes=size, dota_total=len(dota), dota_live=sum(1 for m in dota if m["live"]),
                   cs_live=sum(1 for m in cs if m["live"]))
        pick = sorted(dota, key=lambda m: not m["live"])[:MAX_MATCHES]
        if not any(m["live"] for m in pick):
            pick += [m for m in cs if m["live"]][:1]
        hints = []
        for m in pick:
            row, _ = snapshot(m)
            out["matches"].append(row)
            hints += row.get("hints") or []
        out["sportscast"] = sc = sportscast({str(m["fid"]) for m in pick}, [m["t1"] for m in pick] + [m["t2"] for m in pick])
        sc_hints = ((sc or {}).get("events") or {}).get("hints") or []
        out["ok"] = bool(out["matches"])
        if not pick:
            out["verdict"] = "в линии сейчас нет матчей Dota 2 — нажми проверку во время матча (лучше во время драфта)"
        elif hints or sc_hints:
            out["verdict"] = f"⚠️ есть совпадения с героями/словами драфта: в снимке матча {len(hints)}, в матч-центре {len(sc_hints)} — смотри файл"
        else:
            live = any(m["live"] for m in pick if m.get("kind") == "dota")
            out["verdict"] = ("героев и драфта в ответе нет" if live else "live-матча Dota нет — снят прематч; для проверки драфта нажми во время игры") \
                + ("; матч-центр по матчу найден" if (sc or {}).get("ours") else "; в матч-центре этого матча нет")
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    finally:
        out["ms"] = round((time.time() - t0) * 1000)
    return out
