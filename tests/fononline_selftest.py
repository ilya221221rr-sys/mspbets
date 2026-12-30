"""tests/fononline_selftest.py — проверка общего кэша линии Fonbet (extras/fononline.py).

Что проверяем:
  - первый вызов скачивает, второй — берёт из кэша без загрузки (TTL);
  - ответ 304 (If-Modified-Since) → тело не скачивается, кэш отдаётся;
  - force=True игнорирует TTL и перезагружает;
  - ошибка в загрузке сохраняется в stats() и выбрасывается при вызове;
  - reset() очищает кэш и счётчики.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("TURSO_DATABASE_URL", "file:fononline_test.db")

from extras import fononline, fonodds  # noqa: E402
import requests as _rq  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    print(f"  {'✓' if cond else '✗ FAIL'} {name}" + (f" — {extra}" if extra and not cond else ""))
    if not cond:
        FAILED.append(name)


class FakeResp:
    status_code = 200
    headers = {"Last-Modified": "Wed, 21 Oct 2026 07:28:00 GMT"}
    content = b"x"


LINE = {"events": [{"id": 1}], "customFactors": [], "eventBlocks": [], "sports": []}

calls = {"n": 0, "lm": None}


def make_get(status=200):
    def _get(path, params, timeout, headers=None):
        calls["n"] += 1
        if status == 304:
            return None, 0
        calls["lm"] = headers.get("If-Modified-Since") if headers else None
        # настоящий _http_get сохраняет заголовки ответа в _last_hdr — имитируем это
        fonodds._last_hdr.clear()
        fonodds._last_hdr.update({"Last-Modified": "Wed, 21 Oct 2026 07:28:00 GMT"})
        return LINE, 9000
    return _get


print("\n== Fononline: общий кэш линии")
fonodds._http_get = make_get(200)
fononline.reset()

line = fononline.get_line()
check("первый вызов скачивает линию", line == LINE and calls["n"] == 1, f"calls={calls['n']}")
st = fononline.stats()
check("статус: одна загрузка, линия есть", st["calls"] == 1 and line is not None, str(st))
check("Last-Modified запомнился", st["lm"] == "Wed, 21 Oct 2026 07:28:00 GMT", str(st["lm"]))

line2 = fononline.get_line()
check("второй вызов в TTL — из кэша, без загрузки", line2 is line and calls["n"] == 1, f"calls={calls['n']}")
check("stats: hits увеличились", fononline.stats()["hits"] == 1)

# 304 — сервер говорит «не изменилось»
fonodds._http_get = make_get(304)
line3 = fononline.get_line(force=True)
check("304 с валидным кэшем — тело не скачивается, отдаётся кэш", line3 == LINE and calls["n"] == 2, f"calls={calls['n']}")

# сброс TTL и обычная загрузка
fononline.reset()
fonodds._http_get = make_get(200)
calls["n"] = 0
line4 = fononline.get_line()
check("после reset — новая загрузка", line4 == LINE and calls["n"] == 1 and fononline.stats()["calls"] == 1)

# force — игнорирует TTL
calls["n"] = 0
line5 = fononline.get_line(force=True)
check("force=True перезагружает даже в TTL", line5 == LINE and calls["n"] == 1, f"calls={calls['n']}")

# ошибка загрузки
def _fail_get(path, params, timeout, headers=None):
    raise _rq.ConnectionError("линия не отвечает")

fonodds._http_get = _fail_get
fononline.reset()
try:
    fononline.get_line()
    check("ошибка загрузки выбрасывается", False)
except _rq.ConnectionError:
    check("ошибка загрузки выбрасывается", True)
check("ошибка сохраняется в stats()", fononline.stats()["err"] and "ConnectionError" in fononline.stats()["err"])

print()
if FAILED:
    print(f"Итого: {len(FAILED)} ✗")
    sys.exit(1)
print("Итого: все проверки прошли")
