// UI-проверка «Пенальти», «Виртуального футбола» и «Вкладов» (jsdom).
// Запуск (свежая база): LOCAL_DB=/tmp/ui/X.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/X.db NODE_PATH=/tmp/ui/node_modules node tests/wave3_ui.js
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
  return { get: (u) => fetch(BASE + u, { headers: h }).then((r) => r.json()) };
};
const sql = (q) => execSync(`${PY} -c "import sqlite3,sys; c=sqlite3.connect('${DB}'); c.execute(sys.argv[1]); c.commit()" "${q}"`);
const sqlGet = (q) => JSON.parse(execSync(`${PY} -c "import sqlite3,sys,json; c=sqlite3.connect('${DB}'); print(json.dumps(c.execute(sys.argv[1]).fetchall()))" "${q}"`).toString());
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const num = (t) => Number(String(t).replace(/[^\d]/g, ''));

(async () => {
  const uid = 7401;
  await asUser(uid, 'Футболист').get('/api/me');
  sql(`UPDATE users SET balance=50000000 WHERE user_id=${uid}`);
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdomError: ' + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(uid, 'Футболист'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push('window.error: ' + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push('unhandled: ' + (e.reason && e.reason.message)));
  await sleep(3000);
  const d = w.document, M = w.MSP;
  const $ = (id) => d.getElementById(id), $$ = (s) => [...d.querySelectorAll(s)];
  const bal = () => num($('balance').textContent);
  await M.loadMe(); await sleep(300);
  // диалог подтверждения — сразу «ОК»
  const okDialog = async () => { await sleep(150); $('dialog-ok').click(); };

  console.log('\n== Пенальти');
  await M.showTab('games'); await sleep(400);
  const pc = $$('#games .hub-card[data-tab="penalty"]')[0];
  check('карточка «Пенальти» в хабе', !!pc && /Пенальти/.test(pc.textContent) && /RTP 97%/.test(pc.textContent), pc && pc.textContent);
  pc.click(); await sleep(800);
  check('экран «Пенальти» открыт, «Игры» подсвечены', !$('penalty').classList.contains('hidden') && ($$('.nav-btn.active')[0] || {}).dataset?.tab === 'games');
  check('ворота: 6 зон, неактивны до старта', $$('#pn-goal .pn-zone').length === 6 && $$('#pn-goal .pn-zone.live').length === 0);
  check('таблица множителей: 1 гол x1.45 … 5 голов x7.36', /x1\.45/.test($('pn-table').textContent) && /x7\.36/.test($('pn-table').textContent), $('pn-table').textContent);
  $('pn-bet').value = '100000';
  let b0 = bal();
  d.querySelector('[data-action="pn-start"]').click(); await sleep(900);
  check('старт: ставка списана, зоны активны, «Забей хотя бы один»', bal() <= b0 - 100000 + 20000 && $$('#pn-goal .pn-zone.live').length === 6 && /Забей/.test($('pn-cashout').textContent) && $('pn-cashout').disabled, [b0, bal()]);
  sql(`UPDATE penalty_games SET plan='[[0,3],[0,3],[0,3],[0,3],[0,3]]' WHERE user_id=${uid}`);
  $$('#pn-goal .pn-zone')[2].click(); await sleep(800);
  check('гол: ⚽ в зоне, точка серии, множитель 1.45x', $$('#pn-goal .pn-zone.goal').length === 1 && $$('#pn-dots .pn-dot.ok').length === 1 && $('pn-mult').textContent === '1.45x', $('pn-mult').textContent);
  check('вратарь прыгнул влево (класс dl), зоны прыжка подсвечены', $('pn-keeper').classList.contains('dl') && $$('#pn-goal .pn-zone.dive').length === 2);
  $$('#pn-goal .pn-zone')[5].click(); await sleep(800);
  check('кнопка «Забрать 218 000 PTS»', /Забрать\s218\s000 PTS/.test($('pn-cashout').textContent) && !$('pn-cashout').disabled, $('pn-cashout').textContent);
  const b1 = bal();
  $('pn-cashout').click(); await sleep(900);
  check('забрал +218 000, снова настройки', bal() >= b1 + 218000 && /\+218\s000/.test($('pn-res').textContent) && !$('pn-setup').classList.contains('hidden'), [b1, bal(), $('pn-res').textContent]);

  // вратарь
  $$('#pn-modes .pn-mode[data-v="keeper"]')[0].click(); await sleep(200);
  check('режим вратаря: выбора сложности нет, таблица сейвов', $('pn-lvbox').classList.contains('hidden') && /x18\.00/.test($('pn-table').textContent), $('pn-table').textContent);
  $('pn-bet').value = '10000';
  d.querySelector('[data-action="pn-start"]').click(); await sleep(900);
  check('вратарь: 3 кнопки прыжка, кнопки «Забрать» нет', !$('pn-cols').classList.contains('hidden') && $$('#pn-cols button').length === 3 && $('pn-cashout').classList.contains('hidden'));
  sql(`UPDATE penalty_games SET plan='[0,0,0,0,0]' WHERE user_id=${uid}`);
  for (let i = 0; i < 2; i++) { $$('#pn-cols button')[0].click(); await sleep(700); }
  check('2 сейва: «2 из 5», выплата 10 000', $('pn-mult').textContent === '2 из 5' && num($('pn-cash').textContent) === 10000, [$('pn-mult').textContent, $('pn-cash').textContent]);
  // уходим и возвращаемся — серия на месте
  await M.showTab('games'); await sleep(300); await M.showTab('penalty'); await sleep(800);
  check('после перехода — та же серия вратаря', !$('pn-cols').classList.contains('hidden') && $('pn-mult').textContent === '2 из 5');
  for (let i = 0; i < 3; i++) { $$('#pn-cols button')[0].click(); await sleep(700); }
  check('5 сейвов: x18 = +180 000', /5 сейва! \+180\s000/.test($('pn-res').textContent) && !$('pn-setup').classList.contains('hidden'), $('pn-res').textContent);

  console.log('\n== Виртуальный футбол');
  await M.showTab('games'); await sleep(400);
  const vcard = $$('#games .hub-card[data-tab="vfoot"]')[0];
  check('карточка «Виртуальный футбол» в хабе', !!vcard && /Виртуальный футбол/.test(vcard.textContent));
  vcard.click(); await sleep(1200);
  check('тур: 6 матчей и таймер', $$('#vf-list .vf-match').length === 6 && /новый тур через \d:\d\d/.test($('vf-timer').textContent), $('vf-timer').textContent);
  $$('#vf-list .vf-head')[1].click(); await sleep(300);
  check('матч раскрыт: 9 исходов, кнопка неактивна без выбора', $$('#vf-list .vf-odd').length === 9 && d.querySelector('[data-action="vf-play"]').disabled);
  $('vf-bet').value = '200000';
  for (const k of ['1', 'over', 'late_yes', 'X']) { d.querySelector(`.vf-odd[data-k="${k}"]`).click(); await sleep(150); }
  check('выбрано 3 исхода (4-й не дали), сумма 600 000, ставка сохранилась', $$('.vf-odd.on').length === 3 && /Исходов: 3 · всего 600\s000/.test($('vf-sum').textContent) && $('vf-bet').value === '200000', $('vf-sum').textContent);
  b0 = bal();
  d.querySelector('[data-action="vf-play"]').click(); await sleep(1500);
  const r = sqlGet(`SELECT bet, payout FROM game_rounds WHERE user_id=${uid} AND game='vfoot'`)[0];
  check('трансляция идёт: табло, минута, лента', !$('vf-live').classList.contains('hidden') && $('vf-list-wrap').classList.contains('hidden') && /\d+'/.test($('vf-min').textContent) && !!$('vf-skip'));
  check('на балансе пока только списание (без спойлера)', Math.abs(bal() - (b0 - 600000)) <= 20000, [b0, bal(), r]);
  check('матч уже рассчитан на сервере', r && r[0] === 600000, r);
  await sleep(2500);
  const m1 = num($('vf-min').textContent);
  check('минуты идут (' + m1 + "')", m1 >= 5 && m1 < 90);
  $('vf-skip').click(); await sleep(800);
  check("финальный свисток, 90'", /Финальный свисток/.test($('vf-feed').textContent) && $('vf-min').textContent === "90'");
  check('результат: 3 строки исходов и итог', $$('#vf-res .vf-pr').length === 3 && (r[1] ? new RegExp('Выигрыш \\+' ).test($('vf-res').textContent) : /не зашла/.test($('vf-res').textContent)), $('vf-res').textContent);
  await sleep(1500);
  check('баланс после трансляции = списание + выигрыш', Math.abs(bal() - (b0 - 600000 + r[1])) <= 40000, [b0, bal(), r]);
  const fin = sqlGet(`SELECT sim FROM (SELECT detail AS sim FROM game_rounds WHERE user_id=${uid} AND game='vfoot')`)[0][0];
  const sc = JSON.parse(fin).score;
  check('счёт на табло = счёт в журнале раундов', $('vf-sc').textContent.replace(/\s/g, '') === `${sc[0]}:${sc[1]}`, [$('vf-sc').textContent, sc]);
  d.querySelector('[data-action="vf-again"]').click(); await sleep(1000);
  check('«Ещё матч» → снова список тура', !$('vf-list-wrap').classList.contains('hidden') && $$('#vf-list .vf-match').length === 6);

  console.log('\n== Вклады');
  await M.showTab('profile'); await sleep(900);
  const mi = d.querySelector('#profile-body .menu [data-tab="deposits"]');
  check('пункт «Вклады» в меню профиля', !!mi && /Вклады/.test(mi.textContent));
  mi.click(); await sleep(1000);
  check('экран «Вклады»: 3 срока, сумма, калькулятор', !$('deposits').classList.contains('hidden') && $$('#dp-body .dp-plan').length === 3 && /Через/.test($('dp-calc').textContent), $('dp-body').textContent.slice(0, 200));
  d.querySelector('.dp-plan[data-v="14d"]').click(); await sleep(200);
  $('dp-amount').value = '1000000'; $('dp-amount').dispatchEvent(new w.Event('input', { bubbles: true })); await sleep(100);
  check('калькулятор: 1 000 000 на 14 дней → 1 150 000 (+150 000)', /1\s150\s000 PTS/.test($('dp-calc').textContent) && /\+150\s000/.test($('dp-calc').textContent), $('dp-calc').textContent);
  b0 = bal();
  d.querySelector('[data-action="dp-open"]').click(); await okDialog(); await sleep(1000);
  check('вклад открыт: −1 000 000, карточка вклада', bal() === b0 - 1000000 && $$('#dp-body .dp-dep').length === 1 && /осталось 13 дн|осталось 14 дн/.test($('dp-body').textContent), [b0, bal()]);
  check('кнопка «досрочно · 970 000 PTS»', /досрочно · 970\s000 PTS/.test(d.querySelector('[data-action="dp-close"]').textContent));
  sql(`UPDATE deposits SET ends_at='2020-01-01T00:00:00+00:00' WHERE user_id=${uid}`);
  await M.showTab('deposits'); await sleep(900);
  const cl = d.querySelector('[data-action="dp-claim"]');
  check('созрел: кнопка «Забрать 1 150 000 PTS»', !!cl && /Забрать 1\s150\s000 PTS/.test(cl.textContent), cl && cl.textContent);
  const b2 = bal();
  cl.click(); await sleep(1000);
  check('забрал: +1 150 000, история и «Заработано +150 000»', bal() === b2 + 1150000 && /\+150\s000/.test(d.querySelector('.dp-sum').textContent) && $$('#dp-body .dp-h').length === 1, [b2, bal()]);
  // досрочно
  d.querySelector('.dp-plan[data-v="3d"]').click(); await sleep(200);
  $('dp-amount').value = '100000';
  d.querySelector('[data-action="dp-open"]').click(); await okDialog(); await sleep(1000);
  const b3 = bal();
  d.querySelector('[data-action="dp-close"]').click(); await okDialog(); await sleep(1000);
  check('досрочно: вернулось 97 000', bal() === b3 + 97000 && /досрочно −3\s000/.test($('dp-body').textContent), [b3, bal()]);
  await M.showTab('bonus'); await sleep(800);
  check('баннер «Вклады» в «Бонусах»', !!d.querySelector('.dp-banner[data-tab="deposits"]'));
  await M.showTab('ledger'); await sleep(1200);
  check('журнал: подписи «Вклад» и «Проценты по вкладу»', /Вклад ·/.test($('ledger-list').textContent) && /Проценты по вкладу/.test($('ledger-list').textContent), $('ledger-list').textContent.slice(0, 300));

  check('без ошибок JS', errors.length === 0, errors.slice(0, 5));
  console.log(`\nИТОГО: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
