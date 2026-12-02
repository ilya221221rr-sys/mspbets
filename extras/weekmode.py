"""
extras/weekmode.py — «Режим недели»: каждую неделю особые правила одной части приложения.

Режимы идут по кругу (номер недели по Москве % 7), админ может выбрать режим текущей недели сам
(plus_meta «w2_mode:<неделя>»). Сами бонусы начисляет фоновая сверка wave2.tick по журналу —
код игр и расчёт ставок не меняются:
  * tower    — +25% к чистому выигрышу в Башне, мастерство Башни ×2;
  * express  — +25% к чистому выигрышу экспрессов (старых и «Экспресс+»);
  * draw     — угаданная ничья (одинар на X) — +50% к чистому выигрышу;
  * mastery  — опыт мастерства во всех играх ×2;
  * boss     — урон по боссу недели ×2;
  * cards    — карты усилений выпадают в 2 раза чаще, бесплатных карт дня — 2;
  * cashback — 5% от проигрыша каждого раунда в играх возвращается сразу.
"""
import os

from . import w2base

MODES = [
    {"key": "tower", "name": "Неделя Башни", "icon": "🗼", "text": "+25% к чистому выигрышу в Башне и двойной опыт мастерства Башни"},
    {"key": "express", "name": "Неделя экспрессов", "icon": "🔥", "text": "+25% к чистому выигрышу экспрессов — обычных и «Экспресс+»"},
    {"key": "draw", "name": "Неделя ничьих", "icon": "🤝", "text": "Угаданная ничья (ставка на X) — +50% к чистому выигрышу"},
    {"key": "mastery", "name": "Неделя мастеров", "icon": "🎓", "text": "Опыт мастерства во всех играх ×2"},
    {"key": "boss", "name": "Неделя охоты", "icon": "👹", "text": "Урон по боссу недели ×2"},
    {"key": "cards", "name": "Неделя карт", "icon": "🃏", "text": "Карты усилений выпадают в 2 раза чаще, бесплатных карт дня — 2"},
    {"key": "cashback", "name": "Неделя возврата", "icon": "💸", "text": "5% от проигрыша каждого раунда в играх возвращается сразу"},
]
MODE = {m["key"]: m for m in MODES}

TOWER_PCT = 25
EXPRESS_PCT = 25
DRAW_PCT = 50
CASHBACK_PCT = 5
BONUS_CAP = int(os.getenv("W2_WEEK_BONUS_CAP", "5000000"))  # не больше 5 млн за одну ставку/раунд


def key_for(conn, meta_get, week=None):
    week = week or w2base.week_key()
    forced = os.getenv("W2_MODE", "")
    if forced in MODE:
        return forced
    k = meta_get(conn, f"w2_mode:{week}")
    if k in MODE:
        return k
    return MODES[w2base.week_num() % len(MODES)]["key"]


def info(conn, meta_get):
    k = key_for(conn, meta_get)
    _, end = w2base.week_bounds()
    return {**MODE[k], "ends_at": end.isoformat(), "week": w2base.week_key()}


def bonus(pct, profit):
    return max(0, min(BONUS_CAP, int(profit) * pct // 100))
