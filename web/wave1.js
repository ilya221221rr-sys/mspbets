/* ==========================================================
   MSPBETS — первая волна MSP 3.0:
     • 🔥 бонус к экспрессу (+5% … +50%) и 🛡 страховка экспресса — прямо в купонах
     • 🎁 фрибеты: кнопка «Фрибетом» в купоне П1/X/П2, в окне рынков и в экспрессе+
     • 🎟 сезонный пропуск: 30 уровней за ставки месяца, бесплатная и премиум-дорожки
     • 📜 ставки на доп. рынки и экспрессы+ — в общей «Истории ставок» с карточкой ставки
     • 🔗 «Поделиться» любой ставкой: друг открывает ссылку и ставит так же
   Подключается после plus.js и использует мосты window.MSP и MSP.plus.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U || !M.plus) return;
  const { api, post, toast, ok, fail, dialog, fmt, esc, haptic, state, U } = M;
  const P = M.plus;
  const tg = M.tg;
  const $ = (id) => document.getElementById(id);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const main = document.querySelector('main.main');
  const anchor = $('history');
  const panel = (id, html) => { const s = document.createElement('section'); s.id = id; s.className = 'panel hidden'; s.innerHTML = html; main.insertBefore(s, anchor); return s; };
  const back = (to, label) => `<button class="back" type="button" data-tab="${to}">← ${label}</button>`;
  const head = (t, p) => `<div class="panel-head"><h2>${t}</h2>${p ? `<p>${p}</p>` : ''}</div>`;
  const navTo = (tab) => $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
  const short = (n) => { n = Number(n) || 0; const f = (v, k = 10) => (Math.round(v * k) / k).toString().replace('.', ','); return n >= 1e9 ? f(n / 1e9, 100) + 'B' : n >= 1e6 ? f(n / 1e6, 100) + 'M' : n >= 1e3 ? f(n / 1e3) + 'K' : String(n); };
  const dt = (iso) => { try { return new Date(iso).toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); } catch (_) { return ''; } };
  const o2 = (v) => Number(v || 0).toFixed(2);
  const loading = '<div class="skeleton"></div><div class="skeleton"></div>';
  const pay = (amount, odds) => Math.floor(Number(amount) * Math.round(Number(odds) * 100) / 100);
  const pickText = (title, c) => { try { return M.pickText(title, c); } catch (_) { return { '1': 'П1', X: 'Ничья', '2': 'П2' }[c] || c; } };
  const plural = (n, a, b, c) => { const m10 = n % 10, m100 = n % 100; return m10 === 1 && m100 !== 11 ? a : m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20) ? b : c; };
  const daysLeft = (iso) => { const ms = new Date(iso) - Date.now(); if (ms <= 0) return 'сегодня'; const d = Math.floor(ms / 864e5), h = Math.floor(ms % 864e5 / 36e5); return d ? `${d} ${plural(d, 'день', 'дня', 'дней')}` : `${h} ч`; };

  const W = { sum: null, at: 0, loading: null, rules: null, hist: [], fb: {}, perks: {}, sp: null };
  const DEF_RULES = { boost: { 3: 5, 4: 10, 5: 15, 6: 20, 7: 25, 8: 30, 9: 35, 10: 40, 11: 45, 12: 50 }, boost_min_odds: 1.3, boost_cap: 1000000, ins_min_legs: 4, ins_min_odds: 1.3, ins_cap: 100000, fb_days: 7 };
  const R = () => W.rules || DEF_RULES;

  // ==========================================================
  //  Сводка: правила, фрибеты, пропуск (один лёгкий запрос, кэш 20 с)
  // ==========================================================
  function loadSum(force) {
    if (!force && W.sum && Date.now() - W.at < 20000) return Promise.resolve(W.sum);
    if (W.loading) return W.loading;
    W.loading = api('/api/v2/wave1/summary').then((d) => { W.sum = d; W.rules = d.rules; W.at = Date.now(); syncUi(); return d; })
      .catch(() => W.sum).finally(() => { W.loading = null; });
    return W.loading;
  }
  const fbList = () => (W.sum && W.sum.freebets) || [];
  function syncUi() {
    const n = fbList().length;
    $$('.w1-fb-btn').forEach((b) => { b.classList.toggle('hidden', !n); const c = b.querySelector('i'); if (c) c.textContent = n; });
    perkLines();
    passBanner();
    cbPopup();
  }

  // ==========================================================
  //  🔥 Бонус к экспрессу и 🛡 страховка: подсказки в купонах
  // ==========================================================
  function boostPct(n) { const b = R().boost; const max = Math.max(...Object.keys(b).map(Number)); return n >= 3 ? Number(b[Math.min(n, max)] || 0) : 0; }
  function perkHtml(odds, amount) {
    if (odds.length < 2) return '';
    const r = R();
    const n = odds.filter((o) => o >= r.boost_min_odds).length;
    const pct = boostPct(n);
    const total = Math.round(odds.reduce((a, o) => a * o, 1) * 100) / 100;
    const lines = [];
    if (pct) {
      const bonus = Math.min(r.boost_cap, Math.floor(Math.max(0, pay(amount, total) - amount) * pct / 100));
      const next = boostPct(n + 1);
      lines.push(`<div class="w1-perk on">🔥 <span>Бонус экспресса <b>+${pct}%</b>${amount >= 1 ? ` · <b>+${fmt(bonus)}</b> PTS к выигрышу` : ''}${next > pct && odds.length < 12 ? `<small>ещё 1 событие с кф ≥ ${o2(r.boost_min_odds)} → +${next}%</small>` : ''}</span></div>`);
    } else {
      lines.push(`<div class="w1-perk">🔥 <span>Ещё ${3 - n} ${plural(3 - n, 'событие', 'события', 'событий')} с кф ≥ ${o2(r.boost_min_odds)} — и бонус <b>+5%</b> к выигрышу<small>до +50% за 12 событий</small></span></div>`);
    }
    const ins = odds.length >= r.ins_min_legs && odds.every((o) => o >= r.ins_min_odds);
    lines.push(ins
      ? `<div class="w1-perk on">🛡 <span>Застрахован: не зайдёт одно событие — вернём ставку фрибетом<small>до ${fmt(r.ins_cap)} PTS · ставки фрибетом не страхуются</small></span></div>`
      : `<div class="w1-perk">🛡 <span>Страховка — от ${r.ins_min_legs} событий, у каждого кф ≥ ${o2(r.ins_min_odds)}</span></div>`);
    return lines.join('');
  }
  function perkBox(parent, id, beforeSel) {
    if (!parent) return null;
    let box = $(id);
    if (!box) { box = document.createElement('div'); box.id = id; box.className = 'w1-perks'; const ref = parent.querySelector(beforeSel); parent.insertBefore(box, ref || null); }
    return box;
  }
  function perkLines() {
    const mxp = $('mx-panel');
    if (mxp) {
      const box = perkBox(mxp.querySelector('.express-body'), 'w1-mx-perk', '.express-foot');
      const legs = P.MX.legs.filter((l) => !l.closed);
      if (box) { const h = perkHtml(legs.map((l) => Number(l.odds)), Math.floor(Number(($('mx-amount') || {}).value)) || 0); if (box.dataset.h !== h) { box.innerHTML = h; box.dataset.h = h; } }
      fbButton(mxp.querySelector('.btn-row'), 'w1-fb-mx');
    }
    const exp = $('express-body');
    if (exp) {
      const box = perkBox(exp, 'w1-ex-perk', '.express-foot');
      const h = perkHtml((state.cart || []).map((i) => Number(i.odds)), Math.floor(Number(($('express-amount') || {}).value)) || 0);
      if (box && box.dataset.h !== h) { box.innerHTML = h; box.dataset.h = h; }
      fbButton(exp.querySelector('.btn-row'), 'w1-fb-ex');
    }
  }
  function fbButton(row, action) {
    if (!row || row.querySelector(`[data-action="${action}"]`)) return;
    row.insertAdjacentHTML('beforeend', `<button class="btn w1-fb-btn${fbList().length ? '' : ' hidden'}" type="button" data-action="${action}">🎁 Фрибетом <i>${fbList().length}</i></button>`);
  }
  const watch = (el, fn, opts = { childList: true, subtree: true }) => { if (el) new MutationObserver(fn).observe(el, opts); };
  let perkT = 0;
  const perkSoon = () => { clearTimeout(perkT); perkT = setTimeout(() => { perkLines(); if ((P.MX.legs.length || (state.cart || []).length)) loadSum(); }, 40); };
  watch($('cart-list'), perkSoon);
  document.addEventListener('input', (e) => { if (e.target && (e.target.id === 'mx-amount' || e.target.id === 'express-amount')) perkSoon(); });
  // купон экспресса+ создаётся лениво — ждём его появления
  const waitMx = new MutationObserver(() => { const p = $('mx-panel'); if (p) { waitMx.disconnect(); watch($('mx-list'), perkSoon); perkSoon(); } });
  if ($('mx-panel')) { watch($('mx-list'), perkSoon); perkSoon(); } else waitMx.observe(document.body, { childList: true, subtree: true });

  // ==========================================================
  //  🎁 Фрибеты: выбор жетона и ставка
  // ==========================================================
  function ensureFbModal() {
    let m = $('w1-fb-modal');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'w1-fb-modal'; m.className = 'modal modal-center hidden'; m.dataset.action = 'w1-fb-backdrop';
    m.innerHTML = '<div class="sheet w1-fb-sheet" role="dialog" aria-modal="true"><div class="sheet-head"><div class="sheet-title">🎁 Поставить фрибетом</div><button class="icon-btn" type="button" data-action="w1-fb-cancel" aria-label="Закрыть"><svg class="ico"><use href="#i-x"/></svg></button></div><div id="w1-fb-pick"></div></div>';
    document.body.appendChild(m);
    return m;
  }
  let fbResolve = null;
  function fbPick(odds, what) {
    const list = fbList();
    if (!list.length) { toast('Фрибетов пока нет — их дают страховка экспресса и сезонный пропуск', 'err'); return Promise.resolve(null); }
    const m = ensureFbModal();
    $('w1-fb-pick').innerHTML = `<div class="w1-fb-what">${esc(what)} · кф <b>${o2(odds)}</b></div>` + list.map((f) => `
      <button type="button" class="w1-fb-item" data-action="w1-fb-choose" data-id="${f.id}">
        <span class="w1-fb-am">🎁 ${fmt(f.amount)}</span>
        <span class="w1-fb-tx"><b>Чистый выигрыш ${fmt(Math.max(0, pay(f.amount, odds) - f.amount))} PTS</b><small>${esc(f.source_label)} · сгорит через ${daysLeft(f.expires_at)}</small></span>
      </button>`).join('') + '<div class="muted-note">Баланс не списывается. При выигрыше получаешь выигрыш без суммы фрибета, при отмене матча фрибет вернётся.</div>';
    m.classList.remove('hidden');
    return new Promise((res) => { fbResolve = res; });
  }
  const fbClose = (v) => { const m = $('w1-fb-modal'); if (m) m.classList.add('hidden'); if (fbResolve) { const r = fbResolve; fbResolve = null; r(v); } };
  M.actions['w1-fb-choose'] = (el) => fbClose(fbList().find((f) => f.id === Number(el.dataset.id)) || null);
  M.actions['w1-fb-cancel'] = () => fbClose(null);
  M.actions['w1-fb-backdrop'] = (el, e) => { if (e.target === el) fbClose(null); };

  async function fbUse(body, fb) {
    const r = await post('/api/v2/freebets/use', { ...body, freebet_id: fb.id });
    haptic('success');
    ok(`🎁 Ставка фрибетом ${fmt(r.amount)} принята · кф ${o2(r.odds)} · чистый выигрыш ${fmt(r.net_win)} PTS`);
    U.after(r);
    W.sum.freebets = fbList().filter((f) => f.id !== fb.id); syncUi();
    loadSum(true);
    return r;
  }
  M.actions['w1-fb-mx'] = async (el) => {
    const legs = P.MX.legs;
    if (legs.length < 2) return toast('Минимум 2 события с разных матчей', 'err');
    if (legs.some((l) => l.closed)) return toast('Убери из купона закрытые матчи', 'err');
    await loadSum();
    const total = Math.round(legs.reduce((a, l) => a * l.odds, 1) * 100) / 100;
    const fb = await fbPick(total, `Экспресс+ из ${legs.length} ${plural(legs.length, 'события', 'событий', 'событий')}`);
    if (!fb) return;
    el.disabled = true;
    try {
      await fbUse({ type: 'mx', legs: legs.map(({ event_id, market, pick, odds }) => ({ event_id, market, pick, odds })) }, fb);
      P.MX.legs.splice(0); P.mxSave(); P.mxRender(); if (M.renderEvents) M.renderEvents();
    } catch (e) {
      fail(e);
      if (/изменил|закрыт/i.test(e.message) && P.mxQuote) P.mxQuote(true);
    } finally { el.disabled = false; }
  };
  // обычный экспресс П1/X/П2 (старый купон внизу экрана)
  M.actions['w1-fb-ex'] = async (el) => {
    const cart = state.cart || [];
    if (cart.length < 2) return toast('Мин. 2 события для экспресса', 'err');
    await loadSum();
    const total = Math.round(cart.reduce((a, i) => a * Number(i.odds), 1) * 100) / 100;
    const fb = await fbPick(total, `Экспресс из ${cart.length} ${plural(cart.length, 'события', 'событий', 'событий')}`);
    if (!fb) return;
    el.disabled = true;
    try {
      await fbUse({ type: 'express', items: cart.map((i) => ({ event_id: i.eventId, choice: i.choice, odds: Number(i.odds) })) }, fb);
      // очистка купона — штатной кнопкой «Очистить» (её обработчик внутри app.js, наружу не экспортирован)
      const clr = document.querySelector('#express-body [data-action="express-clear"]');
      if (clr) clr.click(); else { state.cart = []; state.expressOpen = false; if (M.renderEvents) M.renderEvents(); }
      M.loadMe().catch(() => {});
    } catch (e) {
      fail(e);
      if (/изменил/i.test(e.message) && M.loadEvents) { // обновим кэфы в купоне по свежей линии
        try {
          await M.loadEvents();
          (state.cart || []).forEach((i) => { const ev = (state.events || []).find((x) => x.id === i.eventId); const o = ev && (i.choice === '1' ? ev.odds_1 : i.choice === 'X' ? ev.odds_x : ev.odds_2); if (o) i.odds = Number(o); });
          const t = $('cart-total'); if (t) t.textContent = (state.cart || []).reduce((a, i) => a * i.odds, 1).toFixed(2);
          perkSoon();
        } catch (_) {}
      }
    } finally { el.disabled = false; }
  };
  M.actions['w1-fb-mk'] = async (el) => {
    const s = P.MK.sel, d = P.MK.ev;
    if (!s || !d) return;
    await loadSum();
    const fb = await fbPick(s.odds, `${d.title} — ${P.fullLabel(s.market, s.label)}`);
    if (!fb) return;
    el.disabled = true;
    try {
      await fbUse(s.market === '1x2' ? { type: 'single', event_id: d.event_id, choice: s.pick, odds: s.odds } : { type: 'market', event_id: d.event_id, market: s.market, pick: s.pick, odds: s.odds }, fb);
      P.MK.sel = null; await P.mkLoad(d.event_id);
    } catch (e) { fail(e); if (/изменил/i.test(e.message)) { try { await P.mkLoad(d.event_id, true); } catch (_) {} } } finally { el.disabled = false; }
  };
  M.actions['w1-fb-slip'] = async (el) => {
    const s = state.slip;
    if (!s) return;
    await loadSum();
    const ev = (state.events || []).find((x) => x.id === s.eventId);
    const fb = await fbPick(s.odds, `${ev ? ev.title + ' — ' : ''}${ev ? pickText(ev.title, s.choice) : s.choice}`);
    if (!fb) return;
    el.disabled = true;
    try {
      await fbUse({ type: 'single', event_id: s.eventId, choice: s.choice, odds: s.odds }, fb);
      $('bet-slip-modal').classList.add('hidden');
      M.loadMe().catch(() => {});
    } catch (e) { fail(e); } finally { el.disabled = false; }
  };
  // кнопка в старом купоне одинара
  const slipBtn = $('slip-submit-btn');
  if (slipBtn) slipBtn.insertAdjacentHTML('afterend', '<button class="btn btn-block w1-fb-btn w1-fb-slip hidden" type="button" data-action="w1-fb-slip">🎁 Поставить фрибетом <i>0</i></button>');
  watch($('bet-slip-modal'), () => { if (!$('bet-slip-modal').classList.contains('hidden')) loadSum(); }, { attributes: true, attributeFilter: ['class'] });
  // кнопка в окне доп. рынков (оно создаётся при первом открытии)
  const origMkOpen = M.actions['mk-open'];
  M.actions['mk-open'] = (el, e) => {
    const sh = $('w1-shared'); if (sh) sh.classList.add('hidden');
    const p = origMkOpen(el, e);
    fbButton(document.querySelector('#mk-slip .mk-slip-btns'), 'w1-fb-mk');
    loadSum();
    return p;
  };

  // ==========================================================
  //  📜 История ставок: доп. рынки и экспрессы+ в общем списке
  // ==========================================================
  const LEG_ICON = { won: '✅', lost: '❌', void: '↩️', pending: '⏳', cashed: '💸' };
  const LEG_TXT = { won: 'Зашло', lost: 'Не зашло', void: 'Возврат', pending: 'Ожидает' };
  const keyOf = (b) => `${b.kind}:${b.id}`;
  const amountOf = (b) => Number(b.points != null ? b.points : b.amount);
  const oddsOf = (b) => Number(b.locked_odds != null ? b.locked_odds : b.odds);
  function legOdds(b) { return (b.legs || []).map((l) => Number(l.odds)); }
  function tagsFor(b) {
    const t = [], fb = W.fb[keyOf(b)], pk = W.perks[keyOf(b)];
    if (fb) t.push(`🎁 Фрибет ${fmt(fb.amount)}`);
    if (pk && pk.perk === 'boost') t.push(`🔥 +${pk.pct}% · +${fmt(pk.amount)}`);
    if (pk && pk.perk === 'insurance') t.push(`🛡 Фрибет ${fmt(pk.amount)}`);
    if (!pk && b.status === 'pending' && (b.kind === 'express' || b.kind === 'mx')) {
      const odds = legOdds(b), r = R();
      const pct = boostPct(odds.filter((o) => o >= r.boost_min_odds).length);
      if (pct) t.push(`🔥 +${pct}%`);
      if (!fb && odds.length >= r.ins_min_legs && odds.every((o) => o >= r.ins_min_odds)) t.push('🛡 Страховка');
    }
    return t.map((x) => `<span class="hist-tag w1-tag">${esc(x)}</span>`).join('');
  }
  function newHistBtn(b, i) {
    const cls = b.status === 'won' ? 'won' : b.status === 'lost' ? 'lost' : 'pending';
    const fb = W.fb[keyOf(b)];
    const st = b.status === 'won' ? `Выиграл: +${fmt(fb ? b.payout - fb.amount : b.payout)} PTS` : b.status === 'lost' ? 'Проиграл' : b.status === 'void' ? 'Возврат ставки' : 'В ожидании';
    const won = b.legs.filter((l) => l.status === 'won').length;
    const what = b.kind === 'mx' ? `Экспресс+ · ${b.legs.length} ${plural(b.legs.length, 'событие', 'события', 'событий')} · Зашло ${won} из ${b.legs.length}` : 'Исход: ' + esc(b.legs[0] ? b.legs[0].label : '');
    return `<button type="button" class="hist ${cls} w1-hist" data-action="w1-bet-open" data-i="${i}" data-w1="1">
      <div class="hist-top"><span class="hist-sport">${b.kind === 'mx' ? '🚀 Экспресс+' : '📊 ' + esc(b.sport || 'Доп. рынок')}</span><span class="hist-meta">Кф ${o2(b.odds)}</span></div>
      <div class="hist-title">${esc(b.title)}</div>
      <div class="hist-meta">${what} · Ставка: ${fmt(b.amount)} PTS${b.legs[0] && b.legs[0].score && b.kind === 'market' ? ` · Счёт ${esc(b.legs[0].score)}` : ''}</div>
      <div class="hist-status">${st}</div>${tagsFor(b)}
    </button>`;
  }
  let merging = false, mergeSeq = 0;
  async function histMerge() {
    const list = $('history-list');
    if (!list || merging) return;
    const my = ++mergeSeq;
    let d;
    try { d = await api('/api/v2/betcards/history'); } catch (_) { return; }
    if (my !== mergeSeq || list.querySelector('[data-w1-mark]') || list.querySelector('.skeleton')) return;
    merging = true;
    try {
      W.hist = d.bets || []; W.fb = d.freebets || {}; W.perks = d.perks || {}; if (d.rules) W.rules = d.rules;
      const items = [];
      $$('#history-list .hist[data-action="bet-open"]').forEach((n) => {
        const h = (state.history || [])[Number(n.dataset.idx)];
        if (!h) return;
        if (!n.querySelector('.w1-tag')) n.insertAdjacentHTML('beforeend', tagsFor(h));
        items.push({ t: h.created_at || '', n });
      });
      const tmp = document.createElement('div');
      tmp.innerHTML = W.hist.map(newHistBtn).join('');
      Array.from(tmp.children).forEach((n, i) => items.push({ t: W.hist[i].created_at || '', n }));
      if (W.hist.length) {
        items.sort((a, b) => (a.t < b.t ? 1 : a.t > b.t ? -1 : 0));
        list.replaceChildren(...items.map((x) => x.n));
      }
      const mark = document.createElement('i'); mark.hidden = true; mark.dataset.w1Mark = '1';
      list.appendChild(mark);
    } finally { merging = false; }
  }
  // старый код перерисовывает историю (открытие раздела, выкуп) — каждый раз доклеиваем новые рынки
  const histList = $('history-list');
  let histT = 0;
  watch(histList, () => {
    if (merging || !histList || histList.querySelector('[data-w1-mark]') || histList.querySelector('.skeleton')) return;
    if (histList.querySelector('.empty') && !state.history) return; // ошибка загрузки
    clearTimeout(histT); histT = setTimeout(histMerge, 30);
  }, { childList: true });
  const histHead = document.querySelector('#history .panel-head p');
  if (histHead) histHead.textContent = 'Все ставки: исходы, экспрессы, тоталы, форы, точный счёт и экспрессы+. Нажми на ставку — карточка и «Поделиться».';

  // ---------------- Карточка ставки ----------------
  function perksBlock(b) {
    const fb = W.fb[keyOf(b)], pk = W.perks[keyOf(b)], r = R(), rows = [];
    if (fb) rows.push(`🎁 Ставка фрибетом ${fmt(fb.amount)} PTS — при выигрыше начисляется чистый выигрыш, сумма фрибета не возвращается${fb.state === 'debt' ? ` · к удержанию ещё ${fmt(fb.owed)} PTS` : ''}`);
    if (pk && pk.perk === 'boost') rows.push(`🔥 Бонус к экспрессу +${pk.pct}%: начислено +${fmt(pk.amount)} PTS`);
    if (pk && pk.perk === 'insurance') rows.push(`🛡 Страховка экспресса: ставка возвращена фрибетом ${fmt(pk.amount)} PTS`);
    if (!pk && b.status === 'pending' && (b.kind === 'express' || b.kind === 'mx')) {
      const odds = legOdds(b), pct = boostPct(odds.filter((o) => o >= r.boost_min_odds).length);
      const amount = amountOf(b);
      if (pct) rows.push(`🔥 Зайдёт — бонус +${pct}% к чистому выигрышу (≈ +${fmt(Math.min(r.boost_cap, Math.floor(Math.max(0, pay(amount, oddsOf(b)) - amount) * pct / 100)))} PTS)`);
      if (!fb && odds.length >= r.ins_min_legs && odds.every((o) => o >= r.ins_min_odds)) rows.push(`🛡 Застрахован: не зайдёт одно событие — вернём ${fmt(Math.min(amount, r.ins_cap))} PTS фрибетом`);
    }
    return rows.length ? `<div class="w1-card-perks">${rows.map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : '';
  }
  function decorateOldCard() {
    const h = state.bet;
    if (!h || h._w1) return;
    const legs = $('bet-card-legs');
    if (legs && !legs.querySelector('.w1-card-perks')) legs.insertAdjacentHTML('beforeend', perksBlock(h));
    if (W.fb[keyOf(h)]) $('bet-cashout-btn').classList.add('hidden');
  }
  window.addEventListener('click', (e) => {
    if (e.target.closest && e.target.closest('[data-action="bet-open"]')) setTimeout(decorateOldCard, 0);
  }, true);
  // свежая цена выкупа приходит позже — ставкам фрибетом выкуп не показываем
  watch($('bet-cashout-btn'), () => { const h = state.bet, b = $('bet-cashout-btn'); if (h && (h._w1 || W.fb[keyOf(h)]) && !b.classList.contains('hidden')) b.classList.add('hidden'); }, { attributes: true, attributeFilter: ['class'] });

  function openNewCard(b) {
    state.bet = { ...b, _w1: true };
    const fb = W.fb[keyOf(b)], mx = b.kind === 'mx';
    $('bet-card-title').textContent = b.title;
    $('bet-card-sport').textContent = mx ? '🚀 Экспресс+' : `📊 Доп. рынок${b.sport ? ' · ' + b.sport : ''}`;
    $('bet-card-choice').textContent = mx ? `Экспресс+ · ${b.legs.length}` : (b.legs[0] ? b.legs[0].label : '—');
    $('bet-card-points').textContent = fb ? `🎁 ${fmt(b.amount)} фрибет` : `${fmt(b.amount)} PTS`;
    $('bet-card-odds').textContent = o2(b.odds);
    const label = $('bet-card-win-label'), win = $('bet-card-win');
    const net = (v) => (fb ? Math.max(0, v - b.amount) : v);
    if (b.status === 'lost') { label.textContent = 'Выигрыш'; win.textContent = '0 PTS'; }
    else if (b.status === 'void') { label.textContent = 'Возврат'; win.textContent = fb ? 'фрибет' : `${fmt(b.amount)} PTS`; }
    else if (b.status === 'won') { label.textContent = 'Выигрыш'; win.textContent = `${fmt(net(b.payout))} PTS`; }
    else { label.textContent = 'Возможный выигрыш'; win.textContent = `${fmt(net(pay(b.amount, b.odds)))} PTS`; }
    $('bet-card-banner').className = 'bet-banner' + (b.status === 'won' ? ' won' : b.status === 'lost' ? ' lost' : '');
    $('bet-card-status').textContent = { won: 'Выигрыш', lost: 'Проигрыш', void: 'Возврат' }[b.status] || 'В ожидании';
    const won = b.legs.filter((l) => l.status === 'won').length;
    $('bet-card-legs').innerHTML = `<div class="bet-legs-head"><span>${mx ? 'Исходы событий' : 'Итог матча'}</span><span>${mx ? `Зашло ${won} из ${b.legs.length}` : ''}</span></div>` + b.legs.map((l) => `
      <div class="leg ${l.status}">
        <span class="leg-ic">${LEG_ICON[l.status] || '⏳'}</span>
        <div class="leg-main">
          ${mx ? `<div class="leg-title">${esc(l.title)}</div>` : ''}
          <div class="leg-meta">Твой исход: <b>${esc(l.label)}</b> · кф ${o2(l.odds)}${l.score ? ` · Счёт: <b>${esc(l.score)}</b>` : ''}</div>
        </div>
        <span class="leg-st">${LEG_TXT[l.status] || ''}</span>
      </div>`).join('') + perksBlock(b);
    $('bet-cashout-btn').classList.add('hidden');
    $('bet-modal').classList.remove('hidden');
  }
  M.actions['w1-bet-open'] = (el) => { const b = W.hist[Number(el.dataset.i)]; if (b) { haptic('light'); openNewCard(b); } };

  // ==========================================================
  //  🔗 Поделиться ставкой (любой вид) — ссылка, по которой друг поставит так же
  // ==========================================================
  const BOT_LINK = 'https://t.me/mspbetsbot';
  // Live-ставки CS2 / Dota 2 и доп. рынки киберспорта: в ленте и по ссылке — карточка и «Открыть матч» (повторить в один клик нельзя)
  const ES_KINDS = ['cslive', 'dotalive', 'esm'];
  Object.assign(P.KIND_RU, { cslive: '⚡ CS2 Live', dotalive: '⚡ Dota 2 Live', esm: '🎮 Киберспорт' });
  const esGo = (b) => {
    const l = b.legs && b.legs[0];
    if (!ES_KINDS.includes(b.kind) || b.status !== 'pending' || !l || !l.open) return '';
    return `<button class="btn btn-sm btn-ghost w1-es-go" type="button" data-action="w1-es-go" data-kind="${b.kind}" data-live="${b.live ? 1 : 0}" data-id="${l.event_id}">${b.live ? '⚡ Открыть live' : '🎮 Рынки матча'}</button>`;
  };
  const feedCard = (b, opts) => { const h = P.betCard(b, opts), go = esGo(b); return go ? h.replace(/<\/div>\s*$/, go + '</div>') : h; };
  M.actions['w1-es-go'] = async (el) => {
    haptic('light');
    const sh = $('w1-shared'); if (sh) sh.classList.add('hidden');
    const id = Number(el.dataset.id), kind = el.dataset.kind;
    if (kind === 'dotalive' && M.tabs.dotalive) { await M.showTab('dotalive'); return; }
    if (kind === 'cslive') {
      await M.showTab('matches');
      const box = $('cs-live'); if (box) box.scrollIntoView({ behavior: 'smooth', block: 'start' });
      if (box && box.classList.contains('hidden')) toast('Матч сейчас не в эфире', 'err');
      return;
    }
    if (M.actions['esm-open']) M.actions['esm-open']({ dataset: { id: String(id) } });
  };
  function shareText(b) {
    const amount = amountOf(b), odds = oddsOf(b), fb = W.fb[keyOf(b)];
    const legs = b.legs || [];
    const lab = (l) => (b.kind === 'single' || b.kind === 'express' ? pickText(l.title, l.choice) : l.label);
    let body;
    if (legs.length > 1) {
      const t = b.kind === 'mx' ? '🚀 Мой экспресс+ в MSPBETS!' : '🔥 Мой экспресс в MSPBETS!';
      body = `${t}\n\n${legs.map((l, i) => `${i + 1}. ${l.title}\n    ✅ ${lab(l)} · кф ${o2(l.odds)}`).join('\n')}\n\n💰 Ставка: ${fmt(amount)} PTS${fb ? ' (фрибет)' : ''}\n📈 Общий кф: ${o2(odds)}`;
    } else {
      const l = legs[0] || { title: b.title, choice: b.choice, label: b.choice };
      body = `🔥 Моя ставка в MSPBETS!\n\n${b.sport && b.kind === 'single' ? `🏆 ${b.sport}\n` : ''}⚔️ ${l.title || b.title}\n✅ ${b.kind === 'market' ? 'Рынок' : 'Мой исход'}: ${lab(l)}\n💰 Ставка: ${fmt(amount)} PTS${fb ? ' (фрибет)' : ''}\n📈 Кф: ${o2(odds)}`;
    }
    const pk = W.perks[keyOf(b)];
    if (b.status === 'won') body += `\n🏆 Зашла! Выигрыш: +${fmt(b.kind === 'single' || b.kind === 'express' ? pay(amount, odds) : b.payout)} PTS${pk && pk.perk === 'boost' ? ` и бонус +${pk.pct}%` : ''}`;
    else if (b.status === 'pending' && ES_KINDS.includes(b.kind)) body += '\n\n👉 Открой ссылку и следи за матчем:';
    else if (b.status === 'pending') body += '\n\n👉 Открой ссылку и поставь так же в один клик:';
    else body += '\n\n👉 Заходи и прогнозируй:';
    return body;
  }
  async function shareBet(b) {
    if (!b) return;
    let link = BOT_LINK;
    try { link = (await post('/api/v2/betcards/share', { kind: b.kind, id: b.id })).link; } catch (_) {}
    const text = shareText(b);
    try { if (tg && tg.openTelegramLink) { tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(text)}`); return; } } catch (_) {}
    if (await U.copyText(`${text}\n${link}`)) ok('Текст и ссылка скопированы'); else toast('Не удалось поделиться', 'err');
  }
  window.addEventListener('click', (e) => {
    const el = e.target.closest && e.target.closest('#bet-modal [data-action="share"]');
    if (!el || !state.bet) return;
    e.stopPropagation(); e.preventDefault();
    shareBet(state.bet);
  }, true);

  // Открыть ставку по ссылке t.me/<бот>?startapp=bet_…
  function ensureShared() {
    let m = $('w1-shared');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'w1-shared'; m.className = 'modal modal-center hidden'; m.dataset.action = 'w1-sh-backdrop';
    m.innerHTML = '<div class="sheet w1-sh-sheet" role="dialog" aria-modal="true"><div class="sheet-head"><div class="sheet-title">🔗 Ставка друга</div><button class="icon-btn" type="button" data-action="w1-sh-close" aria-label="Закрыть"><svg class="ico"><use href="#i-x"/></svg></button></div><div id="w1-sh-body"></div></div>';
    document.body.appendChild(m);
    return m;
  }
  async function openShared(p) {
    const m = ensureShared();
    $('w1-sh-body').innerHTML = loading;
    m.classList.remove('hidden');
    try {
      const [b] = await Promise.all([api('/api/v2/betcards/shared?p=' + encodeURIComponent(p)), P.loadAvail()]);
      W.sp = b;
      const extra = [];
      if (b.freebet) extra.push('🎁 сделана фрибетом');
      if (b.perk && b.perk.perk === 'boost') extra.push(`🔥 бонус +${b.perk.pct}%`);
      if (b.perk && b.perk.perk === 'insurance') extra.push('🛡 сработала страховка');
      const es = ES_KINDS.includes(b.kind);
      $('w1-sh-body').innerHTML = P.betCard(b, { who: true, markets: !b.me }) + (extra.length ? `<div class="muted-note">${extra.join(' · ')}</div>` : '') +
        (b.me ? '<div class="muted-note">Это твоя ставка — так её видят друзья по ссылке.</div>'
          : es ? (esGo(b) ? `<div class="w1-es-sh">${esGo(b)}</div><div class="muted-note">${b.live ? 'Live-кэфы меняются каждые секунды — повторить ставку в один клик нельзя, открой матч и выбери рынок сам.' : 'Повторить ставку в один клик нельзя — открой рынки матча и выбери сам.'}</div>`
            : '<div class="muted-note">Матч уже закончился или ставка рассчитана. Загляни в «Матчи»!</div>')
          : b.copyable ? `<button class="btn btn-primary btn-block" type="button" data-action="w1-sh-copy">Поставить так же · кф ${o2(b.odds)}</button><div class="muted-note">Ставка будет сделана по текущим коэффициентам. 📊 — все рынки матча.</div>`
            : '<div class="muted-note">Матчи уже начались или ставка рассчитана — поставить так же нельзя. Загляни в «Матчи»!</div>');
    } catch (e) { $('w1-sh-body').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  }
  M.actions['w1-sh-close'] = () => $('w1-shared').classList.add('hidden');
  M.actions['w1-sh-backdrop'] = (el, e) => { if (e.target === el) el.classList.add('hidden'); };
  M.actions['w1-sh-copy'] = async (el) => {
    const b = W.sp; if (!b) return;
    const v = await dialog({ title: 'Поставить так же', text: b.legs.length > 1 ? `Экспресс из ${b.legs.length} событий` : `${b.legs[0].title} — ${b.legs[0].label}`, fields: [{ name: 'a', label: 'Сумма, PTS', value: '100', type: 'number' }], okText: 'Поставить' });
    if (!v) return;
    el.disabled = true;
    try { const r = await post('/api/v2/betcards/shared/copy', { p: b.p, amount: Number(v.a) }); ok(`Ставка принята · кф ${o2(r.odds)}`); U.after(r); $('w1-shared').classList.add('hidden'); }
    catch (e) { fail(e); } finally { el.disabled = false; }
  };
  try {
    const sp = tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param;
    if (sp && /^bet_[semxcdg]\d{1,12}_[0-9a-f]{12}$/.test(sp)) setTimeout(() => openShared(sp), 1200);
  } catch (_) {}
  M.openSharedBet = openShared;

  // ==========================================================
  //  🎁 Раздел «Мои фрибеты»
  // ==========================================================
  panel('freebets', back('profile', 'Профиль') + head('🎁 Фрибеты', 'Бесплатные ставки: выигрыш твой, сумма фрибета не возвращается') + '<div id="w1-fb-body"></div>');
  M.tabs.freebets = async () => {
    navTo('profile');
    const box = $('w1-fb-body');
    box.innerHTML = loading;
    const d = await api('/api/v2/freebets');
    const act = d.active.length ? d.active.map((f) => `<div class="w1-fb-card"><b>🎁 ${fmt(f.amount)}</b><span>${esc(f.source_label)}${f.note ? `<small>${esc(f.note)}</small>` : ''}</span><em>${daysLeft(f.expires_at)}</em></div>`).join('')
      : '<div class="empty">Активных фрибетов нет.<br>Их дают 🛡 страховка экспресса и 🎟 сезонный пропуск.</div>';
    const hist = d.history.map((f) => `<div class="tx"><span class="ic">${f.status === 'used' ? '🎯' : '⌛'}</span><div class="tt"><b>${fmt(f.amount)} · ${esc(f.source_label)}</b><small>${f.status === 'used' ? 'использован ' + dt(f.used_at) : 'сгорел'}</small></div></div>`).join('');
    box.innerHTML = (d.active.length ? `<div class="w1-fb-total">Всего: <b>${fmt(d.total)} PTS</b> в ${d.active.length} ${plural(d.active.length, 'фрибете', 'фрибетах', 'фрибетах')}</div>` : '') + act +
      `<div class="gcard w1-howto"><b>Как поставить фрибетом</b><ol><li>Открой матч и выбери исход — или «📊 Тоталы, форы» для доп. рынков.</li><li>В купоне нажми <b>«🎁 Фрибетом»</b> и выбери жетон.</li><li>Работает для П1/X/П2, доп. рынков и экспресса+.</li></ol><small>Выиграл — получаешь выигрыш без суммы фрибета. Матч отменён — фрибет вернётся. Срок жизни: страховка ${d.days} дн., пропуск 14 дн.</small></div>` +
      (hist ? '<div class="sub-head">История</div>' + hist : '');
    loadSum(true);
  };

  // ==========================================================
  //  🎟 Сезонный пропуск
  // ==========================================================
  panel('spass', back('bonus', 'Бонусы') + head('🎟 Сезонный пропуск', 'Делай ставки — получай уровни и награды. Каждый месяц новый сезон.') + '<div id="w1-pass-body"></div>');
  const rw = (r) => (r.type === 'freebet' ? `🎁 ${short(r.amount)}<small>фрибет</small>` : `💰 ${short(r.amount)}<small>PTS</small>`);
  async function passLoad() {
    const d = await api('/api/v2/pass');
    const box = $('w1-pass-body');
    const pct = d.level >= d.max_level ? 100 : Math.min(100, d.into_level / d.level_points * 100);
    const t = d.totals;
    const top = `<div class="gcard w1-pass-top">
        <div class="w1-pass-row"><div><small>Сезон</small><b>${esc(d.title)}</b></div><div class="w1-pass-lv"><small>Уровень</small><b>${d.level}<i>/${d.max_level}</i></b></div><div><small>До конца</small><b>${daysLeft(d.ends_at)}</b></div></div>
        <div class="bar w1-pass-bar"><i style="width:${pct}%"></i></div>
        <div class="w1-pass-sub">${d.level >= d.max_level ? '🏆 Максимальный уровень!' : `Уровень ${d.level + 1}: ${fmt(d.into_level)} / ${fmt(d.level_points)} PTS ставок`} · за сезон ${fmt(d.points)} PTS</div>
        <div class="muted-note">Уровень 1 — ${fmt(d.level_base)} PTS ставок, каждый следующий дороже на ${fmt(d.level_step)} (30-й — ${fmt(d.level_base + d.level_step * (d.max_level - 1))}). Ставки на матчи засчитываются полностью, в играх — на ${d.game_share}%, фрибетом — не засчитываются. В этом сезоне: матчи ${fmt(d.sport_wager)}, игры ${fmt(d.game_wager)}.</div>
        ${d.claimable ? `<button class="btn btn-primary btn-block" type="button" data-action="w1-pass-claim">Забрать награды (${d.claimable})</button>` : ''}
        ${d.premium ? '<div class="w1-prem-on">👑 Премиум активен</div>' : `<button class="btn btn-block w1-prem-btn" type="button" data-action="w1-pass-buy" data-price="${d.price}">👑 Премиум за ${fmt(d.price)} PTS<small>ещё ${short(t.premium.pts)} PTS и фрибеты на ${short(t.premium.freebet)} · награды за пройденные уровни сразу</small></button>`}
      </div>`;
    const rows = d.levels.map((l) => {
      const reached = l.level <= d.level;
      const cell = (tr, r, claimed, locked) => `<div class="w1-rw ${tr}${claimed ? ' got' : ''}${locked ? ' locked' : ''}${reached && !claimed && !locked ? ' ready' : ''}">${rw(r)}${claimed ? '<em>✓</em>' : locked ? '<em>🔒</em>' : ''}</div>`;
      return `<div class="w1-lv${reached ? ' on' : ''}${l.level === d.level + 1 ? ' next' : ''}"><span class="w1-lv-n">${l.level}<small>${short(l.cost)}</small></span>${cell('free', l.free, l.free_claimed, false)}${cell('prem', l.premium, l.premium_claimed, !d.premium)}</div>`;
    }).join('');
    box.innerHTML = top + `<div class="w1-track-head"><span></span><span>Бесплатно</span><span>👑 Премиум</span></div><div class="w1-track">${rows}</div>
      <div class="muted-note">За сезон: бесплатно ${fmt(t.free.pts)} PTS + фрибеты на ${fmt(t.free.freebet)}; премиум ещё ${fmt(t.premium.pts)} PTS + фрибеты на ${fmt(t.premium.freebet)}. Фрибеты пропуска живут ${d.fb_days} дн.</div>`;
    const nx = box.querySelector('.w1-lv.next');
    if (nx && d.level > 3) setTimeout(() => nx.scrollIntoView({ block: 'center', behavior: 'smooth' }), 120);
  }
  M.tabs.spass = async () => { navTo('bonus'); $('w1-pass-body').innerHTML = loading; await passLoad(); };
  M.actions['w1-pass-claim'] = async (el) => {
    el.disabled = true;
    try { const r = await post('/api/v2/pass/claim'); haptic('success'); ok('🎟 ' + r.message); U.after(r); await passLoad(); loadSum(true); }
    catch (e) { fail(e); el.disabled = false; }
  };
  M.actions['w1-pass-buy'] = async (el) => {
    const yes = await dialog({ title: '👑 Премиум-пропуск', text: `Стоимость ${fmt(Number(el.dataset.price))} PTS до конца сезона. Откроются премиум-награды всех уровней — за уже пройденные можно забрать сразу.`, okText: 'Купить' });
    if (!yes) return;
    el.disabled = true;
    try { const r = await post('/api/v2/pass/buy'); haptic('success'); ok('👑 Премиум активирован!'); U.setBal(r.balance); await passLoad(); loadSum(true); }
    catch (e) { fail(e); el.disabled = false; }
  };
  // баннер в «Бонусах»
  const bonusBody = $('bonus-body');
  if (bonusBody) bonusBody.insertAdjacentHTML('beforebegin', '<div id="w1-pass-bonus"></div>');
  function passBanner() {
    const box = $('w1-pass-bonus'), s = W.sum && W.sum.pass;
    if (!box || !s) return;
    const fbN = fbList().length;
    const cb = W.sum && W.sum.comeback;
    box.innerHTML = (cb && cb.available ? `<button type="button" class="dw-banner w1-cb-banner" data-action="w1-cb-open"><span class="dw-b-ic">👋</span><span class="dw-b-t"><b>Бонус за возвращение</b><small>${cbGift(cb)} — тебя не было ${cb.days} ${plural(cb.days, 'день', 'дня', 'дней')}</small></span><span class="dw-b-go">Забрать</span></button>` : '') + `<button type="button" class="dw-banner w1-pass-banner${s.claimable ? ' ready' : ''}" data-tab="spass"><span class="dw-b-ic">🎟</span><span class="dw-b-t"><b>Сезонный пропуск · ${esc(s.title)}</b><small>${s.claimable ? `Можно забрать наград: ${s.claimable}` : (s.level >= s.max_level ? `Уровень ${s.level} из ${s.max_level} · пройден целиком!` : `Уровень ${s.level} из ${s.max_level} · до следующего ${short(s.level_points - s.into_level)} PTS ставок`)}${s.premium ? ' · 👑' : ''}</small></span><span class="dw-b-go">${s.claimable ? 'Забрать' : '→'}</span></button>` +
      (fbN ? `<button type="button" class="dw-banner w1-fb-banner" data-tab="freebets"><span class="dw-b-ic">🎁</span><span class="dw-b-t"><b>Фрибеты: ${fbN}</b><small>На ${fmt(fbList().reduce((a, f) => a + f.amount, 0))} PTS · ближайший сгорит через ${daysLeft(fbList()[0].expires_at)}</small></span><span class="dw-b-go">→</span></button>` : '');
  }
  M.tabs.bonus = ((orig) => async () => { const p = loadSum(true); if (orig) await orig(); await p; passBanner(); })(M.tabs.bonus);
  // пункты меню профиля
  M.tabs.profile = ((orig) => async () => {
    if (orig) await orig();
    const menu = document.querySelector('#profile-body .menu');
    if (menu && !menu.querySelector('[data-tab="spass"]')) {
      const h = menu.querySelector('[data-tab="history"]');
      const html = '<button data-tab="spass"><span class="i">🎟</span>Сезонный пропуск<small>награды за ставки</small></button><button data-tab="freebets"><span class="i">🎁</span>Мои фрибеты<small>бесплатные ставки</small></button>';
      if (h) h.insertAdjacentHTML('afterend', html); else menu.insertAdjacentHTML('afterbegin', html);
    }
    if (menu && !menu.querySelector('[data-action="w1-docs"]')) {
      menu.insertAdjacentHTML('beforeend', '<button type="button" data-action="w1-docs"><span class="i">📄</span>Документы<small>соглашение, правила, конфиденциальность</small></button>');
    }
    if (menu && !menu.querySelector('[data-action="w1-selfban"]')) {
      menu.insertAdjacentHTML('beforeend', '<button type="button" data-action="w1-selfban"><span class="i">🔒</span>Оформить самозапрет<small>ограничение игр на срок</small></button>');
    }
  })(M.tabs.profile);
  // 📄 Документы (extras/legal.py): публичные страницы сайта — в Telegram открываются во встроенном браузере
  M.actions['w1-docs'] = () => {
    haptic('light');
    const url = new URL('/docs', location.href).href;
    try { if (tg && tg.openLink) { tg.openLink(url); return; } } catch (_) {}
    window.open(url, '_blank', 'noopener');
  };
  // 🔒 Самозапрет (extras/selfban.py): оформление через профиль; снимается только через поддержку
  const selfbanModal = () => {
    let m = $('w1-selfban-modal');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'w1-selfban-modal'; m.className = 'modal modal-center hidden'; m.dataset.action = 'w1-sb-backdrop';
    m.innerHTML = '<div class="sheet w1-sb-sheet" role="dialog" aria-modal="true"><div id="w1-sb-body"></div></div>';
    document.body.appendChild(m);
    return m;
  };
  function sbOpen() {
    const m = selfbanModal();
    $('w1-sb-body').innerHTML = `<div class="w1-sb-wave">🔒</div>
      <div class="w1-sb-title">Самозапрет</div>
      <div class="w1-sb-sub">Временно ограничь игру: ставки и торги аукциона будут заблокированы до окончания срока. Снять самозапрет можно только через поддержку.</div>
      <div class="label">Срок, часы</div>
      <div class="w1-sb-opts" id="w1-sb-opts">
        <button class="tw-lv" type="button" data-action="w1-sb-opt" data-h="24"><b>24 часа</b><small>1 день</small></button>
        <button class="tw-lv" type="button" data-action="w1-sb-opt" data-h="72"><b>72 часа</b><small>3 дня</small></button>
        <button class="tw-lv" type="button" data-action="w1-sb-opt" data-h="168"><b>168 часов</b><small>7 дней</small></button>
        <button class="tw-lv" type="button" data-action="w1-sb-opt" data-h="720"><b>720 часов</b><small>30 дней</small></button>
      </div>
      <button class="btn btn-primary btn-block btn-lg" type="button" data-action="w1-sb-confirm">Оформить самозапрет</button>
      <button class="btn btn-ghost btn-block" type="button" data-action="w1-sb-cancel">Отмена</button>
      <div class="muted-note">Самозапрет самовольно не снимается — только через поддержку (проверка аккаунта).</div>`;
    m.classList.remove('hidden');
  }
  const sbHide = () => { const m = $('w1-selfban-modal'); if (m) m.classList.add('hidden'); };
  M.actions['w1-selfban'] = () => { haptic('light'); sbOpen(); };
  M.actions['w1-sb-opt'] = (el) => {
    $$('#w1-sb-opts .tw-lv').forEach((b) => b.classList.toggle('active', b === el));
    haptic('light');
  };
  M.actions['w1-sb-cancel'] = () => sbHide();
  M.actions['w1-sb-backdrop'] = (el, e) => { if (e.target === el) sbHide(); };
  M.actions['w1-sb-confirm'] = async (el) => {
    const opt = $$('#w1-sb-opts .tw-lv.active')[0];
    if (!opt) { toast('Выберите срок самозапрета', 'err'); return; }
    el.disabled = true;
    try {
      const r = await post('/api/v2/selfban', { hours: Number(opt.dataset.h) });
      haptic('success'); ok('🔒 Самозапрет оформлен');
      sbHide();
      if (r.self_ban_until) {
        const d = new Date(r.self_ban_until);
        toast(`🔒 Самозапрет до ${d.toLocaleDateString('ru-RU')}`, 'ok');
      }
      if (M.tabs.profile) M.tabs.profile();
    } catch (e) { fail(e); } finally { el.disabled = false; }
  };

  // ==========================================================
  //  👋 Бонус за возвращение (3+ дня без ставок): окно при входе + баннер в «Бонусах»
  // ==========================================================
  const cbGift = (c) => `+${fmt(c.pts)} PTS${c.freebet ? ` и фрибет ${fmt(c.freebet)}` : ''}`;
  function cbModal() {
    let m = $('w1-cb-modal');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'w1-cb-modal'; m.className = 'modal modal-center hidden'; m.dataset.action = 'w1-cb-backdrop';
    m.innerHTML = '<div class="sheet w1-cb-sheet" role="dialog" aria-modal="true"><div id="w1-cb-body"></div></div>';
    document.body.appendChild(m);
    return m;
  }
  function cbOpen() {
    const c = W.sum && W.sum.comeback;
    if (!c || !c.available) return;
    const m = cbModal();
    $('w1-cb-body').innerHTML = `<div class="w1-cb-wave">👋</div>
      <div class="w1-cb-title">С возвращением!</div>
      <div class="w1-cb-sub">Тебя не было ${c.days} ${plural(c.days, 'день', 'дня', 'дней')} — держи подарок:</div>
      <div class="w1-cb-gifts"><div class="w1-cb-gift"><b>+${fmt(c.pts)}</b><small>PTS на баланс</small></div>${c.freebet ? `<div class="w1-cb-gift fb"><b>🎁 ${fmt(c.freebet)}</b><small>фрибет на 7 дней</small></div>` : ''}</div>
      <button class="btn btn-primary btn-block btn-lg" type="button" data-action="w1-cb-claim">Забрать бонус</button>
      <button class="btn btn-ghost btn-block" type="button" data-action="w1-cb-later">Позже</button>
      <div class="muted-note">Бонус за возвращение можно получать не чаще раза в неделю. Он также ждёт тебя в «Бонусах».</div>`;
    m.classList.remove('hidden');
  }
  const cbHide = () => { const m = $('w1-cb-modal'); if (m) m.classList.add('hidden'); };
  function cbPopup() { // показываем само один раз за заход в приложение
    const c = W.sum && W.sum.comeback;
    if (!c || !c.available || W.cbShown) return;
    W.cbShown = true;
    setTimeout(cbOpen, 600);
  }
  M.actions['w1-cb-open'] = () => cbOpen();
  M.actions['w1-cb-later'] = () => cbHide();
  M.actions['w1-cb-backdrop'] = (el, e) => { if (e.target === el) cbHide(); };
  M.actions['w1-cb-claim'] = async (el) => {
    el.disabled = true;
    try {
      const r = await post('/api/v2/comeback/claim');
      haptic('success'); ok('👋 ' + r.message); U.after(r);
      cbHide();
      if (W.sum) W.sum.comeback = { available: false };
      await loadSum(true);
    } catch (e) { fail(e); el.disabled = false; cbHide(); loadSum(true); }
  };

  // ==========================================================
  //  👥 «Лента ставок игроков»: ставки ВСЕХ игроков всех видов (исходы, тоталы, форы, счёт, экспрессы),
  //  не только те, что ещё можно скопировать. Фильтры — чипами сверху.
  // ==========================================================
  const FEED_F = [['all', 'Все'], ['live', '⚡ Live'], ['markets', '📊 Тоталы, форы, счёт'], ['single', '🎯 П1 / X / П2'], ['express', '🧩 Экспрессы'], ['copy', '👥 Можно скопировать']];
  const FD = { f: 'all', seq: 0 };
  const socialHead = document.querySelector('#social .panel-head p');
  if (socialHead) socialHead.textContent = 'Ставки всех игроков: исходы, тоталы, форы, точный счёт, экспрессы и live-ставки на киберспорт. Ставки на несыгранные матчи можно скопировать.';
  async function feedLoad() {
    const box = $('social-body'); if (!box) return;
    const my = ++FD.seq;
    const chips = `<div class="w1-feed-f">${FEED_F.map(([k, t]) => `<button type="button" class="w1-chip${FD.f === k ? ' on' : ''}" data-action="w1-feed-f" data-f="${k}">${t}</button>`).join('')}</div>`;
    box.innerHTML = chips + loading;
    try {
      const [d] = await Promise.all([api('/api/v2/betcards/feed?f=' + FD.f), P.loadAvail()]);
      if (my !== FD.seq) return;
      const empty = { live: 'Live-ставок пока нет', markets: 'Ставок на тоталы, форы и точный счёт пока нет', copy: 'Сейчас нет ставок на несыгранные матчи', express: 'Экспрессов пока нет' }[FD.f] || 'Ставок пока нет';
      box.innerHTML = chips + (d.bets.length ? d.bets.map((b) => feedCard(b, { who: true, copy: !b.mine, markets: !b.mine })).join('') : `<div class="empty">${empty}</div>`);
    } catch (e) { if (my === FD.seq) box.innerHTML = chips + `<div class="empty">${esc(e.message)}</div>`; }
  }
  M.tabs.social = async () => { navTo('profile'); await feedLoad(); };
  M.actions['w1-feed-f'] = (el) => { FD.f = el.dataset.f; feedLoad(); };

  // ==========================================================
  //  🛠 Админ-панель → «🎁 Фрибеты»: выдать по ID/@username, список выданных, отмена
  // ==========================================================
  const admDrop = $('admin-dropdown-points');
  const admAnchor = admDrop ? admDrop.closest('details') : document.querySelector('#admin details.acc');
  if (admAnchor) {
    admAnchor.insertAdjacentHTML('afterend', `<details class="acc" id="w1-adm-fb">
      <summary>🎁 Фрибеты</summary>
      <form id="w1-adm-fb-form" class="acc-body" autocomplete="off">
        <input id="w1-adm-fb-target" class="input" type="text" placeholder="ID или @username игрока" list="w1-adm-fb-users" required>
        <datalist id="w1-adm-fb-users"></datalist>
        <div class="row">
          <label class="w1-adm-l">Сумма фрибета<input id="w1-adm-fb-amount" class="input" type="number" min="1" max="10000000" placeholder="напр. 5000" required inputmode="numeric"></label>
          <label class="w1-adm-l">Штук<input id="w1-adm-fb-count" class="input" type="number" min="1" max="10" value="1" inputmode="numeric"></label>
          <label class="w1-adm-l">Дней<input id="w1-adm-fb-days" class="input" type="number" min="1" max="60" value="7" inputmode="numeric"></label>
        </div>
        <input id="w1-adm-fb-note" class="input" type="text" maxlength="80" placeholder="Комментарий для игрока (необязательно)">
        <button class="btn btn-primary" type="submit" id="w1-adm-fb-submit">🎁 Выдать фрибет</button>
      </form>
      <div class="acc-body" style="padding-top:0">
        <div class="w1-adm-head"><span class="label">Выданные админом</span><button class="btn btn-sm btn-ghost" type="button" data-action="w1-adm-fb-find">Фрибеты игрока</button></div>
        <div id="w1-adm-fb-list" class="promo-list"><div class="empty">Загрузка...</div></div>
      </div>
    </details>`);
    const ST_FB = { active: ['🟢', 'активен'], used: ['🎯', 'поставлен'], expired: ['⌛', 'сгорел'], revoked: ['🚫', 'отменён'] };
    const ddmm = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' }); };
    let admWho = '';
    async function admList(target) {
      admWho = target || '';
      const box = $('w1-adm-fb-list'); if (!box) return;
      try {
        const rows = await api('/api/v2/freebets/admin/list' + (admWho ? '?target=' + encodeURIComponent(admWho) : ''));
        const head = admWho ? `<div class="muted-note">Фрибеты игрока ${esc(admWho)} · <a href="#" data-action="w1-adm-fb-all">все выданные</a></div>` : '';
        box.innerHTML = head + (rows.length ? rows.map((f) => { const st = ST_FB[f.status] || ['•', f.status]; return `<div class="promo-row">
          <div class="promo-info"><div class="promo-code">🎁 ${fmt(f.amount)} · ${esc(f.name)} <small class="w1-adm-id">${f.user_id}</small></div>
          <div class="promo-meta">${st[0]} ${st[1]}${f.status === 'active' ? ` до ${ddmm(f.expires_at)}` : ''} · ${esc(admWho ? f.source_label : f.note || '')} · выдан ${ddmm(f.created_at)}</div></div>
          ${f.status === 'active' ? `<button class="btn btn-sm btn-ghost" type="button" data-action="w1-adm-fb-revoke" data-id="${f.id}" data-t="${esc(fmt(f.amount) + ' — ' + f.name)}">Отменить</button>` : ''}</div>`; }).join('') : '<div class="empty">Пока пусто</div>');
      } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
    }
    function admUsers() { // подсказки из списка игроков, который уже загружает админка
      const dl = $('w1-adm-fb-users'), src = $('drop-user-id');
      if (!dl || !src) return;
      dl.innerHTML = [...src.options].filter((o) => o.value).slice(0, 300).map((o) => `<option value="${esc(o.value)}">${esc(o.textContent)}</option>`).join('');
    }
    $('w1-adm-fb-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = $('w1-adm-fb-submit'); btn.disabled = true;
      try {
        const target = $('w1-adm-fb-target').value.trim();
        const r = await post('/api/v2/freebets/admin/give', { target, amount: Number($('w1-adm-fb-amount').value), count: Number($('w1-adm-fb-count').value) || 1,
          days: Number($('w1-adm-fb-days').value) || 7, note: $('w1-adm-fb-note').value.trim() });
        haptic('success'); ok('🎁 ' + r.message);
        $('w1-adm-fb-amount').value = ''; $('w1-adm-fb-note').value = ''; $('w1-adm-fb-count').value = '1';
        await admList(admWho);
        loadSum(true);
      } catch (err) { fail(err); } finally { btn.disabled = false; }
    });
    M.actions['w1-adm-fb-find'] = async () => {
      const v = await dialog({ title: 'Фрибеты игрока', fields: [{ name: 't', label: 'ID или @username', value: $('w1-adm-fb-target').value || '' }], okText: 'Показать' });
      if (v && v.t) admList(v.t.trim());
    };
    M.actions['w1-adm-fb-all'] = (el, e) => { if (e) e.preventDefault(); admList(''); };
    M.actions['w1-adm-fb-revoke'] = async (el) => {
      const yes = await dialog({ title: 'Отменить фрибет?', text: el.dataset.t + '\nИгрок больше не сможет им поставить.', okText: 'Отменить фрибет' });
      if (!yes) return;
      try { await post('/api/v2/freebets/admin/revoke', { id: Number(el.dataset.id) }); ok('Фрибет отменён'); admList(admWho); } catch (e) { fail(e); }
    };
    M.tabs.admin = ((orig) => async () => { const p = orig ? orig() : null; admList(admWho); setTimeout(admUsers, 1500); return p; })(M.tabs.admin);
  }

  // ==========================================================
  //  Журнал: подписи для новых видов операций
  // ==========================================================
  const KIND = { freebet: ['🎁', 'Фрибет'], freebet_stake: ['🎁', 'Фрибет: сумма жетона'], acca_boost: ['🔥', 'Бонус к экспрессу'], pass_reward: ['🎟', 'Сезонный пропуск'], pass_buy: ['👑', 'Премиум-пропуск'], comeback: ['👋', 'Бонус за возвращение'] };
  const ledger = $('ledger-list');
  if (ledger) {
    const fix = () => $$('#ledger-list .tx').forEach((tx) => {
      if (tx.dataset.w1) return;
      tx.dataset.w1 = '1';
      const small = tx.querySelector('.tt small'), ic = tx.querySelector('.ic');
      if (!small || !ic) return;
      const k = Object.keys(KIND).find((x) => small.textContent.startsWith(x + ' ·'));
      if (k) { ic.textContent = KIND[k][0]; small.textContent = small.textContent.replace(k, KIND[k][1]); }
    });
    watch(ledger, fix, { childList: true });
  }

  setTimeout(() => loadSum(), 2500);
})();
