// UI-проверка входа на САЙТЕ (web/webauth.js) в jsdom: обычный браузер (без Telegram) и Mini App.
// Запуск: LOCAL_DB=/tmp/ui/D.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/D.db NODE_PATH=/tmp/ui/node_modules node tests/webauth_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const BASE = 'http://127.0.0.1:8123';
const KEY = 'msp_web_token';
function initData(id, name) {
  const d = { user: JSON.stringify({ id, first_name: name, username: 'u' + id }), auth_date: String(Math.floor(Date.now() / 1000)) };
  const chk = Object.keys(d).sort().map((k) => `${k}=${d[k]}`).join('\n');
  const sec = crypto.createHmac('sha256', 'WebAppData').update('123456:TESTTOKEN').digest();
  d.hash = crypto.createHmac('sha256', sec).update(chk).digest('hex');
  return new URLSearchParams(d).toString();
}
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let HTML;

async function open({ tgInit = '', token = null, mock = null, url = '/', noTg = false, proxy = false, ua = '', session = null } = {}) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image)|steamstatic|telegram\.org|navigation to another Document/.test(m)) errors.push('jsdomError: ' + m); });
  const log = [];
  const dom = new JSDOM(HTML, {
    url: BASE + url, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__opened = [];
      w.fetch = (u, o = {}) => {
        const s = String(u);
        const hdr = o.headers && (o.headers.get ? o.headers.get('X-Telegram-Init-Data') : o.headers['X-Telegram-Init-Data']);
        log.push({ url: s, hdr: hdr || '', method: o.method || 'GET', t: Date.now() });
        if (mock) { const m = mock(s, o); if (m) return m; }
        return fetch(new URL(s, BASE), o);
      };
      w.__log = log;
      if (token) w.localStorage.setItem(KEY, token);
      w.__events = [];
      if (ua) Object.defineProperty(w.navigator, 'userAgent', { get: () => ua });
      if (proxy) w.TelegramWebviewProxy = { postEvent: (t, d) => w.__events.push([t, d]) };
      if (session) for (const [k, v] of Object.entries(session)) w.sessionStorage.setItem(k, v);
      if (!noTg) w.Telegram = { WebApp: { initData: tgInit, initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {},
        HapticFeedback: { impactOccurred() {}, notificationOccurred() {} },
        openLink(u) { w.__navigated = u; }, openTelegramLink(u) { w.__navigated = u; } } };
      w.open = (u) => { w.__opened.push(u); return null; };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push('window.error: ' + e.message));
  w.addEventListener('unhandledrejection', (e) => { const m = e.reason && e.reason.message; if (!/Сессия|Откройте/.test(m || '')) errors.push('unhandled: ' + m); });
  await sleep(2500);
  return w;
}
const fill = (w, form, vals) => { for (const [k, v] of Object.entries(vals)) form.querySelector(`[name="${k}"]`).value = v; };
const submit = (w, form) => form.dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
const visible = (el) => el && !el.classList.contains('hidden');

(async () => {
  HTML = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const mail = `ui${Date.now()}@mail.ru`;

  console.log('\n== Сайт: первый заход');
  let w = await open(), d = w.document;
  check('экран входа показан', visible(d.getElementById('wa')) && /Войти через Telegram/.test(d.getElementById('wa').textContent));
  check('класс web на <html>', d.documentElement.classList.contains('web'));
  check('ссылка на бота готова (login_…)', /^https:\/\/t\.me\/\w+\?start=login_[A-Za-z0-9]+$/.test(d.getElementById('wa-tg').href), d.getElementById('wa-tg').href);
  check('запросы приложения ждут входа (не отправлены, нет «Откройте через Telegram»)', !w.__log.some((l) => /\/api\/(v2\/me|events)/.test(l.url)) && !/Откройте через Telegram/.test(d.body.textContent), w.__log.map((l) => l.url).join(' '));
  check('предупреждение о виртуальных PTS', /виртуальные/.test(d.getElementById('wa').textContent));
  check('под входом ссылки на соглашение, политику, «О проекте», правила', ['/terms', '/privacy', '/about', '/rules'].every((u) => d.querySelector(`#wa .wa-docs a[href="${u}"]`)) && /не букмекер/.test(d.querySelector('#wa .wa-docs').textContent));

  // неверный вход
  let f = d.getElementById('wa-form');
  fill(w, f, { email: mail, password: 'неверный-пароль' }); submit(w, f); await sleep(800);
  check('неверный пароль → понятная ошибка', /Неверная почта или пароль/.test(d.getElementById('wa-err').textContent), d.getElementById('wa-err').textContent);

  // регистрация
  d.querySelector('[data-wa-tab="reg"]').click(); await sleep(50);
  f = d.getElementById('wa-form');
  check('вкладка «Регистрация»: имя, почта, пароль ×2', ['name', 'email', 'password', 'password2'].every((n) => f.querySelector(`[name="${n}"]`)));
  fill(w, f, { name: 'Сайтовый', email: mail, password: 'пароль-сайт-1', password2: 'пароль-другой' }); submit(w, f); await sleep(300);
  check('пароли не совпадают → ошибка', /не совпадают/.test(d.getElementById('wa-err').textContent));
  fill(w, f, { password2: 'пароль-сайт-1' }); submit(w, f); await sleep(2500);
  check('после регистрации экран входа скрыт', !visible(d.getElementById('wa')));
  const tok = w.localStorage.getItem(KEY);
  check('токен сохранён', tok && tok.split('.').length === 2);
  check('приложение загрузилось: «Привет, Сайтовый»', /Сайтовый/.test(d.getElementById('hero-name').textContent), d.getElementById('hero-name').textContent);
  check('запросы идут с заголовком web1.<токен>', w.__log.some((l) => /\/api\/v2\/me/.test(l.url) && l.hdr === 'web1.' + tok));
  await w.MSP.showTab('profile'); await sleep(1200);
  let acc = d.getElementById('wa-acc');
  check('профиль: блок «Аккаунт» — вход «Почта», почта, «Выйти», «Имя»', acc && /Почта/.test(acc.textContent) && acc.textContent.includes(mail)
    && acc.querySelector('[data-action="wa-logout"]') && acc.querySelector('[data-action="wa-name"]'), acc && acc.textContent);
  acc.querySelector('[data-action="wa-name"]').click(); await sleep(200);
  d.querySelector('#dialog-fields input').value = 'Новое Имя'; d.getElementById('dialog-ok').click(); await sleep(1500);
  check('смена имени → «Привет, Новое Имя»', /Новое Имя/.test(d.getElementById('hero-name').textContent), d.getElementById('hero-name').textContent);
  const tok2 = w.localStorage.getItem(KEY);
  w.close();

  console.log('\n== Сайт: повторный заход с сохранённым токеном');
  w = await open({ token: tok2 }); d = w.document;
  check('экрана входа нет', !d.getElementById('wa') || !visible(d.getElementById('wa')));
  check('сразу в приложении', /Новое Имя/.test(d.getElementById('hero-name').textContent));
  // бездействие: фоновые GET на паузе
  const realNow = Date.now.bind(Date);
  w.Date.now = () => realNow() + 11 * 60 * 1000;
  const before = w.__log.length;
  let done = false;
  w.fetch('/api/v2/me').then(() => { done = true; });
  w.fetch('/api/v2/me');
  await sleep(500);
  check('бездействие 10+ мин: GET не уходит, кнопка «на паузе»', !done && visible(d.getElementById('wa-pause')) && /паузе/.test(d.getElementById('wa-pause').textContent));
  d.getElementById('wa-pause').click(); await sleep(800);
  const sent = w.__log.slice(before).filter((l) => /\/api\/v2\/me/.test(l.url));
  check('клик → запрос ушёл, пауза скрыта; одинаковые склеены в один', done && !visible(d.getElementById('wa-pause')) && sent.length === 1, sent.length);
  // выход
  await w.MSP.showTab('profile'); await sleep(1200);
  d.querySelector('[data-action="wa-logout"]').click(); await sleep(100);
  check('«Выйти» стирает токен', !w.localStorage.getItem(KEY));
  w.close();

  console.log('\n== Сайт: просроченная / поддельная сессия');
  w = await open({ token: tok }); d = w.document;   // смена имени не меняет версию сессий — tok ещё валиден
  check('токен до смены имени ещё действует (имя берётся из базы)', !visible(d.getElementById('wa')) && /Новое Имя/.test(d.getElementById('hero-name').textContent), d.getElementById('hero-name').textContent);
  w.close();
  const forged = (() => { const [b] = tok.split('.'); return b + '.AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'; })();
  w = await open({ token: forged }); d = w.document; await sleep(500);
  check('поддельный токен → экран входа «Сессия закончилась»', visible(d.getElementById('wa')) && /Сессия закончилась/.test(d.getElementById('wa').textContent));
  check('…и токен стёрт', !w.localStorage.getItem(KEY));
  // вход по почте после этого
  f = d.getElementById('wa-form');
  fill(w, f, { email: mail.toUpperCase(), password: 'пароль-сайт-1' }); submit(w, f); await sleep(3000);
  check('вход по почте (регистр не важен) → снова в приложении', w.localStorage.getItem(KEY) && (!d.getElementById('wa') || !visible(d.getElementById('wa'))));
  w.close();

  console.log('\n== Сайт: «Войти через Telegram» (подтверждение в боте имитируем ответом poll)');
  const goodTok = 'web1.' + tok2;
  let polls = 0;
  w = await open({ mock: (u) => (/tg\/poll/.test(u) ? (++polls < 2 ? Promise.resolve(new Response('{"status":"pending"}', { status: 200 }))
    : Promise.resolve(new Response(JSON.stringify({ status: 'ok', ok: true, token: goodTok, user: { id: 1, name: 'x' } }), { status: 200 }))) : null) });
  d = w.document;
  const a = d.getElementById('wa-tg');
  a.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  await sleep(300);
  check('после клика — подсказка «нажмите Да, войти» в боте', visible(d.getElementById('wa-wait')) && /Да, войти/.test(d.getElementById('wa-wait').textContent));
  await sleep(4800);
  check('poll каждые 2 с → ok → вошли', polls >= 2 && !visible(d.getElementById('wa')) && w.localStorage.getItem(KEY) === tok2, polls);
  w.close();
  polls = 0;
  w = await open({ mock: (u) => (/tg\/poll/.test(u) ? Promise.resolve(new Response('{"status":"denied"}', { status: 200 })) : null) });
  d = w.document;
  d.getElementById('wa-tg').dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  await sleep(2600);
  check('«Это не я» в боте → «Вход отменён», ссылка обновлена', /Вход отменён/.test(d.getElementById('wa-err').textContent) && visible(d.getElementById('wa')));
  // забыли пароль
  d.querySelector('[data-wa-tab="reset"]').click(); await sleep(50);
  f = d.getElementById('wa-reset');
  check('«Забыли пароль?» → форма с почтой', f && f.querySelector('[name="email"]') && /код придёт в бота/.test(f.textContent));
  fill(w, f, { email: mail }); submit(w, f); await sleep(800);
  f = d.getElementById('wa-reset');
  check('после запроса — поля «код» и «новый пароль», без раскрытия почты', f.querySelector('[name="code"]') && f.querySelector('[name="password"]') && /Если эта почта/.test(d.getElementById('wa').textContent));
  w.close();

  console.log('\n== Сайт: ссылки t.me и ?startapp=');
  w = await open({ token: tok2, url: '/?startapp=bet_123' }); d = w.document;
  check('?startapp= попадает в start_param', w.Telegram.WebApp.initDataUnsafe.start_param === 'bet_123');
  w.Telegram.WebApp.openTelegramLink('https://t.me/x');
  check('openTelegramLink → новая вкладка', w.__opened.includes('https://t.me/x') && !w.__navigated);
  w.close();

  console.log('\n== Mini App в Telegram: всё как раньше + привязка почты');
  const tgUser = 500000000 + Math.floor(Math.random() * 1e6);
  w = await open({ tgInit: initData(tgUser, 'Телега') }); d = w.document;
  check('экрана входа нет, класса web нет', !d.getElementById('wa') && !d.documentElement.classList.contains('web'));
  check('запросы с подписью Telegram (не web1.)', w.__log.some((l) => /\/api\/v2\/me/.test(l.url) && /hash=/.test(l.hdr)));
  await w.MSP.showTab('profile'); await sleep(1500);
  acc = d.getElementById('wa-acc');
  check('профиль: блок «Играть на сайте» с кнопкой «Привязать почту и пароль»', acc && /Играть на сайте/.test(acc.textContent) && /Привязать почту/.test(acc.textContent), acc && acc.textContent);
  check('в Mini App нет кнопки «Выйти»', acc && !acc.querySelector('[data-action="wa-logout"]'));
  acc.querySelector('[data-action="wa-email"]').click(); await sleep(200);
  const ins = d.querySelectorAll('#dialog-fields input');
  check('диалог: почта + пароль ×2 (type=password)', ins.length === 3 && ins[1].type === 'password');
  const tmail = `tg${tgUser}@mail.ru`;
  ins[0].value = tmail; ins[1].value = 'тг-пароль-1'; ins[2].value = 'тг-пароль-1';
  d.getElementById('dialog-ok').click(); await sleep(1500);
  acc = d.getElementById('wa-acc');
  check('почта привязана, кнопка → «Сменить пароль / почту»', acc && acc.textContent.includes(tmail) && /Сменить пароль/.test(acc.textContent), acc && acc.textContent);
  const r = await fetch(BASE + '/api/v2/web/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: tmail, password: 'тг-пароль-1' }) }).then((x) => x.json());
  check('этой почтой можно войти на сайте → тот же Telegram-аккаунт', r.user && r.user.id === tgUser, JSON.stringify(r));
  w.close();

  console.log('\n== Mini App, а скрипт telegram.org не загрузился (данные только в адресе)');
  const blkUser = 600000000 + Math.floor(Math.random() * 1e6);
  const blkInit = initData(blkUser, 'Без скрипта');
  w = await open({ noTg: true, proxy: true, url: '/#tgWebAppData=' + encodeURIComponent(blkInit) + '&tgWebAppVersion=7.10&tgWebAppPlatform=android' }); d = w.document;
  check('экрана входа для сайта НЕТ (не уводит в бота по кругу)', !d.getElementById('wa') && !d.documentElement.classList.contains('web'));
  check('запросы идут с данными Telegram из адреса', w.__log.some((l) => /\/api\/v2\/me/.test(l.url) && l.hdr === blkInit), w.__log.slice(0, 5).map((l) => l.url + ' ' + l.hdr.slice(0, 20)).join(' | '));
  const me = await (await fetch(BASE + '/api/v2/me', { headers: { 'X-Telegram-Init-Data': blkInit } })).json();
  check('сервер узнал игрока (тот же Telegram-аккаунт)', me && me.user_id === blkUser || me.id === blkUser || (me.user && me.user.id === blkUser), JSON.stringify(me).slice(0, 200));
  check('initDataUnsafe.user разобран', w.Telegram.WebApp.initDataUnsafe.user && w.Telegram.WebApp.initDataUnsafe.user.id === blkUser);
  check('замена скрипта сообщила Telegram «готово» (web_app_ready)', w.__events.some(([t]) => t === 'web_app_ready'), JSON.stringify(w.__events.slice(0, 5)));
  w.Telegram.WebApp.HapticFeedback.impactOccurred('light');
  w.Telegram.WebApp.openTelegramLink('https://t.me/share/url?url=x');
  check('вибрация и ссылки t.me — через протокол Telegram', w.__events.some(([t]) => t === 'web_app_trigger_haptic_feedback') && w.__events.some(([t, dd]) => t === 'web_app_open_tg_link' && /\/share\/url\?url=x/.test(dd)));
  const saved = w.sessionStorage.getItem('msp_tg_launch');
  w.close();
  w = await open({ noTg: true, proxy: true, session: { msp_tg_launch: saved } }); d = w.document;
  check('после перезагрузки (адрес без данных) — вход сохраняется', !d.getElementById('wa') && w.__log.some((l) => /\/api\/v2\/me/.test(l.url) && l.hdr === blkInit));
  w.close();
  w = await open({ noTg: true, url: '/#tgWebAppData=' + encodeURIComponent('user=%7B%22id%22%3A1%7D&auth_date=1') }); d = w.document;
  check('кривые данные без подписи — обычный экран входа сайта', !!d.getElementById('wa'));
  w.close();

  console.log('\n== Сайт открыт ссылкой внутри Telegram (встроенный браузер)');
  w = await open({ ua: 'Mozilla/5.0 (Linux; Android 14) Chrome/120 Mobile Safari/537.36 Telegram-Android/11.2.0' }); d = w.document;
  const inapp = d.querySelector('#wa .wa-inapp a[data-wa="app"]');
  check('вверху «Открыть в приложении Telegram» → t.me/<бот>?startapp', !!inapp && /^https:\/\/t\.me\/\w+\?startapp$/.test(inapp.href), inapp && inapp.href);
  w.close();
  w = await open(); d = w.document;
  check('обычный браузер: только мелкая ссылка на приложение, без плашки', !d.querySelector('#wa .wa-inapp') && !!d.querySelector('#wa .wa-applink'));
  w.close();

  console.log('\nОшибки JS:', errors.length ? errors : 'нет');
  check('без ошибок JS', errors.length === 0, errors.join('\n'));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
