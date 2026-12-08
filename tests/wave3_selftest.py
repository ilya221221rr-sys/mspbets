"""
Самопроверка «Пенальти» (extras/penalty.py), «Виртуального футбола» (extras/vfoot.py) и «Вкладов» (extras/deposits.py):
    python tests/wave3_selftest.py
Локальная база, Turso не трогается; сеть не нужна.
"""
import hashlib
import hmac
import json
import logging
import math
import os
import sys
import tempfile
import time
from collections import Counter
from itertools import product
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "w3.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, deposits, mastery, penalty, powercards, vfoot, w2base, wave1, wave2  # noqa: F401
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


def give(uid, amount):
    conn = core.ctx.get_db(); core.adjust(conn, uid, amount, "admin", "тест"); conn.commit(); conn.close()


def last_tx():
    return sql("select coalesce(max(id),0) from transactions", fetch=True)[0][0]


def kind_sum(uid, kind, since=0):
    return sql("select coalesce(sum(amount),0) from transactions where user_id=? and kind=? and id>?", (uid, kind, since), fetch=True)[0][0]


def journal_ok(uid, label):
    b = sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]
    sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
    check(f"журнал сходится с балансом ({label})", 1000 + sm == b, (1000 + sm, b))


def set_plan(uid, plan):
    sql("update penalty_games set plan=? where user_id=?", (json.dumps(plan), uid))


# ====================================================================== математика
print("\n== Пенальти: математика")
for lv, (_, p) in penalty.LEVELS.items():
    cover = Counter(z for d in penalty.DIVES[lv] for z in d)
    check(f"«{lv}»: каждая зона закрыта одинаково часто → шанс гола {p:.3f} при любом выборе",
          len(cover) == 6 and all(abs(1 - cover[z] / len(penalty.DIVES[lv]) - p) < 1e-9 for z in range(6)), cover)
    rtps = [p ** k * penalty.mult(lv, k) for k in range(1, 6)]
    check(f"«{lv}»: RTP любой стратегии выкупа ≤ 97% и ≥ 96%", all(0.96 <= r <= 0.97 + 1e-9 for r in rtps), [round(r, 4) for r in rtps])
pk = [math.comb(5, k) * (1 / 3) ** k * (2 / 3) ** (5 - k) for k in range(6)]
rtp_k = sum(pk[k] * penalty.KEEPER_PAY[k] for k in range(6))
check(f"вратарь: RTP {rtp_k * 100:.2f}% (96–97,5%)", 0.96 <= rtp_k <= 0.975, rtp_k)
check("вратарь: сейв 1/3 при любом прыжке", all(sum(1 for z in range(6) if z in c) == 2 for c in penalty.COLS))

print("\n== Виртуальный футбол: математика")
worst = (1, None)
for (h, a) in product(vfoot.TEAMS, repeat=2):
    if h == a:
        continue
    lh, la = vfoot.lambdas(h, a)
    pr = vfoot.probs(lh, la)
    for g in (("1", "X", "2"), ("over", "under"), ("btts_yes", "btts_no"), ("late_yes", "late_no")):
        s = sum(pr[k] for k in g)
        if abs(s - 1) > 1e-9:
            worst = (0, (h, a, g, s))
    for k, v in pr.items():
        o = vfoot.odds_of(v)
        if o < 50 and o > 1.01 and v * o > 0.96 + 1e-9:
            worst = (0, (h, a, k, v * o))
check("вероятности каждого рынка в сумме 1, RTP каждого исхода ≤ 96%", worst[0] == 1, worst[1])
m0 = vfoot.match(vfoot.tour_no(), 0)
check("тур: 6 матчей, у каждого 9 исходов с коэффициентами", len(vfoot.tour_view(vfoot.tour_no())["matches"]) == 6 and len(m0["odds"]) == 9, m0)
check("пары тура одинаковы при повторном расчёте (для всех игроков)", vfoot._pairs(12345) == vfoot._pairs(12345) and vfoot._pairs(12345) != vfoot._pairs(12346))
check("в туре 3 матча РПЛ и 3 еврокубковых, команды не повторяются",
      all(len({t for p in vfoot._pairs(t0) for t in p}) == 12 for t0 in range(100, 140)) and
      [m["league"] for m in vfoot.tour_view(777)["matches"]] == ["РПЛ"] * 3 + ["Еврокубки"] * 3)
# Монте-Карло: симуляция совпадает с моделью коэффициентов
h, a = "Зенит", "Ахмат"
lh, la = vfoot.lambdas(h, a)
pr = vfoot.probs(lh, la)
N = 20000
cnt = Counter()
for _ in range(N):
    s = vfoot.simulate(h, a)
    gh, ga = s["score"]
    for k in vfoot.MARKETS:
        cnt[k] += vfoot.wins(k, gh, ga, s["late"])
    assert sum(1 for e in s["events"] if e["type"] == "goal") == gh + ga
    assert all(1 <= e["min"] <= 90 for e in s["events"])
dev = {k: round(cnt[k] / N - pr[k], 4) for k in vfoot.MARKETS}
check(f"Монте-Карло {N} матчей «{h} — {a}»: частоты совпадают с моделью (±1,5%)", all(abs(v) < 0.015 for v in dev.values()), dev)
s = vfoot.simulate(h, a)
last = [e["score"] for e in s["events"] if e["type"] == "goal"]
check("трансляция: счёт по голам сходится с итогом", (last[-1] if last else [0, 0]) == s["score"], (last, s["score"]))

# ====================================================================== API
with TestClient(A.app) as c:
    p = U(c, 700, "Бомбардир")
    p.bal(); give(700, 1_000_000_000)

    print("\n== Пенальти: API")
    cfg = p.get("/api/v2/penalty/config").json()
    check("конфиг: 5 ударов, 2 уровня, таблица вратаря", cfg["shots"] == 5 and len(cfg["levels"]) == 2 and cfg["keeper_pay"] == penalty.KEEPER_PAY, cfg)
    check("«Пенальти» и «Вирт. футбол» в мастерстве и картах", all(g in w2base.GAMES and g in powercards.CARD_GAMES for g in ("penalty", "vfoot")))
    check("удар без серии → 400", p.post("/api/v2/penalty/kick", {"choice": 0}).status_code == 400)
    check("выкуп без серии → 400", p.post("/api/v2/penalty/cashout").status_code == 400)
    check("неизвестный режим → 400", p.post("/api/v2/penalty/start", {"bet": 100, "mode": "x"}).status_code == 400)
    check("ставка 0 → 400", p.post("/api/v2/penalty/start", {"bet": 0}).status_code == 400)
    t0 = last_tx()
    r = p.post("/api/v2/penalty/start", {"bet": 1_000_000, "mode": "striker", "level": "normal"})
    check("серия начата, ставка списана", r.status_code == 200 and kind_sum(700, "game_bet", t0) == -1_000_000, r.text[:200])
    check("план вратаря не уходит клиенту", "plan" not in r.text and "plan" not in p.get("/api/v2/penalty/state").text)
    check("вторую серию не начать", p.post("/api/v2/penalty/start", {"bet": 100}).status_code == 400)
    check("выкуп до первого гола → 400", p.post("/api/v2/penalty/cashout").status_code == 400)
    check("зона 6 → 400", p.post("/api/v2/penalty/kick", {"choice": 6}).status_code == 400)
    set_plan(700, [[0, 3]] * 5)  # вратарь всегда прыгает влево
    j = p.post("/api/v2/penalty/kick", {"choice": 2}).json()
    check("гол в правую девятку, x1.45", j["shot"]["goal"] and not j["over"] and j["state"]["mult"] == 1.45, j)
    j = p.post("/api/v2/penalty/kick", {"choice": 5}).json()
    check("второй гол: x2.18", j["state"]["mult"] == penalty.mult("normal", 2) == 2.18, j["state"])
    st = p.get("/api/v2/penalty/state").json()
    check("состояние сохраняется", st["active"] and st["shot"] == 2 and st["cashout"] == 2_180_000, st)
    t0 = last_tx()
    j = p.post("/api/v2/penalty/cashout").json()
    check("выкуп: 1 000 000 × 2.18 = 2 180 000", j["payout"] == 2_180_000 and kind_sum(700, "game_win", t0) == 2_180_000, j)
    check("серия закрыта", not p.get("/api/v2/penalty/state").json()["active"])
    # сейв
    p.post("/api/v2/penalty/start", {"bet": 50_000, "mode": "striker", "level": "star"})
    set_plan(700, [[0, 1, 3]] * 5)
    t0 = last_tx()
    j = p.post("/api/v2/penalty/kick", {"choice": 1}).json()
    check("сейв: серия окончена, выплаты нет", j["over"] and j["payout"] == 0 and j["shot"]["save"] and kind_sum(700, "game_win", t0) == 0, j)
    # 5 из 5
    p.post("/api/v2/penalty/start", {"bet": 10_000, "mode": "striker", "level": "star"})
    set_plan(700, [[0, 1, 3]] * 5)
    for i in range(5):
        j = p.post("/api/v2/penalty/kick", {"choice": 5}).json()
    check("5 из 5 «Звезда»: выплата сама, x31.04", j["over"] and j["mult"] == penalty.mult("star", 5) == 31.04 and j["payout"] == 310_400, j)
    # вратарь
    t0 = last_tx()
    r = p.post("/api/v2/penalty/start", {"bet": 100_000, "mode": "keeper", "level": "star"})
    check("режим вратаря: уровень всегда «Обычный»", r.json()["state"]["level"] == "normal" and r.json()["state"]["saves"] == 0, r.text[:200])
    check("вратарю нельзя выкупать", p.post("/api/v2/penalty/cashout").status_code == 400)
    check("прыжок 3 → 400", p.post("/api/v2/penalty/kick", {"choice": 3}).status_code == 400)
    set_plan(700, [0, 4, 2, 5, 1])  # удары бота
    dives = [0, 1, 2, 0, 0]  # сейв, сейв, сейв, мимо (5 → правый столбец), мимо (1 → центр)
    for d in dives:
        j = p.post("/api/v2/penalty/kick", {"choice": d}).json()
    check("вратарь: 3 сейва → x2.2 = 220 000", j["over"] and j["saves"] == 3 and j["payout"] == 220_000 and kind_sum(700, "game_win", t0) == 220_000, j)
    rounds = sql("select count(*), sum(bet), sum(payout) from game_rounds where user_id=700 and game='penalty'", fetch=True)[0]
    check("все 4 серии записаны в раунды игр", rounds == (4, 1_160_000, 2_710_400), rounds)
    wave2.process()
    xp = sql("select xp from w2_mastery where user_id=700 and game='penalty'", fetch=True)
    check("мастерство «Пенальти» растёт", xp and xp[0][0] > 0, xp)
    journal_ok(700, "пенальти")

    print("\n== Виртуальный футбол: API")
    t = p.get("/api/v2/vfoot/tour").json()
    check("тур: 6 матчей, таймер, рынки", len(t["matches"]) == 6 and 0 < t["ends_in"] <= vfoot.TOUR_SEC and len(t["markets"]) == 9, t.get("ends_in"))
    m = t["matches"][2]
    check("старый тур → 400", p.post("/api/v2/vfoot/play", {"tour": t["tour"] - 2, "idx": 0, "picks": [{"market": "1", "bet": 100}]}).status_code == 400)
    check("матч 6 → 400", p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 6, "picks": [{"market": "1", "bet": 100}]}).status_code == 400)
    check("без исходов → 400", p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 0, "picks": []}).status_code == 400)
    check("4 исхода → 400", p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 0, "picks": [{"market": k, "bet": 100} for k in ("1", "X", "2", "over")]}).status_code == 400)
    check("повтор исхода → 400", p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 0, "picks": [{"market": "1", "bet": 100}] * 2}).status_code == 400)
    check("неизвестный исход → 400", p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 0, "picks": [{"market": "zz", "bet": 100}]}).status_code == 400)
    b0 = p.bal(); t0 = last_tx()
    r = p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 2, "picks": [{"market": "1", "bet": 300_000}, {"market": "X", "bet": 200_000}, {"market": "late_yes", "bet": 100_000}]})
    j = r.json()
    gh, ga = j["sim"]["score"]
    exp = sum(core.pay(pk["bet"], m["odds"][pk["market"]]) for pk in j["picks"] if vfoot.wins(pk["market"], gh, ga, j["sim"]["late"]))
    check("матч сыгран, ставка 600 000 списана, выплата по коэффициентам", r.status_code == 200 and j["bet"] == 600_000 and kind_sum(700, "game_bet", t0) == -600_000
          and j["payout"] == exp == kind_sum(700, "game_win", t0), (r.text[:300], exp))
    extra = sum(kind_sum(700, k, t0) for k in ("levelup", "achievement", "quest"))
    check("баланс в ответе верный (с учётом бонусов уровня/достижений)", j["balance"] == p.bal() == b0 - 600_000 + exp + extra, (j["balance"], p.bal(), b0 - 600_000 + exp, extra))
    check("П1 и Х не могут сыграть вместе", not (j["picks"][0]["win"] and j["picks"][1]["win"]))
    check("ответ: команды тура и хроника", j["match"]["home"] == m["home"] and j["sim"]["events"] and all("text" in e for e in j["sim"]["events"]))
    check("«/watched» отвечает ok", p.post("/api/v2/vfoot/watched").json()["ok"])
    wins_ = 0
    for _ in range(30):
        jj = p.post("/api/v2/vfoot/play", {"tour": t["tour"], "idx": 0, "picks": [{"market": "over", "bet": 1000}, {"market": "under", "bet": 1000}]}).json()
        wins_ += sum(1 for pk in jj["picks"] if pk["win"])
    check("ТБ + ТМ 2,5: ровно один из двух заходит каждый раз", wins_ == 30, wins_)
    rr = sql("select count(*) from game_rounds where user_id=700 and game='vfoot'", fetch=True)[0][0]
    check("матчи записаны в раунды игр", rr == 31, rr)
    journal_ok(700, "вирт. футбол")

    print("\n== Вклады")
    d = p.get("/api/v2/deposit").json()
    check("тарифы 3 / 7 / 14 дней: +2 / +6 / +15%", [(x["days"], x["rate_pct"]) for x in d["plans"]] == [(3, 2), (7, 6), (14, 15)], d["plans"])
    check("неизвестный срок → 400", p.post("/api/v2/deposit/open", {"plan": "1d", "amount": 100_000}).status_code == 400)
    r = p.post("/api/v2/deposit/open", {"plan": "7d", "amount": 9_999})
    check("меньше минимума → 400 с понятным текстом", r.status_code == 400 and "Минимальный вклад" in r.text, r.text)
    q = U(c, 701, "Бедный"); q.bal()
    check("больше баланса → 400", q.post("/api/v2/deposit/open", {"plan": "3d", "amount": 10_000}).status_code == 400)
    check("больше лимита → 400", p.post("/api/v2/deposit/open", {"plan": "3d", "amount": deposits.MAX_TOTAL + 1}).status_code == 400)
    b0 = p.bal(); t0 = last_tx()
    r = p.post("/api/v2/deposit/open", {"plan": "7d", "amount": 10_000_000})
    j = r.json()
    check("вклад 10 млн на 7 дней открыт, деньги списаны", r.status_code == 200 and j["balance"] == b0 - 10_000_000 and kind_sum(700, "deposit", t0) == -10_000_000, r.text[:300])
    dep = j["state"]["active"][0]
    check("проценты +600 000, досрочно вернётся 9 700 000", dep["interest"] == 600_000 and dep["early_back"] == 9_700_000 and not dep["ready"], dep)
    check("вклад — не ставка: не в раундах и не в ставках", sql("select count(*) from game_rounds where user_id=700 and game like 'dep%'", fetch=True)[0][0] == 0)
    check("забрать до срока через «claim» → 400", p.post("/api/v2/deposit/claim", {"id": dep["id"]}).status_code == 400)
    p.post("/api/v2/deposit/open", {"plan": "3d", "amount": 1_000_000})
    p.post("/api/v2/deposit/open", {"plan": "14d", "amount": 2_000_000})
    check("4-й вклад → 400", p.post("/api/v2/deposit/open", {"plan": "3d", "amount": 10_000}).status_code == 400)
    st = p.get("/api/v2/deposit").json()
    check("во вкладах 13 млн", st["in_deposits"] == 13_000_000 and len(st["active"]) == 3, st["in_deposits"])
    # досрочно
    d14 = [x for x in st["active"] if x["plan"] == "14d"][0]
    b0 = p.bal()
    j = p.post("/api/v2/deposit/close", {"id": d14["id"]}).json()
    check("досрочно: 2 000 000 − 3% = 1 940 000", j["payout"] == 1_940_000 and p.bal() == b0 + 1_940_000, j.get("payout"))
    check("повторно закрыть → 400", p.post("/api/v2/deposit/close", {"id": d14["id"]}).status_code == 400)
    check("чужой вклад не закрыть", q.post("/api/v2/deposit/close", {"id": dep["id"]}).status_code == 400)
    # созрел: claim
    past = "2020-01-01T00:00:00+00:00"
    sql("update deposits set ends_at=? where id=?", (past, dep["id"]))
    st = p.get("/api/v2/deposit").json()
    check("созревший вклад помечен «ready»", [x for x in st["active"] if x["id"] == dep["id"]][0]["ready"])
    b0 = p.bal(); t0 = last_tx()
    j = p.post("/api/v2/deposit/claim", {"id": dep["id"]}).json()
    check("забрал: 10 000 000 + 600 000", j["payout"] == 10_600_000 and p.bal() == b0 + 10_600_000 and kind_sum(700, "deposit_interest", t0) == 600_000, j.get("payout"))
    check("повторно забрать → 400", p.post("/api/v2/deposit/claim", {"id": dep["id"]}).status_code == 400)
    # созрел: фоновая выплата + уведомление
    d3 = [x for x in p.get("/api/v2/deposit").json()["active"] if x["plan"] == "3d"][0]
    sql("update deposits set ends_at=? where id=?", (past, d3["id"]))
    core.ctx.bot = object()
    SENT.clear(); b0 = p.bal()
    n = deposits.payout_due()
    check("фоновая сверка выплатила 1 000 000 + 2%", n == 1 and p.bal() == b0 + 1_020_000, (n, p.bal() - b0))
    check("уведомление в бота", SENT and SENT[0][0] == 700 and "Вклад созрел" in SENT[0][1], SENT)
    check("повторная сверка ничего не платит", deposits.payout_due() == 0 and p.bal() == b0 + 1_020_000)
    core.ctx.bot = None
    st = p.get("/api/v2/deposit").json()
    check("история: 3 закрытых, заработано 620 000", len(st["history"]) == 3 and st["earned"] == 620_000 and not st["active"], (len(st["history"]), st["earned"]))
    # досрочно по созревшему — честная выплата
    p.post("/api/v2/deposit/open", {"plan": "3d", "amount": 100_000})
    dd = p.get("/api/v2/deposit").json()["active"][0]
    sql("update deposits set ends_at=? where id=?", (past, dd["id"]))
    j = p.post("/api/v2/deposit/close", {"id": dd["id"]}).json()
    check("кнопка «досрочно» после срока платит с процентами (102 000)", j["payout"] == 102_000, j)
    check("wave1.tick включает выплату вкладов", "deposits.payout_due" in open("extras/wave1.py", encoding="utf-8").read())
    journal_ok(700, "вклады")

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
