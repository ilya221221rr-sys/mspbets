/* ==========================================================
   MSPBETS — новогодние игры: Кено, «Подарки под ёлкой», Хай-Лоу.
   Результат всегда определяет сервер (extras/newgames.py), здесь только отрисовка.
   Подключается после остальных скриптов и использует мост window.MSP.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, fail, fmt, haptic, U } = M;
  const $ = (id) => document.getElementById(id);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;
  const esc = U.esc;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const lite = () => document.documentElement.classList.contains('lite');
  const x2 = (n) => { n = Number(n); return (n >= 100 ? Math.round(n) : n.toFixed(2).replace(/\.?0+$/, '')) ; };
  const mx = (n) => 'x' + x2(n);
  const navGames = () => $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'games'));
  const res = (id, cls, text) => { const r = $(id); if (r) { r.className = 'res-pop ' + cls; r.textContent = text; } };
  const sec = (id, html) => { const s = document.createElement('section'); s.id = id; s.className = 'panel hidden'; s.innerHTML = html; main.insertBefore(s, anchor); return s; };

  // ---------- карточки в хабе игр ----------
  const hub = document.querySelector('#games .hub');
  if (hub) {
    hub.insertAdjacentHTML('afterbegin', `
      <button class="hub-card wide" data-tab="gifts" style="--hc:#FF5D5D"><span class="ng-new">NEW</span><span class="hub-ico">🎁</span><span class="hub-name">Подарки под ёлкой</span><span class="hub-sub">3 коробки · открой одну · до x1000 · RTP 96%</span></button>
      <button class="hub-card wide" data-tab="keno" style="--hc:#5BC8FF"><span class="ng-new">NEW</span><span class="hub-ico">❄️</span><span class="hub-name">Кено «Снежинки»</span><span class="hub-sub">40 чисел · выбери до 10 · до x10 000 · RTP ≈ 96%</span></button>
      <button class="hub-card wide" data-tab="hilo" style="--hc:#7CFFB2"><span class="ng-new">NEW</span><span class="hub-ico">🃏</span><span class="hub-name">Хай-Лоу</span><span class="hub-sub">Выше или ниже? Серия растёт · забирай когда хочешь · RTP 97%</span></button>`);
  }
  const back = '<button class="back" type="button" data-tab="games">← Игры</button>';

  // ==========================================================
  //  КЕНО
  // ==========================================================
  sec('keno', `${back}
    <div class="panel-head"><h2>Кено «Снежинки»</h2><p>Выбери от 1 до 10 чисел — сервер вытянет 10 снежинок из 40. Чем больше совпадений, тем выше множитель.</p></div>
    <div class="gcard">
      <div class="mines-info"><div><small>Выбрано</small><b id="kn-cnt">0 / 10</b></div><div><small>Совпало</small><b id="kn-hit">—</b></div><div><small>Множитель</small><b id="kn-mult">—</b></div></div>
      <div class="kn-grid" id="kn-grid"></div>
      <div class="res-pop" id="kn-res"></div>
      <div class="kn-pay" id="kn-pay"></div>
      <div class="btn-row" style="margin:8px 0"><button class="btn btn-ghost" type="button" data-action="kn-auto">🎲 Случайные 5</button><button class="btn btn-ghost" type="button" data-action="kn-clear">Очистить</button></div>
      ${U.betBox('kn-bet', 100)}
      <button class="btn btn-primary btn-block btn-lg" type="button" style="margin-top:10px" id="kn-play" data-action="kn-play">Играть</button>
      <div class="rtp-note" id="kn-rtp">Числа выбираешь ты, вытягивает сервер. Таблица выплат показана выше и зависит от того, сколько чисел выбрано.</div>
    </div>`);
  const KN = { cfg: null, picks: new Set(), busy: false, shown: false };
  function knGrid() {
    let h = '';
    for (let i = 1; i <= 40; i++) h += `<button type="button" class="kn-cell" data-action="kn-pick" data-n="${i}">${i}</button>`;
    $('kn-grid').innerHTML = h;
  }
  function knRender() {
    $$('#kn-grid .kn-cell').forEach((c) => { c.classList.toggle('on', KN.picks.has(Number(c.dataset.n))); });
    const k = KN.picks.size;
    $('kn-cnt').textContent = k + ' / 10';
    const t = KN.cfg && KN.cfg.tables[String(k)];
    $('kn-pay').innerHTML = t
      ? '<span class="kn-pl">Угадал →</span>' + Object.keys(t).map((h) => `<span class="kn-pc" data-h="${h}"><b>${h}</b><i>${mx(t[h])}</i></span>`).join('')
      : '<span class="kn-pl">Выбери числа — появится таблица выплат</span>';
    if (KN.cfg && k) $('kn-rtp').textContent = `Выбрано ${k} — RTP этой ставки ${String(KN.cfg.rtp[String(k)]).replace('.', ',')}%. Числа вытягивает сервер.`;
  }
  M.tabs.keno = async () => {
    navGames();
    if (!KN.cfg) { try { KN.cfg = await api('/api/v2/ng/keno/config'); } catch (e) { fail(e); } }
    if (!$('kn-grid').children.length) knGrid();
    knRender();
  };
  M.actions['kn-pick'] = (el) => {
    if (KN.busy) return;
    if (KN.shown) { KN.shown = false; $$('#kn-grid .kn-cell').forEach((c) => c.classList.remove('hit', 'draw', 'miss')); res('kn-res', '', ''); $('kn-hit').textContent = '—'; $('kn-mult').textContent = '—'; }
    const n = Number(el.dataset.n);
    if (KN.picks.has(n)) KN.picks.delete(n);
    else if (KN.picks.size < 10) KN.picks.add(n);
    else { haptic('error'); return; }
    haptic('light'); knRender();
  };
  M.actions['kn-clear'] = () => { if (KN.busy) return; KN.picks.clear(); KN.shown = false; $$('#kn-grid .kn-cell').forEach((c) => c.classList.remove('hit', 'draw', 'miss')); res('kn-res', '', ''); knRender(); };
  M.actions['kn-auto'] = () => {
    if (KN.busy) return;
    KN.picks.clear(); KN.shown = false; $$('#kn-grid .kn-cell').forEach((c) => c.classList.remove('hit', 'draw', 'miss')); res('kn-res', '', '');
    while (KN.picks.size < 5) KN.picks.add(1 + Math.floor(Math.random() * 40));
    haptic('light'); knRender();
  };
  M.actions['kn-play'] = async () => {
    if (KN.busy) return;
    if (!KN.picks.size) { fail(new Error('Выбери хотя бы одно число')); return; }
    KN.busy = true; const btn = $('kn-play'); btn.disabled = true;
    try {
      const picks = [...KN.picks];
      const r = await post('/api/v2/ng/keno/play', { bet: U.bet('kn-bet'), picks });
      KN.shown = true;
      $$('#kn-grid .kn-cell').forEach((c) => c.classList.remove('hit', 'draw', 'miss'));
      const cells = Object.fromEntries($$('#kn-grid .kn-cell').map((c) => [c.dataset.n, c]));
      let hits = 0;
      for (const n of r.draw) {
        const c = cells[n]; const mine = KN.picks.has(n);
        c.classList.add(mine ? 'hit' : 'draw'); if (mine) hits++;
        $('kn-hit').textContent = hits + ' из ' + picks.length; haptic(mine ? 'medium' : 'light');
        if (!lite()) await sleep(120);
      }
      picks.forEach((n) => { if (!r.draw.includes(n)) cells[n].classList.add('miss'); });
      $('kn-hit').textContent = r.hits.length + ' из ' + picks.length;
      $('kn-mult').textContent = r.mult ? mx(r.mult) : 'x0';
      $$('#kn-pay .kn-pc').forEach((p) => p.classList.toggle('now', Number(p.dataset.h) === r.hits.length));
      res('kn-res', r.payout > 0 ? (r.win ? 'win' : '') : 'lose', r.payout > 0 ? `${r.win ? 'Выигрыш' : 'Возврат части'}: +${fmt(r.payout)} PTS (${mx(r.mult)})` : 'Мимо — повезёт в следующий раз');
      haptic(r.win ? 'success' : 'light'); U.after(r);
    } catch (e) { fail(e); } finally { KN.busy = false; btn.disabled = false; }
  };

  // ==========================================================
  //  ПОДАРКИ ПОД ЁЛКОЙ
  // ==========================================================
  const GF_MODES = [
    { key: 'cozy', name: 'Тихая ночь', sub: 'до x5' }, { key: 'snow', name: 'Снежный ком', sub: 'до x40' }, { key: 'santa', name: 'Дед Мороз', sub: 'до x1000' },
  ];
  sec('gifts', `${back}
    <div class="panel-head"><h2>Подарки под ёлкой</h2><p>Выбери режим, поставь и открой одну из трёх коробок. Что внутри — решает сервер.</p></div>
    <div class="gcard">
      <div class="gf-tree" aria-hidden="true">🎄</div>
      <div class="gf-boxes" id="gf-boxes">${[0, 1, 2].map((i) => `<button type="button" class="gf-box" data-action="gf-open" data-i="${i}"><span class="gf-ico">🎁</span><b class="gf-val"></b></button>`).join('')}</div>
      <div class="res-pop" id="gf-res">Выбери коробку</div>
      <div class="label">Режим</div>
      <div class="tw-levels" id="gf-modes">${GF_MODES.map((m, i) => `<button type="button" class="tw-lv${i === 0 ? ' active' : ''}" data-action="gf-mode" data-v="${m.key}"><b>${m.name}</b><small>${m.sub}</small></button>`).join('')}</div>
      <div class="gf-prizes" id="gf-prizes"></div>
      <div style="margin-top:10px">${U.betBox('gf-bet', 100)}</div>
      <div class="rtp-note" id="gf-rtp">Ставка списывается при открытии коробки. Нажми на любую из трёх — они равноценны.</div>
    </div>`);
  const GF = { cfg: null, mode: 'cozy', busy: false, opened: false };
  function gfPrizes() {
    const m = GF.cfg && GF.cfg.modes.find((x) => x.key === GF.mode);
    if (!m) return;
    $('gf-prizes').innerHTML = '<span class="kn-pl">Внутри может быть:</span>' + ['0', ...m.prizes].map((p) => `<span class="kn-pc"><i>${mx(p)}</i></span>`).join('');
    $('gf-rtp').textContent = `RTP режима «${m.name}» — ${String(m.rtp).replace('.', ',')}%. Ставка списывается при открытии коробки.`;
  }
  function gfReset() {
    $$('#gf-boxes .gf-box').forEach((b) => { b.className = 'gf-box'; b.querySelector('.gf-ico').textContent = '🎁'; b.querySelector('.gf-val').textContent = ''; });
    GF.opened = false;
  }
  M.tabs.gifts = async () => {
    navGames();
    if (!GF.cfg) { try { GF.cfg = await api('/api/v2/ng/gifts/config'); } catch (e) { fail(e); } }
    gfReset(); res('gf-res', '', 'Выбери коробку'); gfPrizes();
  };
  M.actions['gf-mode'] = (el) => {
    if (GF.busy) return; GF.mode = el.dataset.v; haptic('light');
    $$('#gf-modes .tw-lv').forEach((b) => b.classList.toggle('active', b === el)); gfPrizes();
  };
  M.actions['gf-open'] = async (el) => {
    if (GF.busy) return;
    if (GF.opened) gfReset();
    GF.busy = true;
    const i = Number(el.dataset.i), boxes = $$('#gf-boxes .gf-box');
    try {
      boxes[i].classList.add('shake');
      const r = await post('/api/v2/ng/gifts/open', { bet: U.bet('gf-bet'), mode: GF.mode, box: i });
      haptic('medium'); if (!lite()) await sleep(450);
      boxes.forEach((b, k) => {
        const v = r.boxes[k]; b.classList.remove('shake'); b.classList.add('open', k === i ? 'mine' : 'dim', v >= 1 ? 'good' : 'empty');
        b.querySelector('.gf-ico').textContent = v >= 100 ? '👑' : v >= 10 ? '💎' : v >= 1 ? '🎊' : v > 0 ? '🍬' : '🕸️';
        b.querySelector('.gf-val').textContent = v ? mx(v) : 'пусто';
      });
      GF.opened = true;
      res('gf-res', r.win ? 'win' : r.payout ? '' : 'lose', r.payout ? `${r.win ? '🎉 ' : ''}+${fmt(r.payout)} PTS (${mx(r.mult)})` : 'Пустая коробка — попробуй другую!');
      haptic(r.win ? 'success' : 'light'); U.after(r);
    } catch (e) { boxes[i].classList.remove('shake'); fail(e); } finally { GF.busy = false; }
  };

  // ==========================================================
  //  ХАЙ-ЛОУ
  // ==========================================================
  const RK = { 1: 'A', 11: 'J', 12: 'Q', 13: 'K' };
  const SU = ['♠', '♥', '♦', '♣'];
  const rk = (n) => RK[n] || String(n);
  const cardHtml = (n, s, cls) => `<div class="hl-card ${cls || ''} ${s === 1 || s === 2 ? 'red' : ''}"><b>${rk(n)}</b><i>${SU[s] || '♠'}</i></div>`;
  sec('hilo', `${back}
    <div class="panel-head"><h2>Хай-Лоу</h2><p>Следующая карта выше или ниже? Ничья засчитывается в твою пользу. Серия угаданных карт растит множитель.</p></div>
    <div class="gcard">
      <div class="mines-info"><div><small>Множитель</small><b id="hl-mult">1.00x</b></div><div><small>Карт подряд</small><b id="hl-steps">0</b></div><div><small>Забрать</small><b id="hl-cash">0</b></div></div>
      <div class="hl-table"><div class="hl-hist" id="hl-hist"></div><div class="hl-main" id="hl-main"><div class="hl-card back">?</div></div></div>
      <div class="res-pop" id="hl-res"></div>
      <div id="hl-setup">
        ${U.betBox('hl-bet', 100)}
        <button class="btn btn-primary btn-block btn-lg" type="button" style="margin-top:10px" data-action="hl-start">Раздать карту</button>
      </div>
      <div id="hl-play" class="hidden">
        <div class="btn-row hl-btns">
          <button class="btn hl-hi" type="button" id="hl-hi" data-action="hl-guess" data-d="hi">⬆ Выше<small></small></button>
          <button class="btn hl-lo" type="button" id="hl-lo" data-action="hl-guess" data-d="lo">⬇ Ниже<small></small></button>
        </div>
        <button class="btn btn-warn btn-block btn-lg" type="button" id="hl-cashout" style="margin-top:10px" data-action="hl-cash">Забрать</button>
      </div>
      <div class="rtp-note">Колода бесконечная: каждая карта выпадает с шансом 1/13. Множитель за шаг = 97% / шанс угадать. Дойдёшь до x1000 — выигрыш зачислится сам. RTP 97%.</div>
    </div>`);
  const HL = { st: null, busy: false };
  function hlRender(over) {
    const st = HL.st;
    $('hl-setup').classList.toggle('hidden', !!st);
    $('hl-play').classList.toggle('hidden', !st);
    $('hl-mult').textContent = st ? Number(st.mult).toFixed(2) + 'x' : '1.00x';
    $('hl-steps').textContent = st ? st.steps : '0';
    $('hl-cash').textContent = st ? fmt(st.cashout) : '0';
    if (st) {
      $('hl-main').innerHTML = cardHtml(st.card, st.suit, 'cur');
      $('hl-hist').innerHTML = (st.history || []).slice(-6).map((h) => `<span class="hl-chip ${h.s === 1 || h.s === 2 ? 'red' : ''}">${rk(h.c)}${SU[h.s]}<em>${h.d === 'hi' ? '⬆' : '⬇'}</em></span>`).join('');
      ['hi', 'lo'].forEach((d) => {
        const o = st.options[d], b = $('hl-' + d);
        b.disabled = HL.busy || !o.ok;
        b.querySelector('small').textContent = o.ok ? `${String(o.p).replace('.', ',')}% · ${mx(o.mult)}` : 'выиграет всегда';
      });
      const cb = $('hl-cashout'); cb.disabled = HL.busy || !st.steps;
      cb.textContent = st.steps ? `Забрать ${fmt(st.cashout)} PTS` : 'Угадай хотя бы одну карту';
    } else if (!over) { $('hl-main').innerHTML = '<div class="hl-card back">?</div>'; $('hl-hist').innerHTML = ''; }
  }
  M.tabs.hilo = async () => {
    navGames();
    try { const d = await api('/api/v2/ng/hilo/state'); HL.st = d.active ? d : null; } catch (_) { HL.st = null; }
    res('hl-res', '', ''); hlRender();
  };
  M.actions['hl-start'] = async () => {
    if (HL.busy) return; HL.busy = true;
    try {
      const r = await post('/api/v2/ng/hilo/start', { bet: U.bet('hl-bet') });
      HL.st = r.state; res('hl-res', '', 'Выше или ниже?'); U.after(r); haptic('medium');
    } catch (e) { fail(e); } finally { HL.busy = false; hlRender(); }
  };
  M.actions['hl-guess'] = async (el) => {
    if (HL.busy || !HL.st) return; HL.busy = true; hlRender();
    const prev = HL.st;
    try {
      const r = await post('/api/v2/ng/hilo/guess', { dir: el.dataset.d });
      if (r.state) { HL.st = r.state; res('hl-res', 'win', `Угадал! Теперь ${Number(r.state.mult).toFixed(2)}x`); haptic('light'); }
      else if (r.done) { HL.st = null; $('hl-main').innerHTML = cardHtml(r.next, r.next_suit, 'cur flip'); res('hl-res', 'win', `Потолок! +${fmt(r.payout)} PTS (${mx(r.mult)})`); U.after(r); haptic('success'); }
      else { HL.st = null; $('hl-main').innerHTML = cardHtml(r.next, r.next_suit, 'cur flip bad'); $('hl-hist').innerHTML = ''; res('hl-res', 'lose', `Выпала ${rk(r.next)}${SU[r.next_suit]} — не угадал. Ставка сгорела`); U.after(r); haptic('error'); }
    } catch (e) { fail(e); if (/активной/.test(e.message)) HL.st = null; else HL.st = prev; }
    finally { HL.busy = false; hlRender(true); }
  };
  M.actions['hl-cash'] = async () => {
    if (HL.busy || !HL.st) return; HL.busy = true;
    try {
      const r = await post('/api/v2/ng/hilo/cashout');
      HL.st = null; res('hl-res', 'win', `+${fmt(r.payout)} PTS (${mx(r.mult)})`); U.after(r); haptic('success');
    } catch (e) { fail(e); } finally { HL.busy = false; hlRender(true); }
  };
})();
