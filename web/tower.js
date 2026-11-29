/* ==========================================================
   MSPBETS — игра «Башня»: 9 этажей, на каждом выбери ячейку и не попади в ловушку.
   Забирай выигрыш после любого этажа. Ловушки расставляет сервер, клиент только рисует.
   Подключается после остальных скриптов и использует мост window.MSP.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, fail, fmt, haptic, U } = M;
  const $ = (id) => document.getElementById(id);
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;
  const x2 = (n) => Number(n).toFixed(2);
  const short = (n) => { n = Number(n) || 0; const f = (v) => (Math.round(v * 10) / 10).toString().replace('.', ','); return n >= 1e9 ? f(n / 1e9) + 'B' : n >= 1e6 ? f(n / 1e6) + 'M' : n >= 1e3 ? f(n / 1e3) + 'K' : String(n); };
  const FLOORS = 9;
  const LV = [
    { key: 'easy', name: 'Лёгкая', cells: 4, traps: 1 },
    { key: 'medium', name: 'Средняя', cells: 3, traps: 1 },
    { key: 'hard', name: 'Сложная', cells: 2, traps: 1 },
    { key: 'expert', name: 'Эксперт', cells: 3, traps: 2 },
    { key: 'master', name: 'Мастер', cells: 4, traps: 3 },
  ];
  const mult = (lv, k) => { if (k <= 0) return 1; const p = (lv.cells - lv.traps) / lv.cells; return Math.floor(0.97 / Math.pow(p, k) * 100) / 100; };

  // карточка в хабе игр
  const hub = document.querySelector('#games .hub');
  if (hub) {
    hub.insertAdjacentHTML('afterbegin', `<button class="hub-card wide" data-tab="tower" style="--hc:#B26BFF"><span class="tw-new">NEW</span><span class="hub-ico">🗼</span><span class="hub-name">Башня</span><span class="hub-sub">9 этажей · 5 сложностей · до x${short(mult(LV[4], FLOORS))} · RTP 97%</span></button>`);
  }

  const sec = document.createElement('section');
  sec.id = 'tower'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="games">← Игры</button>
    <div class="panel-head"><h2>Башня</h2><p>Поднимайся по этажам, выбирай ячейку и не попадай в ловушку · забирай в любой момент · RTP 97%</p></div>
    <div class="gcard">
      <div class="mines-info"><div><small>Множитель</small><b id="tw-mult">1.00x</b></div><div><small>Следующий</small><b id="tw-next">—</b></div><div><small>Забрать</small><b id="tw-cash">0</b></div></div>
      <div class="tw-tower" id="tw-tower"></div>
      <div class="res-pop" id="tw-res"></div>
      <div id="tw-setup">
        <div class="label">Сложность</div>
        <div class="tw-levels" id="tw-levels">${LV.map((l, i) => `<button type="button" class="tw-lv${i === 0 ? ' active' : ''}" data-action="tw-level" data-v="${l.key}"><b>${l.name}</b><small>${l.cells - l.traps} из ${l.cells} · до x${short(mult(l, FLOORS))}</small></button>`).join('')}</div>
        <div style="margin-top:10px">${U.betBox('tw-bet', 100)}</div>
        <button class="btn btn-primary btn-block btn-lg" type="button" style="margin-top:10px" data-action="tw-start">Начать восхождение</button>
      </div>
      <button class="btn btn-warn btn-block btn-lg hidden" type="button" id="tw-cashout" data-action="tw-cash">Забрать</button>
      <div class="rtp-note">На каждом этаже одна или несколько ловушек. Прошёл этаж — множитель растёт. Прошёл все 9 — выигрыш зачисляется сам. Ловушки расставляет сервер до начала игры.</div>
    </div>`;
  main.insertBefore(sec, anchor);

  const TW = { level: 'easy', st: null, over: null, busy: false };
  const lvOf = (k) => LV.find((l) => l.key === k) || LV[0];

  function render() {
    const st = TW.st, o = TW.over;
    const lv = lvOf(st ? st.level : o ? o.level : TW.level);
    const picks = st ? st.picks : o ? o.picks : [];
    const cur = st ? picks.length : -1;
    let h = '';
    for (let f = FLOORS - 1; f >= 0; f--) {
      const row = [];
      for (let c = 0; c < lv.cells; c++) {
        let cls = 'tw-cell', txt = '';
        const picked = picks[f] === c;
        const trap = o && o.traps && o.traps[f] && o.traps[f].includes(c);
        if (picked && !trap) { cls += ' safe'; txt = '💎'; }
        if (trap) { cls += picked ? ' trap' : ' trap dim'; txt = '💀'; }
        else if (o && o.traps && f >= picks.length) cls += ' dim';
        const live = st && f === cur && !TW.busy;
        if (live) cls += ' live';
        row.push(`<button type="button" class="${cls}" data-action="tw-pick" data-c="${c}" ${live ? '' : 'disabled'}>${txt || (live ? '?' : '')}</button>`);
      }
      h += `<div class="tw-floor${st && f === cur ? ' cur' : ''}"><span class="tw-x">x${x2(mult(lv, f + 1))}</span><div class="tw-row" style="--n:${lv.cells}">${row.join('')}</div></div>`;
    }
    $('tw-tower').innerHTML = h;
    $('tw-setup').classList.toggle('hidden', !!st);
    $('tw-cashout').classList.toggle('hidden', !st);
    $('tw-mult').textContent = st ? x2(st.mult) + 'x' : '1.00x';
    $('tw-next').textContent = st && st.next_mult ? x2(st.next_mult) + 'x' : '—';
    $('tw-cash').textContent = st ? fmt(st.cashout) : '0';
    const cb = $('tw-cashout');
    cb.disabled = !st || !st.picks.length || TW.busy;
    cb.textContent = st && st.picks.length ? `Забрать ${fmt(st.cashout)} PTS` : 'Пройди хотя бы один этаж';
  }
  const res = (cls, text) => { const r = $('tw-res'); r.className = 'res-pop ' + cls; r.textContent = text; };

  M.tabs.tower = async () => {
    document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'games'));
    try { const d = await api('/api/v2/tower/state'); TW.st = d.active ? d : null; } catch (_) { TW.st = null; }
    TW.over = null; res('', ''); render();
  };
  M.actions['tw-level'] = (el) => {
    TW.level = el.dataset.v; TW.over = null;
    document.querySelectorAll('#tw-levels .tw-lv').forEach((b) => b.classList.toggle('active', b === el));
    haptic('light'); render();
  };
  M.actions['tw-start'] = async () => {
    if (TW.busy) return; TW.busy = true;
    try {
      const r = await post('/api/v2/tower/start', { bet: U.bet('tw-bet'), level: TW.level });
      TW.st = r.state; TW.over = null; res('', ''); U.after(r); haptic('medium');
    } catch (e) { fail(e); } finally { TW.busy = false; render(); }
  };
  M.actions['tw-pick'] = async (el) => {
    if (TW.busy || !TW.st) return; TW.busy = true;
    const lvl = TW.st.level;
    try {
      const r = await post('/api/v2/tower/pick', { cell: Number(el.dataset.c) });
      haptic(r.boom ? 'error' : 'light');
      if (r.boom) { TW.over = { level: lvl, picks: r.picks, traps: r.traps }; TW.st = null; res('lose', 'Ловушка! Ставка сгорела'); U.after(r); }
      else if (r.done) { TW.over = { level: lvl, picks: r.picks, traps: r.traps }; TW.st = null; res('win', `Вершина! +${fmt(r.payout)} PTS (x${x2(r.mult)})`); U.after(r); haptic('success'); }
      else TW.st = r.state;
    } catch (e) { fail(e); if (/активной/.test(e.message)) TW.st = null; }
    finally { TW.busy = false; render(); }
  };
  M.actions['tw-cash'] = async () => {
    if (TW.busy || !TW.st) return; TW.busy = true;
    const lvl = TW.st.level;
    try {
      const r = await post('/api/v2/tower/cashout');
      TW.over = { level: lvl, picks: r.picks, traps: r.traps }; TW.st = null;
      res('win', `+${fmt(r.payout)} PTS (x${x2(r.mult)})`); U.after(r); haptic('success');
    } catch (e) { fail(e); } finally { TW.busy = false; render(); }
  };
  render();
})();
