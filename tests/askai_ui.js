// UI-проверка «Спросить ИИ» в поддержке (jsdom): 🎯 → выбор матча / ставки, плашка, готовые вопросы, ✕,
// кнопки «💬 Спросить ИИ» на карточке матча и в карточке ставки, обычная поддержка без изменений.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/D.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/D.db NODE_PATH=/tmp/ui/node_modules node tests/askai_ui.js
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

async function open(uid, name, query = '', ls = {}, startParam = '') {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(`[${uid}] jsdomError: ` + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push(`[${uid}] console.error: ` + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/' + query, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      for (const k in ls) w.localStorage.setItem(k, ls[k]);  // как сохранённый выбор на устройстве
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: startParam ? { start_param: startParam } : {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink(u) { w.__tgLinks = (w.__tgLinks || []).concat(u); } } };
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



const iso = (min) => new Date(Date.now() + min * 60000).toISOString().replace(/\.\d+Z$/, '+00:00');
const addEv = (title, sport, min, status = 'open', result = 'NULL') => { sql(`INSERT INTO events (sport, title, starts_at, status, result, odds_1, odds_x, odds_2, created_at) VALUES ('${sport}', '${title}', '${iso(min)}', '${status}', ${result}, 1.8, NULL, 2.2, '${iso(0)}')`); return sqlGet(`SELECT MAX(id) FROM events`)[0][0]; };

(async () => {
  const U = 7801;
  await asUser(U, 'Аналитик').get('/api/me');
  sql(`DELETE FROM events`);
  const e1 = addEv('Team Spirit — NAVI', 'CS2', 120);
  const e2 = addEv('Liquid — Falcons', 'Dota 2', -30);
  const e3 = addEv('Зенит — Спартак', 'Футбол', 600);
  sql(`INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (${U}, ${e1}, '1', 5000, 1.9, 'pending', '${iso(-10)}')`);
  const pid = sqlGet(`SELECT MAX(id) FROM predictions`)[0][0];
  const { w, d, M, $, $$ } = await open(U, 'Аналитик');

  console.log('\n== чат поддержки');
  await M.showTab('support'); await sleep(1500);
  check('кнопка 🎯 рядом с 📎 и «Отправить»', !!$('askai-pick') && $('askai-pick').parentElement === $('sup-send').parentElement);
  check('плашки нет, пока ничего не прикреплено', $('askai-bar').classList.contains('hidden'));
  $('askai-pick').click(); await sleep(1200);
  check('открылся выбор: вкладки «Матч» и «Ставка»', !$('askai-modal').classList.contains('hidden') && $$('.askai-seg-b').length === 2);
  const items = () => $$('#askai-list .askai-item');
  check('в списке матчи ленты', items().length === 3, items().length);
  check('идущий матч — первым, с меткой LIVE', /Liquid/.test(items()[0].textContent) && !!items()[0].querySelector('.askai-live'));
  $$('.askai-mtabs .chip').find((b) => b.dataset.m === 'live').click(); await sleep(1000);
  check('вкладка Live — только идущий', items().length === 1 && /Liquid/.test(items()[0].textContent));
  $$('.askai-mtabs .chip').find((b) => b.dataset.m === 'all').click(); await sleep(800);
  $('askai-q').value = 'зенит'; $('askai-q').dispatchEvent(new w.Event('input')); await sleep(1300);
  check('поиск «зенит» (кириллица)', items().length === 1 && /Зенит/.test(items()[0].textContent), items().map((x) => x.textContent.trim()).join('|'));
  $('askai-q').value = 'spirit'; $('askai-q').dispatchEvent(new w.Event('input')); await sleep(1300);
  items()[0].click(); await sleep(1300);
  check('матч прикреплён: плашка «🔗 Team Spirit — NAVI»', !$('askai-bar').classList.contains('hidden') && /Team Spirit — NAVI/.test($('askai-label').textContent), $('askai-label').textContent);
  check('готовые вопросы по матчу', /Кто фаворит/.test($('askai-quick').textContent) && /Почему изменился/.test($('askai-quick').textContent), $('askai-quick').textContent);
  check('подсказка в поле ввода — про матч', /про матч/.test($('sup-text').placeholder));
  $$('#askai-quick .askai-q-btn')[0].click(); await sleep(2500);
  const th = () => $('sup-thread').textContent;
  check('вопрос с плашкой и ответ в чате', /Team Spirit — NAVI/.test(th()) && /Кто фаворит/.test(th()) && $$('#sup-thread .sup-msg.ai').length >= 1, th().slice(-300));
  check('строка 🔗 оформлена плашкой', $$('#sup-thread .askai-tag').length >= 1);
  check('ответ по цифрам (ИИ без ключа выключен)', /шансы такие/.test(th()), th().slice(-200));
  $('sup-text').value = 'А форма?';
  $('sup-form').dispatchEvent(new w.Event('submit', { cancelable: true, bubbles: true })); await sleep(2500);
  let rows = sqlGet(`SELECT text FROM support_messages WHERE sender='user' ORDER BY id`);
  check('свой вопрос при плашке ушёл ИИ-аналитику', rows.length === 2 && rows[1][0].startsWith('🔗 ') && /А форма\?/.test(rows[1][0]), JSON.stringify(rows));
  check('сохранено на устройстве', /Team Spirit/.test(w.localStorage.getItem('askai_ctx') || ''));
  d.querySelector('[data-action="askai-detach"]').click(); await sleep(400);
  check('✕ — плашка снята', $('askai-bar').classList.contains('hidden') && !w.localStorage.getItem('askai_ctx'));
  $('sup-text').value = 'Обычный вопрос';
  $('sup-form').dispatchEvent(new w.Event('submit', { cancelable: true, bubbles: true })); await sleep(2500);
  rows = sqlGet(`SELECT text FROM support_messages WHERE sender='user' ORDER BY id`);
  check('без плашки — обычная поддержка (без 🔗)', rows.length === 3 && rows[2][0] === 'Обычный вопрос', JSON.stringify(rows));

  console.log('\n== выбор ставки');
  $('askai-pick').click(); await sleep(600);
  $$('.askai-seg-b').find((b) => b.dataset.t === 'bet').click(); await sleep(1300);
  check('вкладка «Ставка»: моя ставка, без поиска', items().length === 1 && /Ординар/.test(items()[0].textContent) && $('askai-mtools').classList.contains('hidden'), $('askai-list').textContent);
  items()[0].click(); await sleep(1500);
  check('ставка прикреплена', new RegExp('Ставка #' + pid).test($('askai-label').textContent), $('askai-label').textContent);
  check('готовые вопросы по ставке: шанс и выкуп', /Какой шанс/.test($('askai-quick').textContent) && /Брать выкуп/.test($('askai-quick').textContent), $('askai-quick').textContent);
  d.querySelector('[data-action="askai-detach"]').click();

  console.log('\n== кнопки на карточках');
  await M.showTab('matches'); await sleep(1500);
  const btns = $$('#event-list .askai-card-btn');
  check('«💬 Спросить ИИ про матч» на каждой карточке', btns.length === $$('#event-list article.match .ai-btn').length && btns.length > 0, btns.length);
  btns.find((b) => Number(b.dataset.id) === e3).click(); await sleep(2000);
  check('открылась «Поддержка» с прикреплённым матчем', !$('support').classList.contains('hidden') && /Зенит — Спартак/.test($('askai-label').textContent), $('askai-label').textContent);
  await M.showTab('history'); await sleep(1500);
  const h = $$('#history-list [data-action="bet-open"], [data-action="bet-open"]')[0];
  check('ставка в истории', !!h);
  if (h) {
    h.click(); await sleep(600);
    check('в карточке ставки — «💬 Спросить ИИ про ставку»', !!$('askai-bet-btn') && !$('bet-modal').classList.contains('hidden'));
    $('askai-bet-btn').click(); await sleep(2000);
    check('карточка закрыта, в «Поддержке» прикреплена ставка', $('bet-modal').classList.contains('hidden') && !$('support').classList.contains('hidden')
      && new RegExp('Ставка #' + pid).test($('askai-label').textContent), $('askai-label').textContent);
  }

  console.log('\nОшибки JS:', errors.length ? errors.slice(0, 5) : 'нет');
  check('ошибок JS нет', errors.length === 0, errors.slice(0, 3));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})();
