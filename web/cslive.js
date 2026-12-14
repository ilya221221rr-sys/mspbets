/* ==========================================================
   MSPBETS — 🔴 CS2 live прямо в ленте матчей (extras/cslive.py).
   Над списком матчей — блок «LIVE · CS2»: идущие матчи CS2 ИЗ ЛЕНТЫ СТАВОК, которые букмекер ведёт в live:
   счёт по картам и раунды идущей карты, live-ставки «Победа на карте N» и «Победа в матче» (кэфы — live-линия,
   приём через 5 с по свежей линии). Обновление раз в 5 с, пока лента открыта и приложение на переднем плане;
   если live-матчей нет — раз в 30 с. app.js не трогаем: блок — постоянный узел внутри #matches.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, fail, fmt, esc, haptic } = M;
  const $ = (id) => document.getElementById(id);
  const matches = $('matches');
  if (!matches) return;

  const FAST = 5000, SLOW = 30000;
  const CS = { games: [], timer: 0, busy: false, slip: null, odds: {}, placing: false, my: {}, myAt: 0 };

  const box = document.createElement('section');
  box.id = 'cs-live'; box.className = 'csl hidden';
  matches.insertBefore(box, matches.querySelector('.toolbar') || $('event-list') || null);
  const slipEl = document.createElement('div');
  slipEl.className = 'csl-slip';

  const initials = (n) => String(n || '?').replace(/[^\p{L}\p{N}\s]/gu, '').trim().split(/\s+/).filter(Boolean).map((w) => w[0]).join('').slice(0, 2).toUpperCase() || '?';
  const logo = (t) => (t.logo && /^https?:\/\//.test(t.logo)
    ? `<span class="csl-logo"><img src="${esc(t.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.textContent='${esc(initials(t.name))}'"></span>`
    : `<span class="csl-logo">${esc(initials(t.name))}</span>`);
  const ord = (n) => `${n}-я карта`;
  const plural = (n) => { const a = n % 10, b = n % 100; return a === 1 && b !== 11 ? 'матч' : a >= 2 && a <= 4 && (b < 12 || b > 14) ? 'матча' : 'матчей'; };
  const game = (eid) => CS.games.find((g) => g.event_id === eid) || null;

  // компактная карточка: лига и раунды — строкой сверху, команды со счётом по картам — одной строкой,
  // рынки — две строки «Карта N / Матч» с кнопками П1 / П2 (колонки — под хозяином и гостем)
  const short = (m, g) => (m.key === 'map' ? `Карта ${g.map_no}` : 'Матч');
  function card(g) {
    const r = g.rounds;
    const flashes = {};
    const mk = g.markets.map((m) => {
      const lab = `<span class="csl-mk-t" title="${esc(m.title)}">${esc(short(m, g))}</span>`;
      if (!m.open || !m.odds) return `<div class="csl-mk">${lab}<div class="csl-closed" title="${esc(m.title)}">🔒 ${esc(m.reason || 'Закрыт')}</div></div>`;
      const btn = (k) => {
        const id = `${g.event_id}:${m.key}:${k}`, o = m.odds[k], was = CS.odds[id];
        const dir = was && o !== was ? (o > was ? 'up' : 'down') : '';
        flashes[id] = o;
        const sel = CS.slip && CS.slip.eid === g.event_id && CS.slip.market === m.key && CS.slip.pick === k;
        return `<button type="button" class="csl-odd ${dir}${sel ? ' sel' : ''}" data-action="csl-pick" data-e="${g.event_id}" data-m="${m.key}" data-p="${k}"
          aria-label="${esc(m.title)}: ${esc(g[k].name)} ${o.toFixed(2)}"><span>${k === 'home' ? 'П1' : 'П2'}</span><b>${o.toFixed(2)}${dir === 'up' ? '▲' : dir === 'down' ? '▼' : ''}</b></button>`;
      };
      return `<div class="csl-mk">${lab}${btn('home')}${btn('away')}</div>`;
    }).join('');
    Object.assign(CS.odds, flashes);
    const mine = CS.my[g.event_id] || [];
    const my = mine.slice(0, 2).map((b) => `<div class="csl-my-row ${b.status}"><span>${esc(b.label)}</span><span>${fmt(b.amount)} × ${Number(b.odds).toFixed(2)}</span><b>${
      { pending: '⏳', won: '✅', lost: '❌', refund: '↩️', cashed: '💸' }[b.status] || ''}</b></div>`).join('');
    return `<article class="csl-card" data-e="${g.event_id}">
      <div class="csl-head"><span class="csl-lg">${esc(g.league || 'CS2')}${g.best_of ? ' · BO' + g.best_of : ''}</span>
        <span class="csl-sub">${ord(g.map_no)}${r ? ` <b>${r[0]}:${r[1]}</b>` : ''}</span></div>
      <div class="csl-teams">
        <div class="csl-team">${logo(g.home)}<span>${esc(g.home.name)}</span></div>
        <div class="csl-score" title="Счёт по картам"><b>${g.maps[0]}</b><i>:</i><b>${g.maps[1]}</b></div>
        <div class="csl-team r"><span>${esc(g.away.name)}</span>${logo(g.away)}</div>
      </div>
      <div class="csl-mks">${mk}</div>
      ${g.best_of && g.best_of > 1 ? `<button type="button" class="esm-more" data-action="esm-open" data-id="${g.event_id}">🎮 Ещё рынки: счёт серии, тоталы, раунды</button>` : ''}
      ${M.streams ? M.streams.btn(g.event_id) : ''}
      <div class="csl-slot"></div>
      ${my ? `<div class="csl-my"><div class="csl-my-h">Мои live-ставки${mine.length > 2 ? ` · ещё ${mine.length - 2} в «Истории»` : ''}</div>${my}</div>` : ''}
    </article>`;
  }

  const SHOW = 2;   // сколько матчей видно сразу — остальные по кнопке «Ещё»
  const LS = 'csl_collapsed';
  CS.collapsed = (() => { try { return localStorage.getItem(LS) === '1'; } catch (_) { return false; } })();
  CS.more = false;
  function render() {
    if (!CS.games.length) { box.classList.add('hidden'); box.innerHTML = ''; slipEl.remove(); return; }
    const focused = document.activeElement && document.activeElement.id === 'csl-amt';
    slipEl.remove();
    const n = CS.games.length, g0 = CS.games[0];
    // купон открыт у матча за пределами первых SHOW — показываем все
    const slipIdx = CS.slip ? CS.games.findIndex((g) => g.event_id === CS.slip.eid) : -1;
    const all = CS.more || slipIdx >= SHOW;
    const list = CS.collapsed ? [] : all ? CS.games : CS.games.slice(0, SHOW);
    const peek = CS.collapsed ? `<span class="csl-peek">${esc(g0.home.name)} <b>${g0.maps[0]}:${g0.maps[1]}</b> ${esc(g0.away.name)}</span>` : '';
    box.classList.toggle('collapsed', CS.collapsed);
    box.innerHTML = `<button type="button" class="csl-top" data-action="csl-fold" aria-expanded="${!CS.collapsed}">
        <span class="csl-dot"></span><span class="csl-ttl"><b>LIVE · CS2</b><small>${n} ${plural(n)} из ленты · обновление раз в 5 с</small></span>
        ${peek}<span class="csl-chev">${CS.collapsed ? '▾' : '▴'}</span></button>
      ${list.map(card).join('')}
      ${!CS.collapsed && n > SHOW ? `<button type="button" class="csl-more" data-action="csl-more">${all ? 'Свернуть' : `Ещё ${n - SHOW} ${plural(n - SHOW)}`}</button>` : ''}`;
    box.classList.remove('hidden');
    renderSlip();
    if (focused) { const i = $('csl-amt'); if (i) i.focus(); }
  }
  M.actions['csl-fold'] = () => {
    if (CS.slip && CS.slip.wait) return;
    haptic('light');
    CS.collapsed = !CS.collapsed;
    if (CS.collapsed) CS.slip = null;
    try { localStorage.setItem(LS, CS.collapsed ? '1' : '0'); } catch (_) { /* приватный режим */ }
    render();
  };
  M.actions['csl-more'] = () => { haptic('light'); CS.more = !CS.more; render(); };

  function curMarket() {
    const s = CS.slip, g = s && game(s.eid);
    return g ? g.markets.find((m) => m.key === s.market) || null : null;
  }
  function renderSlip() {
    const s = CS.slip, g = s && game(s.eid);
    const slot = g && box.querySelector(`.csl-card[data-e="${g.event_id}"] .csl-slot`);
    if (!s || !slot) { slipEl.remove(); return; }
    const m = curMarket();
    const o = m && m.open && m.odds ? m.odds[s.pick] : null;
    const reason = !m ? 'Рынок недоступен' : !m.open ? (m.reason || 'Рынок закрыт') : '';
    const was = s.odds, changed = o && was && o !== was && !s.wait;
    if (o && !s.wait) s.odds = o;
    const prev = slipEl.querySelector('#csl-amt');
    const amt = prev ? prev.value : String(s.amount || Math.min(1000000, g.max));
    slipEl.innerHTML = `<div class="csl-slip-head"><b>${esc(g[s.pick].name)}</b><small>${esc(m ? m.title : '')}</small><button type="button" class="csl-x" data-action="csl-x" aria-label="Закрыть">✕</button></div>
      <div class="csl-slip-odds">Кэф <b>${s.odds ? s.odds.toFixed(2) : '—'}</b>${changed ? ` <em class="${o > was ? 'up' : 'down'}">${o > was ? '▲' : '▼'} было ${was.toFixed(2)}</em>` : ''}</div>
      <div class="amount-row"><input id="csl-amt" class="input" type="number" inputmode="numeric" min="${g.min}" max="${g.max}" value="${esc(amt)}"></div>
      <div class="csl-chips">${[100000, 1000000, 5000000].map((v) => `<button type="button" class="chip" data-action="csl-amt" data-v="${v}">${v >= 1e6 ? v / 1e6 + 'M' : v / 1e3 + 'K'}</button>`).join('')}<button type="button" class="chip" data-action="csl-amt" data-v="max">MAX</button></div>
      <div class="csl-pay" id="csl-pay"></div>
      <div class="csl-note">Приём через ${g.delay || 5} с по свежему кэфу · выкуп — в «Истории»</div>
      ${s.wait ? `<div class="csl-wait">⏳ Принимаем ставку… <b id="csl-wait">${Math.max(1, Math.ceil((s.waitUntil - Date.now()) / 1000))}</b></div>`
        : `<button type="button" class="btn btn-primary csl-place" data-action="csl-place" ${reason ? 'disabled' : ''}>${reason ? esc(reason) : 'Поставить'}</button>`}`;
    slot.appendChild(slipEl);
    const inp = slipEl.querySelector('#csl-amt');
    const pay = () => { const a = Math.floor(Number(inp.value) || 0); $('csl-pay').textContent = s.odds && a > 0 ? `Возможная выплата: ${fmt(Math.floor(a * Math.round(s.odds * 100) / 100))} PTS` : ''; s.amount = a; };
    inp.oninput = pay; pay();
  }

  M.actions['csl-pick'] = (el) => {
    haptic('light');
    if (CS.slip && CS.slip.wait) return;
    const eid = Number(el.dataset.e), g = game(eid), m = g && g.markets.find((x) => x.key === el.dataset.m);
    CS.slip = { eid, market: el.dataset.m, pick: el.dataset.p, odds: m && m.odds ? m.odds[el.dataset.p] : null, amount: CS.slip ? CS.slip.amount : 0 };
    render();
    setTimeout(() => { const i = $('csl-amt'); if (i) i.scrollIntoView({ behavior: 'smooth', block: 'center' }); }, 50);
  };
  M.actions['csl-x'] = () => { if (CS.slip && CS.slip.wait) return; CS.slip = null; render(); };
  M.actions['csl-amt'] = (el) => {
    const i = $('csl-amt'), g = CS.slip && game(CS.slip.eid); if (!i || !g) return;
    const bal = Math.floor((M.state && M.state.me && M.state.me.balance) || 0) || g.max;
    i.value = el.dataset.v === 'max' ? Math.max(g.min, Math.min(g.max, bal)) : el.dataset.v;
    i.dispatchEvent(new Event('input'));
  };
  M.actions['csl-place'] = async () => {
    const s = CS.slip, g = s && game(s.eid); if (!s || !g || CS.placing) return;
    const amount = Math.floor(Number(($('csl-amt') || {}).value) || 0);
    if (amount < g.min || amount > g.max) { fail(new Error(`Ставка от ${fmt(g.min)} до ${fmt(g.max)} PTS`)); return; }
    CS.placing = true;
    try {
      let odds = s.odds;
      for (let attempt = 0; attempt < 3; attempt++) {
        const st = await M.post('/api/v2/cslive/bet/start', { event_id: s.eid, market: s.market, pick: s.pick, odds, amount });
        if (st.changed) {
          const yes = await M.dialog({ title: 'Кэф изменился', text: `Новый кэф: ${st.odds.toFixed(2)} (был ${odds.toFixed(2)}). Поставить ${fmt(amount)} PTS по новому кэфу?`, okText: 'Поставить', cancelText: 'Отмена' });
          if (!yes) return;
          odds = st.odds; continue;
        }
        s.wait = true; s.waitUntil = Date.now() + (st.wait || 5) * 1000; s.odds = odds; renderSlip();
        const tick = setInterval(() => { const w = $('csl-wait'); if (w) w.textContent = Math.max(1, Math.ceil((s.waitUntil - Date.now()) / 1000)); }, 250);
        let r;
        try {
          await M.sleep(Math.max(0, s.waitUntil - Date.now()) + 150);
          r = await M.post('/api/v2/cslive/bet/confirm', { token: st.token });
          while (r && r.wait && !r.ok) { await M.sleep(r.wait * 1000 + 100); r = await M.post('/api/v2/cslive/bet/confirm', { token: st.token }); }
        } finally { clearInterval(tick); s.wait = false; }
        if (r.changed) {
          renderSlip();
          const yes = await M.dialog({ title: 'Кэф изменился', text: `За 5 секунд кэф упал: ${r.was.toFixed(2)} → ${r.odds.toFixed(2)}. Поставить ${fmt(amount)} PTS по новому кэфу?`, okText: 'Поставить', cancelText: 'Отмена' });
          if (!yes) return;
          odds = r.odds; continue;
        }
        if (r.ok) {
          if (M.U && M.U.after) M.U.after(r);
          haptic('success'); M.ok(`🔴 Ставка принята: ${r.label} · кф ${r.odds.toFixed(2)}`);
          CS.slip = null; await loadMy(true); render();
        }
        return;
      }
    } catch (e) { if (CS.slip) CS.slip.wait = false; fail(e); render(); }
    finally { CS.placing = false; }
  };

  async function loadMy(force) {
    if (!CS.games.length || (!force && Date.now() - CS.myAt < 60000)) return;
    CS.myAt = Date.now();
    try {
      const r = await api('/api/v2/cslive/mybets');
      const by = {};
      (r.bets || []).forEach((b) => { (by[b.event_id] = by[b.event_id] || []).push(b); });
      CS.my = by;
    } catch (_) { /* не критично */ }
  }

  const visible = () => !document.hidden && !matches.classList.contains('hidden');
  async function load() {
    if (CS.busy) return;
    CS.busy = true;
    try {
      const d = await api('/api/v2/cslive/live');
      CS.games = d.games || [];
      await loadMy(false);
      if (!(CS.slip && CS.slip.wait)) render(); else renderSlip();
    } catch (_) { /* следующая попытка по таймеру */ } finally { CS.busy = false; }
  }
  function loop() {
    clearTimeout(CS.timer);
    CS.timer = setTimeout(async () => { if (visible()) await load(); loop(); }, CS.games.length ? FAST : SLOW);
  }
  document.addEventListener('visibilitychange', () => { if (visible()) load(); });
  const prevLeave = M.leave;
  M.leave = (name) => { if (name === 'matches') setTimeout(() => { if (visible()) load(); }, 60); if (prevLeave) prevLeave(name); };
  load(); loop();
  M.cslive = { load, render, state: CS };
})();
