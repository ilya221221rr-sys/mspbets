"""
Самопроверка 🛡 проверки аккаунта (extras/verify.py) и 🩺 «Здоровья сервера» (extras/health.py):
    python tests/verify_selftest.py
Локальная база, Turso не трогается; сеть не нужна.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "vf.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, games, health, plus, verify
from fastapi.testclient import TestClient

core.ctx.bot = None
OK = FAIL = 0
SENT = []
core.notify = lambda uid, text: SENT.append((uid, text))


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


def init_data(uid, name="U"):
    d = {"user": json.dumps({"id": uid, "first_name": name, "username": f"u{uid}"}), "auth_date": str(int(time.time()))}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sec = hmac.new(b"WebAppData", os.environ["BOT_TOKEN"].encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(sec, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


class U:
    def __init__(s, c, uid, name="U"):
        s.c, s.uid, s.h = c, uid, {"X-Telegram-Init-Data": init_data(uid, name)}
    def get(s, p, **kw): return s.c.get(p, headers=s.h, **kw)
    def post(s, p, j=None): return s.c.post(p, headers=s.h, json=j or {})
    def bal(s): return s.get("/api/v2/me").json()["balance"]


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


def adj(uid, amount, kind="admin"):
    """Начисление «из фона» (без игрока в запросе) — как расчёт ставок."""
    with core.db() as conn:
        return core.adjust(conn, uid, amount, kind, "тест")


def pending(uid):
    return bool(sql("select 1 from verifications where user_id=? and status='pending'", (uid,), fetch=True))


def journal_ok(uid, label):
    b = sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]
    sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
    check(f"журнал сходится с балансом ({label})", 1000 + sm == b, (1000 + sm, b))


JPG = lambda i: base64.b64encode(b"\xff\xd8\xff\xe0" + bytes([i % 256]) * 3000 + os.urandom(64)).decode()


class Win:  # кубик всегда «выигрывает»
    def randrange(self, n): return 0


with TestClient(A.app) as c:
    adm = U(c, 1, "Админ"); adm.bal()
    print("== запуск ==")
    check("счётчики базы стоят на core.ctx.get_db и app.get_db", getattr(core.ctx.get_db, "_health", False) and getattr(A.get_db, "_health", False))
    check("хуки в core.adjust стоят", core.adjust_guard is verify.guard and core.adjust_after is verify.after)
    check("прослойка ActingUser подключена", any(getattr(m, "cls", None) is verify.ActingUser for m in A.app.user_middleware))
    check("настройки по умолчанию: 100M и ×4 за 60 с", verify.cfg()["win_min"] == 100_000_000 and verify.cfg()["win_mult"] == 4 and verify.cfg()["window"] == 60)

    print("\n== автопроверка крупного выигрыша ==")
    p = U(c, 501, "Везунчик"); p.bal()
    adj(501, 10_000_000)                         # выдача админом — не считается
    check("выдача админом не ставит проверку", not pending(501))
    adj(501, 150_000_000, "game_win")            # +150M при балансе 10M → ≥100M и ≥ 4×10M
    check("+150M при балансе 10M → проверка", pending(501) and 501 in verify._pending)
    check("уведомления игроку и админу", any(u == 501 and "Нужна проверка" in t for u, t in SENT) and any(u == 1 and "ID 501" in t for u, t in SENT))
    r = p.post("/api/v2/games/coin", {"bet": 100, "side": "heads"})
    check("ставка в мини-игре → 403 с «🛡»", r.status_code == 403 and r.json()["detail"].startswith("🛡"), r.text)
    r = p.post("/api/v2/games/dice", {"bet": 100, "chance": 50, "direction": "under"})
    check("Dice тоже закрыт", r.status_code == 403)
    check("просмотр работает (GET /me)", p.get("/api/v2/me").status_code == 200)
    st = p.get("/api/v2/verify/status").json()
    check("статус: required, причина «Крупный выигрыш»", st["required"] and st["reason"] == "win" and "выигрыш" in st["reason_text"], st)
    b0 = p.bal(); adj(501, 777, "win")
    check("фоновое начисление (расчёт ставки) проходит", p.bal() == b0 + 777)
    note = sql("select note from verifications where user_id=501", fetch=True)[0][0]
    check("в причине сумма и баланс до", "150 000 000" in note.replace("\u00a0", " ") and "10 001 000" in note.replace("\u00a0", " "), note)

    print("\n== когда НЕ ставится ==")
    for uid, start, win, label in ((502, 50_000_000, 150_000_000, "×3 от баланса"), (503, 0, 90_000_000, "меньше 100M")):
        U(c, uid).bal()
        if start:
            adj(uid, start)
        adj(uid, win, "game_win")
        check(f"{label} → без проверки", not pending(uid))
    U(c, 504).bal()
    adj(504, 60_000_000, "game_win"); adj(504, 60_000_000, "game_win")
    check("два выигрыша по 60M за минуту → проверка", pending(504))
    U(c, 505).bal()
    adj(505, 60_000_000, "game_win")
    verify._wins[505] = type(verify._wins[505])([(t - 61, d) for t, d in verify._wins[505]], maxlen=500)
    adj(505, 60_000_000, "game_win")
    check("с разницей больше минуты → без проверки", not pending(505))
    U(c, 506).bal()
    adj(506, 200_000_000, "refund"); adj(506, 200_000_000, "deposit_interest")
    check("возвраты и проценты по вкладам не считаются", not pending(506))

    print("\n== выигрыш в самом запросе не откатывается ==")
    g = U(c, 507, "Кубик"); g.bal(); adj(507, 100_000_000)
    games.RNG = Win()
    r = g.post("/api/v2/games/dice", {"bet": 100_000_000, "chance": 1, "direction": "under"})
    check("выигрыш ×97 зачислен (200)", r.status_code == 200 and r.json()["payout"] == 9_700_000_000, r.text[:200])
    games.RNG = core.RNG
    check("и проверка поставлена", pending(507))
    check("следующая ставка → 403", g.post("/api/v2/games/dice", {"bet": 100, "chance": 50, "direction": "under"}).status_code == 403)
    journal_ok(507, "кубик")

    print("\n== проверка лицом ==")
    check("start без проверки → 400", U(c, 502).post("/api/v2/verify/start").status_code == 400)
    ch = p.post("/api/v2/verify/start").json()
    check("задание: прямо + 3 шага в случайном порядке", ch["steps"][0] == "center" and sorted(ch["steps"][1:]) == ["left", "mouth", "right"], ch)
    fr = [{"step": s, "jpeg": JPG(i)} for i, s in enumerate(ch["steps"])]
    check("чужой nonce → 400", p.post("/api/v2/verify/submit", {"nonce": "x", "frames": fr}).status_code == 400)
    check("шаги не по заданию → 400", p.post("/api/v2/verify/submit", {"nonce": ch["nonce"], "frames": fr[::-1]}).status_code == 400)
    same = [{"step": s, "jpeg": fr[0]["jpeg"]} for s in ch["steps"]]
    check("одинаковые кадры → 400", p.post("/api/v2/verify/submit", {"nonce": ch["nonce"], "frames": same}).status_code == 400)
    bad = [dict(f) for f in fr]; bad[1]["jpeg"] = base64.b64encode(b"GIF89a" + b"0" * 3000).decode()
    check("не JPEG → 400", p.post("/api/v2/verify/submit", {"nonce": ch["nonce"], "frames": bad}).status_code == 400)
    r = p.post("/api/v2/verify/submit", {"nonce": ch["nonce"], "frames": fr, "metrics": {"yaw_l": 0.71, "yaw_r": 0.28}})
    check("правильные кадры → проверка снята", r.status_code == 200 and not pending(501) and 501 not in verify._pending, r.text)
    check("ставки снова работают", p.post("/api/v2/games/coin", {"bet": 100, "side": "heads"}).status_code == 200)
    check("админу пришло «прошёл проверку»", any(u == 1 and "прошёл проверку" in t for u, t in SENT))
    check("повторная отправка того же задания → 400", p.post("/api/v2/verify/submit", {"nonce": ch["nonce"], "frames": fr}).status_code == 400)
    vid = sql("select id from verifications where user_id=501", fetch=True)[0][0]
    fd = adm.get(f"/api/v2/verify/admin/frames/{vid}").json()
    check("админ видит 4 кадра и метрики", len(fd["frames"]) == 4 and fd["metrics"].get("yaw_l") == 0.71, list(fd))
    check("кадры игроку не отдаются", p.get(f"/api/v2/verify/admin/frames/{vid}").status_code == 403)
    sql("update verifications set frames_at='2000-01-01T00:00:00' where id=?", (vid,))
    adm.get("/api/v2/verify/admin/list")
    check(f"через {verify.FRAMES_DAYS} дней кадры удаляются", adm.get(f"/api/v2/verify/admin/frames/{vid}").status_code == 404)
    codes = [g.post("/api/v2/verify/start").status_code for _ in range(verify.STARTS_PER_HOUR + 1)]
    check("не больше 8 попыток в час", codes[:verify.STARTS_PER_HOUR] == [200] * verify.STARTS_PER_HOUR and codes[-1] == 429, codes)

    print("\n== админка ==")
    lst = adm.get("/api/v2/verify/admin/list").json()
    check("список активных: 504 и 507", {i["user_id"] for i in lst["items"]} == {504, 507} and lst["active"] == 2, [i["user_id"] for i in lst["items"]])
    check("список всех: и снятая 501", 501 in {i["user_id"] for i in adm.get("/api/v2/verify/admin/list?status=all").json()["items"]})
    check("игроку список недоступен", p.get("/api/v2/verify/admin/list").status_code == 403)
    r = adm.post("/api/v2/verify/admin/off", {"id": lst["items"][0]["id"]})
    check("«Снять» по id", r.status_code == 200 and not pending(lst["items"][0]["user_id"]), r.text)
    r = adm.post("/api/v2/verify/admin/assign", {"target": "@u502", "note": "подозрительно"})
    check("«Назначить» по @username", r.status_code == 200 and pending(502), r.text)
    check("повторно — «уже висит»", "уже" in adm.post("/api/v2/verify/admin/assign", {"target": "502"}).json()["message"])
    check("назначить себе нельзя", adm.post("/api/v2/verify/admin/assign", {"target": "1"}).status_code == 400)
    check("неизвестный игрок → 404", adm.post("/api/v2/verify/admin/assign", {"target": "@nobody_here"}).status_code == 404)
    check("игрок назначать не может", p.post("/api/v2/verify/admin/assign", {"target": "502"}).status_code == 403)
    r = adm.post("/api/v2/verify/admin/off", {"target": "502"})
    check("«Снять» по ID игрока", r.status_code == 200 and not pending(502))
    check("игроку пришло «снята»", any(u == 502 and "снята" in t for u, t in SENT))

    print("\n== выдача админом ==")
    q = U(c, 510, "Получатель"); q.bal()
    r = adm.post("/api/v2/verify/admin/grant", {"target": "510", "amount": 500_000_000, "verify": True})
    check("«Выдать и поставить проверку»: баллы + проверка", r.status_code == 200 and q.bal() == 1000 + 500_000_000 and pending(510), r.text)
    check("причина — «grant»", sql("select reason from verifications where user_id=510", fetch=True)[0][0] == "grant")
    check("игрок с проверкой не может играть", q.post("/api/v2/games/coin", {"bet": 100, "side": "heads"}).status_code == 403)
    r = adm.post("/api/v2/verify/admin/grant", {"target": "510", "amount": 1000, "verify": False})
    check("админ может начислять игроку на проверке", r.status_code == 200 and q.bal() == 1000 + 500_001_000)
    U(c, 511).bal()
    adm.post("/api/v2/verify/admin/grant", {"target": "511", "amount": 500_000_000, "verify": False})
    check("«Просто выдать» — без проверки", not pending(511))
    check("игрок выдавать не может", p.post("/api/v2/verify/admin/grant", {"target": "501", "amount": 5}).status_code == 403)
    check("сумма 0 → 400", adm.post("/api/v2/verify/admin/grant", {"target": "511", "amount": 0}).status_code == 400)
    old = adm.post("/api/admin/give-points", {"target": "511", "amount": 10, "action": "add"})
    check("старая выдача тоже работает", old.status_code == 200, old.text)
    journal_ok(510, "выдача")

    print("\n== настройки ==")
    r = adm.post("/api/v2/verify/admin/settings", {"win_min": 1000, "win_mult": 2, "window": 30, "grant_min": 5000, "match_wins": False})
    check("сохранены", r.status_code == 200 and r.json()["cfg"]["win_min"] == 1000 and r.json()["cfg"]["window"] == 30, r.text)
    with core.db() as conn:
        saved = json.loads(plus.meta_get(conn, "verify_cfg"))
    check("лежат в plus_meta", saved["grant_min"] == 5000 and saved["match_wins"] is False)
    U(c, 520).bal()
    adj(520, 5000, "win")
    check("выплаты по матчам выключены → без проверки", not pending(520))
    adj(520, 20000, "game_win")          # баланс до: 1000 + 5000 = 6000 → 20000 ≥ 1000 и ≥ 2 × 6000
    check("мини-игры с порогом 1000 и ×2 → проверка", pending(520))
    adm.post("/api/v2/verify/admin/settings", {"auto": False})
    U(c, 521).bal(); adj(521, 10 ** 10, "game_win")
    check("автопроверка выключена → без проверки", not pending(521))
    check("плохое значение → 400", adm.post("/api/v2/verify/admin/settings", {"win_min": "abc"}).status_code == 400)
    check("игроку настройки недоступны", p.post("/api/v2/verify/admin/settings", {"auto": True}).status_code == 403)
    adm.post("/api/v2/verify/admin/settings", dict(verify.DEFAULTS))

    print("\n== после перезапуска ==")
    verify._pending.clear(); verify.init()
    check("список проверок восстановлен из базы", verify._pending >= {510, 520}, verify._pending)
    sql("update verifications set status='off' where user_id=520")
    r = U(c, 520).post("/api/v2/games/coin", {"bet": 10, "side": "heads"})
    check("снято мимо памяти → не блокируем (сверка с базой)", r.status_code == 200 and 520 not in verify._pending, r.text)
    tk = verify._acting.set((510, "GET"))
    try:
        with core.db() as conn:
            core.adjust(conn, 510, 5, "daily", "GET-начисление")
        check("в GET-запросе (ленивые начисления) не блокируем", True)
    except Exception as e:
        check("в GET-запросе (ленивые начисления) не блокируем", False, e)
    finally:
        verify._acting.reset(tk)

    print("\n== 🩺 здоровье сервера ==")
    check("игроку недоступно", p.get("/api/v2/health/stats").status_code == 403)

    def slow_tx():
        with core.db() as conn:
            conn.execute("UPDATE users SET first_name=first_name WHERE user_id=1")
            time.sleep(0.65)
    slow_tx()
    s = adm.get("/api/v2/health/stats").json()
    check("память: RSS, пик, лимит 512", s["mem"]["rss"] > 0 and s["mem"]["limit"] == 512 and s["mem"]["peak"] >= s["mem"]["rss"] * 0.5, s["mem"])
    check("есть хотя бы одна точка графика", len(s["mem"]["samples"]) >= 1)
    sl = [x for x in s["db"]["slow"] if x["caller"] == "verify_selftest.slow_tx"]
    check("долгая транзакция с именем функции и удержанием записи", sl and sl[0]["hold"] >= 0.6 and sl[0]["n"] == 1, s["db"]["slow"][:3])
    check("агрегаты по функциям", any(x["caller"] == "verify.admin_list" for x in s["db"]["callers"]) or len(s["db"]["callers"]) > 3)
    check("счётчик запросов растёт", s["db"]["total"]["stmts"] > 50 and s["db"]["total"]["tx"] > 10, s["db"]["total"])

    class Busy:
        def execute(self, *a): raise ValueError("SQLITE_BUSY: database is locked")
        def close(self): pass
    holder = health.Tracked(type("C", (), {"execute": lambda s, *a: None, "close": lambda s: None, "commit": lambda s: None})(), "feed.settle_finished")
    holder.execute("UPDATE predictions SET status='won'")
    time.sleep(0.05)
    victim = health.Tracked(Busy(), "games.dice")
    try:
        victim.execute("UPDATE users SET balance=balance-1")
    except ValueError:
        pass
    victim.close()
    holder.close()
    s = adm.get("/api/v2/health/stats").json()
    b = s["db"]["busy"][0] if s["db"]["busy"] else {}
    check("BUSY посчитан за час и сутки", s["db"]["busy_hour"] == 1 and s["db"]["busy_day"] == 1, s["db"]["busy_hour"])
    check("видно, кто держал запись", b.get("caller") == "games.dice" and b.get("holders") and b["holders"][0]["caller"] == "feed.settle_finished", b)

    from extras import fonodds
    real = fonodds._http_get
    fonodds._http_get = lambda path, params, timeout: ({"events": []}, 8_000_000)
    health._wrap_line_get()
    fonodds._http_get("/events/listBase", {}, 1)
    fonodds._http_get("/events/event", {}, 1)
    fonodds._http_get = real
    s = adm.get("/api/v2/health/stats").json()
    check("загрузка линии записана (только listBase)", len(s["mem"]["lines"]) == 1 and s["mem"]["lines"][0]["size"] == 8_000_000, s["mem"]["lines"])
    r = adm.post("/api/v2/health/trim")
    check("«Освободить память»", r.status_code == 200 and r.json()["before"] > 0, r.text)
    check("игроку «освободить» недоступно", p.post("/api/v2/health/trim").status_code == 403)

    # потокобезопасность счётчиков
    errs = []
    def worker():
        try:
            for _ in range(20):
                with core.db() as conn:
                    conn.execute("SELECT 1").fetchall()
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    check("параллельные соединения без ошибок", not errs, errs[:1])
    check("открытых обёрток не осталось", not [o for o in health._open.values() if o._n], [o._caller for o in health._open.values()])

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
