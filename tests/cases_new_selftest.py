"""
Самопроверка: новые дорогие кейсы (extras/cases_new.py) — 2 по Dota 2 и 2 по CS2, цена от 200 000 PTS:
    python tests/cases_new_selftest.py
Локальная база, сеть не нужна.
"""
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_SOURCE="model")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import catalog, cases as CC, core
from extras.cases_new import NEW_CASES, NEW_CS2_CASES, NEW_DOTA_CASES, rarity_rel
from fastapi.testclient import TestClient
from PIL import Image

OK = FAIL = 0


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


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


def path(url):
    return url.split("?")[0].lstrip("/")


print("\n— каталог")
check("2 новых Dota-кейса и 2 CS2", len(NEW_DOTA_CASES) == 2 and len(NEW_CS2_CASES) == 2)
check("все новые кейсы от 200 000 PTS", all(c["price"] >= 200_000 for c in NEW_CASES), [c["price"] for c in NEW_CASES])
check("новые кейсы — в конце ALL_CASES (номера старых не сдвинуты)", catalog.ALL_CASES[-4:] == NEW_CASES and len(catalog.ALL_CASES) == 15)
built = catalog.build()
old_names = [c["name"] for c in built[:11]]
check("старые 11 кейсов на месте и в том же порядке", old_names[6] == "Dota 2: Золотой тайник" and old_names[10] == "CS2: Ножи и легенды", old_names)
check("слаги новых кейсов case12…case15", [c["slug"] for c in built[11:]] == ["case12", "case13", "case14", "case15"])
check("ключи кейсов уникальны", len({c["key"] for c in catalog.ALL_CASES}) == len(catalog.ALL_CASES))
check("названия кейсов уникальны", len({c["name"] for c in catalog.ALL_CASES}) == len(catalog.ALL_CASES))
old_imgs = {i["image"] for c in built[:11] for i in c["items"]}
old_skin_names = {i["name"] for c in built[:11] for i in c["items"]}
for c, src in zip(built[11:], NEW_CASES):
    n = c["name"]
    tot = sum(i["weight"] for i in c["items"])
    rtp = sum(i["weight"] * i["price"] for i in c["items"]) / tot / c["price"]
    check(f"«{n}»: RTP {rtp*100:.2f}% == цель {src['rtp']*100:.0f}% (±0.5)", abs(rtp - src["rtp"]) <= 0.005)
    check(f"«{n}»: RTP в рамках 90–95%", 0.90 <= rtp <= 0.9501)
    check(f"«{n}»: сумма весов = {catalog.WEIGHT_TOTAL}", tot == catalog.WEIGHT_TOTAL, tot)
    check(f"«{n}»: у каждого предмета шанс > 0", all(i["weight"] > 0 for i in c["items"]))
    check(f"«{n}»: дороже кейса хотя бы 1/3 предметов", sum(i["price"] > c["price"] for i in c["items"]) * 3 >= len(c["items"]))
    check(f"«{n}»: самый дорогой предмет ≥ 3× цены кейса", max(i["price"] for i in c["items"]) >= 3 * c["price"])
    check(f"«{n}»: имена предметов без повторов", len({i["name"] for i in c["items"]}) == len(c["items"]))
    check(f"«{n}»: предметы отсортированы по цене", [i["price"] for i in c["items"]] == sorted(i["price"] for i in c["items"]))
    check(f"«{n}»: обложка существует, 256×256", os.path.exists(path(c["image"])) and Image.open(path(c["image"])).size == (256, 256))
    miss = [i["image"] for i in c["items"] if not os.path.exists(path(i["image"]))]
    check(f"«{n}»: все картинки предметов существуют", not miss, miss)
    news = [i for i in c["items"] if i["name"] not in old_skin_names]
    check(f"«{n}»: новых скинов (которых нет в старых кейсах) ≥ 8", len(news) >= 8, len(news))
    check(f"«{n}»: новые скины — с новыми картинками", all(i["image"] not in old_imgs for i in news))
    check(f"«{n}»: редкости от Common до Legendary/Immortal",
          c["items"][0]["rarity"] == "Common" and c["items"][-1]["rarity"] in ("Legendary", "Immortal"),
          [i["rarity"] for i in c["items"]])
dirs = {"Dota": "web/dota/", "CS2": "web/cs2/"}
for c in built[11:13]:
    check(f"«{c['name']}»: картинки Dota — 256×256 RGBA", all(i["image"].startswith("/web/dota/") and Image.open(path(i["image"])).size == (256, 256) for i in c["items"]))
for c in built[13:]:
    check(f"«{c['name']}»: картинки CS2 — ширина 320, прозрачный фон",
          all(i["image"].startswith("/web/cs2/") and Image.open(path(i["image"])).width == 320
              and Image.open(path(i["image"])).mode == "RGBA" and Image.open(path(i["image"])).getpixel((0, 0))[3] == 0 for i in c["items"]))
check("rarity_rel: границы", [rarity_rel(p, 100) for p in (10, 49, 50, 99, 100, 249, 250, 499, 500, 5000)]
      == ["Common", "Common", "Rare", "Rare", "Epic", "Epic", "Legendary", "Legendary", "Immortal", "Immortal"])
check("старые кейсы: редкость по-прежнему абсолютная", all(i["rarity"] == catalog.rarity_abs(i["price"]) for c in built[6:11] for i in c["items"]))

print("\n— засев базы и API")
c = TestClient(A.app)
c.__enter__()
core.ctx.bot = None
H = {"X-Telegram-Init-Data": init_data(100, "Игрок")}
cs = c.get("/api/v2/cases", headers=H).json()["cases"]
check("в API 15 кейсов (11 старых + 4 новых)", len(cs) == 15, [x["name"] for x in cs])
byname = {x["name"]: x for x in cs}
for src in NEW_CASES:
    x = byname.get(src["name"])
    check(f"«{src['name']}» в API, цена {src['price']}", x and x["price"] == src["price"])
    if not x:
        continue
    check(f"«{src['name']}»: RTP на экране == цели", abs(x["rtp"] - src["rtp"] * 100) <= 0.5, x["rtp"])
    check(f"«{src['name']}»: сумма шансов 100%", abs(sum(i["chance"] for i in x["items"]) - 100) < 0.01)
    check(f"«{src['name']}»: описание есть", len(x["desc"]) > 20)
    check(f"«{src['name']}»: {len(src['items'])} предметов", len(x["items"]) == len(src["items"]))
    check(f"«{src['name']}»: картинки из API существуют",
          os.path.exists(path(x["image_url"])) and all(os.path.exists(path(i["image_url"])) for i in x["items"]))
cnt1 = sql("select count(*) from cases", fetch=True)[0][0]; sk1 = sql("select count(*) from skins", fetch=True)[0][0]
CC.seed(); CC.seed()
check("seed() идемпотентен: кейсы и скины не дублируются",
      sql("select count(*) from cases", fetch=True)[0][0] == cnt1 and sql("select count(*) from skins", fetch=True)[0][0] == sk1)
old = [x for x in cs if x["name"] in old_names]
check("старые кейсы активны и с прежними ценами", len(old) == 11 and {x["name"]: x["price"] for x in old}["Dota 2: Арканы"] == 20000)

print("\n— открытие дорогого кейса")
x = byname["CS2: Ножи и перчатки"]
c.get("/api/v2/me", headers=H)  # строка игрока в users
sql("update users set balance=1000 where user_id=100")
r = c.post("/api/v2/cases/open", json={"case_id": x["id"]}, headers=H)
check("без денег — отказ", r.status_code in (400, 402), r.text)
sql("update users set balance=10000000 where user_id=100")
got = []
for src in NEW_CASES:
    r = c.post("/api/v2/cases/open", json={"case_id": byname[src["name"]]["id"]}, headers=H)
    check(f"открытие «{src['name']}»", r.status_code == 200, r.text)
    if r.status_code == 200:
        got.append(r.json()["skin"]["name"])
        check("выпал предмет из этого кейса", r.json()["skin"]["name"] in {i[0] for i in src["items"]})
inv = c.get("/api/v2/inventory", headers=H).json()
check("4 предмета в инвентаре", len(inv) == 4, len(inv))
check("ledger: списана ровно сумма цен 4 кейсов",
      -sum(r[0] for r in sql("select amount from transactions where user_id=100 and amount<0", fetch=True)) == sum(s["price"] for s in NEW_CASES))
print("\n— апгрейдер: новые скины как цели")
new_names = {i[0] for src in NEW_CASES for i in src["items"]} - old_skin_names
cheap = min(inv, key=lambda i: i["price"])
t = c.get(f"/api/v2/upgrade/targets?inv_ids={cheap['inv_id']}", headers=H).json()
tn = {x["name"] for x in t["targets"]}
check(f"в целях апгрейда есть новые скины (из {cheap['price']} PTS)", tn & new_names, sorted(tn)[:5])
check("шансы целей 4–90%", all(4 <= x["chance"] <= 90 for x in t["targets"]))
top = max((x for x in t["targets"] if x["name"] in new_names), key=lambda x: x["price"])
exp = int(cheap["price"] * 0.95 * 10000 // top["price"]) / 100
check(f"шанс на «{top['name']}» = 95%·src/цель = {exp}%", abs(top["chance"] - exp) < 1e-9)
ur = c.post("/api/v2/upgrade", json={"inv_ids": [cheap["inv_id"]], "target_id": top["id"]}, headers=H)
check("апгрейд в новый скин выполняется", ur.status_code == 200 and ur.json()["chance"] == top["chance"], ur.text)
if ur.status_code == 200 and ur.json().get("win"):
    check("выигранный скин в инвентаре", any(i["name"] == top["name"] for i in c.get("/api/v2/inventory", headers=H).json()))
# из старого дешёвого скина — дорогие новые скины в зоне ≥ 4%
lo = min(i["price"] for i in built[13]["items"])  # самый дешёвый нож
check("из ножа за 25 000 доступны цели до ~590 000 (4%)", int(lo * 0.95 * 10000 // 590_000) >= 400)

# Монте-Карло: частоты == шансам на экране
for src in NEW_CASES:
    x = byname[src["name"]]; N = 40000; cnt = {}
    for _ in range(N):
        it, _, _ = CC._pick(x["items"]); cnt[it["name"]] = cnt.get(it["name"], 0) + 1
    worst = max(abs(cnt.get(i["name"], 0) / N * 100 - i["chance"]) for i in x["items"])
    check(f"«{src['name']}»: частоты ≈ шансам (макс. откл. {worst:.2f} п.п.)", worst < 1.0)

c.__exit__(None, None, None)
print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
