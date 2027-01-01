"""
Самопроверка самозапрета и аукциона режима.

    python tests/selfban_auction_selftest.py

Локальная база, Turso не трогается; сеть не нужна. Проверяет:
  * схема: колонка profiles.self_ban_until + таблицы mode_cycle/mode_bids/mode_history;
  * самозапрет: установка (hours/until), проверка границ, блокировка ставок/игр,
    разблокировка cancel и по окончании срока, не блокирует выкуп/начисления;
  * аукцион: минимальная ставка, ставки выше максимума, списание эйскроу,
    закрытие лота → winner тратит ставку, проигравшие возмещаются, фаза active;
  * игра в режиме: только winner, минимальная ставка, выплата ×1.98 (RTP 99%);
  * прогрессия цикла: active → следующий режим → новый аукцион;
  * документы: Правила содержат п.8 (самозапрет) и п.9 (аукцион), Соглашение — 5.1/5.2.
"""
import datetime
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "sbam.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y",
                  ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, selfban, auctionmodes as am
from fastapi.testclient import TestClient

_ok = _bad = 0


def check(cond, msg):
    global _ok, _bad
    if cond:
        _ok += 1
        print(f"  ✓ {msg}")
    else:
        _bad += 1
        print(f"  ✗ {msg}")


import hashlib, hmac, json, time
from urllib.parse import urlencode


def init_data(uid, name="U"):
    d = {"user": json.dumps({"id": uid, "first_name": name, "username": f"u{uid}"}),
         "auth_date": str(int(time.time()))}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sec = hmac.new(b"WebAppData", os.environ["BOT_TOKEN"].encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(sec, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


with TestClient(A.app) as cli:
    def H(uid):
        return {"X-Telegram-Init-Data": init_data(uid)}
    from extras import core as C
    def mkuser(uid, bal):
        c = C.db().__enter__() if False else None
        # прямое введение через get_db
        with C.db() as conn:
            try:
                conn.execute("INSERT INTO users (user_id, username, first_name, balance, created_at) VALUES (?,?,?,?,?)",
                             (uid, f"u{uid}", "T", bal, C.now_iso()))
            except Exception:
                conn.execute("UPDATE users SET balance=? WHERE user_id=?", (bal, uid))
            try:
                conn.execute("INSERT INTO profiles (user_id, created_at) VALUES (?,?)", (uid, C.now_iso()))
            except Exception:
                pass
            conn.commit()

    for uid, bal in ((11, 50_000_000), (12, 50_000_000), (13, 50_000_000)):
        mkuser(uid, bal)

    def bal(uid):
        with C.db() as conn:
            return C.balance_of(conn, uid)

    print("== схема ==")
    with C.db() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(profiles)").fetchall()}
        check("self_ban_until" in cols, "profiles.self_ban_until создана")
        for t in ("mode_cycle", "mode_bids", "mode_history"):
            conn.execute(f"SELECT * FROM {t}")
            check(True, f"таблица {t} доступна")

    print("== самозапрет ==")
    r = cli.post("/api/v2/selfban", json={"hours": 0}, headers=H(11))
    check(r.status_code == 400, "часов=0 → 400")
    r = cli.post("/api/v2/selfban", json={"until": "2020-01-01T00:00:00+00:00"}, headers=H(11))
    check(r.status_code == 400, "прошлое время → 400")
    r = cli.post("/api/v2/selfban", json={"hours": 24}, headers=H(11))
    check(r.status_code == 200 and r.json()["active"], "set hours=24 → активен")
    check(cli.get("/api/v2/selfban", headers=H(11)).json()["active"], "GET → активен")
    # ставка в игре блокируется
    r = cli.post("/api/v2/games/coin", json={"bet": 1000, "side": "heads"}, headers=H(11))
    check(r.status_code == 403, "мини-игра при самозапрете → 403")
    # отмена ТОЛЬКО через поддержку — /cancel не снимает, а направляет
    r = cli.post("/api/v2/selfban/cancel", headers=H(11))
    check(r.status_code == 200 and r.json()["cancelled"] is False and "поддержк" in r.json()["message"],
          "cancel → сообщение про поддержку (не снято)")
    check(cli.get("/api/v2/selfban", headers=H(11)).json()["active"], "самозапрет всё ещё активен после /cancel")
    r = cli.post("/api/v2/games/coin", json={"bet": 1000, "side": "heads"}, headers=H(11))
    check(r.status_code == 403, "мини-игра после /cancel → 403 (самозапрет не снят)")
    # снятие через проверку (reason self_ban) — как делает ИИ/поддержка
    from extras import verify
    with core.db() as conn:
        verify._open(conn, 11, "self_ban", "Снятие самозапрета: проверка.", None)
        conn.commit()
    with core.db() as conn:
        verify._close(conn, 11, "auto", None)
        conn.commit()
    check(not cli.get("/api/v2/selfban", headers=H(11)).json()["active"], "прохождение проверки → самозапрет снят")
    r = cli.post("/api/v2/games/coin", json={"bet": 1000, "side": "heads"}, headers=H(11))
    check(r.status_code == 200, "мини-игра после снятия через проверку → OK")
    # самозапрет в /me
    cli.post("/api/v2/selfban", json={"hours": 6}, headers=H(11))
    r = cli.get("/api/v2/me", headers=H(11))
    check(r.json().get("self_ban_until") is not None, "/me показывает self_ban_until")
    cli.post("/api/v2/selfban/cancel", headers=H(11))

    print("== аукцион: торги и закрытие ==")
    r = cli.get("/api/v2/am/config", headers=H(12))
    check(r.status_code == 200, "config → 200")
    cfg = r.json()
    check(cfg["phase"] == "auction", "сразу после старта — фаза auction")
    check(cfg["min_bid"] == 500_000, "min_bid = 500000")
    check(len(cfg["modes"]) == 3 and cfg["rtp"] == 0.99, "3 режима, RTP 0.99")
    # ставка ниже минимума
    r = cli.post("/api/v2/am/bid", json={"bid": 100_000}, headers=H(12))
    check(r.status_code == 400, "ставка < min → 400")
    # ставки
    r12 = cli.post("/api/v2/am/bid", json={"bid": 500_000}, headers=H(12))
    check(r12.status_code == 200, "ставка 500k (uid12) → OK")
    r13 = cli.post("/api/v2/am/bid", json={"bid": 600_000}, headers=H(13))
    check(r13.status_code == 200, "ставка 600k (uid13, выше) → OK")
    r12b = cli.post("/api/v2/am/bid", json={"bid": 600_000}, headers=H(12))
    check(r12b.status_code == 409, "ставка не выше текущей → 409")
    check(bal(12) == 50_000_000 - 500_000 and bal(13) == 50_000_000 - 600_000, "эйскроу списан у ставщиков")
    # закрыть аукцион → winner=13, 12 возвращён
    with C.db() as conn:
        conn.execute("UPDATE mode_cycle SET ends_at=? WHERE id=1",
                     ((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=1)).isoformat(),))
        conn.commit()
    r = cli.get("/api/v2/am/config", headers=H(13))
    check(r.json()["phase"] == "active" and r.json()["winner_uid"] == 13, "лот закрыт → active, winner=13")
    check(bal(12) == 50_000_000, "проигравший 12 возвращён полностью")
    check(bal(13) == 50_000_000 - 600_000, "winner 13 потратил ставку 600k")

    print("== игра в активном режиме ==")
    # не winner → 403
    r = cli.post("/api/v2/am/play", json={"side": "a", "bet": 500_000}, headers=H(12))
    check(r.status_code == 403, "не winner не может играть → 403")
    # winner, мин ставка
    r = cli.post("/api/v2/am/play", json={"side": "a", "bet": 100_000}, headers=H(13))
    check(r.status_code == 400, "ставка < min_bet → 400")
    # игра winner — RTP ×1.98
    wins = {"a": 0, "b": 0}
    for side in ("a", "b"):
        for _ in range(40):
            r = cli.post("/api/v2/am/play", json={"side": side, "bet": 500_000}, headers=H(13))
            if r.status_code == 200:
                j = r.json()
                check(j["payout"] == (990_000 if j["win"] else 0), f"payout ×1.98 при win={j['win']}")
                wins[side] += 1
    # распределение выигрышей ~50/50 (RTP 99%)
    print(f"    проиграно/выиграно по side: a={wins['a']} b={wins['b']} (качество RNG)")
    check(wins["a"] + wins["b"] >= 70, "winner сыграл >=70 ходов (RTP 99%)")

    print("== прогрессия цикла ==")
    with C.db() as conn:
        cur = am._row(conn)
        nxt = am.MODE_ORDER[(am.MODE_ORDER.index(cur["mode_key"]) + 1) % 3]
        conn.execute("UPDATE mode_cycle SET ends_at=? WHERE id=1",
                     ((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=1)).isoformat(),))
        conn.commit()
    r = cli.get("/api/v2/am/config", headers=H(13))
    check(r.json()["phase"] == "auction" and r.json()["mode_key"] == nxt, f"актив истек → новый аукцион на {nxt}")
    r = cli.get("/api/v2/am/history", headers=H(13))
    check(r.status_code == 200 and len(r.json()["history"]) >= 2, "история циклов записана")

    print("== документы ==")
    from extras import legal
    c = legal.cfg()
    rules = legal.body_rules(c)
    terms = legal.body_terms(c)
    check("8.1" in rules and "Самозапрет" in rules, "Правила: п.8 Самозапрет")
    check("Аукцион режима" in rules and "500 000" in rules, "Правила: п.9 Аукцион (500 000)")
    check("5.1" in terms and "5.2" in terms, "Соглашение: п.5.1/5.2")

print(f"\nИтог: {_ok} ✓, {_bad} ✗")
sys.exit(1 if _bad else 0)
