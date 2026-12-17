"""
extras/removed.py — удалённые игры: Plinko, Кено «Снежинки», Пенальти.

  * REMOVED — ключи игр в журнале (game_rounds / w2_mastery). Названия остаются в w2base.GAMES, чтобы старые раунды
    в истории и журнале подписывались как раньше; в «Мастерстве» удалённая игра видна, только пока у игрока есть
    незабранные награды за её уровни (заработанное не пропадает).
  * cleanup() — при запуске (из wave1.init): незаконченные серии «Пенальти» (ставка уже списана) возвращаются
    игроку — ставка или текущая сумма выкупа, если она больше, — и таблица penalty_games удаляется.
    Повторный запуск ничего не делает (таблицы уже нет). Ошибка не роняет запуск.
"""
import json
import logging
import math

from . import core
from .core import money

log = logging.getLogger("mspbets.removed")

REMOVED = frozenset({"plinko", "keno", "penalty"})
_PEN_P = {"normal": 2 / 3, "star": 1 / 2}   # шанс гола в «Пенальти» (как было в extras/penalty.py)


def _pen_refund(bet, mode, level, shots):
    """Сколько вернуть за незаконченную серию: не меньше ставки; в режиме удара — сумма выкупа после голов, если больше."""
    if mode == "striker" and shots and level in _PEN_P:
        mult = math.floor(0.97 / _PEN_P[level] ** len(shots) * 100) / 100
        return max(int(bet), core.pay(bet, mult))
    return int(bet)


def cleanup():
    try:
        with core.db() as conn:
            if not core.one(conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='penalty_games'"):
                return 0
            rows = core.all_(conn, "SELECT user_id, bet, mode, level, shots FROM penalty_games")
            notes = []
            for uid, bet, mode, level, shots in rows:
                try:
                    sh = json.loads(shots or "[]")
                except Exception:
                    sh = []
                amount = _pen_refund(bet, mode, level, sh)
                core.adjust(conn, uid, amount, "refund", "Возврат: игра «Пенальти» удалена", ref="penalty")
                notes.append((uid, f"⚽ Игра «Пенальти» удалена из MSPBETS. За незаконченную серию возвращено <b>{money(amount)} PTS</b>."))
            conn.execute("DROP TABLE IF EXISTS penalty_games")
            core.notify_many(conn, notes)
        if rows:
            log.info("Пенальти удалены, возвращено серий: %s", len(rows))
        return len(rows)
    except Exception as e:      # не роняем запуск — повторим при следующем
        log.warning("removed.cleanup: %s", e)
        return 0
