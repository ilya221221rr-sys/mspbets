"""
Самопроверка документов (extras/legal.py): /about, /terms, /rules, /privacy и /api/v2/legal.
    python tests/legal_selftest.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "legal.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", FEED_ENABLED="0", PLUS_BG="0")
for k in ("LEGAL_EMAIL", "LEGAL_OPERATOR", "LEGAL_INN", "LEGAL_OGRN", "LEGAL_ADDRESS", "SITE_URL"):
    os.environ.pop(k, None)
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core
from fastapi.testclient import TestClient

core.ctx.bot = None
OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


with TestClient(A.app) as c:
    print("\n== страницы без входа")
    pages = {}
    for slug in ("about", "terms", "rules", "privacy"):
        r = c.get(f"/{slug}")
        pages[slug] = r.text
        check(f"/{slug}: 200, html, без авторизации", r.status_code == 200 and r.headers["content-type"].startswith("text/html"), r.status_code)
        check(f"/{slug}: canonical на mspbets-1, description, lang=ru",
              f'rel="canonical" href="https://mspbets-1.onrender.com/{slug}"' in r.text and 'name="description"' in r.text and '<html lang="ru">' in r.text)
        check(f"/{slug}: навигация по всем документам", all(f'href="/{s}"' in r.text for s in ("about", "terms", "rules", "privacy")))
        check(f"/{slug}: HEAD тоже отвечает", c.head(f"/{slug}").status_code == 200)
    t = pages["terms"]
    check("соглашение: не букмекер и не организатор азартных игр (244-ФЗ)", "не является</b> букмекерской конторой" in t and "244-ФЗ" in t and "138-ФЗ" in t)
    check("соглашение: PTS без денежной стоимости, нельзя купить/вывести", "не имеют денежной стоимости" in t and "нельзя</b> купить, продать, вывести" in t)
    check("соглашение: запрет продажи аккаунтов и PTS", "продавать, покупать или обменивать аккаунты" in t)
    check("оператор по умолчанию — «Проект MSPBETS», без выдуманных реквизитов", "Проект MSPBETS" in pages["about"] and "ИНН" not in pages["about"] and "ОГРН" not in pages["about"])
    check("без почты — контакт через «Поддержку» и бота", "раздел «Поддержка»" in pages["privacy"] and "mailto:" not in pages["privacy"] and "@mspbetsbot" in pages["privacy"])
    check("политика: 152-ФЗ, трансграничная передача, хеш пароля", "152-ФЗ" in pages["privacy"] and "трансграничную" in pages["privacy"] and "scrypt" in pages["privacy"])
    check("правила: фрибет не выкупается, возврат при отмене", "Прогнозы фрибетом не выкупаются" in pages["rules"] and "возвращается" in pages["rules"])
    check("нет возрастной отметки 18+ (решение владельца)", all("18+" not in p for p in pages.values()))

    print("\n== реквизиты из окружения")
    os.environ.update(LEGAL_OPERATOR="ООО «МСПБЕТС»", LEGAL_EMAIL="help@example.org", LEGAL_INN="1234567890", LEGAL_OGRN="1234567890123",
                      SITE_URL="https://mspbets.example/")
    a = c.get("/about").text
    check("оператор, ИНН, ОГРН, почта показываются, когда заданы", "ООО «МСПБЕТС»" in a and "1234567890" in a and "1234567890123" in a and "mailto:help@example.org" in a, a[:300])
    check("SITE_URL меняет canonical (без двойного слэша)", 'href="https://mspbets.example/about"' in a)
    check("оператор в соглашении", "ООО «МСПБЕТС»</b>" in c.get("/terms").text or "ООО «МСПБЕТС»" in c.get("/terms").text)
    os.environ["LEGAL_EMAIL"] = '"><script>alert(1)</script>@x.ru'
    p = c.get("/privacy").text
    check("кривая почта с HTML — не выводится (нет XSS)", "<script>alert" not in p and "mailto:" not in p)
    os.environ["LEGAL_OPERATOR"] = "<b>X</b>"
    check("оператор экранируется", "&lt;b&gt;X&lt;/b&gt;" in c.get("/about").text)
    for k in ("LEGAL_EMAIL", "LEGAL_OPERATOR", "LEGAL_INN", "LEGAL_OGRN", "SITE_URL"):
        os.environ.pop(k, None)

    print("\n== API и соседи")
    j = c.get("/api/v2/legal").json()
    check("/api/v2/legal: 4 документа со ссылками", [d["slug"] for d in j["docs"]] == ["about", "terms", "rules", "privacy"] and j["docs"][1]["url"].endswith("/terms"))
    check("robots.txt не закрывает документы", "Disallow: /terms" not in c.get("/robots.txt").text and "Disallow: /\n" not in c.get("/robots.txt").text)
    check("главная страница приложения не сломалась", c.get("/").status_code == 200 and "MSPBETS" in c.get("/").text)
    check("файл подтверждения Google на месте", c.get("/googlef028db4df172f8ee.html").status_code == 200)

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
