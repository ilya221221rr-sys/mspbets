"""
extras/health.py — 🩺 «Здоровье сервера» для админа: память процесса и 🐢 работа с базой.

Память
  * сколько держит процесс (VmRSS из /proc/self/status), пик с запуска (VmHWM), число потоков, время с запуска;
  * точка раз в 5 минут за последние 24 часа (в памяти, ~300 чисел, в базу ничего не пишется);
  * последние 10 загрузок полной линии Fonbet (кто запросил, размер, время, память до/после) — самый тяжёлый момент;
  * кнопка «Освободить память»: gc.collect() + malloc_trim(0) — показывает, сколько вернулось системе.

База
  * каждое соединение оборачивается счётчиком (обёртка ставится при запуске на core.ctx.get_db и app.get_db —
    сами файлы app.py / core.py не меняются): сколько запросов в транзакции, сколько она длилась и сколько
    держала запись (от первого INSERT/UPDATE до commit), какая функция её открыла;
  * SQLITE_BUSY / «database is locked»: счётчик за час и сутки и, для каждой ошибки, какие транзакции в этот момент
    держали запись. Все писатели — в одном процессе (1 воркер), поэтому список точный;
  * накладные расходы — один вызов time.perf_counter() на запрос (ничтожно рядом с походом в Turso по сети).

Только для админа: /api/v2/health/*.
"""
import collections
import ctypes
import gc
import logging
import os
import sys
import threading
import time

from fastapi import APIRouter, HTTPException, Request

from . import core

log = logging.getLogger("mspbets.health")
router = APIRouter(prefix="/api/v2/health")

LIMIT_MB = int(os.getenv("MEM_LIMIT_MB", "512"))   # лимит тарифа Render free
SAMPLE_SEC = 300
SLOW_HOLD, SLOW_DUR = 0.5, 1.5          # «долгая» транзакция: держала запись ≥ 0,5 с или была открыта ≥ 1,5 с
DAY = 86400

_t_start = time.time()
_lock = threading.Lock()
_samples = collections.deque(maxlen=DAY // SAMPLE_SEC + 2)   # (t, rss_mb, statements, busy)
_lines = collections.deque(maxlen=10)                          # загрузки полной линии Fonbet
_slow = collections.deque(maxlen=300)                          # долгие транзакции за сутки
_busy = collections.deque(maxlen=200)                          # ошибки BUSY с «виновниками»
_busy_t = collections.deque(maxlen=20000)                      # время каждой ошибки BUSY (для счётчиков)
_by_caller = {}                                                # функция → агрегаты
_open = {}                                                     # id(обёртки) → открытая обёртка (для «кто держал»)
_tot = {"stmts": 0, "tx": 0, "busy": 0}
_state = {"installed": False, "sampler": False}
_WRITE_SKIP = ("SELECT", "PRAGMA", "WITH", "EXPLAI")
_SKIP_FN = {"db", "get_db", "_tracked", "__enter__", "__exit__", "helper", "inner", "_raw_connect"}


# ====================================================================== память
def _status():
    out = {}
    try:
        with open("/proc/self/status") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k in ("VmRSS", "VmHWM", "Threads"):
                    out[k] = int(v.split()[0])
    except Exception:
        pass
    return out


def rss_mb():
    s = _status()
    if "VmRSS" in s:
        return round(s["VmRSS"] / 1024, 1)
    try:
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:
        return 0.0


def trim():
    """gc.collect() + malloc_trim(0): вернуть системе свободную память. Возвращает (до, после) в МБ."""
    before = rss_mb()
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass
    return before, rss_mb()


def _sample():
    with _lock:
        _samples.append((time.time(), rss_mb(), _tot["stmts"], _tot["busy"]))


def _sampler():
    while True:
        try:
            _sample()
        except Exception as e:
            log.debug("health sample: %s", e)
        time.sleep(SAMPLE_SEC)


# ====================================================================== кто открыл
def _caller(depth=2):
    """Первая «настоящая» функция по стеку (не обёртки, не contextlib, не core.db). Формат «модуль.функция»."""
    try:
        f = sys._getframe(depth)
    except ValueError:
        return "?"
    for _ in range(12):
        if f is None:
            break
        code = f.f_code
        fn = code.co_filename
        if not (fn.endswith(("contextlib.py", "health.py", "threading.py")) or code.co_name in _SKIP_FN):
            mod = os.path.splitext(os.path.basename(fn))[0]
            return f"{mod}.{code.co_name}"
        f = f.f_back
    return "?"


def _is_busy(e):
    s = str(e).lower()
    return "sqlite_busy" in s or "database is locked" in s or "busy" in s and "sqlite" in s


# ====================================================================== обёртка соединения
class Tracked:
    """Прозрачная обёртка соединения: считает запросы, время транзакции, удержание записи, ловит BUSY."""
    __slots__ = ("_inner", "_caller", "_t0", "_w0", "_n", "_nw", "_closed", "__weakref__")

    def __init__(self, c, caller):
        self._inner, self._caller = c, caller
        self._t0, self._w0, self._n, self._nw, self._closed = time.perf_counter(), None, 0, 0, False
        with _lock:
            _open[id(self)] = self

    # --- запросы
    def execute(self, sql, *a, **k):
        self._n += 1
        if self._w0 is None and str(sql).lstrip()[:6].upper() not in _WRITE_SKIP:
            self._w0 = time.perf_counter()
        if self._w0 is not None:
            self._nw += 1
        try:
            return self._inner.execute(sql, *a, **k)
        except Exception as e:
            if _is_busy(e):
                _on_busy(self, str(sql))
            raise

    def executemany(self, sql, *a, **k):
        self._n += 1
        self._nw += 1
        if self._w0 is None:
            self._w0 = time.perf_counter()
        try:
            return self._inner.executemany(sql, *a, **k)
        except Exception as e:
            if _is_busy(e):
                _on_busy(self, str(sql))
            raise

    def executescript(self, *a, **k):
        self._n += 1
        if self._w0 is None:
            self._w0 = time.perf_counter()
        return self._inner.executescript(*a, **k)

    # --- конец транзакции
    def commit(self):
        try:
            return self._inner.commit()
        except Exception as e:
            if _is_busy(e):
                _on_busy(self, "COMMIT")
            raise
        finally:
            self._segment("commit")

    def rollback(self):
        try:
            return self._inner.rollback()
        finally:
            self._segment("rollback")

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._segment("close")
        finally:
            with _lock:
                _open.pop(id(self), None)
            self._inner.close()

    def _segment(self, how):
        """Записать отрезок «от открытия/прошлого commit до сейчас», если в нём были запросы."""
        now = time.perf_counter()
        n, nw, w0, t0 = self._n, self._nw, self._w0, self._t0
        self._t0, self._w0, self._n, self._nw = now, None, 0, 0
        if not n:
            return
        dur, hold = now - t0, (now - w0) if w0 is not None else 0.0
        with _lock:
            _tot["stmts"] += n
            _tot["tx"] += 1
            a = _by_caller.get(self._caller)
            if a is None:
                if len(_by_caller) > 400:
                    _by_caller.clear()
                a = _by_caller[self._caller] = {"n": 0, "dur": 0.0, "max_dur": 0.0, "hold": 0.0, "max_hold": 0.0,
                                                "stmts": 0, "max_stmts": 0, "writes": 0}
            a["n"] += 1
            a["dur"] += dur
            a["hold"] += hold
            a["stmts"] += n
            a["writes"] += 1 if w0 is not None else 0
            a["max_dur"] = max(a["max_dur"], dur)
            a["max_hold"] = max(a["max_hold"], hold)
            a["max_stmts"] = max(a["max_stmts"], n)
            if hold >= SLOW_HOLD or dur >= SLOW_DUR:
                _slow.append({"t": time.time(), "caller": self._caller, "dur": round(dur, 3), "hold": round(hold, 3),
                              "n": n, "writes": nw, "end": how})

    # --- остальное как у исходного соединения
    def cursor(self, *a, **k):
        if self._w0 is None:
            self._w0 = time.perf_counter()   # курсор может писать — считаем запись с этого момента
        return self._inner.cursor(*a, **k)

    def __getattr__(self, name):
        return getattr(self._inner, name)   # в т.ч. ._c у PooledConn (тест пула)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _on_busy(me, sql):
    now_p, now = time.perf_counter(), time.time()
    with _lock:
        holders = [{"caller": o._caller, "held": round(now_p - o._w0, 2), "n": o._n}
                   for o in list(_open.values()) if o is not me and o._w0 is not None]
        holders.sort(key=lambda h: -h["held"])
        _tot["busy"] += 1
        _busy_t.append(now)
        _busy.append({"t": now, "caller": me._caller, "sql": " ".join(sql.split())[:90], "holders": holders[:5]})
    log.warning("SQLITE_BUSY в %s; запись держали: %s", me._caller,
                ", ".join(f"{h['caller']} {h['held']}с" for h in holders[:3]) or "не видно (другой процесс?)")


def _tracked(get_db):
    if getattr(get_db, "_health", False):
        return get_db

    def wrapper(*a, **k):
        return Tracked(get_db(*a, **k), _caller(2))
    wrapper._health = True
    wrapper._orig = get_db
    return wrapper


# ====================================================================== загрузки линии
def _wrap_line_get():
    try:
        from . import fonodds
    except Exception:
        return
    orig = fonodds._http_get
    if getattr(orig, "_health", False):
        return

    def get(path, params, timeout, headers=None):
        # headers подхватывается только если оригинал принимает 4-й аргумент (тестовые апператы — нет)
        if headers is not None:
            try:
                import inspect
                sig = inspect.signature(orig)
                _ok = len(sig.parameters) >= 4 or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            except (TypeError, ValueError):
                _ok = False
            headers = headers if _ok else None
        if path != "/events/listBase":
            return orig(path, params, timeout) if headers is None else orig(path, params, timeout, headers)
        who, before, t0 = _caller(2), rss_mb(), time.time()
        item = {"t": t0, "who": who, "before": before, "size": 0, "sec": 0.0, "after": before, "err": None}
        try:
            res = orig(path, params, timeout) if headers is None else orig(path, params, timeout, headers)
            item["size"] = res[1]
            return res
        except Exception as e:
            item["err"] = f"{type(e).__name__}"
            raise
        finally:
            item["sec"] = round(time.time() - t0, 1)
            item["after"] = rss_mb()   # разбор JSON уже внутри _http_get — «после» показывает пик удержания
            with _lock:
                _lines.append(item)
    get._health = True
    fonodds._http_get = get


def install():
    """Поставить счётчики: на core.ctx.get_db и app.get_db (сами файлы не меняются). Повторный вызов безопасен."""
    if os.getenv("HEALTH_TRACK", "1") in ("0", "false", "off"):
        return
    c = core.ctx
    if c.get_db and not getattr(c.get_db, "_health", False):
        c.get_db = _tracked(c.get_db)
    for name in ("app", "__main__"):
        m = sys.modules.get(name)
        if m is not None and callable(getattr(m, "get_db", None)) and hasattr(m, "PooledConn"):
            if not getattr(m.get_db, "_health", False):
                m.get_db = _tracked(m.get_db)
    _wrap_line_get()
    _state["installed"] = True
    if not _state["sampler"]:
        _state["sampler"] = True
        threading.Thread(target=_sampler, daemon=True, name="health-sampler").start()


# ====================================================================== API
def _admin(request):
    user = core.auth(request)
    if int(user["id"]) not in core.ctx.admin_ids:
        raise HTTPException(403, "Только для админа")


def snapshot():
    st = _status()
    rss = round(st.get("VmRSS", 0) / 1024, 1) if st else rss_mb()
    now = time.time()
    with _lock:
        samples = [{"t": round(t), "mb": mb} for t, mb, _, _ in _samples if now - t <= DAY]
        # запросы к базе за последние 5 минут — по двум последним точкам (или с запуска)
        lines = [dict(x) for x in reversed(_lines)]
        slow = sorted((dict(x) for x in _slow if now - x["t"] <= DAY), key=lambda x: -max(x["hold"], x["dur"] / 3))[:20]
        busy = [dict(x) for x in reversed(_busy) if now - x["t"] <= DAY][:20]
        busy_h = sum(1 for t in _busy_t if now - t <= 3600)
        busy_d = sum(1 for t in _busy_t if now - t <= DAY)
        callers = sorted(({"caller": k, **{kk: (round(vv, 3) if isinstance(vv, float) else vv) for kk, vv in v.items()},
                           "avg_dur": round(v["dur"] / v["n"], 3), "avg_stmts": round(v["stmts"] / v["n"], 1)}
                          for k, v in _by_caller.items()), key=lambda x: -x["hold"])[:15]
        open_now = [{"caller": o._caller, "open": round(time.perf_counter() - o._t0, 1),
                     "held": round(time.perf_counter() - o._w0, 1) if o._w0 is not None else 0, "n": o._n}
                    for o in list(_open.values()) if o._n]
        tot = dict(_tot)
    try:
        from . import fononline
        fol = fononline.stats()
    except Exception:
        fol = {}
    return {
        "mem": {"rss": rss, "peak": round(st.get("VmHWM", 0) / 1024, 1) if st else None, "limit": LIMIT_MB,
                "threads": st.get("Threads"), "uptime": round(now - _t_start), "samples": samples, "lines": lines},
        "line": fol,
        "db": {"tracking": _state["installed"], "busy_hour": busy_h, "busy_day": busy_d, "busy": busy, "slow": slow,
               "callers": callers, "open": sorted(open_now, key=lambda x: -x["held"])[:10], "total": tot,
               "since": round(_t_start), "slow_hold": SLOW_HOLD, "slow_dur": SLOW_DUR},
        "now": round(now),
    }


@router.get("/stats")
def stats(request: Request):
    _admin(request)
    return snapshot()


@router.post("/trim")
def do_trim(request: Request):
    _admin(request)
    before, after = trim()
    return {"ok": True, "before": before, "after": after, "freed": round(max(0.0, before - after), 1)}
