# MSPBETS — нативное Android-приложение

Нативный клиент mspbets на Kotlin. Вход через Telegram (флоу `extras/webauth.py` — без домена и
BotFather: приложение просит ссылку `t.me/<бот>?start=login_<код>`, пользователь подтверждает
в боте, приложение получает токен `web1.<токен>` и использует его в заголовке
`X-Telegram-Init-Data` для всех API-запросов).

**Полный дубль сайта**: все разделы веб-сайта mspbets перенесены в нативное приложение.

## Экраны

**Основная навигация (нижняя):**

- **Вход** — Telegram-подтверждение, токен хранится локально.
- **Матчи** — лента `/api/events` (П1/Ничья/П2, кэфы, время, лига). Клик → детали матча.
- **Детали матча** — выбор исхода, ввод суммы, расчёт выигрыша (`/api/calc-win`), ставку
  (`/api/predict`), добавление в экспресс, доп. рынки (`/api/v2/markets`).
- **Экспресс** — набор из ≥2 событий, общий кф, ставку (`/api/express`), экспресс+ (`/api/v2/mexpress`).
- **History** — ординары/экспрессы/live-ставки (`/api/history`) со статусом и выкупом
  (`/api/cashout/offer` + `/api/cashout`).
- **Профиль** — баланс и имя (`/api/me`), рейтинг (`/api/rating`), вход в соцфункции, выход.

**Игры (раздел «Игры»):**

- **Краш** — краш-игра с long-poll (`/api/v2/crash/*`), авто-вывод.
- **Блэкджек** — сдача/остановка/удвоение (`/api/v2/games/blackjack/*`).
- **Кейсы** — открытие, инвентарь, апгрейды, коллекции (`/api/v2/cases`, `/api/v2/inventory`,
  `/api/v2/upgrade`, `/api/v2/collections`).
- **Башня** — 9 этажей, выбор ячейки (`/api/v2/tower/*`).
- **Нарды** — игра на двоих (`/api/v2/nards/*`).
- **Рулетка** — ставки и спин (`/api/v2/roulette/*`).
- **Hi-Lo** — «выше/ниже» с нарастающим множителем (`/api/v2/ng/hilo/*`).
- **Мины** — открытие клеток (`/api/v2/mines/*`).
- **Монета / Кубик / Колесо** — быстрые мини-игры (`/api/v2/games/*`).
- **Подарки** — коробки с множителями (`/api/v2/ng/gifts/*`).

**Live (раздел «Live»):**

- **Dota 2 Live** — список live-матчей, детали, ставки (`/api/v2/dotalive/*`).
- **CS2 Live** — live-матчи и ставки (`/api/v2/cslive/*`).
- **ES-рынки** — доп. рынки киберспорта (`/api/v2/esm/*`).

**Социальность (раздел «Профиль» → Социальность):**

- Квесты, достижения, реферал, турниры, фида (`/api/v2/quests`, `/api/v2/achievements`,
  `/api/v2/referral`, `/api/v2/tournaments`, `/api/v2/social/feed`).
- **Пополнение** — бонусы за пополнение (`/api/v2/deposit`).
- **Фрибеты** (`/api/v2/freebets`), **Сезонный пасс** (`/api/v2/pass`), **Дуэли** (`/api/v2/duels`),
  **Ежедневное колесо** (`/api/v2/dailywheel`), **Джекпот** (`/api/v2/jackpot`), **Обновления**
  (`/api/v2/updates`).

**Поддержка (раздел «Чат»):**

- Чат с AI/оператором (`/api/v2/support/thread`, `/api/v2/support/send`, `/api/v2/support/human`).

## Сборка

В Android Studio: открыть папку `android/` и нажать Run. Или командной строкой:

```bash
cd android
./gradlew assembleRelease -PAPI_BASE="https://mspbets-1.onrender.com"
# APK: app/build/outputs/apk/release/app-release.apk
```

`API_BASE` — адрес сервера mspbets (по умолчанию `https://mspbets-1.onrender.com`).

Автоматическая сборка: workflow `.github/workflows/android-build.yml` — на push в `main`
(при изменениях в `android/**`) собирает релиз-APK и выкладывает артефакт.

## API

То же, что и сайт: `/api/me`, `/api/events`, `/api/predict`, `/api/express`,
`/api/history`, `/api/cashout/*`, `/api/rating`, `/api/v2/web/tg/start|poll`, плюс все
модули игр, live-ставок, соцфункций и поддержки — см. `app/src/main/java/com/mspbets/app/api/Api.kt`.
