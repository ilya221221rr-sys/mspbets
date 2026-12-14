// UI-проверка «Dota 2 Live» (jsdom).
// Запуск (свежая база, ответ Steam из файла):
//   LOCAL_DB=/tmp/ui/D.db PLUS_BG=0 DOTABET_SOURCE=model DOTALIVE_FIXTURE=tests/fixtures/dotalive_steam.json python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/D.db NODE_PATH=/tmp/ui/node_modules node tests/dotalive_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const BASE = 'http://127.0.0.1:8123';
const { execSync } = require('child_process');
const DB = process.env.LOCAL_DB || '/tmp/ui/D.db';
const PY = process.env.PY || '/tmp/venv/bin/python';
// матчи Dota 2 в ленте ставок (Liquid — OG из ответа Steam в ленте НЕТ — его быть не должно)
function seedFeed() {
  const code = `
import sqlite3, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
for title, m, st, lg in (('Gaimin Gladiators — Spirit', -40, 'closed', 'PGL Wallachia'), ('BetBoom — Tundra', 20, 'open', 'PGL Wallachia'), ('Team Falcons — Aurora', -5, 'closed', 'BLAST Slam')):
    cur = c.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES ('Dota 2',?,?,?,1.8,NULL,2.0,?)", (title, f(m), st, f(0)))
    h, a = title.split(' — ')
    c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (cur.lastrowid, 'panda', 'ps:dota2:%d' % cur.lastrowid, lg, 'panda/dota2', h, a, f(m), f(0)))
c.execute("UPDATE users SET balance=50000000 WHERE user_id=7801")
c.commit()`;
  execSync(`${PY} -c "${code.replace(/"/g, '\\"')}"`);
}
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

(async () => {
  const uid = 7801;
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(uid, 'Зритель') } });
  seedFeed();
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image)|steamstatic|x\/gg/.test(m)) errors.push('jsdomError: ' + m); });
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => { if (/dotalive\/match\//.test(String(u))) w.__mreq = (w.__mreq || 0) + 1; return fetch(new URL(u, BASE), o); };
      w.Telegram = { WebApp: { initData: initData(uid, 'Зритель'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push('window.error: ' + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push('unhandled: ' + (e.reason && e.reason.message)));
  await sleep(3500);
  const d = w.document, M = w.MSP;
  const $ = (id) => d.getElementById(id), $$ = (s) => [...d.querySelectorAll(s)];

  console.log('\n== Баннер в ленте');
  const banner = d.querySelector('#matches .dl-banner');
  const nxt = banner && banner.nextElementSibling;   // между ними может стоять блок «LIVE · CS2» (web/cslive.js)
  check('баннер стоит над переключателем «Одинар/Экспресс»', !!banner && (nxt === d.querySelector('#matches .toolbar') || (nxt.id === 'cs-live' && nxt.nextElementSibling === d.querySelector('#matches .toolbar'))));
  check('баннер виден: «LIVE · Dota 2», 2 матча, топ-матч со счётом', banner && !banner.classList.contains('hidden') && /LIVE · Dota 2/.test(banner.textContent)
    && /2 матча из ленты идут прямо сейчас/.test(banner.textContent) && /Team Spirit\s*24:17\s*Gaimin Gladiators/.test(banner.textContent), banner && banner.textContent);

  console.log('\n== Список');
  banner.click(); await sleep(1500);
  check('экран открыт, подсвечены «Матчи»', !$('dotalive').classList.contains('hidden') && ($$('.nav-btn.active')[0] || {}).dataset?.tab === 'matches');
  check('справочник героев загружен', !!w.DOTA_CONST && w.DOTA_CONST.heroes[8][0] === 'Juggernaut');
  const cards = $$('#dl-body .dl-card');
  check('3 карточки: 2 идут + 1 «скоро»', cards.length === 3 && $$('#dl-body button.dl-card.live').length === 2 && $$('#dl-body div.dl-card.soon').length === 1, cards.map((c) => c.className));
  check('Team Liquid — OG (нет в ленте ставок) не показан', !/Liquid/.test($('dl-body').textContent));
  check('«скоро»: Team Falcons vs Aurora, «Ждём трансляцию», не кликается', /Team Falcons/.test(cards[2].textContent) && /Ждём трансляцию/.test(cards[2].textContent) && /vs/.test(cards[2].querySelector('.dl-sc').textContent) && !cards[2].dataset.action);
  check('карточка 1: время 31:xx, лига, BO3 и серия 1:0, счёт 24:17', /31:\d\d/.test(cards[0].textContent) && /BO3 · серия 1:0/.test(cards[0].textContent) && /24\s*:\s*17/.test(cards[0].querySelector('.dl-sc').textContent), cards[0].textContent.replace(/\s+/g, ' '));
  check('карточка 1: по 5 иконок героев и плашка преимущества', cards[0].querySelectorAll('.dl-heroes img.dl-hico').length === 10 && !!cards[0].querySelector('.dl-lead'));
  check('карточка 2: «Драфт», 3 выбранных героя из 10', /Драфт/.test(cards[1].textContent) && cards[1].querySelectorAll('img.dl-hico').length === 3);
  check('подпись источника: Steam, задержку задаёт организатор, список — каждые 5 с', /Данные: Steam · задержку данных задаёт организатор турнира \(обычно 2–15 мин\) · обновление каждые 5 с/.test($('dl-body').textContent));
  check('кнопки проверки источников кэфов у обычного игрока нет', !d.querySelector('[data-action="dl-probe"]'));

  console.log('\n== Матч');
  cards[0].click(); await sleep(1200);
  const body = $('dl-body');
  check('табло: Team Spirit 24 : 17 Gaimin Gladiators', /Team Spirit/.test(body.querySelector('.dl-board').textContent) && body.querySelector('.dl-big').textContent.replace(/\s/g, '') === '24:17');
  const c0 = $('dl-clock').textContent;
  check('часы игры идут', /^31:\d\d$/.test(c0), c0);
  check('полоса преимущества и зрители', !!body.querySelector('.dl-bar i') && /48\s?210 зрителей/.test(body.textContent));
  const st = body.querySelector('.dl-stats').textContent;
  check('статистика: башни 8/11, бараки 6/6, Рошан через 5:12', /8\/11/.test(st) && /6\/6/.test(st) && /Рошан возродится через 5:12/.test(st), st.replace(/\s+/g, ' '));
  check('мини-карта: 10 героев, один павший с таймером 23', body.querySelectorAll('.dl-map .dl-pin').length === 10 && body.querySelectorAll('.dl-map .dl-pin.dead').length === 1 && /23/.test(body.querySelector('.dl-pin.dead text').textContent));
  console.log('\n== Мини-карта патча 7.42a');
  const mc = body.querySelector('.dl-mapcard');
  check('картинка карты 7.42a с нашего сервера, подпись патча, время суток', mc && /\/web\/dotamap\/map_7\.42a\.webp$/.test(mc.querySelector('img.dl-mapimg').getAttribute('src'))
    && /патч 7\.42a/.test(mc.querySelector('.dl-sub').textContent) && /день/.test(mc.querySelector('.dl-sub').textContent), mc && mc.querySelector('.dl-sub').textContent);
  check('22 башни: у Radiant разрушено 3 (маска 1974), у Dire — 7 (маска 1796)', mc.querySelectorAll('.dl-b.tower').length === 22
    && mc.querySelectorAll('.dl-b.tower.r.down').length === 3 && mc.querySelectorAll('.dl-b.tower.d.down').length === 7);
  check('12 бараков: у Dire разрушено 2 (маска 51), 2 трона', mc.querySelectorAll('.dl-b.rax').length === 12 && mc.querySelectorAll('.dl-b.rax.down').length === 2
    && mc.querySelectorAll('.dl-b.rax.d.down').length === 2 && mc.querySelectorAll('.dl-b.fort').length === 2 && !mc.querySelector('.dl-b.fort.threat'));
  check('Рошан: 31-я минута, день → верхняя яма, убит, таймер 5:12', mc.querySelectorAll('.dl-o.rosh').length === 2 && mc.querySelectorAll('.dl-o.rosh.on').length === 1
    && mc.querySelector('.dl-o.rosh.on.dead') && /5:12/.test(mc.querySelector('.dl-o.rosh.on').textContent) && /верхняя яма|убит/.test(mc.querySelector('.dl-maplegend').textContent));
  check('Торментор — на противоположной стороне (справа снизу)', mc.querySelectorAll('.dl-o.torm.on').length === 1 && /Торментор · справа снизу/.test(mc.querySelector('.dl-maplegend').textContent));
  check('аванпосты, Twin Gates, лотосы на карте', mc.querySelectorAll('.dl-o.outpost').length === 2 && mc.querySelectorAll('.dl-o.gate').length === 2 && mc.querySelectorAll('.dl-o.lotus').length === 2);

  console.log('\n== Live-ставки');
  const bc = body.querySelector('.dl-bet');
  check('блок «📈 Live-ставки»: 2 рынка, 4 кнопки с кэфами, лимит 10 000 000', bc && bc.querySelectorAll('.dl-mk').length === 2 && bc.querySelectorAll('.dl-odd').length === 4
    && /Победа на карте 2/.test(bc.textContent) && /Победа в матче \(BO3, live\)/.test(bc.textContent) && /10\s000\s000/.test(bc.textContent), bc && bc.textContent.replace(/\s+/g, ' '));
  const odd = bc.querySelector('.dl-odd.r[data-m="map"]');
  const oddVal = parseFloat(odd.querySelector('b').textContent);
  check('кэф Spirit на карту — число > 1', oddVal > 1, odd.textContent);
  odd.click(); await sleep(200);
  const slip = () => body.querySelector('.dl-slip');
  check('купон открылся: Team Spirit, кэф, поле суммы', slip() && /Team Spirit/.test(slip().textContent) && !!slip().querySelector('#dl-amt'));
  const amt = slip().querySelector('#dl-amt'); amt.value = '250000'; amt.dispatchEvent(new w.Event('input'));
  check('возможная выплата посчитана', /Возможная выплата: [\d\s]+ PTS/.test(slip().textContent));

  check('пики и баны: 10 пиков, 14 банов', body.querySelectorAll('.dl-draft .dl-hico.pick').length === 10 && body.querySelectorAll('.dl-draft .dl-hico.ban').length === 14);
  const rows = body.querySelectorAll('.dl-team .dl-pl');
  check('10 игроков', rows.length === 10, rows.length);
  check('игрок: ник Yatoro, герой Juggernaut, K/D/A, 5 предметов + пустой слот', /Yatoro/.test(rows[0].textContent) && /Juggernaut · ур\. \d+/.test(rows[0].textContent)
    && /^\d+\/\d+\/\d+$/.test(rows[0].querySelector('.dl-pl-num b').textContent) && rows[0].querySelectorAll('img.dl-item').length === 5 && rows[0].querySelectorAll('i.dl-item.empty').length === 1, rows[0].textContent.replace(/\s+/g, ' '));
  check('павший игрок отмечен (☠ 23 с)', rows[6].classList.contains('dead') && /☠ 23 с/.test(rows[6].textContent));
  check('без примечания «нет подробной статистики»', !/подробная статистика игроков не передаётся/.test(body.textContent));
  check('экран матча: реальная задержка из Steam (~2 мин), без плашки «отстают» при 2 минутах', /задержка данных ~2 мин \(задаёт организатор турнира\)/.test(body.textContent) && !body.querySelector('.dl-lag'));
  check('экран матча: «обновление каждые 5 с» (частота от сервера)', /обновление каждые 5 с/.test(body.textContent), body.querySelector('.rtp-note:last-child') && body.querySelector('.rtp-note:last-child').textContent);
  const r0 = w.__mreq;
  await sleep(5600);
  check('через 5,6 с телефон сам запросил матч ещё раз (ровно 1 раз)', w.__mreq - r0 === 1, [r0, w.__mreq]);
  check('плашка «Матч из ленты ставок», ставки закрыты', /Матч из ленты ставок/.test(body.textContent) && /Приём ставок закрыт/.test(body.textContent));
  check('часы ушли вперёд', $('dl-clock').textContent !== c0, [c0, $('dl-clock').textContent]);
  check('купон пережил автообновление: сумма 250000 на месте', slip() && slip().querySelector('#dl-amt').value === '250000');
  const bal0 = M.state.me.balance;
  slip().querySelector('[data-action="dl-place"]').click(); await sleep(700);
  check('после «Поставить» — отсчёт «Принимаем ставку…»', slip() && /Принимаем ставку/.test(slip().textContent), slip() && slip().textContent.replace(/\s+/g, ' '));
  await sleep(6500);
  check('через 5 с ставка принята: купон закрыт, тост', !slip() && /Ставка принята/.test($('toast').textContent), $('toast').textContent);
  check('баланс уменьшился на 250 000 (± награды за уровень)', M.state.me.balance <= bal0 - 250000 + 50000 && M.state.me.balance < bal0, [bal0, M.state.me.balance]);
  check('«Мои live-ставки»: 1 ставка «В игре»', body.querySelectorAll('.dl-my-row.pending').length === 1 && /Team Spirit — победа \(карта 2\)/.test(body.querySelector('.dl-my').textContent));

  console.log('\n== Назад и драфт');
  d.querySelector('[data-action="dl-back"]').click(); await sleep(1000);
  check('«← Все матчи» вернул список', $$('#dl-body .dl-card').length === 3);
  $$('#dl-body .dl-card')[1].click(); await sleep(1000);
  check('драфт: часы «Драфт», без полосы золота, карта со зданиями, но без героев', $('dl-clock').textContent === 'Драфт' && !body.querySelector('.dl-bar')
    && body.querySelectorAll('.dl-map .dl-b.tower').length === 22 && !body.querySelector('.dl-map .dl-pin'));
  check('драфт без скорборда (OpenDota-уровень данных) — live-ставок нет', /Live-ставки — только при полных данных Steam/.test(body.textContent) && !body.querySelector('.dl-odd'));
  check('драфт: состав по 5 игроков, «выбирает героя» у невыбравших', $$('#dl-body .dl-team .dl-pl').length === 10 && /выбирает героя/.test(body.textContent));
  check('драфт: примечание про подробную статистику', /подробная статистика игроков не передаётся/.test(body.textContent));
  check('драфт: ставки ещё открыты — кнопка «Поставить»', !!body.querySelector('[data-action="dl-bet"]'));

  console.log('\n== Уход с экрана');
  await M.showTab('matches'); await sleep(600);
  const DLs = M.dotaLive.state;
  check('опрос остановлен при уходе с экрана', !DLs.timer && !DLs.tick);
  const r1 = w.__mreq; await sleep(5600);
  check('после ухода запросов матча больше нет', w.__mreq === r1, [r1, w.__mreq]);
  check('лента матчей на месте', !$('matches').classList.contains('hidden'));

  console.log('\nОшибки страницы:', errors.length ? errors : 'нет');
  check('без JS-ошибок', errors.length === 0, errors.join('\n'));
  console.log(`\nИтого: ${okc} ✓, ${bad} ✗`);
  w.close();
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
