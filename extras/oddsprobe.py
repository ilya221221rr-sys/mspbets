"""
extras/oddsprobe.py — 🔧 проверка источников live-кэфов букмекеров прямо с нашего сервера (только для админа).

Зачем: из песочницы разработки сайты букмекеров не открываются, а сервер (Render, Франкфурт) — в другой стране,
и букмекеры по-разному пускают разные страны. Кнопка «Проверить источники кэфов» на экране «Dota 2 Live» (видна только
админу) за раз опрашивает известные открытые адреса линии и показывает: ответил ли сайт, код, время, размер, тип,
сколько раз встретилось «Dota» и кусок ответа вокруг первого упоминания Dota — по нему пишется разбор кэфов.

Ничего не пишет в базу, ставок не касается. Свои адреса можно добавить: ODDSPROBE_EXTRA="Имя|https://…;Имя2|https://…".
"""
import os
import re
import threading
import time

import requests
from fastapi import APIRouter, HTTPException, Request

from . import core
from .core import auth

router = APIRouter(prefix="/api/v2/dotalive/admin")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
# (имя, адрес, доп. заголовки) — публичные адреса, которые грузят сами сайты букмекеров в браузере
SOURCES = [
    ("Fonbet (line01)", "https://line01.bkfon-resources.com/events/list?lang=ru&version=0", {}),
    ("Fonbet (line02)", "https://line02.bkfon-resources.com/events/list?lang=ru&version=0", {}),
    ("Fonbet (bk6bba)", "https://line-lb01-w.bk6bba-resources.com/events/list?lang=ru&version=0", {}),
    ("Pinnacle", "https://guest.api.arcadia.pinnacle.com/0.1/sports/12/matchups?withSpecials=false&brandId=0",
     {"X-API-Key": "CmX2KcMrXuFmNg6YFbmTxE0y9CIrOi0R", "Referer": "https://www.pinnacle.com/"}),
    ("1xBet (live)", "https://1xbet.com/LiveFeed/Get1x2_VZip?sports=40&count=100&lng=ru&mode=4&getEmpty=true", {}),
    ("Melbet (live)", "https://melbet.com/LiveFeed/Get1x2_VZip?sports=40&count=100&lng=ru&mode=4&getEmpty=true", {}),
    ("GG.BET", "https://gg.bet/ru/dota-2", {}),
    ("BetBoom", "https://betboom.ru/esport/dota-2", {}),
]
TIMEOUT = 10
SNIP = 1500
_last = {"t": 0.0}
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
    for t in th:
        t.start()
    for t in th:
        t.join(TIMEOUT + 5)
    return [r for r in out if r]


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
        res = run_probe()
    finally:
        _busy.release()
    return {"results": res, "region": os.getenv("RENDER_REGION") or None, "at": core.now_iso()}
