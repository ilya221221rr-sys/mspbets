/* ==========================================================
   MSPBETS — 🏦 «Вклады» (extras/deposits.py): PTS под процент на 3 / 7 / 14 дней.
   Экран открывается из меню профиля и баннера в «Бонусах». Срок вышел — сервер вернёт сумму с процентами сам.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, fail, ok, fmt, esc, haptic, dialog, U } = M;
  const $ = (id) => document.getElementById(id);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;

  const sec = document.createElement('section');
  sec.id = 'deposits'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="profile">← Профиль</button>
    <div class="panel-head"><h2>Вклады</h2><p>Положи баллы на срок — заберёшь с процентами. Без риска</p></div>
    <div id="dp-body"><div class="skeleton"></div></div>`;
  main.insertBefore(sec, anchor);

  const DP = { d: null, plan: '7d', busy: false };
  const left = (iso) => {
    const s = Math.max(0, (new Date(iso) - Date.now()) / 1000);
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d} дн ${h} ч` : h ? `${h} ч ${m} мин` : `${m} мин`;
  };
  const pct = (dep) => { const a = new Date(dep.created_at), b = new Date(dep.ends_at); return Math.min(100, Math.max(0, (Date.now() - a) / (b - a) * 100)); };

  function render() {
    const d = DP.d; if (!d) return;
    const plan = d.plans.find((p) => p.key === DP.plan) || d.plans[0];
    const full = d.active.length >= d.max_active;
    $('dp-body').innerHTML = `
      <div class="gcard dp-sum"><div><small>Во вкладах</small><b>${fmt(d.in_deposits)}</b></div><div><small>Заработано</small><b class="win">+${fmt(d.earned)}</b></div><div><small>Вкладов</small><b>${d.active.length} / ${d.max_active}</b></div></div>
      <div class="gcard">
        <div class="label">Срок</div>
        <div class="dp-plans">${d.plans.map((p) => `<button type="button" class="dp-plan${p.key === plan.key ? ' active' : ''}" data-action="dp-plan" data-v="${p.key}"><b>+${p.rate_pct}%</b><small>${esc(p.name)}</small></button>`).join('')}</div>
        <label class="label" for="dp-amount" style="margin-top:10px">Сумма, PTS</label>
        <div class="amount-row"><input id="dp-amount" class="input" type="number" min="${d.min}" value="${Math.max(d.min, Math.min(100000, Math.floor(d.balance)))}" inputmode="numeric">
          <button class="chip" type="button" data-action="dp-op" data-op="half">½</button><button class="chip" type="button" data-action="dp-op" data-op="max">MAX</button></div>
        <div class="dp-calc" id="dp-calc"></div>
        <button class="btn btn-primary btn-block btn-lg" type="button" data-action="dp-open" ${full ? 'disabled' : ''}>${full ? `Уже ${d.max_active} вклада — дождись окончания` : '🏦 Открыть вклад'}</button>
        <div class="rtp-note">Процент — за весь срок. По окончании сумма с процентами вернётся на баланс сама, напишем в бота. Досрочно — без процентов и со штрафом ${d.early_fee_pct}%. Минимум ${fmt(d.min)}, всего во вкладах до ${fmt(d.max_total)} PTS. Вклад — не ставка: опыт и урон боссу не даёт.</div>
      </div>
      ${d.active.length ? `<div class="label" style="margin:14px 2px 6px">Мои вклады</div>${d.active.map((x) => `<div class="gcard dp-dep">
        <div class="dp-row"><b>${fmt(x.amount)} PTS</b><span class="win">+${fmt(x.interest)}</span></div>
        <div class="dp-row"><small>${esc(x.plan_name)} · +${x.rate_pct}%</small><small>${x.ready ? 'срок вышел ✅' : 'осталось ' + left(x.ends_at)}</small></div>
        <div class="dp-bar"><i style="width:${x.ready ? 100 : pct(x)}%"></i></div>
        ${x.ready ? `<button class="btn btn-primary btn-block" type="button" data-action="dp-claim" data-id="${x.id}">Забрать ${fmt(x.amount + x.interest)} PTS</button>`
          : `<button class="btn btn-ghost btn-block" type="button" data-action="dp-close" data-id="${x.id}">Забрать досрочно · ${fmt(x.early_back)} PTS</button>`}
      </div>`).join('')}` : ''}
      ${d.history.length ? `<div class="label" style="margin:14px 2px 6px">История</div><div class="gcard">${d.history.map((x) => `<div class="dp-row dp-h"><small>${esc(x.plan_name)} · ${fmt(x.amount)}</small><b class="${x.payout >= x.amount ? 'win' : 'lose'}">${x.status === 'paid' ? '+' + fmt(x.payout - x.amount) : 'досрочно −' + fmt(x.amount - x.payout)}</b></div>`).join('')}</div>` : ''}`;
    calc();
  }
  function calc() {
    const el = $('dp-calc'), d = DP.d; if (!el || !d) return;
    const plan = d.plans.find((p) => p.key === DP.plan) || d.plans[0];
    const a = Math.floor(Number($('dp-amount').value)) || 0;
    const inc = Math.floor(a * Math.round(plan.rate_pct * 100) / 10000);
    el.innerHTML = a >= d.min ? `Через ${esc(plan.name)}: <b>${fmt(a + inc)} PTS</b> <span class="win">(+${fmt(inc)})</span>` : `Минимум ${fmt(d.min)} PTS`;
  }
  sec.addEventListener('input', (e) => { if (e.target && e.target.id === 'dp-amount') calc(); });

  async function load() { DP.d = await api('/api/v2/deposit'); render(); }
  M.tabs.deposits = async () => {
    $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'profile'));
    try { await load(); } catch (e) { $('dp-body').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  };
  M.actions['dp-plan'] = (el) => { DP.plan = el.dataset.v; const v = $('dp-amount').value; haptic('light'); render(); $('dp-amount').value = v; calc(); };
  M.actions['dp-op'] = (el) => {
    const i = $('dp-amount'), bal = Math.floor(DP.d.balance), room = DP.d.max_total - DP.d.in_deposits;
    i.value = Math.max(DP.d.min, Math.min(room, el.dataset.op === 'max' ? bal : Math.floor((Math.floor(Number(i.value)) || 0) / 2)));
    calc();
  };
  M.actions['dp-open'] = async () => {
    if (DP.busy) return;
    const amount = Math.floor(Number($('dp-amount').value));
    const plan = DP.d.plans.find((p) => p.key === DP.plan);
    if (!(amount >= DP.d.min)) { fail(new Error(`Минимальный вклад ${fmt(DP.d.min)} PTS`)); return; }
    const yes = await dialog({ title: 'Открыть вклад?', text: `${fmt(amount)} PTS на ${plan.name} под +${plan.rate_pct}%. Досрочно — без процентов и со штрафом ${DP.d.early_fee_pct}%.`, okText: 'Открыть' });
    if (!yes) return;
    DP.busy = true;
    try { const r = await post('/api/v2/deposit/open', { plan: DP.plan, amount }); DP.d = r.state; U.setBal(r.balance); haptic('success'); ok('🏦 Вклад открыт'); render(); }
    catch (e) { fail(e); } finally { DP.busy = false; }
  };
  M.actions['dp-claim'] = async (el) => {
    if (DP.busy) return; DP.busy = true;
    try { const r = await post('/api/v2/deposit/claim', { id: Number(el.dataset.id) }); DP.d = r.state; U.setBal(r.balance); haptic('success'); ok(`🏦 +${fmt(r.payout)} PTS на балансе`); render(); }
    catch (e) { fail(e); load().catch(() => {}); } finally { DP.busy = false; }
  };
  M.actions['dp-close'] = async (el) => {
    if (DP.busy) return;
    const x = DP.d.active.find((a) => a.id === Number(el.dataset.id)); if (!x) return;
    const yes = await dialog({ title: 'Забрать досрочно?', text: `Вернётся ${fmt(x.early_back)} PTS из ${fmt(x.amount)}: проценты (+${fmt(x.interest)}) сгорят, штраф ${DP.d.early_fee_pct}%. Осталось ждать ${left(x.ends_at)}.`, okText: 'Забрать', danger: true });
    if (!yes) return;
    DP.busy = true;
    try { const r = await post('/api/v2/deposit/close', { id: x.id }); DP.d = r.state; U.setBal(r.balance); haptic('medium'); ok(`Возвращено ${fmt(r.payout)} PTS`); render(); }
    catch (e) { fail(e); load().catch(() => {}); } finally { DP.busy = false; }
  };

  // пункт меню профиля
  if (M.tabs.profile) {
    M.tabs.profile = ((orig) => async () => {
      const p = await orig();
      const menu = document.querySelector('#profile-body .menu');
      if (menu && !menu.querySelector('[data-tab="deposits"]')) menu.insertAdjacentHTML('afterbegin', '<button data-tab="deposits"><span class="i">🏦</span>Вклады<small>+2% · +6% · +15%</small></button>');
      return p;
    })(M.tabs.profile);
  }
  // баннер в «Бонусах»
  const bonusBody = $('bonus-body');
  if (bonusBody) bonusBody.insertAdjacentHTML('beforebegin', '<button type="button" class="dw-banner dp-banner" data-tab="deposits"><span class="dw-b-ic">🏦</span><span class="dw-b-t"><b>Вклады</b><small>Положи баллы на 3, 7 или 14 дней — до +15% без риска</small></span><span class="dw-b-go">→</span></button>');

  // журнал операций: подписи для вкладов
  const KIND = { deposit: ['🏦', 'Вклад'], deposit_back: ['🏦', 'Возврат вклада'], deposit_interest: ['💹', 'Проценты по вкладу'] };
  const ledger = $('ledger-list');
  if (ledger) {
    const fix = () => $$('#ledger-list .tx').forEach((tx) => {
      if (tx.dataset.dp) return;
      tx.dataset.dp = '1';
      const small = tx.querySelector('.tt small'), ic = tx.querySelector('.ic');
      if (!small || !ic) return;
      const k = Object.keys(KIND).find((x) => small.textContent.startsWith(x + ' ·'));
      if (k) { ic.textContent = KIND[k][0]; small.textContent = small.textContent.replace(k, KIND[k][1]); }
    });
    new MutationObserver(fix).observe(ledger, { childList: true });
  }
})();
