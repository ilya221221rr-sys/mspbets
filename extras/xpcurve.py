"""
extras/xpcurve.py — разовый переход на новую (крутую) кривую опыта с сохранением уровней.

Было: уровень n стоил 100·(n−1)² XP. Стало (extras/core.py): 100·(n−1)³ XP.
Чтобы никто не потерял уровень, ранг и VIP, опыт каждого игрока пересчитывается один раз:
уровень остаётся тем же, прогресс внутри уровня — в той же доле (например, «половина до следующего»).
Дальше качаться дольше.

Безопасно для Turso и повторного запуска:
  * сначала одно чтение, потом короткие транзакции по CHUNK игроков (2 запроса в каждой);
  * опыт меняется прибавкой (xp = xp + delta), а не перезаписью — параллельные ставки не теряются;
  * обработанные игроки помечаются в xp_curve_done в той же транзакции, что и прибавка
    (падение посередине — продолжим с того же места, без двойного начисления);
  * по окончании ставится флаг plus_meta.xp_curve_v2 — больше миграция не запускается.
"""
import logging
import math

from . import core
from .core import all_, db, now_iso

log = logging.getLogger("mspbets.xpcurve")

FLAG = "xp_curve_v2"
CHUNK = 200
SCHEMA = ["CREATE TABLE IF NOT EXISTS xp_curve_done (user_id INTEGER PRIMARY KEY, old_xp INTEGER NOT NULL, new_xp INTEGER NOT NULL, created_at TEXT NOT NULL)"]


def old_level(xp):
    return math.isqrt(max(0, int(xp)) // 100) + 1


def convert(xp):
    """Опыт по новой кривой с тем же уровнем и той же долей прогресса внутри уровня."""
    xp = max(0, int(xp))
    lvl = old_level(xp)
    lo, hi = 100 * (lvl - 1) ** 2, 100 * lvl ** 2
    frac = (xp - lo) / (hi - lo)
    nlo, nhi = core.xp_for_level(lvl), core.xp_for_level(lvl + 1)
    new = nlo + int(frac * (nhi - nlo))
    return max(xp, min(new, nhi - 1))


def migrate(meta_get, meta_set):
    """Возвращает число пересчитанных игроков (0, если миграция уже была)."""
    with db() as conn:  # только чтения
        if meta_get(conn, FLAG):
            return 0
        rows = all_(conn, "SELECT p.user_id, p.xp FROM profiles p LEFT JOIN xp_curve_done d ON d.user_id=p.user_id WHERE d.user_id IS NULL")
    todo = [(int(u), int(x or 0), convert(x or 0)) for u, x in rows]
    for i in range(0, len(todo), CHUNK):
        part = todo[i:i + CHUNK]
        now = now_iso()
        with db() as conn:
            moved = [(u, new - old) for u, old, new in part if new != old]
            if moved:
                case = " ".join("WHEN ? THEN ?" for _ in moved)
                conn.execute(f"UPDATE profiles SET xp = xp + CASE user_id {case} ELSE 0 END WHERE user_id IN ({','.join('?' * len(moved))})",
                             [x for u, d in moved for x in (u, d)] + [u for u, _ in moved])
            conn.execute("INSERT OR IGNORE INTO xp_curve_done (user_id, old_xp, new_xp, created_at) VALUES "
                         + ",".join(["(?,?,?,?)"] * len(part)), [x for u, old, new in part for x in (u, old, new, now)])
    with db() as conn:
        meta_set(conn, FLAG, now_iso())
    if todo:
        log.info("Кривая опыта: уровни сохранены, пересчитано игроков: %s", len(todo))
    return len(todo)
