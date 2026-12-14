"""
extras/oddsprobe.py — 🔧 проверка источников live-кэфов букмекеров прямо с нашего сервера (только для админа).

Зачем: из песочницы разработки сайты букмекеров не открываются, а сервер (Render, Франкфурт) — в другой стране,
и букмекеры по-разному пускают разные страны. Кнопка «Проверить источники кэфов» на экране «Dota 2 Live» (видна только
админу) за раз опрашивает известные открытые адреса линии и показывает: ответил ли сайт, код, время, размер, тип,
сколько раз встретилось «Dota» и кусок ответа вокруг первого упоминания Dota — по нему пишется разбор кэфов.

Для JSON-ответов дополнительно отдаёт скелет структуры (shape) и пару объектов с Dota целиком (dota_items), а в region —
страну и IP сервера (как его видят сайты). POST /oddsprobe/send — последний результат файлом от бота в личку админу. Ничего не пишет в базу, ставок не касается. Свои адреса можно добавить: ODDSPROBE_EXTRA="Имя|https://…;Имя2|https://…".
"""
import json
import os
import re
import threading
import time

import requests
from fastapi import APIRouter, HTTPException, Request

from . import core, fonodds, fonraw
from .core import auth

router = APIRouter(prefix="/api/v2/dotalive/admin")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
# (имя, адрес, доп. заголовки) — публичные адреса, которые грузят сами сайты букмекеров в браузере.
# Круг 1 (14.12.2026, с Render/Франкфурт): старые хосты Fonbet не существуют (DNS), Pinnacle — Cloudflare 403,
# 1xBet/Melbet — редирект на /block (Германия закрыта), GG.BET — 404, BetBoom — 401 (антибот). Круг 2 — ниже.
# Круг 2 (14.12.2026): Fonbet (lb51/lb52/54w) — 200, ~7.8 МБ, Dota есть → подключён (extras/fonodds.py); Leon — 500;
# Polymarket — 200 (запасной вариант). Теперь проверяется вся цепочка Fonbet (fonodds.self_check) + Polymarket.
SOURCES = [
    ("Polymarket (тег dota-2)", "https://gamma-api.polymarket.com/events?tag_slug=dota-2&active=true&closed=false&limit=50", {}),
]
GEO = [("https://polymarket.com/api/geoblock", "country"), ("https://api.country.is/", "country")]
TIMEOUT = 15
PROBE_PAUSE = 3.0   # пауза между кругами эксперимента «обновляется ли снимок Fonbet»
SNIP = 2500
SHAPE_MAX = 1800
_last = {"t": 0.0, "result": None}
_busy = threading.Lock()


def _sources():
    out = list(SOURCES)
    for part in (os.getenv("ODDSPROBE_EXTRA") or "").split(";"):
        if "|" in part:
            name, url = part.split("|", 1)
            if url.strip().startswith("https://"):
                out.append((name.strip()[:40], url.strip(), {}))
    return out


def _snippet(text):
    m = re.search(r"dota", text, re.I)
    if not m:
        return text[:600]
    a = max(0, m.start() - SNIP // 3)
    return text[a:a + SNIP]


def _shape(v, depth=0):
    """Скелет JSON: ключи, типы и длины списков (по первому элементу) — чтобы написать разбор по реальной структуре."""
    if depth > 3:
        return "…"
    if isinstance(v, dict):
        return {k: _shape(x, depth + 1) for k, x in list(v.items())[:25]}
    if isinstance(v, list):
        return [f"len={len(v)}", _shape(v[0], depth + 1)] if v else []
    return type(v).__name__


def _dota_items(data):
    """Пара первых объектов JSON, где упоминается Dota (событие/матч целиком, не длиннее 6000 символов каждый).
    Для линии Fonbet (sports + events + customFactors) — сами события Dota-турниров и их кэфы."""
    import json
    found = []
    if isinstance(data, dict) and isinstance(data.get("sports"), list) and isinstance(data.get("events"), list):
        ids = {x.get("id") for x in data["sports"] if isinstance(x, dict) and re.search(r"dota", str(x.get("name")), re.I)}
        evs = [e for e in data["events"] if isinstance(e, dict) and e.get("sportId") in ids][:2]
        facs = {f.get("e"): f for f in (data.get("customFactors") or []) if isinstance(f, dict)}
        for e in evs:
            found.append(json.dumps({"event": e, "factors": facs.get(e.get("id"))}, ensure_ascii=False)[:6000])
        if found:
            return found

    def walk(v, depth=0):
        if len(found) >= 2 or depth > 6:
            return
        if isinstance(v, dict):
            txt = json.dumps(v, ensure_ascii=False)
            if re.search(r"dota", txt, re.I) and len(txt) <= 6000:
                found.append(txt)
                return
            for x in v.values():
                walk(x, depth + 1)
        elif isinstance(v, list):
            for x in v[:3000]:
                walk(x, depth + 1)
    walk(data)
    return found


def server_geo():
    for url, key in GEO:
        try:
            r = requests.get(url, timeout=6, headers={"User-Agent": UA})
            j = r.json()
            if j.get(key):
                return f"{j[key]} · {j.get('ip', '')}".strip(" ·")
        except Exception:
            continue
    return None


def probe_one(name, url, headers):
    t0 = time.time()
    res = {"name": name, "url": url, "ok": False, "status": None, "ms": None, "bytes": 0, "type": None, "dota": 0,
           "snippet": "", "error": None}
    try:
        r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
                                                        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.6", **headers})
        text = r.text or ""
        res.update(status=r.status_code, bytes=len(r.content or b""), type=(r.headers.get("content-type") or "")[:60],
                   dota=len(re.findall(r"dota", text, re.I)), snippet=_snippet(text), final_url=r.url[:200])
        res["ok"] = r.status_code == 200 and res["dota"] > 0
        if "json" in res["type"] or text[:1] in "{[":
            try:
                data = r.json()
                res["shape"] = str(_shape(data))[:SHAPE_MAX]
                res["dota_items"] = _dota_items(data)
            except Exception:
                pass
        if r.status_code == 200 and re.search(r"access denied|forbidden|запрещ|недоступ|blocked|captcha|cloudflare", text[:4000], re.I):
            res["note"] = "похоже на блокировку / капчу"
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    res["ms"] = round((time.time() - t0) * 1000)
    return res


def run_probe():
    srcs = _sources()
    out = [None] * len(srcs)

    def work(i, s):
        out[i] = probe_one(*s)
    th = [threading.Thread(target=work, args=(i, s), daemon=True) for i, s in enumerate(srcs)]
    fon = {}
    th.append(threading.Thread(target=lambda: fon.update(r=fonodds.self_check(pause=PROBE_PAUSE)), daemon=True))
    th.append(threading.Thread(target=lambda: fon.update(raw=fonraw.raw_dump()), daemon=True))   # есть ли драфт у Fonbet
    for t in th:
        t.start()
    for t in th:
        t.join(fonodds.LINE_TIMEOUT + 60)
    _last["raw"] = fon.get("raw")
    return ([fon["r"]] if fon.get("r") else []) + ([raw_row(fon["raw"])] if fon.get("raw") else []) + [r for r in out if r]


def raw_row(raw):
    """Строка «сырые данные Fonbet» для экрана проверки (полные данные — в файле, ключ fon_raw)."""
    ms = raw.get("matches") or []
    sc = raw.get("sportscast") or {}
    brief = {"матчи": [{"матч": m.get("match"), "live": m.get("live"), "поля события": m.get("event_keys"),
                        "поля eventMiscs": m.get("misc_keys"), "liveEventInfos": bool(m.get("liveEventInfos")),
                        "совпадения": len(m.get("hints") or []), "ошибка": m.get("error")} for m in ms],
             "матч-центр": {"путь": sc.get("list_path"), "трансляций": sc.get("items"), "наш матч": bool(sc.get("ours")),
                            "поток событий": bool((sc.get("events") or {}).get("types")), "ошибка": sc.get("error")}}
    return {"name": raw.get("name"), "url": "fonbet /events/event + /sportscast", "ok": bool(raw.get("ok")),
            "status": 200 if not raw.get("error") else None, "ms": raw.get("ms"), "bytes": raw.get("line_bytes") or 0,
            "type": "application/json", "dota": raw.get("dota_total") or 0, "note": raw.get("verdict"),
            "snippet": json.dumps(brief, ensure_ascii=False, default=str)[:3000], "error": raw.get("error")}


@router.get("/oddsprobe")
def oddsprobe(request: Request):
    user = auth(request)
    if int(user["id"]) not in (core.ctx.admin_ids or set()):
        raise HTTPException(403, "Только для админа")
    if time.time() - _last["t"] < 20:
        raise HTTPException(429, "Проверка уже была только что — подождите 20 секунд")
    if not _busy.acquire(blocking=False):
        raise HTTPException(429, "Проверка уже идёт")
    try:
        _last["t"] = time.time()
        geo = {}
        gt = threading.Thread(target=lambda: geo.update(v=server_geo()), daemon=True)  # параллельно с опросом сайтов
        gt.start()
        res = run_probe()
        gt.join(8)
    finally:
        _busy.release()
    out = {"results": res, "region": os.getenv("RENDER_REGION") or geo.get("v"), "at": core.now_iso(), "fonbet_live": fonodds.status()}
    _last["full"] = {**out, "fon_raw": _last.get("raw")}   # в файл — с сырыми данными; на экран — без (они большие)
    _last["result"] = out
    return out


async def _send_file(uid, raw, name):
    from aiogram.types import BufferedInputFile
    await core.ctx.bot.send_document(chat_id=uid, document=BufferedInputFile(raw, name),
                                     caption="🔧 Проверка источников кэфов — перешли этот файл в чат разработки")


@router.post("/oddsprobe/send")
def oddsprobe_send(request: Request):
    """Последний результат проверки — файлом в личку админу от бота (копирование в Telegram WebView часто не работает)."""
    import asyncio
    import json
    user = auth(request)
    uid = int(user["id"])
    if uid not in (core.ctx.admin_ids or set()):
        raise HTTPException(403, "Только для админа")
    if not _last["result"]:
        raise HTTPException(400, "Сначала нажми «Проверить источники кэфов»")
    if not core.ctx.bot or not core.ctx.loop:
        raise HTTPException(503, "Бот сейчас недоступен")
    raw = json.dumps(_last.get("full") or _last["result"], ensure_ascii=False, indent=1, default=str).encode()
    stamp = re.sub(r"\D", "", str(_last["result"].get("at") or ""))[:12]
    try:
        asyncio.run_coroutine_threadsafe(_send_file(uid, raw, f"oddsprobe_{stamp}.json"), core.ctx.loop).result(25)
    except Exception as e:
        raise HTTPException(502, f"Бот не смог отправить файл: {type(e).__name__}. Напиши боту /start и попробуй ещё раз")
    return {"ok": True, "bytes": len(raw)}
