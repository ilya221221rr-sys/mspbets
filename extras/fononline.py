"""extras/fononline.py — общий загрузчик линии Fonbet (events/listBase).

Одна полная линия (~8 МБ) кэшируется здесь и служит всем потребителям:
  - extras/fonodds.py   — live-поиск пар лента ↔ Fonbet
  - extras/esmarkets.py — прематч-кэфы П1/П2
  - extras/health.py    — метрики загрузок (wrapит fonodds._http_get, т.е. этот путь)

Почему: до этого каждый потребитель качал listBase независимо — дублирование трафика
(Render Hobby: 5 ГБ/мес). Теперь одна загрузка под общей блокировкой, TTL = FONLINE_TTL
(по умолчанию 600 с), условие If-Modified-Since: если линия не изменилась, сервер
отдаёт 304 и тело не скачивается. После загрузки старый кэш удаляется и вызывается
gc.collect() + malloc_trim(0), чтобы удержать RSS низким.
"""
import gc
import logging
import os
import threading
import time

try:
    from ctypes import CDLL, c_int
except Exception:  # pragma: no cover — не Linux/glibc?
    CDLL = None
    c_int = None

log = logging.getLogger("mspbets.fononline")

TTL = int(os.getenv("FONLINE_TTL", "600"))        # полная линия — не чаще раза в 10 мин
# FONBET_LINE_ENABLED=0 — полностью выключить загрузку линии Fonbet (без сети).
# Тогда доп. рынки (esmarkets) не грузятся, CS-live по линии Fonbet закрывается
# (переходит на модель), Dota-live использует модель (DOTABET_SOURCE=model/auto).
ENABLED = (os.getenv("FONBET_LINE_ENABLED", "1") or "1").strip().lower() in ("1", "true", "yes", "on")

_state = {"t": 0.0, "ok_t": 0.0, "line": None, "lm": None, "err": None,
          "busy": False, "calls": 0, "hits": 0, "bytes": 0}
_lock = threading.Lock()


def _fetch(headers):
    """Вызов fonodds._http_get напрямую (динамически, чтобы health-wrap учли загрузку).

    headers передаётся только если загрузчик поддерживает 4-й аргумент (production _http_get —
    да; тестовые апператы иногда принимают ровно 3 аргумента — тогда headers пропускается)."""
    from . import fonodds
    params = {"lang": "ru", "scopeMarket": 1600}
    fn = fonodds._http_get
    if headers:
        try:
            import inspect
            sig = inspect.signature(fn)
            ok = len(sig.parameters) >= 4 or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        except (TypeError, ValueError):
            ok = False
        if ok:
            return fn("/events/listBase", params, fonodds.LINE_TIMEOUT, headers=headers)
    return fn("/events/listBase", params, fonodds.LINE_TIMEOUT)


def _trim():
    gc.collect()
    if CDLL is not None:
        try:
            CDLL("libc.so.6").malloc_trim(c_int(0))
        except Exception:
            pass


def get_line(force=False):
    """Общая полная линия. Возвращает parsed dict (из кэша или после загрузки).

    force=True — игнорировать TTL и перезагрузить. Ошибки сети пробрасываются;
    последняя ошибка сохраняется в _state["err"] для диагностики.
    Если загрузка уже идёт в другом потоке — дожидаемся её завершения (до 30 с),
    потом отдаём кэш (валидный, если загрузка прошла успешно).
    """
    now = time.time()
    with _lock:
        if not ENABLED:
            return None                      # линия Fonbet отключена (FONBET_LINE_ENABLED=0) — без сети
        if not force and _state["line"] is not None and (now - _state["t"]) < TTL:
            _state["hits"] += 1
            return _state["line"]
        busy = _state["busy"]
    if busy:
        # загрузка уже идёт в другом потоке — дождёмся (не держа ёнлок)
        deadline = time.time() + 30
        while time.time() < deadline:
            with _lock:
                if not _state["busy"] and _state["line"] is not None:
                    if not force:
                        _state["hits"] += 1
                    return _state["line"]
                if not _state["busy"]:
                    return _state["line"]
            time.sleep(0.2)
        return _state["line"]
    with _lock:
        if _state["busy"]:
            return _state["line"]
        _state["busy"] = True
    try:
        headers = {"If-Modified-Since": _state["lm"]} if _state["lm"] else None
        line, size = _fetch(headers)
        if line is None:
            # 304 — линия не изменилась: кэш уже есть, тело не шло (If-Modified-Since отправлялся,
            # только если был предыдущий успешный ответ → кэш валиден)
            with _lock:
                _state["hits"] += 1
                cached = _state["line"]
            if cached is None:
                raise RuntimeError("304 без кэша линии — повтор загрузки")
            return cached
        lm = None
        try:
            from . import fonodds
            lm = fonodds._last_hdr.get("Last-Modified")
        except Exception:
            pass
        with _lock:
            old = _state["line"]
            _state.update(line=line, t=now, ok_t=time.time(), lm=lm, err=None,
                          calls=_state["calls"] + 1, bytes=size)
        del old
        _trim()
        log.info("fononline: линия загрузилась за %.1f с, %d байт, TTL %d с", time.time() - now, size, TTL)
        return line
    except Exception as e:
        with _lock:
            _state["err"] = f"{type(e).__name__}: {str(e)[:120]}"
        raise
    finally:
        with _lock:
            _state["busy"] = False


def stats():
    """Для админки: возраст кэша, статистика загрузок."""
    with _lock:
        now = time.time()
        return {"age": round(now - _state["ok_t"]) if _state["ok_t"] else None,
                "lm": _state["lm"], "calls": _state["calls"], "hits": _state["hits"],
                "bytes": _state["bytes"], "err": _state["err"], "ttl": TTL, "now": round(now, 1)}


def reset():
    """Сброс кэша (тесты)."""
    with _lock:
        _state.update(t=0.0, ok_t=0.0, line=None, lm=None, err=None, busy=False,
                      calls=0, hits=0, bytes=0)
