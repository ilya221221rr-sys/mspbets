# MSPBETS — нативное Android-приложение

Нативный клиент mspbets на Kotlin. Вход через Telegram (флоу `extras/webauth.py` — без домена и
BotFather: приложение просит ссылку `t.me/<бот>?start=login_<код>`, пользователь подтверждает
в боте, приложение получает токен `web1.<токен>` и использует его в заголовке
`X-Telegram-Init-Data` для всех API-запросов).

## Экраны

- **Вход** — Telegram-подтверждение, токен хранится локально.
- **Матчи** — лента `/api/events` (П1/Ничья/П2, кэфы, время, лига). Клик → детали матча.
- **Детали матча** — выбор исхода, ввод суммы, расчёт выигрыша (`/api/calc-win`), ставку
  (`/api/predict`), добавление в экспресс.
- **Экспресс** — набор из ≥2 событий, общий кф, ставку (`/api/express`).
- **История** — ординары/экспрессы/live-ставки (`/api/history`) со статусом и выкупом
  (`/api/cashout/offer` + `/api/cashout`).
- **Профиль** — баланс и имя (`/api/me`), рейтинг (`/api/rating`), выход.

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
`/api/history`, `/api/cashout/*`, `/api/rating`, `/api/v2/web/tg/start|poll`.
