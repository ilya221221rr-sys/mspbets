/* ==========================================================
   MSPBETS — игра «Пенальти» (extras/penalty.py).
   «Бьёшь ты»: выбери зону ворот, вратарь прыгает (решение принял сервер заранее), множитель растёт с каждым голом.
   «Ты вратарь»: бот бьёт 5 раз, прыгай влево / в центр / вправо, платим по числу сейвов.
   Подключается после остальных скриптов, использует мост window.MSP.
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
  const SHOTS = 5;
  const LV = { normal: { name: 'Обычный', p: 2 / 3, sub: 'закрывает 2 зоны из 6' }, star: { name: 'Звезда', p: 1 / 2, sub: 'закрывает 3 зоны из 6' } };
  const KEEPER_PAY = [0, 0, 1.0, 2.2, 5.0, 18.0];
  const mult = (lv, k) => (k <= 0 ? 1 : Math.floor(0.97 / Math.pow(LV[lv].p, k) * 100) / 100);
  const COLS = ['⬅️ Влево', '⬆️ Центр', '➡️ Вправо'];

  const hub = document.querySelector('#games .hub');
  if (hub) hub.insertAdjacentHTML('afterbegin', `<button class="hub-card wide" data-tab="penalty" style="--hc:#2ECC71"><span class="pn-new">NEW</span><span class="hub-ico">⚽</span><span class="hub-name">Пенальти</span><span class="hub-sub">5 ударов · бей сам или стой в воротах · до x${Math.floor(mult('star', 5))} · RTP 97%</span></button>`);

  const sec = document.createElement('section');
  sec.id = 'penalty'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="games">← Игры</button>
    <div class="panel-head"><h2>Пенальти</h2><p>Серия из 5 ударов · каждый гол поднимает множитель · забирай в любой момент · RTP 97%</p></div>
    <div class="gcard">
      <div class="pn-modes" id="pn-modes">
        <button type="button" class="pn-mode active" data-action="pn-mode" data-v="striker"><b>⚽ Бьёшь ты</b><small>выбери угол</small></button>
        <button type="button" class="pn-mode" data-action="pn-mode" data-v="keeper"><b>🧤 Ты вратарь</b><small>лови удары бота</small></button>
      </div>
      <div class="mines-info"><div><small id="pn-l1">Множитель</small><b id="pn-mult">1.00x</b></div><div><small id="pn-l2">Следующий</small><b id="pn-next">—</b></div><div><small id="pn-l3">Забрать</small><b id="pn-cash">0</b></div></div>
      <div class="pn-dots" id="pn-dots"></div>
      <div class="pn-pitch"><div class="pn-goal" id="pn-goal"></div><div class="pn-keeper" id="pn-keeper">🧤</div><div class="pn-spot">⚽</div></div>
      <div class="pn-cols hidden" id="pn-cols">${COLS.map((c, i) => `<button type="button" class="btn btn-ghost" data-action="pn-dive" data-c="${i}">${c}</button>`).join('')}</div>
      <div class="res-pop" id="pn-res"></div>
      <div id="pn-setup">
        <div id="pn-lvbox"><div class="label">Вратарь соперника</div>
          <div class="pn-levels">${Object.entries(LV).map(([k, l], i) => `<button type="button" class="pn-lv${i === 0 ? ' active' : ''}" data-action="pn-level" data-v="${k}"><b>${l.name}</b><small>${l.sub} · до x${x2(mult(k, SHOTS))}</small></button>`).join('')}</div></div>
        <div class="pn-table" id="pn-table"></div>
        <div style="margin-top:10px">${U.betBox('pn-bet', 100)}</div>
        <button class="btn btn-primary btn-block btn-lg" type="button" style="margin-top:10px" data-action="pn-start" id="pn-startbtn">Начать серию</button>
      </div>
      <button class="btn btn-warn btn-block btn-lg hidden" type="button" id="pn-cashout" data-action="pn-cash">Забрать</button>
      <div class="rtp-note" id="pn-note"></div>
    </div>`;
  main.insertBefore(sec, anchor);

  const PN = { mode: 'striker', level: 'normal', st: null, last: null, over: null, busy: false };

  function goalHtml(shot, live) {
    let h = '';
    for (let z = 0; z < 6; z++) {
      let cls = 'pn-zone', txt = '';
      if (shot) {
        const dived = shot.dive.includes(z);
        if (dived) cls += ' dive';
        if (z === shot.zone) { cls += shot.goal ? ' goal' : ' save'; txt = shot.goal ? '⚽' : '🧤'; }
      }
      if (live) cls += ' live';
      h += `<button type="button" class="${cls}" data-action="pn-kick" data-z="${z}" ${live ? '' : 'disabled'}>${txt}</button>`;
    }
    return h;
  }

  const side = (dive) => { const c = new Set(dive.map((z) => z % 3)); return c.has(0) && !c.has(2) ? 'l' : c.has(2) && !c.has(0) ? 'r' : c.size === 1 ? 'c' : 'w'; };
  function render() {
    const st = PN.st, o = PN.over, mode = st ? st.mode : o ? o.mode : PN.mode;
    const shots = st ? st.shots : o ? o.shots : [];
    const striker = mode === 'striker';
    document.querySelectorAll('#pn-modes .pn-mode').forEach((b) => { b.classList.toggle('active', b.dataset.v === mode); b.disabled = !!st; });
    $('pn-goal').innerHTML = goalHtml(PN.last, !!st && striker && !PN.busy);
    const kp = $('pn-keeper');
    kp.className = 'pn-keeper' + (PN.last ? ' d' + side(PN.last.dive) : '');
    $('pn-cols').classList.toggle('hidden', !(st && !striker));
    document.querySelectorAll('#pn-cols button').forEach((b) => { b.disabled = PN.busy; });
    $('pn-dots').innerHTML = Array.from({ length: SHOTS }, (_, i) => { const s = shots[i]; const ok = s && (striker ? s.goal : s.save); return `<span class="pn-dot${s ? (ok ? ' ok' : ' no') : ''}">${s ? (ok ? (striker ? '⚽' : '🧤') : '✕') : i + 1}</span>`; }).join('');
    $('pn-setup').classList.toggle('hidden', !!st);
    $('pn-lvbox').classList.toggle('hidden', mode !== 'striker');
    $('pn-cashout').classList.toggle('hidden', !(st && striker));
    if (striker) {
      $('pn-l1').textContent = 'Множитель'; $('pn-l2').textContent = 'Следующий'; $('pn-l3').textContent = 'Забрать';
      $('pn-mult').textContent = st ? x2(st.mult) + 'x' : '1.00x';
      $('pn-next').textContent = st && st.next_mult ? x2(st.next_mult) + 'x' : '—';
      $('pn-cash').textContent = st ? fmt(st.cashout) : '0';
      const lv = st ? st.level : PN.level;
      $('pn-table').innerHTML = Array.from({ length: SHOTS }, (_, i) => `<span><small>${i + 1} гол</small><b>x${x2(mult(lv, i + 1))}</b></span>`).join('');
      $('pn-note').textContent = 'Вратарь выбирает прыжок до первого удара — сервер решил всё заранее и не знает, куда ты ударишь. Каждый гол поднимает множитель, сейв сжигает ставку. 5 из 5 — выплата сама.';
    } else {
      const sv = st ? st.saves : 0;
      $('pn-l1').textContent = 'Сейвов'; $('pn-l2').textContent = 'Сейчас'; $('pn-l3').textContent = 'Выплата';
      $('pn-mult').textContent = `${sv} из ${SHOTS}`;
      $('pn-next').textContent = 'x' + x2(KEEPER_PAY[sv]);
      $('pn-cash').textContent = st ? fmt(st.now_pay) : '0';
      $('pn-table').innerHTML = KEEPER_PAY.map((m, i) => (i >= 2 ? `<span><small>${i} сейва</small><b>x${x2(m)}</b></span>` : '')).join('');
      $('pn-note').textContent = 'Бот бьёт в одну из 6 зон, ты прыгаешь влево, в центр или вправо и закрываешь столбец из 2 зон — шанс сейва 1/3. Платим по числу сейвов после 5 ударов.';
    }
    const cb = $('pn-cashout');
    cb.disabled = !st || !st.shots.length || PN.busy;
    cb.textContent = st && st.shots.length ? `Забрать ${fmt(st.cashout)} PTS` : 'Забей хотя бы один';
  }
  const res = (cls, text) => { const r = $('pn-res'); r.className = 'res-pop ' + cls; r.textContent = text; };

  M.tabs.penalty = async () => {
    document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'games'));
    try { const d = await api('/api/v2/penalty/state'); PN.st = d.active ? d : null; } catch (_) { PN.st = null; }
    if (PN.st) PN.mode = PN.st.mode;
    PN.over = null; PN.last = PN.st && PN.st.shots.length ? PN.st.shots[PN.st.shots.length - 1] : null; res('', ''); render();
  };
  M.actions['pn-mode'] = (el) => { if (PN.st) return; PN.mode = el.dataset.v; PN.over = null; PN.last = null; res('', ''); haptic('light'); render(); };
  M.actions['pn-level'] = (el) => {
    PN.level = el.dataset.v;
    document.querySelectorAll('#penalty .pn-lv').forEach((b) => b.classList.toggle('active', b === el));
    haptic('light'); render();
  };
  M.actions['pn-start'] = async () => {
    if (PN.busy) return; PN.busy = true;
    try {
      const r = await post('/api/v2/penalty/start', { bet: U.bet('pn-bet'), mode: PN.mode, level: PN.level });
      PN.st = r.state; PN.over = null; PN.last = null; res('', PN.mode === 'striker' ? 'Выбери угол ворот' : 'Бот разбегается… куда прыгнешь?'); U.after(r); haptic('medium');
    } catch (e) { fail(e); } finally { PN.busy = false; render(); }
  };
  async function shoot(choice) {
    if (PN.busy || !PN.st) return; PN.busy = true;
    const mode = PN.st.mode, level = PN.st.level;
    render();
    try {
      const r = await post('/api/v2/penalty/kick', { choice });
      PN.last = r.shot;
      const good = mode === 'striker' ? r.shot.goal : r.shot.save;
      haptic(good ? 'light' : 'error');
      if (r.over) {
        PN.over = { mode, level, shots: r.shots }; PN.st = null;
        if (mode === 'striker') res(r.payout ? 'win' : 'lose', r.payout ? `5 из 5! +${fmt(r.payout)} PTS (x${x2(r.mult)})` : 'Сейв! Ставка сгорела');
        else res(r.payout ? 'win' : 'lose', r.payout ? `${r.saves} сейва! +${fmt(r.payout)} PTS (x${x2(r.mult)})` : `Сейвов: ${r.saves} — нужно хотя бы 2`);
        if (r.payout) haptic('success');
        U.after(r);
      } else {
        PN.st = r.state;
        res(good ? 'win' : 'lose', mode === 'striker' ? `ГОЛ! Теперь x${x2(r.state.mult)}` : good ? 'Сейв! 🧤' : 'Гол… следующий удар');
      }
    } catch (e) { fail(e); if (/активной/.test(e.message)) PN.st = null; }
    finally { PN.busy = false; render(); }
  }
  M.actions['pn-kick'] = (el) => shoot(Number(el.dataset.z));
  M.actions['pn-dive'] = (el) => shoot(Number(el.dataset.c));
  M.actions['pn-cash'] = async () => {
    if (PN.busy || !PN.st) return; PN.busy = true;
    const { mode, level } = PN.st;
    try {
      const r = await post('/api/v2/penalty/cashout');
      PN.over = { mode, level, shots: r.shots }; PN.st = null;
      res('win', `+${fmt(r.payout)} PTS (x${x2(r.mult)})`); U.after(r); haptic('success');
    } catch (e) { fail(e); } finally { PN.busy = false; render(); }
  };
  render();
})();
