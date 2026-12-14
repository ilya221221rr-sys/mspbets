/* ==========================================================
   MSPBETS — 🎮 доп. рынки киберспорта (extras/esmarkets.py).
   • Карточки Dota 2 / CS2 в ленте: метка источника кэфов П1/П2 («📈 линия» — Fonbet, «🧮 модель» — Эло) и кнопка
     «🎮 Карты, счёт серии, тоталы +N» → окно со всеми рынками (вкладки «Серия», «Карта 1…»).
   • Live: кнопка «🎮 Ещё рынки» в карточках CS2 live и Dota 2 Live (data-action="esm-open" data-id=…) — то же окно
     в live-режиме: обновление раз в 5 с, приём в два шага (заявка → подтверждение через 5 с по свежей линии).
   • Админу в окне — «🛠 Факторы Fonbet»: сырые факторы матча с сервера (номера фор/тоталов карт и раундов).
   app.js не трогаем: кнопки добавляются наблюдателем за #event-list, обработчики — через MSP.actions.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M) return;
  const { api, post, ok, fail, toast, fmt, esc, haptic } = M;
  const U = () => M.U || { after() {} };
  const $ = (id) => document.getElementById(id);
  const ES = { avail: {}, at: 0, loading: null, ev: null, tab: 'series', sel: null, timer: 0, busy: false, wait: 0, probe: null };
  const ST = { pending: ['⏳', 'В игре'], won: ['✅', 'Выигрыш'], lost: ['❌', 'Проигрыш'], refund: ['↩️', 'Возврат'], cashed: ['💸', 'Выкуплена'] };

  // ---------------- карточки ленты ----------------
  function loadAvail(force) {
    if (!force && Date.now() - ES.at < 60000) return Promise.resolve(ES.avail);
    if (ES.loading) return ES.loading;
    ES.loading = api('/api/v2/esm/available').then((d) => { ES.avail = (d && d.events) || {}; ES.at = Date.now(); return ES.avail; })
      .catch(() => ES.avail).finally(() => { ES.loading = null; });
    return ES.loading;
  }
  function inject() {
    document.querySelectorAll('#event-list .match').forEach((card) => {
      const a = ES.avail[card.dataset.id];
      let btn = card.querySelector('.esm-btn'), badge = card.querySelector('.esm-src');
      if (!a) { if (btn) btn.remove(); if (badge) badge.remove(); return; }
      const head = card.querySelector('.match-head');
      const bh = `${a.src === 'fonbet' ? '📈 линия' : '🧮 модель'}${a.bo ? ' · BO' + a.bo : ''}`;
      const title = a.src === 'fonbet' ? 'П1/П2 — по линии букмекера (без его маржи) + наша маржа 8%' : 'П1/П2 — по нашей модели (рейтинг Эло): матча нет в линии букмекера';
      if (head && !badge) head.insertAdjacentHTML('beforeend', `<span class="esm-src ${a.src === 'fonbet' ? 'fon' : 'mdl'}" title="${esc(title)}">${bh}</span>`);
      else if (badge && badge.textContent !== bh) { badge.textContent = bh; badge.className = `esm-src ${a.src === 'fonbet' ? 'fon' : 'mdl'}`; badge.title = title; }
      if (!a.n) { if (btn) btn.remove(); return; }
      const html = `🎮 Карты, счёт серии, тоталы <b>+${a.n}</b>`;
      if (btn) { if (btn.dataset.h !== html) { btn.innerHTML = html; btn.dataset.h = html; } return; }
      const odds = card.querySelector('.odds');
      if (!odds) return;
      const anchor = card.querySelector('.mk-btn') || odds;
      anchor.insertAdjacentHTML('afterend', `<button type="button" class="esm-btn" data-action="esm-open" data-id="${esc(card.dataset.id)}">${html}</button>`);
      card.querySelector('.esm-btn').dataset.h = html;
    });
  }
  const list = $('event-list');
  if (list) {
    let t = 0;
    const run = () => { clearTimeout(t); t = setTimeout(async () => { await loadAvail(); inject(); }, 80); };
    new MutationObserver(run).observe(list, { childList: true, subtree: true });
    run();
    setInterval(() => { if (!document.hidden) loadAvail(true).then(inject); }, 120000);
  }

  // ---------------- окно рынков ----------------
  function ensure() {
    let m = $('esm-modal');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'esm-modal'; m.className = 'modal hidden'; m.dataset.action = 'esm-backdrop';
    m.innerHTML = `<div class="sheet tall esm-sheet" role="dialog" aria-modal="true" aria-label="Доп. рынки матча">
      <div class="sheet-head"><div class="sheet-title">🎮 Все рынки</div><button class="icon-btn" type="button" data-action="esm-close" aria-label="Закрыть"><svg class="ico"><use href="#i-x"/></svg></button></div>
      <div id="esm-body"></div>
      <div id="esm-slip" class="esm-slip hidden">
        <div class="esm-slip-top"><div><small>Ваш выбор</small><b id="esm-sel-label"></b></div><div class="esm-slip-odd"><small>Кэф</small><b id="esm-sel-odds"></b></div>
          <button class="icon-btn" type="button" data-action="esm-unsel" aria-label="Убрать"><svg class="ico"><use href="#i-x"/></svg></button></div>
        <div class="esm-amt"><input id="esm-amount" class="input" type="number" min="100" value="1000" inputmode="numeric" aria-label="Сумма ставки">
          <button class="chip" type="button" data-action="esm-chip" data-v="10000">10K</button><button class="chip" type="button" data-action="esm-chip" data-v="100000">100K</button><button class="chip" type="button" data-action="esm-chip" data-v="max">MAX</button></div>
        <button class="btn btn-primary esm-submit" type="button" id="esm-submit" data-action="esm-submit">Поставить</button>
      </div></div>`;
    document.body.appendChild(m);
    $('esm-amount').addEventListener('input', slip);
    return m;
  }
  const isOpen = () => { const m = $('esm-modal'); return !!m && !m.classList.contains('hidden'); };
  const findIt = (d, mk, pk) => { for (const g of (d && d.groups) || []) for (const it of g.items) if (it.market === mk && it.pick === pk) return { g, it }; return null; };

  function betRow(b) {
    const s = ST[b.status] || ['•', b.status];
    const right = b.status === 'won' ? `<b class="esm-win">+${fmt(b.payout)}</b>` : b.status === 'lost' ? `<b class="esm-lose">−${fmt(b.amount)}</b>`
      : b.status === 'pending' ? `<b>${fmt(b.amount)}<small>выплата ${fmt(b.potential)}</small></b>` : `<b>${fmt(b.payout || b.amount)}</b>`;
    return `<div class="esm-bet"><span>${s[0]}</span><div><b>${esc(b.label)} · ${Number(b.odds).toFixed(2)}</b><small>${b.phase === 'live' ? 'Live · ' : ''}${s[1]}</small></div>${right}</div>`;
  }
  function render() {
    const d = ES.ev, body = $('esm-body');
    if (!body) return;
    if (!d) { body.innerHTML = '<div class="esm-load">Загружаем рынки…</div>'; return; }
    const live = d.phase === 'live';
    const score = live && d.score ? `<div class="esm-score"><span class="esm-live">LIVE</span> Счёт серии <b>${d.score[0]}:${d.score[1]}</b>${d.map_no ? ` · идёт карта ${d.map_no}` : ''}${d.rounds ? ` · раунды <b>${d.rounds[0]}:${d.rounds[1]}</b>` : ''}</div>` : '';
    const head = `<div class="esm-match"><b>${esc(d.home)}</b><i>vs</i><b>${esc(d.away)}</b><small>${esc(d.sport)}${d.league ? ' · ' + esc(d.league) : ''}${d.bo ? ' · BO' + d.bo : ''}</small></div>${score}`;
    const mine = (d.my_bets || []).length ? `<div class="esm-sub">Мои ставки на матч</div>${d.my_bets.slice(0, 8).map(betRow).join('')}` : '';
    const admin = d.admin ? `<button type="button" class="btn btn-ghost esm-probe-btn" data-action="esm-probe">🛠 Факторы Fonbet (видно только админу)</button><pre id="esm-probe" class="esm-probe${ES.probe ? '' : ' hidden'}">${esc(ES.probe || '')}</pre>` : '';
    if (!d.groups.length) {
      body.innerHTML = head + `<div class="esm-closed">🔒 ${esc(d.reason || 'Рынков сейчас нет')}</div>` + mine + admin;
      return;
    }
    if (!d.tabs.some((t) => t.key === ES.tab)) ES.tab = d.tabs[0].key;
    const tabs = `<div class="esm-tabs">${d.tabs.map((t) => `<button type="button" class="chip${t.key === ES.tab ? ' active' : ''}" data-action="esm-tab" data-k="${esc(t.key)}">${esc(t.title)}</button>`).join('')}</div>`;
    const groups = d.groups.filter((g) => g.tab === ES.tab).map((g) => `<div class="esm-group"><div class="esm-gt">${esc(g.title)}${g.items.some((i) => i.src === 'fonbet') ? ' <em title="Кэф по линии букмекера + наша маржа">линия</em>' : ''}</div>
      <div class="esm-grid c${g.cols || 2}">${g.items.map((it) => {
        const sel = ES.sel && ES.sel.market === it.market && ES.sel.pick === it.pick;
        return `<button type="button" class="odd esm-odd${sel ? ' selected' : ''}" data-action="esm-pick" data-m="${esc(it.market)}" data-p="${esc(it.pick)}"><span>${esc(it.label)}</span><b>${Number(it.odds).toFixed(2)}</b></button>`;
      }).join('')}</div></div>`).join('');
    const note = live
      ? `Live: ставка принимается через ${d.delay || 5} с по свежей линии — если кэф упадёт, попросим подтвердить заново. До ${fmt(d.max)} PTS.`
      : `Кэфы — из линии букмекера, где она есть, иначе из силы команд по кэфам матча; маржа ${String(d.margin).replace('.', ',')}%. До ${fmt(d.max)} PTS.`;
    body.innerHTML = head + tabs + groups +
      `<div class="esm-note">${esc(note)} Несыгранная карта, отмена матча или нет надёжного итога (счёт раундов, статистика карты) — возврат ставки.</div>` + mine + admin;
  }
  function slip() {
    const s = ES.sel, box = $('esm-slip');
    if (!box) return;
    if (!s) { box.classList.add('hidden'); return; }
    box.classList.remove('hidden');
    $('esm-sel-label').textContent = s.full;
    $('esm-sel-odds').textContent = Number(s.odds).toFixed(2);
    const a = Math.floor(Number($('esm-amount').value)) || 0, b = $('esm-submit');
    if (ES.wait > 0) { b.textContent = `⏳ Принимаем… ${ES.wait} с`; b.disabled = true; return; }
    b.disabled = ES.busy;
    b.textContent = a >= 100 ? `Поставить ${fmt(a)} · выплата ${fmt(Math.floor(a * s.odds))}` : 'Поставить (от 100)';
  }
  async function load(id, keep) {
    const d = await api('/api/v2/esm/event/' + id);
    if (d.event_id !== ES.openId) return;
    ES.ev = d;
    if (ES.sel) {
      const f = findIt(d, ES.sel.market, ES.sel.pick);
      if (f && keep) ES.sel = { ...ES.sel, odds: f.it.odds };
      else if (!f && ES.wait <= 0) ES.sel = null;
    }
    render(); slip();
    clearTimeout(ES.timer);
    if (d.phase === 'live' && isOpen()) ES.timer = setTimeout(() => { if (isOpen() && !document.hidden) load(id, true).catch(() => {}); }, 5000);
  }
  M.actions['esm-open'] = async (el) => {
    haptic('light');
    ensure().classList.remove('hidden');
    clearTimeout(ES.timer);
    ES.ev = null; ES.sel = null; ES.tab = 'series'; ES.probe = null; ES.wait = 0; ES.openId = Number(el.dataset.id);
    render(); slip();
    try { await load(ES.openId); }
    catch (e) { $('esm-body').innerHTML = `<div class="esm-closed">${esc(e.message)}</div>`; }
  };
  const close = () => { const m = $('esm-modal'); if (m) m.classList.add('hidden'); clearTimeout(ES.timer); };
  M.actions['esm-close'] = close;
  M.actions['esm-backdrop'] = (el, e) => { if (e.target === el) close(); };
  M.actions['esm-tab'] = (el) => { ES.tab = el.dataset.k; haptic('light'); render(); };
  M.actions['esm-pick'] = (el) => {
    const f = findIt(ES.ev, el.dataset.m, el.dataset.p);
    if (!f || ES.wait > 0) return;
    const same = ES.sel && ES.sel.market === f.it.market && ES.sel.pick === f.it.pick;
    ES.sel = same ? null : { market: f.it.market, pick: f.it.pick, odds: f.it.odds, full: `${f.g.title}: ${f.it.label}` };
    haptic('light'); render(); slip();
  };
  M.actions['esm-unsel'] = () => { if (ES.wait > 0) return; ES.sel = null; render(); slip(); };
  M.actions['esm-chip'] = (el) => {
    const max = Math.min((ES.ev && ES.ev.max) || 10000000, Math.floor((M.state.me && M.state.me.balance) || 0));
    $('esm-amount').value = el.dataset.v === 'max' ? Math.max(100, max) : el.dataset.v; slip();
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  function done(r) {
    ok(`Ставка принята: ${r.label} · ${Number(r.odds).toFixed(2)}`);
    U().after(r);
    ES.sel = null;
    ES.at = 0;
  }
  M.actions['esm-submit'] = async () => {
    const s = ES.sel, d = ES.ev;
    const amount = Math.floor(Number($('esm-amount').value));
    if (!s || !d || ES.busy) return;
    if (!(amount >= 100)) return toast('Минимальная ставка — 100 PTS', 'err');
    ES.busy = true; slip();
    try {
      const r = await post('/api/v2/esm/bet', { event_id: d.event_id, market: s.market, pick: s.pick, amount, odds: s.odds });
      if (r.changed) { s.odds = r.odds; toast(`Кэф изменился: теперь ${Number(r.odds).toFixed(2)}. Проверьте и поставьте ещё раз`, 'err'); return; }
      if (r.token) {
        let left = Number(r.wait) || 5;
        while (left > 0) { ES.wait = Math.ceil(left); slip(); await sleep(Math.min(1000, left * 1000)); left -= 1; }
        ES.wait = 0;
        let c = await post('/api/v2/esm/bet/confirm', { token: r.token });
        for (let i = 0; i < 3 && c && !c.ok && c.wait; i++) { await sleep(c.wait * 1000); c = await post('/api/v2/esm/bet/confirm', { token: r.token }); }
        if (c.changed) { s.odds = c.odds; toast(`Кэф изменился: ${Number(c.was).toFixed(2)} → ${Number(c.odds).toFixed(2)}. Подтвердите заново`, 'err'); return; }
        if (!c.ok) throw new Error('Ставка не принята — попробуйте ещё раз');
        done(c);
      } else done(r);
      await load(d.event_id).catch(() => {});
    } catch (e) {
      fail(e);
      load(d.event_id, true).catch(() => {});
    } finally { ES.busy = false; ES.wait = 0; render(); slip(); }
  };
  M.actions['esm-probe'] = async () => {
    const d = ES.ev;
    if (!d) return;
    ES.probe = 'Запрос к линии с сервера…'; render();
    try { ES.probe = JSON.stringify(await api('/api/v2/esm/admin/factors?event_id=' + d.event_id), null, 1); }
    catch (e) { ES.probe = 'Ошибка: ' + e.message; }
    render();
  };
})();
