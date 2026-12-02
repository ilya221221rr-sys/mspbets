"""
extras/boss.py — личный босс недели (MSP 4.0).

Каждую неделю (с понедельника 00:00 по Москве) — новый босс. У каждого игрока свой: другие игроки не нужны.
Урон наносят обычные ставки и игры:
  * в босса идёт 30% от суммы ставки; выигранная ставка / раунд — ещё +50% к этому урону
    (от коэффициента и множителя не зависит: ставка 1 млн — это 300–450 тыс. урона);
  * ставка на матч бьёт сразу на 30% ставки, +50% к урону — после расчёта, если зашла;
  * множители только явные: «Неделя охоты» (режим недели) — ×2, карта «Удар ×3» — ×3 на час.
  (Раньше урон = ставка + вся выплата: выигрыш ×9 со ставкой 1 млн давал 10 млн урона — исправлено,
  урон текущей недели пересчитан по новой формуле один раз, см. wave2.recompute_week.)
У босса 5 этапов здоровья. Прошёл этап — забирай награду (PTS + карта усиления).
Награды прошлой недели можно забрать до конца текущей.

Урон начисляет фоновая сверка (wave2.tick) по журналу — код игр и ставок не меняется.
"""
import os

from fastapi import APIRouter, Body, HTTPException, Request

from . import core, powercards, w2base
from .core import all_, auth, db, money, one, touch_user, user_lock

router = APIRouter(prefix="/api/v2/w2/boss")

BOSSES = [
    {"key": "yeti", "name": "Снежный Йети", "icon": "❄️"},
    {"key": "kraken", "name": "Кракен", "icon": "🐙"},
    {"key": "dragon", "name": "Дракон", "icon": "🐉"},
    {"key": "golem", "name": "Каменный Голем", "icon": "🗿"},
    {"key": "minotaur", "name": "Минотавр", "icon": "🐂"},
    {"key": "phoenix", "name": "Феникс", "icon": "🔥"},
    {"key": "hydra", "name": "Гидра", "icon": "🐍"},
    {"key": "lich", "name": "Король-Лич", "icon": "💀"},
]
_K = float(os.getenv("W2_BOSS_SCALE", "1"))  # масштаб здоровья и наград (для тонкой настройки без кода)
# (урон нарастающим итогом, награда PTS, редкость карты)
STAGES = [
    (int(750_000 * _K), int(100_000 * _K), "common"),
    (int(5_000_000 * _K), int(300_000 * _K), "rare"),
    (int(20_000_000 * _K), int(1_000_000 * _K), "rare"),
    (int(100_000_000 * _K), int(3_000_000 * _K), "epic"),
    (int(400_000_000 * _K), int(10_000_000 * _K), "legendary"),
]
DMG_PCT = int(os.getenv("W2_BOSS_DMG_PCT", "30"))  # какая доля ставки идёт в босса, %
WIN_BONUS_PCT = 50  # выигрыш добавляет +50% к урону от этой ставки


def dmg_bet(stake):
    """Урон от самой ставки: 30% суммы."""
    return int(stake) * DMG_PCT // 100


def dmg_win(stake):
    """Добавка за выигрыш: +50% к урону ставки (15% суммы). Для ставки на матч — после расчёта."""
    return int(stake) * DMG_PCT * WIN_BONUS_PCT // 10000


def dmg_round(bet, payout):
    """Урон раунда в игре: 30% ставки, а если раунд выигран — ещё +50% к нему."""
    bet = int(bet)
    return dmg_bet(bet) + (dmg_win(bet) if int(payout) > bet else 0)
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS w2_boss (
        user_id INTEGER NOT NULL, week TEXT NOT NULL, dmg INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, week))""",
]


def boss_for(week):
    try:
        n = int(str(week).split("-W")[1]) + int(str(week).split("-W")[0]) * 53
    except Exception:
        n = 0
    return BOSSES[n % len(BOSSES)]


def stage_of(dmg):
    return sum(1 for need, _, _ in STAGES if dmg >= need)


def add_damage(conn, rows):
    """rows: {(uid, week): урон} — многострочный upsert кусками по 100."""
    items = [(u, w, int(d)) for (u, w), d in rows.items() if d > 0]
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        conn.execute("INSERT INTO w2_boss (user_id, week, dmg) VALUES " + ",".join(["(?,?,?)"] * len(chunk)) +
                     " ON CONFLICT(user_id, week) DO UPDATE SET dmg=dmg+excluded.dmg", [v for it in chunk for v in it])


def damage_map(conn, keys):
    """{(uid, week): урон до начисления} — чтобы понять, какие этапы пройдены этой порцией."""
    out = {}
    by_week = {}
    for u, w in keys:
        by_week.setdefault(w, []).append(u)
    for w, uids in by_week.items():
        for i in range(0, len(uids), 200):
            part = uids[i:i + 200]
            for u, d in all_(conn, f"SELECT user_id, dmg FROM w2_boss WHERE week=? AND user_id IN ({','.join('?' * len(part))})", (w, *part)):
                out[(u, w)] = d
    return out


def _week_state(conn, uid, week, claimed):
    r = one(conn, "SELECT dmg FROM w2_boss WHERE user_id=? AND week=?", (uid, week))
    dmg = int(r[0]) if r else 0
    stages, prev = [], 0
    for i, (need, pts, rar) in enumerate(STAGES, 1):
        st = "claimed" if f"boss:{week}:{i}" in claimed else "ready" if dmg >= need else "locked"
        stages.append({"n": i, "need": need, "from": prev, "reward": pts, "card_rarity": rar, "card_rarity_name": powercards.RARITY[rar]["name"], "status": st})
        prev = need
    return dmg, stages


def state(conn, uid):
    week, pweek = w2base.week_key(), w2base.prev_week_key()
    claimed = w2base.claimed_keys(conn, uid, "boss:")
    dmg, stages = _week_state(conn, uid, week, claimed)
    pdmg, pstages = _week_state(conn, uid, pweek, claimed)
    cur = stage_of(dmg)
    lo = STAGES[cur - 1][0] if cur else 0
    hi = STAGES[cur][0] if cur < len(STAGES) else STAGES[-1][0]
    _, end = w2base.week_bounds()
    return {"week": week, "boss": boss_for(week), "dmg": dmg, "stage": cur, "max_stage": len(STAGES), "defeated": cur >= len(STAGES),
            "hp_left": max(0, hi - dmg), "hp_total": hi - lo, "hp_pct": 0 if cur >= len(STAGES) else round(100 * (hi - dmg) / max(1, hi - lo), 1),
            "stages": stages, "ends_at": end.isoformat(), "ready": sum(1 for s in stages if s["status"] == "ready"),
            "prev": {"week": pweek, "boss": boss_for(pweek), "dmg": pdmg, "stages": [s for s in pstages if s["status"] == "ready"]},
            "rules": f"В босса идёт {DMG_PCT}% от суммы ставки, выигрыш — ещё +50% к этому урону (кэф и множитель не важны)."}


@router.post("/claim")
def claim(request: Request, body: dict = Body(...)):
    user = auth(request)
    uid = int(user["id"])
    week = str(body.get("week") or w2base.week_key())
    n = int(body.get("stage") or 0)
    if week not in (w2base.week_key(), w2base.prev_week_key()):
        raise HTTPException(400, "Награды этой недели уже недоступны")
    if not 1 <= n <= len(STAGES):
        raise HTTPException(400, "Нет такого этапа")
    need, pts, rar = STAGES[n - 1]
    with user_lock(uid), db() as conn:
        touch_user(conn, user)
        r = one(conn, "SELECT dmg FROM w2_boss WHERE user_id=? AND week=?", (uid, week))
        if not r or int(r[0]) < need:
            raise HTTPException(400, f"Этап {n} ещё не пройден")
        if not w2base.claim(conn, uid, f"boss:{week}:{n}"):
            raise HTTPException(400, "Награда уже получена")
        b = boss_for(week)
        bal = core.adjust(conn, uid, pts, "w2_boss", f"{b['icon']} Босс «{b['name']}»: этап {n}", ref=f"boss:{week}:{n}")
        card = powercards.give(conn, uid, powercards.random_type(rar), "boss")
        st = state(conn, uid)
    return {"ok": True, "reward": pts, "card": card, "balance": bal, "state": st,
            "message": f"+{money(pts)} PTS и карта «{card['name']}»"}
