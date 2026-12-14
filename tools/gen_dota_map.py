"""
tools/gen_dota_map.py — мини-карта «Dota 2 Live» из файлов карты текущего патча.

Источник: https://github.com/sikleq/Oldgrowth (MIT, © 2026 sikleq) — вид сверху каждого патча Dota 2
и координаты объектов, вынутые из самого файла карты игры (maps/dota.vpk).

Запуск (раз в патч, когда меняется карта):
    git clone --depth 1 https://github.com/sikleq/Oldgrowth.git /tmp/og
    python tools/gen_dota_map.py /tmp/og 7.42a-v3

Создаёт:
    web/dotamap/map_<патч>.webp  — карта 1024×1024, обрезанная по игровой зоне (кешируется браузером на неделю);
    web/dotamap.js               — window.DOTA_MAP: границы, патч и все объекты в процентах от картинки
                                   (башни/бараки с номером бита Steam tower_state/barracks_state, троны, ямы Рошана,
                                   ущелья Торментора, аванпосты, лотосы, Twin Gates, святилища мудрости, фонтаны, руны).

Привязка картинки к игровым координатам: карта 4096² из Oldgrowth покрывает x −9975…10050, y −10700…10075
(подобрано по 2400 деревьям из mapdata.json, проверено по зданиям); дальше — обрезка CROP и уменьшение.
"""
import json
import os
import sys

from PIL import Image

IMG_X0, IMG_X1, IMG_Y0, IMG_Y1 = -9975, 10050, -10700, 10075   # что покрывает map.webp из Oldgrowth
CROP = (-8700, 8700, -8800, 8600)                                 # игровая зона: x0, x1, y0, y1 (квадрат 17 400)
SIZE = 1024

# Steam tower_state (на команду): 0 верх T1, 1 верх T2, 2 верх T3, 3 центр T1, 4 центр T2, 5 центр T3,
# 6 низ T1, 7 низ T2, 8 низ T3, 9 трон-башня T4 «верхняя», 10 T4 «нижняя».
# barracks_state: 0 верх ближ., 1 верх дальн., 2 центр ближ., 3 центр дальн., 4 низ ближ., 5 низ дальн.
LANES = ("top", "mid", "bot")


def pct(x, y):
    x0, x1, y0, y1 = CROP
    return round((x - x0) / (x1 - x0) * 100, 2), round((y1 - y) / (y1 - y0) * 100, 2)


def team_of(o):
    return "r" if o["x"] + o["y"] < 0 else "d"


def lane_of(o):
    d = o["y"] - o["x"]  # верхняя линия — слева/сверху (y−x велико), нижняя — справа/снизу
    return "top" if d > 1500 else "bot" if d < -1500 else "mid"


def build(og, patch):
    vdir = os.path.join(og, "versions", patch)
    data = json.load(open(os.path.join(vdir, "mapdata.json"), encoding="utf-8"))["data"]
    info = json.load(open(os.path.join(vdir, "info.json"), encoding="utf-8"))
    out = {"towers": [], "barracks": [], "forts": [], "roshan": {}, "tormentor": {}, "outposts": [], "lotus": [],
           "gates": [], "shrines": [], "fountains": [], "runes": [], "lanterns": []}

    towers = data["npc_dota_tower"]
    for o in towers:
        tier = int(o["subType"][-1])
        t = team_of(o)
        if tier < 4:
            bit = LANES.index(lane_of(o)) * 3 + (tier - 1)
            out["towers"].append({"team": t, "bit": bit, "tier": tier, "lane": lane_of(o), "p": pct(o["x"], o["y"])})
    for t in ("r", "d"):  # две башни у трона: «верхняя» — та, что ближе к верхней линии (больше y−x)
        t4 = sorted([o for o in towers if o["subType"] == "tower4" and team_of(o) == t], key=lambda o: o["y"] - o["x"], reverse=True)
        for n, o in enumerate(t4):
            out["towers"].append({"team": t, "bit": 9 + n, "tier": 4, "lane": "base", "p": pct(o["x"], o["y"])})

    t3 = {(team_of(o), lane_of(o)): o for o in towers if o["subType"] == "tower3"}
    for o in data["npc_dota_barracks"]:
        t = team_of(o)
        lane = min(LANES, key=lambda ln: (t3[(t, ln)]["x"] - o["x"]) ** 2 + (t3[(t, ln)]["y"] - o["y"]) ** 2)
        bit = LANES.index(lane) * 2 + (0 if o["subType"] == "melee" else 1)
        out["barracks"].append({"team": t, "bit": bit, "lane": lane, "kind": o["subType"], "p": pct(o["x"], o["y"])})

    for o in data["npc_dota_fort"]:
        out["forts"].append({"team": team_of(o), "p": pct(o["x"], o["y"])})
    for o in data["ent_dota_fountain"]:
        out["fountains"].append({"team": team_of(o), "p": pct(o["x"], o["y"])})
    for o in data["npc_dota_roshan_spawner"]:  # верхняя яма — у Dire (y > 0), нижняя — у Radiant
        out["roshan"]["top" if o["y"] > 0 else "bot"] = pct(o["x"], o["y"])
    for o in data["npc_dota_miniboss_spawner"]:
        out["tormentor"]["top" if o["y"] > 0 else "bot"] = pct(o["x"], o["y"])
    for key, src in (("outposts", "npc_dota_watch_tower"), ("lotus", "npc_dota_lotus_pool"), ("gates", "npc_dota_unit_twin_gate"),
                     ("shrines", "npc_dota_xp_fountain"), ("lanterns", "npc_dota_lantern")):
        out[key] = [pct(o["x"], o["y"]) for o in data[src]]
    out["runes"] = [{"kind": "power", "p": pct(o["x"], o["y"])} for o in data["dota_item_rune_spawner_powerup"]] + \
                   [{"kind": "bounty", "p": pct(o["x"], o["y"])} for o in data["dota_item_rune_spawner_bounty"]]
    out["towers"].sort(key=lambda o: (o["team"], o["bit"]))
    out["barracks"].sort(key=lambda o: (o["team"], o["bit"]))
    assert len(out["towers"]) == 22 and len(out["barracks"]) == 12, "неожиданное число зданий"
    assert all(len([o for o in out["towers"] if o["team"] == t]) == 11 for t in "rd")

    base = patch.split("-")[0]
    name = f"map_{base}.webp"
    os.makedirs("web/dotamap", exist_ok=True)
    im = Image.open(os.path.join(vdir, "map.webp")).convert("RGB")
    W, H = im.size
    px = lambda x: (x - IMG_X0) / (IMG_X1 - IMG_X0) * W
    py = lambda y: (IMG_Y1 - y) / (IMG_Y1 - IMG_Y0) * H
    box = (round(px(CROP[0])), round(py(CROP[3])), round(px(CROP[1])), round(py(CROP[2])))
    im.crop(box).resize((SIZE, SIZE), Image.LANCZOS).save(os.path.join("web/dotamap", name), "WEBP", quality=72, method=6)

    meta = {"patch": base, "build": patch, "date": info.get("date"), "img": f"/web/dotamap/{name}", "crop": CROP,
            "source": "github.com/sikleq/Oldgrowth (MIT)", **out}
    with open("web/dotamap.js", "w", encoding="utf-8") as f:
        f.write("/* Сгенерировано tools/gen_dota_map.py — не редактировать руками. Карта и координаты: github.com/sikleq/Oldgrowth (MIT). */\n")
        f.write("window.DOTA_MAP = " + json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print("ok:", name, os.path.getsize(os.path.join("web/dotamap", name)) // 1024, "КБ;", len(out["towers"]), "башен,",
          len(out["barracks"]), "бараков")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "/tmp/og", sys.argv[2] if len(sys.argv) > 2 else "7.42a-v3")
