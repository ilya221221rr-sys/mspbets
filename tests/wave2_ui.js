// UI-проверка MSP 4.0 (jsdom): режим недели, босс, карты усилений, мастерство, ❄️ снежинки в профиле,
// админка (режим недели и «всем по 1 000 000»), подписи в журнале.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/X.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/X.db NODE_PATH=/tmp/ui/node_modules node tests/wave2_ui.js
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
  return { get: (u) => fetch(BASE + u, { headers: h }).then((r) => r.json()), post: (u, b) => fetch(BASE + u, { method: 'POST', headers: h, body: JSON.stringify(b || {}) }).then((r) => r.json()) };
};
const sql = (q) => execSync(`${PY} -c "import sqlite3,sys; c=sqlite3.connect('${DB}'); c.execute(sys.argv[1]); c.commit()" "${q}"`);
const sqlGet = (q) => JSON.parse(execSync(`${PY} -c "import sqlite3,sys,json; c=sqlite3.connect('${DB}'); print(json.dumps(c.execute(sys.argv[1]).fetchall()))" "${q}"`).toString());
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const num = (t) => Number(String(t).replace(/[^\d]/g, ''));

async function open(uid, name, query = '', ls = {}) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(`[${uid}] jsdomError: ` + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push(`[${uid}] console.error: ` + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/' + query, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      for (const k in ls) w.localStorage.setItem(k, ls[k]);  // как сохранённый выбор на устройстве
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push(`[${uid}] window.error: ` + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push(`[${uid}] unhandled: ` + (e.reason && e.reason.message)));
  await sleep(3500);
  const d = w.document;
  return { w, d, M: w.MSP, $: (id) => d.getElementById(id), $$: (s) => [...d.querySelectorAll(s)] };
}

(async () => {
  const uid = 7401;
  await asUser(uid, 'Игрок').get('/api/me');
  await asUser(777, 'Админ').get('/api/me');
  sql(`UPDATE users SET balance=5000000 WHERE user_id=${uid}`);
  await asUser(777, 'Админ').post('/api/v2/w2/admin/mode', { key: 'tower' });

  const P = await open(uid, 'Игрок', '?theme=winter');
  const { $, $$, M, d } = P;
  const bal = () => num($('balance').textContent);
  await M.loadMe(); await sleep(300);

  console.log('\n== хаб игр и режим недели');
  await M.showTab('games'); await sleep(1500);
  check('баннер режима недели: «Неделя Башни»', /Неделя Башни/.test($('w2-week').textContent) && !$('w2-week').classList.contains('hidden'), $('w2-week').textContent);
  check('карточки «Босс недели», «Карты усилений», «Мастерство» в хабе', ['w2-boss', 'w2-cards', 'w2-mastery'].every((t) => $$(`#games .hub-card[data-tab="${t}"]`).length === 1));
  check('на карточке карт — значок «🎁» (карта дня не получена)', /🎁/.test($('w2-hub-cards').querySelector('.w2-dot').textContent) && !$('w2-hub-cards').querySelector('.w2-dot').classList.contains('hidden'));
  check('на карточке босса — имя босса и этап', /Босс недели: /.test($('w2-hub-boss').textContent) && /Этап 1\/5/.test($('w2-hub-boss').textContent), $('w2-hub-boss').textContent);

  console.log('\n== карты усилений');
  $('w2-hub-cards').click(); await sleep(1200);
  check('экран карт открыт', !$('w2-cards').classList.contains('hidden'));
  check('кнопка «Забрать» карту дня', !!$$('#w2-cards [data-action="w2-daily"]')[0] && !$$('#w2-cards [data-action="w2-daily"]')[0].disabled);
  $$('#w2-cards [data-action="w2-daily"]')[0].click(); await sleep(1200);
  const rv = d.querySelector('.w2-reveal');
  check('окно «Карта дня!» с одной картой', !!rv && rv.querySelectorAll('.w2-card').length === 1, rv && rv.textContent);
  rv.querySelector('button').click(); await sleep(200);
  check('окно закрылось', !d.querySelector('.w2-reveal'));
  check('в инвентаре 1 карта, карта дня — «✓»', /Инвентарь · 1/.test($('w2-cards-body').textContent) && $$('#w2-cards [data-action="w2-daily"]')[0].disabled);
  sql(`INSERT INTO w2_cards (user_id, type, status, source, created_at) VALUES (${uid}, 'gx2', 'inv', 'admin', '2026-01-01T00:00:00+00:00')`);
  await M.showTab('w2-cards'); await sleep(1200);
  const use = $$('#w2-cards [data-action="w2-card-use"][data-t="gx2"]')[0];
  check('карта «×2 к выигрышу раунда» в инвентаре с кнопкой «Активировать»', !!use);
  check('потолок бонуса виден прямо на карте: «до +150 000 000 PTS»', /до \+150\s000\s000 PTS/.test(use.closest('.w2-card').textContent), use.closest('.w2-card').textContent);
  use.click(); await sleep(300);
  check('диалог с описанием карты', /×2 к выигрышу раунда/.test($('dialog-title').textContent) && /не больше 150\s000\s000/.test($('dialog-text').textContent), $('dialog-text').textContent);
  $('dialog-ok').click(); await sleep(1200);
  check('карта в «Активные»: ждёт следующий раунд', /Активные/.test($('w2-cards-body').textContent) && /ждёт следующий раунд/.test($('w2-cards-body').textContent));
  check('на карточке в хабе — «Активна: ✨ ×2…»', /Активна: ✨/.test($('w2-hub-cards').textContent), $('w2-hub-cards').textContent);
  const ret = $$('#w2-cards [data-action="w2-card-cancel"]')[0];
  ret.click(); await sleep(1200);
  check('«Вернуть» — карта снова в инвентаре', !/Активные/.test($('w2-cards-body').textContent) && !!$$('#w2-cards [data-action="w2-card-use"][data-t="gx2"]')[0]);

  console.log('\n== босс недели');
  const week = (await asUser(uid, 'Игрок').get('/api/v2/w2/summary')).boss.week;
  sql(`INSERT OR REPLACE INTO w2_boss (user_id, week, dmg) VALUES (${uid}, '${week}', 6000000)`);
  await M.showTab('w2-boss'); await sleep(1500);
  check('экран босса: этап 3 из 5, нанесено 6 000 000', /Этап 3 из 5/.test($('w2-boss-body').textContent) && /6\s000\s000/.test($('w2-boss-body').textContent), $('w2-boss-body').textContent.slice(0, 200));
  check('правила урона: 30% ставки, выигрыш +50%', /идёт 30% от суммы ставки, выигрыш — ещё \+50% к этому урону/.test($('w2-boss-body').textContent));
  const claims = $$('#w2-boss [data-action="w2-boss-claim"]');
  check('две кнопки «Забрать» (этапы 1 и 2)', claims.length === 2, claims.length);
  const b0 = bal();
  claims[0].click(); await sleep(1500);
  check('этап 1: +100 000 PTS и окно с картой', bal() - b0 === 100000 && !!d.querySelector('.w2-reveal'), bal() - b0);
  d.querySelector('.w2-reveal button').click();
  check('этап 1 — «Получено ✓», осталась одна кнопка', $$('#w2-boss [data-action="w2-boss-claim"]').length === 1 && /Получено ✓/.test($('w2-boss-body').textContent));

  console.log('\n== мастерство');
  sql(`INSERT OR REPLACE INTO w2_mastery (user_id, game, xp) VALUES (${uid}, 'dice', 60)`);
  await M.showTab('w2-mastery'); await sleep(1500);
  const all = $$('#w2-mastery [data-action="w2-mastery-claim"][data-g=""]')[0];
  check('режим «Неделя Башни» показан и на экране мастерства', /Неделя Башни/.test($('w2-mastery-body').textContent));
  check('Dice: 3 уровень, кнопка «Забрать всё: +125 000» (2×25к + 3×25к)', !!all && /125\s000/.test(all.textContent) && /Dice/.test($('w2-mastery-body').textContent), all && all.textContent);
  const m0 = bal();
  all.click(); await sleep(1500);
  check('забрали: +125 000 PTS (уровни 2 и 3)', bal() - m0 === 125000, bal() - m0);
  check('кнопок «Забрать» больше нет', !$$('#w2-mastery [data-action="w2-mastery-claim"]').length);

  console.log('\n== профиль: меню и ❄️ снежинки');
  check('зимняя тема включена (?theme=winter), снег идёт', d.documentElement.getAttribute('data-theme') === 'winter' && !!$('winter-snow'));
  await M.showTab('profile'); await sleep(1500);
  check('в меню профиля — Босс, Карты, Мастерство', ['w2-boss', 'w2-cards', 'w2-mastery'].every((t) => $$(`#profile-body .menu [data-tab="${t}"]`).length === 1));
  const sw = $$('#w2-snow .sw')[0];
  check('переключатель «❄️ Снежинки» включён', !!sw && sw.classList.contains('on'));
  sw.click(); await sleep(300);
  check('выключили: снег пропал, выбор запомнен на устройстве', !$('winter-snow') && !sw.classList.contains('on') && P.w.localStorage.getItem('msp_snow_pref') === '0');
  sw.click(); await sleep(300);
  check('включили обратно: снег снова идёт', !!$('winter-snow') && sw.classList.contains('on') && P.w.localStorage.getItem('msp_snow_pref') === '1');
  sw.click(); await sleep(200);
  const P3 = await open(uid, 'Игрок', '?theme=winter', { msp_snow_pref: '0' });
  await P3.M.showTab('profile'); await sleep(1500);
  check('после перезапуска с выключенным снегом — снега нет, переключатель выключен', !P3.$('winter-snow') && !!P3.$$('#w2-snow .sw')[0] && !P3.$$('#w2-snow .sw')[0].classList.contains('on'));
  const P4 = await open(uid, 'Игрок');
  await P4.M.showTab('profile'); await sleep(1500);
  check('без зимней темы переключателя снега нет', !P4.$('w2-snow') && !P4.$('winter-snow') || P4.d.documentElement.getAttribute('data-theme') === 'winter');
  P.w.close(); P3.w.close(); P4.w.close();

  console.log('\n== админка');
  const A = await open(777, 'Админ');
  await A.M.loadMe(); await A.M.showTab('admin'); await sleep(2500);
  check('админка: «📅 Режим недели» и «⚠️ Всем по 1 000 000 баллов»', !!A.$('w2-adm-mode') && !!A.$('w2-adm-reset'));
  check('статистика перед сбросом загружена', /Игроков:/.test(A.$('w2-adm-reset-stats').textContent) && /Больше 1 млн/.test(A.$('w2-adm-reset-stats').textContent), A.$('w2-adm-reset-stats').textContent);
  check('текущий режим — Неделя Башни', /Неделя Башни/.test(A.$('w2-adm-mode-cur').textContent));
  A.$('w2-adm-mode-sel').value = 'boss';
  A.$$('[data-action="w2-adm-mode"]')[0].click(); await sleep(1200);
  check('режим сменён на «Неделя охоты»', /Неделя охоты/.test(A.$('w2-adm-mode-cur').textContent), A.$('w2-adm-mode-cur').textContent);
  A.$$('[data-action="w2-adm-reset"]')[0].click(); await sleep(300);
  A.$('dialog-fields').querySelector('input').value = 'не то';
  A.$('dialog-ok').click(); await sleep(1200);
  check('неверное слово — сброса нет', sqlGet(`SELECT balance FROM users WHERE user_id=${uid}`)[0][0] !== 1000000);
  A.$$('[data-action="w2-adm-reset"]')[0].click(); await sleep(300);
  A.$('dialog-fields').querySelector('input').value = 'МИЛЛИОН';
  A.$('dialog-ok').click(); await sleep(1800);
  const bals = sqlGet('SELECT DISTINCT balance FROM users');
  check('после сброса у всех ровно 1 000 000', bals.length === 1 && bals[0][0] === 1000000, JSON.stringify(bals));
  check('у админа на экране баланс 1 000 000', num(A.$('balance').textContent) === 1000000, A.$('balance').textContent);
  await A.M.showTab('ledger'); await sleep(1500);
  check('журнал: «🔄 Сброс балансов»', A.$$('#ledger-list .tx').some((t) => /Сброс балансов/.test(t.textContent) && t.querySelector('.ic').textContent === '🔄'));

  console.log('\nОшибки JS:', errors.length ? errors.slice(0, 5) : 'нет');
  check('ошибок JS нет', errors.length === 0, errors.slice(0, 3));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})();
