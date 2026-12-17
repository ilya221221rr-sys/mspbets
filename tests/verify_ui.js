// UI-проверка 🛡 проверки аккаунта (web/verify.js) и 🩺 «Здоровья сервера» (web/health.js) — jsdom.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/X.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/X.db NODE_PATH=/tmp/ui/node_modules node tests/verify_ui.js
// Камеру и модель заменяет заглушка: «лицо» поворачивается так, как просит текущий шаг на экране.
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8123';
const DB = process.env.LOCAL_DB || '/tmp/ui/X.db';
const PY = process.env.PY || '/tmp/venv/bin/python';
function initData(id, name) {
  const d = { user: JSON.stringify({ id, first_name: name, username: 'u' + id }), auth_date: String(Math.floor(Date.now() / 1000)) };
  const chk = Object.keys(d).sort().map((k) => `${k}=${d[k]}`).join('\n');
  const sec = crypto.createHmac('sha256', 'WebAppData').update('123456:TESTTOKEN').digest();
  d.hash = crypto.createHmac('sha256', sec).update(chk).digest('hex');
  return new URLSearchParams(d).toString();
}
const asUser = (id, name) => {
  const h = { 'X-Telegram-Init-Data': initData(id, name), 'Content-Type': 'application/json' };
  return {
    get: (u) => fetch(BASE + u, { headers: h }).then((r) => r.json()),
    post: (u, b) => fetch(BASE + u, { method: 'POST', headers: h, body: JSON.stringify(b || {}) }).then(async (r) => ({ status: r.status, body: await r.json() })),
  };
};
const sqlGet = (q) => JSON.parse(execSync(`${PY} -c "import sqlite3,sys,json; c=sqlite3.connect('${DB}'); print(json.dumps(c.execute(sys.argv[1]).fetchall()))" "${q}"`).toString());
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms = 8000) => { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await sleep(100); } return false; };

// 68 точек «лица»: поворот r (0.5 — прямо) и раскрытие рта g
function face(r, g) {
  const p = Array.from({ length: 68 }, () => ({ x: 200, y: 250 }));
  p[0] = { x: 100, y: 220 }; p[16] = { x: 300, y: 220 }; p[30] = { x: 100 + 200 * r, y: 240 };
  p[60] = { x: 170, y: 300 }; p[64] = { x: 230, y: 300 }; p[62] = { x: 200, y: 300 - g }; p[66] = { x: 200, y: 300 + g };
  return p;
}

async function open(uid, name, extra) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdomError: ' + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      let shot = 0;
      w.HTMLCanvasElement.prototype.toDataURL = () => 'data:image/jpeg;base64,' + Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(3000, ++shot)]).toString('base64');
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
      if (extra) extra(w);
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push('window.error: ' + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push('unhandled: ' + (e.reason && e.reason.message)));
  await sleep(3000);
  return w;
}

(async () => {
  const P = 7501, adminApi = asUser(1, 'Админ'), pApi = asUser(P, 'Игрок');
  await pApi.get('/api/me'); await adminApi.get('/api/me');
  await asUser(7502, 'Другой').get('/api/me');
  const a = await adminApi.post('/api/v2/verify/admin/assign', { target: String(P), note: 'тест UI' });
  check('проверка назначена через API', a.status === 200, JSON.stringify(a.body));

  // ---------------------------------------------------------------- математика
  console.log('\n== математика поворота (web/verify.js)');
  let w = await open(P, 'Игрок', (w) => {
    // заглушки камеры и модели
    w.__pose = 'auto'; w.__camOk = false;
    Object.defineProperty(w.HTMLMediaElement.prototype, 'videoWidth', { get: () => 640 });
    Object.defineProperty(w.HTMLMediaElement.prototype, 'videoHeight', { get: () => 480 });
    w.HTMLMediaElement.prototype.play = () => Promise.resolve();
    Object.defineProperty(w.navigator, 'mediaDevices', { value: { getUserMedia: async () => { if (!w.__camOk) throw new Error('NotAllowedError'); return { getTracks: () => [{ stop() { w.__stopped = (w.__stopped || 0) + 1; } }] }; } } });
    w.faceapi = {
      tf: { ready: async () => {}, getBackend: () => 'stub' },
      nets: { tinyFaceDetector: { loadFromUri: async () => {} }, faceLandmark68TinyNet: { loadFromUri: async () => {} } },
      TinyFaceDetectorOptions: function (o) { this.o = o; },
      detectAllFaces: () => ({ withFaceLandmarks: async () => {
        const txt = (w.document.getElementById('vfy-step') || {}).textContent || '';
        if (w.__pose === 'none') return [];
        const one = (p) => ({ detection: { box: { width: 260 } }, landmarks: { positions: p } });
        if (w.__pose === 'two') return [one(face(0.5, 1)), one(face(0.5, 1))];
        const p = /прямо/.test(txt) ? face(0.5, 1) : /влево/.test(txt) ? face(0.78, 1) : /вправо/.test(txt) ? face(0.22, 1) : /рот/.test(txt) ? face(0.5, 16) : face(0.5, 1);
        return [one(p)];
      } }),
    };
  });
  const d = w.document, M = w.MSP, V = w.MSPVerify;
  const $ = (id) => d.getElementById(id), $$ = (s) => [...d.querySelectorAll(s)];
  check('прямо → center', V.judge('center', face(0.5, 1)) && !V.judge('left', face(0.5, 1)) && !V.judge('right', face(0.5, 1)));
  check('голова влево (нос правее по кадру) → left', V.judge('left', face(0.75, 1)) && !V.judge('right', face(0.75, 1)));
  check('вправо → right', V.judge('right', face(0.25, 1)) && !V.judge('left', face(0.25, 1)));
  check('рот открыт → mouth, закрыт — нет', V.judge('mouth', face(0.5, 15)) && !V.judge('mouth', face(0.5, 1)) && !V.judge('center', face(0.5, 15)));

  console.log('\n== игрок на проверке');
  check('баннер «Нужна проверка аккаунта»', await until(() => !$('vfy-bar').classList.contains('hidden')), $('vfy-bar').className);
  check('камера и модель не грузятся заранее', !$$('script[src*="face-api"]').length);
  // ставка → 403 → окно само
  await M.showTab('games'); await sleep(300);
  const r = await w.fetch('/api/v2/games/coin', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Init-Data': initData(P, 'Игрок') }, body: JSON.stringify({ bet: 10, side: 'heads' }) });
  check('ставка → 403', r.status === 403);
  check('окно проверки открылось само', await until(() => !$('vfy').classList.contains('hidden') && /Проверка аккаунта/.test($('vfy').textContent)));
  check('причина: «Проверку назначил администратор»', /назначил администратор/.test($('vfy').textContent), $('vfy').textContent.slice(0, 200));
  check('«Начать» выключена без согласия', $('vfy-go').disabled);
  const agree = $('vfy-agree'); agree.checked = true; agree.dispatchEvent(new w.Event('change', { bubbles: true }));
  check('после галочки — включена', !$('vfy-go').disabled);
  check('в согласии — 7 дней и ссылка на политику', /7 дней/.test($('vfy').textContent) && !!$$('#vfy a[href="/privacy"]').length);

  // камера запрещена
  $('vfy-go').click();
  check('нет доступа к камере → понятное сообщение', await until(() => /разрешите доступ к камере/i.test($('vfy').textContent)), $('vfy').textContent.slice(0, 160));
  check('кнопка «Попробовать снова»', !!$$('#vfy [data-action="vfy-go"]').length);

  // двое в кадре и нет лица
  w.__camOk = true; w.__pose = 'two';
  $$('#vfy [data-action="vfy-go"]')[0].click();
  check('двое в кадре → подсказка', await until(() => /один человек/.test(($('vfy-hint') || {}).textContent || '')));
  w.__pose = 'none';
  check('нет лица → подсказка про свет', await until(() => /Лицо не найдено/.test(($('vfy-hint') || {}).textContent || '')));
  check('шаг 1 — «Смотрите прямо»', /прямо/.test($('vfy-step').textContent) && $$('#vfy-dots i').length === 4);
  $$('#vfy [data-action="vfy-close"]')[0].click(); await sleep(400);
  check('«Отмена» закрывает окно и гасит камеру', $('vfy').classList.contains('hidden') && w.__stopped >= 1);

  // полный проход
  w.__pose = 'auto';
  M.actions['vfy-open'](); await until(() => !!$('vfy-agree'));
  $('vfy-agree').checked = true; $('vfy-agree').dispatchEvent(new w.Event('change', { bubbles: true }));
  $('vfy-go').click();
  check('все шаги пройдены → «Проверка пройдена»', await until(() => /Проверка пройдена/.test($('vfy').textContent), 20000), $('vfy').textContent.slice(0, 160));
  check('баннер скрыт', $('vfy-bar').classList.contains('hidden'));
  const row = sqlGet(`SELECT status, how, length(frames) FROM verifications WHERE user_id=${P} ORDER BY id DESC LIMIT 1`)[0];
  check('в базе: passed / auto / кадры сохранены', row && row[0] === 'passed' && row[1] === 'auto' && row[2] > 10000, JSON.stringify(row));
  const r2 = await w.fetch('/api/v2/games/coin', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Init-Data': initData(P, 'Игрок') }, body: JSON.stringify({ bet: 10, side: 'heads' }) });
  check('ставки снова работают', r2.status === 200);
  $$('#vfy [data-action="vfy-close"]')[0].click(); await sleep(200);
  check('окно закрывается', $('vfy').classList.contains('hidden'));
  check('админский блок игроку не мешает (данные не грузит)', !$('vfa-list').innerHTML);
  w.close();

  // ---------------------------------------------------------------- админ
  console.log('\n== админка: 🛡 Верификации');
  await adminApi.post('/api/v2/verify/admin/assign', { target: '7502', note: 'для списка' });
  w = await open(1, 'Админ');
  const D = w.document, MM = w.MSP, $a = (id) => D.getElementById(id), $$a = (s) => [...D.querySelectorAll(s)];
  await MM.loadMe(); await MM.showTab('admin'); await sleep(400);
  const acc = $a('vfa-acc');
  check('блок «🛡 Верификации» в админке', !!acc && /Верификации/.test(acc.querySelector('summary').textContent));
  acc.open = true; acc.dispatchEvent(new w.Event('toggle'));
  check('активные: игрок 7502 и счётчик', await until(() => /ID 7502/.test($a('vfa-list').textContent)) && /1/.test($a('vfa-count').textContent), $a('vfa-list').textContent.slice(0, 200));
  check('настройки: 100 000 000 и ×4', $a('vfa-win_min').value === '100000000' && $a('vfa-win_mult').value === '4' && $a('vfa-auto').checked);
  $$a('[data-action="vfa-tab"][data-v="all"]')[0].click();
  check('вкладка «Все»: прошедший сам 7501 с кадрами', await until(() => /прошёл сам/.test($a('vfa-list').textContent) && !!$$a('[data-action="vfa-frames"]').length));
  $$a('[data-action="vfa-frames"]')[0].click();
  check('кадры: 4 картинки', await until(() => $$a('.vfa-frames img').length === 4), $$a('.vfa-frames img').length);
  $$a('[data-action="vfa-tab"][data-v="active"]')[0].click(); await until(() => /ID 7502/.test($a('vfa-list').textContent));
  $$a('[data-action="vfa-off"]')[0].click();
  check('«Снять» — список пуст', await until(() => /Активных проверок нет/.test($a('vfa-list').textContent)));
  $a('vfa-target').value = '@u7502'; $a('vfa-note').value = 'вручную';
  $$a('[data-action="vfa-assign"]')[0].click();
  check('«Назначить» по @username', await until(() => /ID 7502/.test($a('vfa-list').textContent) && /вручную/.test($a('vfa-list').textContent)));
  $a('vfa-win_min').value = '250000000'; $$a('[data-action="vfa-save"]')[0].click();
  check('настройки сохраняются', await until(() => sqlGet("SELECT value FROM plus_meta WHERE key='verify_cfg'").length && JSON.parse(sqlGet("SELECT value FROM plus_meta WHERE key='verify_cfg'")[0][0]).win_min === 250000000));

  console.log('\n== крупная выдача баллов');
  const b0 = sqlGet('SELECT balance FROM users WHERE user_id=7501')[0][0];
  $a('admin-target').value = '7501'; $a('admin-points-amount').value = '1000'; $a('admin-points-action').value = 'add';
  $a('admin-points-form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await sleep(1200);
  check('мелкая выдача — без окна выбора, как раньше', $a('vfy').classList.contains('hidden') && sqlGet('SELECT balance FROM users WHERE user_id=7501')[0][0] === b0 + 1000);
  $a('admin-target').value = '7501'; $a('admin-points-amount').value = '300000000'; $a('admin-points-action').value = 'add';
  $a('admin-points-form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  check('от 100M — окно выбора с 3 кнопками', await until(() => !$a('vfy').classList.contains('hidden') && $$a('#vfy [data-c]').length === 3), $a('vfy').textContent.slice(0, 120));
  check('в окне сумма и игрок', /300\s000\s000/.test($a('vfy').textContent) && /7501/.test($a('vfy').textContent));
  $$a('#vfy [data-c="verify"]')[0].click();
  check('«Выдать и поставить проверку»: баллы + проверка', await until(() => sqlGet('SELECT balance FROM users WHERE user_id=7501')[0][0] === b0 + 1000 + 300000000
    && sqlGet("SELECT reason FROM verifications WHERE user_id=7501 AND status='pending'").length));
  $a('admin-target').value = '7502'; $a('admin-points-amount').value = '200000000'; $a('admin-points-action').value = 'add';
  $a('admin-points-form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => $$a('#vfy [data-c]').length === 3);
  $$a('#vfy [data-c=""]')[0].click(); await sleep(800);
  check('«Отмена» — ничего не начислено', sqlGet('SELECT balance FROM users WHERE user_id=7502')[0][0] < 200000000);

  console.log('\n== 🩺 здоровье сервера');
  const h = $a('hl-acc');
  check('блок «🩺 Здоровье сервера»', !!h);
  h.open = true; h.dispatchEvent(new w.Event('toggle'));
  check('память и лимит 512', await until(() => /Память/.test($a('hlt-out').textContent) && /из 512/.test($a('hlt-out').textContent)), $a('hlt-out').textContent.slice(0, 200));
  check('🐢 База: счётчики BUSY и транзакций', /BUSY за час/.test($a('hlt-out').textContent) && /транзакций/.test($a('hlt-out').textContent));
  check('бейдж в заголовке', /МБ/.test($a('hlt-badge').textContent));
  $$a('[data-action="hlt-trim"]')[0].click();
  check('«Освободить память» отвечает', await until(() => /освобождено/.test(D.body.textContent)));
  h.open = false; h.dispatchEvent(new w.Event('toggle'));
  w.close();

  const real = errors.filter((e) => !/Could not load (link|script|img)|Not implemented: HTMLMediaElement|navigation/.test(e));
  check('без ошибок JS', !real.length, real.slice(0, 5).join('\n'));
  console.log(`\nИТОГО: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.log('CRASH', e); process.exit(1); });
