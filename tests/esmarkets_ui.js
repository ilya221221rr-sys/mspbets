// UI-проверка доп. рынков киберспорта (jsdom): бейдж источника и кнопка в карточке матча, окно рынков, вкладки,
// прематч-ставка, live-ставка в два шага, кнопка «Ещё рынки» в CS2 live, история.
// Запуск (свежая база, фейковая линия Fonbet):
//   LOCAL_DB=/tmp/ui/D.db python tests/esmarkets_serve.py,  затем  LOCAL_DB=/tmp/ui/D.db NODE_PATH=/tmp/ui/node_modules node tests/esmarkets_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8123';
const DB = process.env.LOCAL_DB || '/tmp/ui/D.db';
const PY = process.env.PY || '/tmp/venv/bin/python';
const UID = 7951;

function py(code) { return execSync(`${PY} -c "${code.replace(/"/g, '\\"')}"`).toString(); }
function seed() {
  py(`
import sqlite3, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
for sport, title, m, st, bo in (('CS2', 'FaZe Clan — Natus Vincere', 300, 'open', 3), ('CS2', 'Vitality — MOUZ', -30, 'closed', 3),
                                ('CS2', 'Astralis — G2', 360, 'open', 3), ('Футбол', 'Arsenal — Chelsea', 300, 'open', 0)):
    cur = c.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,1.8,NULL,2.0,?)", (sport, title, f(m), st, f(0)))
    h, a = title.split(' — ')
    c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (cur.lastrowid, 'panda', 'ps:csgo:%d' % cur.lastrowid, 'IEM Katowice', 'panda/csgo', h, a, f(m), f(0)))
    if bo: c.execute("INSERT INTO esm_events (event_id, bo, updated_at) VALUES (?,?,?)", (cur.lastrowid, bo, f(0)))
c.execute("UPDATE users SET balance=50000000 WHERE user_id=${UID}")
c.commit()`);
}
const q = (sql) => py(`import sqlite3; print(sqlite3.connect('${DB}').execute("""${sql}""").fetchall())`).trim();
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
const until = async (f, ms = 8000) => { for (let t = 0; t < ms; t += 100) { if (f()) return true; await sleep(100); } return false; };

(async () => {
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(UID, 'Кибер') } });
  seed();
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image)|steamstatic|x\/gg/.test(m)) errors.push('jsdomError: ' + m); });
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(UID, 'Кибер'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {}, selectionChanged() {} }, openLink() {}, openTelegramLink() {} } };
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
  const click = (el) => el && el.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  const card = (t) => $$('#event-list .match').find((c) => c.textContent.includes(t));

  console.log('\n== Карточки ленты');
  await until(() => card('FaZe') && card('FaZe').querySelector('.esm-btn'));
  const cf = card('FaZe'), ca = card('Astralis'), cfb = card('Arsenal');
  check('FaZe — NaVi: бейдж «📈 линия · BO3» в шапке', cf && /📈 линия · BO3/.test((cf.querySelector('.match-head .esm-src') || {}).textContent || ''), cf && cf.innerHTML.slice(0, 300));
  check('Astralis — G2: бейдж «🧮 модель · BO3»', ca && /🧮 модель · BO3/.test((ca.querySelector('.esm-src') || {}).textContent || ''));
  const btn = cf && cf.querySelector('.esm-btn');
  check('кнопка «🎮 Карты, счёт серии, тоталы +N» после кэфов', btn && /Карты, счёт серии, тоталы\s*\+\d+/.test(btn.textContent) && btn.previousElementSibling
    && (btn.previousElementSibling.classList.contains('odds') || btn.previousElementSibling.classList.contains('mk-btn')), btn && btn.outerHTML);
  check('футбол: ни бейджа, ни кнопки', cfb && !cfb.querySelector('.esm-btn') && !cfb.querySelector('.esm-src'));
  await M.loadEvents(); await sleep(300);
  const cf2 = card('FaZe');
  check('после обновления ленты кэфы FaZe — NaVi — по линии (не 1.80/2.00 из сида), кнопка на месте', !/1\.80[\s\S]*2\.00/.test(cf2.querySelector('.odds').textContent)
    && await until(() => card('FaZe').querySelector('.esm-btn')), cf2.querySelector('.odds').textContent);

  console.log('\n== Окно рынков (прематч)');
  click(card('FaZe').querySelector('.esm-btn'));
  await until(() => $('esm-modal') && $$('#esm-modal .esm-odd').length);
  const modal = $('esm-modal');
  check('окно открыто, заголовок с командами', modal && !modal.classList.contains('hidden') && /FaZe Clan/.test(modal.textContent) && /Natus Vincere/.test(modal.textContent));
  const tabs = $$('#esm-modal .esm-tabs .chip').map((b) => b.textContent);
  check('вкладки: Серия, Карта 1, Карта 2, Карта 3', tabs.join('|') === 'Серия|Карта 1|Карта 2|Карта 3', tabs);
  check('нет data-tab в окне (не перехватывается навигацией)', !modal.querySelector('[data-tab]'));
  const txt = modal.textContent;
  check('на вкладке «Серия»: точный счёт, хоть одну карту, тотал карт', /Точный счёт/.test(txt) && /хотя бы одну карту/i.test(txt) && /Тотал карт/.test(txt), txt.slice(0, 400));
  check('пометки источника кэфов (линия / модель)', modal.querySelector('.esm-odd') && /линия|модель/i.test(txt));
  click($$('#esm-modal .esm-tabs .chip')[1]);
  await sleep(100);
  check('вкладка «Карта 1»: победа на карте и тотал раундов 21.5', /Победа на карте 1/.test(modal.textContent) && /тотал раундов 21\.5/.test(modal.textContent) && /фора по раундам/.test(modal.textContent), modal.querySelector('#esm-body').textContent.replace(/\s+/g, ' ').slice(0, 600));
  click($$('#esm-modal .esm-tabs .chip')[0]);
  await sleep(100);
  const pick = $$('#esm-modal .esm-odd').find((b) => b.dataset.m === 'one' && b.dataset.p === 'away');
  click(pick);
  await sleep(100);
  check('выбор исхода → купон с названием и кэфом', !$('esm-slip').classList.contains('hidden') && /Natus Vincere/.test($('esm-sel-label').textContent)
    && $('esm-sel-odds').textContent === pick.querySelector('b').textContent, $('esm-sel-label').textContent);
  click($$('#esm-slip .chip').find((c) => c.dataset.v === '100000'));
  await sleep(50);
  check('сумма 100K, кнопка показывает выплату', /Поставить 100\s000 · выплата/.test($('esm-submit').textContent), $('esm-submit').textContent);
  const bal0 = M.state.me.balance;
  click($('esm-submit'));
  await until(() => /Ставка принята/.test(d.body.textContent) || $$('#esm-modal .esm-mine .esm-bet, #esm-modal [class*="mine"] li').length, 5000);
  await sleep(700);
  check('ставка в базе: рынок one/away, прематч, 100 000', q("SELECT market, pick, phase, amount FROM esm_bets") === "[('one', 'away', 'pre', 100000)]", q("SELECT market, pick, phase, amount FROM esm_bets"));
  check('блок «Мои ставки на матч» в окне', /Мои ставки/.test(modal.textContent) && /В игре/.test(modal.textContent), modal.textContent.slice(-500));
  check('баланс в шапке уменьшился (с учётом бонусов за ставку)', M.state.me.balance < bal0 - 90000, [bal0, M.state.me.balance]);
  check('купон очищен после ставки', $('esm-slip').classList.contains('hidden'));
  click(modal.querySelector('[data-action="esm-close"]'));
  check('закрытие окна', modal.classList.contains('hidden'));

  console.log('\n== CS2 live → «Ещё рынки» и live-ставка');
  for (let i = 0; i < 24 && !(M.cslive && M.cslive.state.games.length); i++) { await sleep(500); if (M.cslive) await M.cslive.load(); }
  await sleep(300);
  const more = $$('#cs-live .esm-more')[0];
  check('в карточке CS2 live есть «🎮 Ещё рынки»', more && /Ещё рынки/.test(more.textContent), $('cs-live') && $('cs-live').innerHTML.slice(0, 300));
  click(more);
  await until(() => !modal.classList.contains('hidden') && $$('#esm-modal .esm-odd').length);
  check('live-окно: LIVE, счёт 1:0, 2-я карта 8:5', /LIVE/.test(modal.textContent) && /1\s*:\s*0/.test(modal.textContent) && /8\s*:\s*5/.test(modal.textContent), modal.textContent.slice(0, 300));
  const lp = $$('#esm-modal .esm-odd').find((b) => b.dataset.m === 'one');
  check('«хоть одну карту» в live — только за MOUZ', lp && lp.dataset.p === 'away' && $$('#esm-modal .esm-odd').filter((b) => b.dataset.m === 'one').length === 1);
  click(lp);
  $('esm-amount').value = '20000'; $('esm-amount').dispatchEvent(new w.Event('input', { bubbles: true }));
  click($('esm-submit'));
  await sleep(300);
  check('live: кнопка показывает обратный отсчёт задержки', /Принимаем…/.test($('esm-submit').textContent), $('esm-submit').textContent);
  await until(() => q("SELECT COUNT(*) FROM esm_bets WHERE phase='live'") === '[(1,)]', 6000);
  check('live-ставка принята через задержку (фаза live, счёт 1:0 записан)', q("SELECT phase, maps_home, maps_away FROM esm_bets WHERE phase='live'") === "[('live', 1, 0)]",
    q("SELECT phase, maps_home, maps_away FROM esm_bets"));
  click(modal.querySelector('[data-action="esm-close"]'));

  console.log('\n== История');
  M.showTab('history'); await sleep(1500);
  const hs = $$('#history-list .hist').filter((h) => /Доп\. рынок|📈 Live: Выиграет/.test(h.textContent));
  check('обе ставки в истории: прематч «CS2 · Доп. рынок», live «CS2 · Live» с рынком', hs.length === 2, $$('#history-list .hist').map((h) => h.textContent.slice(0, 60)));
  check('у ставки есть кнопка выкупа', hs.some((h) => /Выкуп/i.test(h.textContent)), hs.map((h) => h.textContent.slice(0, 160)));

  console.log('\n== Ошибки страницы');
  check('без ошибок JS', !errors.length, errors.slice(0, 5));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.log('✗ FAIL crash', e); process.exit(1); });
