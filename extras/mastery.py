"""
extras/mastery.py — мастерство в каждой игре (MSP 4.0).

У каждой игры свой уровень мастерства от 1 до 20:
  * опыт: +1 за раунд со ставкой от 100 PTS и ещё +1, если раунд выигран (выплата больше ставки);
  * «Неделя мастеров» — опыт ×2 во всех играх, «Неделя Башни» — ×2 в Башне, карта «Мастерство ×2» — ×2 на час;
  * уровень L требует 15·(L−1)² опыта (2-й — 15, 5-й — 240, 10-й — 1 215, 20-й — 5 415);
  * за каждый новый уровень — L × 25 000 PTS, на 5/10/15/20 — ещё карта усиления и звание.
Опыт начисляет фоновая сверка (wave2.tick) по таблице раундов game_rounds — код игр не меняется.
"""
import os

from fastapi import APIRouter, Body, HTTPException, Request

from . import core, powercards, removed, w2base
from .core import all_, auth, db, money, touch_user, user_lock

router = APIRouter(prefix="/api/v2/w2/mastery")

MAX_LEVEL = 20
MIN_BET = 100
REWARD_STEP = int(os.getenv("W2_MASTERY_STEP", "25000"))
CARD_AT = {5: "rare", 10: "epic", 15: "epic", 20: "legendary"}
TITLES = [(20, "Легенда"), (15, "Гроссмейстер"), (10, "Мастер"), (5, "Знаток"), (1, "Новичок")]
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS w2_mastery (
        user_id INTEGER NOT NULL, game TEXT NOT NULL, xp INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, game))""",
]


def xp_for(level):
    return 15 * (max(1, level) - 1) ** 2


def level_for(xp):
    lv = 1
    while lv < MAX_LEVEL and xp >= xp_for(lv + 1):
        lv += 1
    return lv


def title_for(level):
    return next(t for lv, t in TITLES if level >= lv)


def reward_for(level):
    return level * REWARD_STEP


def add_xp(conn, rows):
    items = [(u, g, int(x)) for (u, g), x in rows.items() if x > 0]
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        conn.execute("INSERT INTO w2_mastery (user_id, game, xp) VALUES " + ",".join(["(?,?,?)"] * len(chunk)) +
                     " ON CONFLICT(user_id, game) DO UPDATE SET xp=xp+excluded.xp", [v for it in chunk for v in it])


def xp_map(conn, keys):
    out = {}
    uids = list({u for u, _ in keys})
    for i in range(0, len(uids), 200):
        part = uids[i:i + 200]
        for u, g, x in all_(conn, f"SELECT user_id, game, xp FROM w2_mastery WHERE user_id IN ({','.join('?' * len(part))})", part):
            out[(u, g)] = x
    return out


def state(conn, uid):
    xp = {g: x for g, x in all_(conn, "SELECT game, xp FROM w2_mastery WHERE user_id=?", (uid,))}
    claimed = w2base.claimed_keys(conn, uid, "mastery:")
    games, ready_total = [], 0
    for g, (name, icon) in w2base.GAMES.items():
        x = int(xp.get(g, 0))
        lv = level_for(x)
        ready = [L for L in range(2, lv + 1) if f"mastery:{g}:{L}" not in claimed]
        if g in removed.REMOVED and not ready:
            continue        # игра удалена (extras/removed.py) — показываем, только пока есть что забрать
        ready_total += len(ready)
        nxt = min(MAX_LEVEL, lv + 1)
        games.append({"game": g, "name": name, "icon": icon, "xp": x, "level": lv, "title": title_for(lv), "max": lv >= MAX_LEVEL,
                      "xp_base": xp_for(lv), "xp_next": xp_for(nxt), "next_reward": reward_for(nxt), "next_card": CARD_AT.get(nxt),
                      "ready": len(ready), "ready_pts": sum(reward_for(L) for L in ready), "ready_cards": sum(1 for L in ready if L in CARD_AT)})
    games.sort(key=lambda r: (-r["ready"], -r["xp"], r["name"]))
    best = max(games, key=lambda r: (r["level"], r["xp"])) if games else None
    return {"games": games, "ready": ready_total, "best": best if best and best["xp"] > 0 else None, "min_bet": MIN_BET,
            "rules": f"+1 опыт за раунд от {MIN_BET} PTS, +1 за выигрыш. Награда за уровень L — L × {money(REWARD_STEP)} PTS, на 5/10/15/20 — карта."}


@router.post("/claim")
def claim(request: Request, body: dict = Body(...)):
    """Забрать все накопленные награды за уровни одной игры (или всех игр, если game не указан)."""
    user = auth(request)
    uid = int(user["id"])
    want = str(body.get("game") or "")
    if want and want not in w2base.GAMES:
        raise HTTPException(400, "Нет такой игры")
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        xp = {g: x for g, x in all_(conn, "SELECT game, xp FROM w2_mastery WHERE user_id=?", (uid,))}
        claimed = w2base.claimed_keys(conn, uid, "mastery:")
        pts, cards, lines = 0, [], []
        for g in ([want] if want else list(w2base.GAMES)):
            lv = level_for(int(xp.get(g, 0)))
            for L in range(2, lv + 1):
                key = f"mastery:{g}:{L}"
                if key in claimed or not w2base.claim(conn, uid, key):
                    continue
                pts += reward_for(L)
                lines.append(f"{w2base.GAMES[g][0]} {L}")
                if L in CARD_AT:
                    cards.append(powercards.give(conn, uid, powercards.random_type(CARD_AT[L]), "mastery"))
        if not pts:
            raise HTTPException(400, "Пока нечего забирать — играй, чтобы поднять мастерство")
        what = w2base.GAMES[want][0] if want else "все игры"
        bal = core.adjust(conn, uid, pts, "w2_mastery", f"🎓 Мастерство ({what}): уровни {', '.join(lines)}"[:200], ref=f"mastery:{want or 'all'}")
        st = state(conn, uid)
    return {"ok": True, "reward": pts, "cards": cards, "balance": bal, "state": st,
            "message": f"+{money(pts)} PTS" + (f" и {_cards_word(len(cards))}" if cards else "")}


def _cards_word(n):
    m10, m100 = n % 10, n % 100
    w = "карта" if m10 == 1 and m100 != 11 else "карты" if 2 <= m10 <= 4 and not 12 <= m100 <= 14 else "карт"
    return f"{n} {w}"
