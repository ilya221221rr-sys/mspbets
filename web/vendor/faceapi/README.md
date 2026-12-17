# face-api (vendored)

`@vladmandic/face-api` 1.7.15, MIT (см. LICENSE) — https://github.com/vladmandic/face-api

Лежит у нас, а не на CDN: CDN в РФ часто недоступны. Загружается только на экране «🛡 Проверка аккаунта» (web/verify.js).

* `face-api.js` — dist/face-api.js (включает TensorFlow.js);
* `models/` — tiny_face_detector (~190 КБ) и face_landmark_68_tiny (~75 КБ).

Модели работают на телефоне игрока; сервер лица не анализирует.
