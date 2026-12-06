/* ==========================================================
   MSPBETS — «Шахматы» против бота: 10 уровней сложности, у каждого свой множитель.
   Победа — ставка × множитель, ничья — ставка возвращается, поражение / «Сдаться» — ставка сгорает.
   Все правила и ход бота — на сервере (extras/chessgame.py, extras/chessbot.py), клиент только рисует.
   Подключается после остальных скриптов и использует мост window.MSP.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, fail, fmt, esc, haptic, dialog, U } = M;
  const $ = (id) => document.getElementById(id);
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;
  const VS = '\uFE0E';
  const GLYPH = { k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟' };
  const LV = [['Новичок', 1.1], ['Ученик', 1.2], ['Любитель', 1.35], ['Игрок', 1.5], ['Опытный', 1.75], ['Сильный', 2.0], ['Эксперт', 2.4], ['Мастер', 2.9], ['Гроссмейстер', 3.5], ['Чемпион', 4.5]];
  const x = (n) => 'x' + String(Number(n)).replace('.', ',');
  const FILES = 'abcdefgh';

  const hub = document.querySelector('#games .hub');
  if (hub) {
    hub.insertAdjacentHTML('afterbegin', `<button class="hub-card wide" data-tab="chess" style="--hc:#e0b05a"><span class="ch-new">NEW</span><span class="hub-ico">♟️</span><span class="hub-name">Шахматы</span><span class="hub-sub">Бот: 10 уровней до ${x(LV[9][1])} · или с другом на PTS</span></button>`);
  }

  const sec = document.createElement('section');
  sec.id = 'chess'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="games">← Игры</button>
    <div class="panel-head"><h2>Шахматы</h2><p>Обыграй бота — чем сильнее соперник, тем больше множитель. Или сыграй с другом на PTS</p></div>
    <div class="seg ch-mode" role="tablist"><button class="seg-btn active" type="button" data-action="ch-mode" data-v="bot">🤖 С ботом</button><button class="seg-btn" type="button" data-action="ch-mode" data-v="pvp">👥 С другом<i class="ch-badge hidden" id="ch-pvp-badge"></i></button></div>
    <div id="ch-pvp" class="hidden"></div>
    <div class="gcard" id="ch-bot">
      <div id="ch-setup">
        <div class="label">Уровень бота</div>
        <div class="ch-levels" id="ch-levels">${LV.map((l, i) => `<button type="button" class="ch-lv${i === 0 ? ' active' : ''}" data-action="ch-level" data-v="${i + 1}"><span class="ch-n">${i + 1}</span><b>${l[0]}</b><small>${x(l[1])}</small></button>`).join('')}</div>
        <div class="label" style="margin-top:10px">Играю за</div>
        <div class="ch-colors" id="ch-colors">
          <button type="button" class="ch-col active" data-action="ch-color" data-v="w"><span class="ch-pc w">${GLYPH.k}${VS}</span>Белых</button>
          <button type="button" class="ch-col" data-action="ch-color" data-v="b"><span class="ch-pc b">${GLYPH.k}${VS}</span>Чёрных</button>
          <button type="button" class="ch-col" data-action="ch-color" data-v="random"><span class="ch-pc">🎲</span>Случайно</button>
        </div>
        <div style="margin-top:10px">${U.betBox('ch-bet', 100)}</div>
        <div class="ch-win" id="ch-win"></div>
        <div class="ch-rule">⏱ На все твои ходы — <b>5 минут</b> на партию. Время бота не считается. Время вышло — поражение.</div>
        <button class="btn btn-primary btn-block btn-lg" type="button" style="margin-top:10px" data-action="ch-start">Начать партию</button>
      </div>
      <div id="ch-game" class="hidden">
        <div class="mines-info"><div><small>Соперник</small><b id="ch-opp">—</b></div><div><small>Ставка</small><b id="ch-stake">0</b></div><div><small>Победа</small><b id="ch-prize">0</b></div></div>
        <div class="ch-top"><div class="ch-status" id="ch-status"></div><div class="ch-clock" id="ch-clock">⏱ 5:00</div></div>
        <div class="ch-wrap"><div class="ch-board" id="ch-board"></div><div class="ch-promo hidden" id="ch-promo"></div></div>
        <div class="ch-moves" id="ch-moves"></div>
        <div class="res-pop" id="ch-res"></div>
        <button class="btn btn-ghost btn-block" type="button" id="ch-resign" data-action="ch-resign">🏳️ Сдаться</button>
        <button class="btn btn-primary btn-block btn-lg hidden" type="button" id="ch-again" data-action="ch-again">Новая партия</button>
      </div>
      <div class="rtp-note">Ход — нажми на свою фигуру, затем на подсвеченную клетку. Пешка на последней горизонтали превращается в выбранную фигуру.
        Ничья (пат, повторение позиции, правило 50 ходов, мало материала) — ставка возвращается. Все ходы проверяет сервер.</div>
      <div id="ch-recent"></div>
    </div>`;
  main.insertBefore(sec, anchor);

  const CH = { level: 1, color: 'w', st: null, sel: null, busy: false, over: null, fen: null, last: null, promo: null, clk: 300000, clkAt: 0, flagging: false };
  const mmss = (ms) => { const t = Math.max(0, Math.ceil(ms / 1000)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
  const running = () => !!(CH.st && CH.st.my_turn && !CH.busy && !CH.over && (CH.mode || 'bot') === 'bot');
  const clockLeft = () => (running() ? CH.clk - (Date.now() - CH.clkAt) : CH.clk);
  function setClock(st) { if (st && st.clock_ms != null) { CH.clk = st.clock_ms; CH.clkAt = Date.now(); } }
  function drawClock() {
    const el = $('ch-clock'); if (!el) return;
    const left = clockLeft();
    el.textContent = '⏱ ' + mmss(left);
    el.classList.toggle('low', left < 30000);
    el.classList.toggle('run', running());
    if (running() && left <= 0 && !CH.flagging) flag();
  }
  async function flag() {
    CH.flagging = true;
    try {
      const r = await post('/api/v2/chess/timeout');
      if (r.over) finish(r); else { CH.clk = r.clock_ms; CH.clkAt = Date.now(); }
    } catch (e) { fail(e); } finally { CH.flagging = false; render(); }
  }
  setInterval(() => { if (CH.st && !$('chess').classList.contains('hidden')) drawClock(); }, 250);

  function parseFen(fen) {
    const rows = fen.split(' ')[0].split('/');
    const b = {};
    rows.forEach((row, ri) => {
      let f = 0;
      for (const c of row) {
        if (/\d/.test(c)) { f += Number(c); continue; }
        b[FILES[f] + (8 - ri)] = c; f++;
      }
    });
    return b;
  }
  const legalMap = () => {
    const m = {};
    ((CH.st && CH.st.legal) || []).forEach((u) => { const a = u.slice(0, 2); (m[a] = m[a] || []).push(u); });
    return m;
  };

  // Общая отрисовка доски (её же использует «Шахматы с другом», web/chesspvp.js)
  function boardHTML({ fen, flip, legal, sel, last, check, action }) {
    const pos = parseFen(fen);
    const lm = {};
    (legal || []).forEach((u) => { const a = u.slice(0, 2); (lm[a] = lm[a] || []).push(u); });
    const targets = sel ? (lm[sel] || []).map((u) => u.slice(2, 4)) : [];
    const lastSq = last ? [last.slice(0, 2), last.slice(2, 4)] : [];
    let h = '';
    for (let r = 0; r < 8; r++) {
      for (let f = 0; f < 8; f++) {
        const file = flip ? 7 - f : f, rank = flip ? r + 1 : 8 - r;
        const sq = FILES[file] + rank;
        const p = pos[sq];
        const dark = (file + rank) % 2 === 1 ? ' dk' : '';  // a1 — тёмное поле
        let cls = 'ch-sq' + dark;
        if (lastSq.includes(sq)) cls += ' last';
        if (sel === sq) cls += ' sel';
        if (targets.includes(sq)) cls += p ? ' cap' : ' dot';
        if (check === sq) cls += ' chk';
        if (lm[sq]) cls += ' mine';
        const coord = (f === 0 ? `<i class="rk">${rank}</i>` : '') + (r === 7 ? `<i class="fl">${FILES[file]}</i>` : '');
        const piece = p ? `<span class="ch-pc ${p === p.toUpperCase() ? 'w' : 'b'}">${GLYPH[p.toLowerCase()]}${VS}</span>` : '';
        h += `<button type="button" class="${cls}" data-action="${action}" data-sq="${sq}">${piece}${coord}</button>`;
      }
    }
    return h;
  }

  function renderBoard() {
    const st = CH.st;
    const fen = CH.fen || (st && st.fen);
    if (!fen) return;
    $('ch-board').innerHTML = boardHTML({
      fen, flip: (st ? st.color : CH.color) === 'b', legal: CH.busy || CH.over || !st ? [] : st.legal,
      sel: CH.sel, last: CH.last, check: CH.busy ? null : st && st.check, action: 'ch-sq',
    });
  }

  function render() {
    const st = CH.st, o = CH.over;
    $('ch-setup').classList.toggle('hidden', !!(st || o));
    $('ch-game').classList.toggle('hidden', !(st || o));
    const lvl = st ? st.level : CH.level;
    $('ch-win').innerHTML = `Победа над «${esc(LV[CH.level - 1][0])}» — ставка <b>${x(LV[CH.level - 1][1])}</b>`;
    if (st || o) {
      const s = st || o.state;
      $('ch-opp').textContent = `${s.level}. ${s.level_name}`;
      $('ch-stake').textContent = fmt(s.bet);
      $('ch-prize').textContent = `${fmt(s.win)} (${x(s.mult)})`;
      let status = '';
      if (o) status = '';
      else if (CH.busy) status = '🤖 Бот думает…';
      else if (st.my_turn) status = st.check ? '⚠️ Шах! Твой ход' : '✅ Твой ход';
      else status = '🤖 Ход бота';
      $('ch-status').textContent = status;
      $('ch-status').classList.toggle('hidden', !status);
      const mv = (st || o.state).moves || [];
      let mh = '';
      for (let i = 0; i < mv.length; i += 2) mh += `<span><i>${i / 2 + 1}.</i> ${esc(mv[i])}${mv[i + 1] ? ' ' + esc(mv[i + 1]) : ''}</span>`;
      $('ch-moves').innerHTML = mh || '<span class="muted">Ходов пока нет</span>';
      $('ch-moves').scrollLeft = 1e6;
      $('ch-resign').classList.toggle('hidden', !!o);
      $('ch-resign').disabled = CH.busy;
      $('ch-again').classList.toggle('hidden', !o);
      drawClock();
    }
    void lvl;
    renderBoard();
  }
  const res = (cls, text) => { const r = $('ch-res'); r.className = 'res-pop ' + cls; r.textContent = text; };

  async function loadRecent() {
    try {
      const c = await api('/api/v2/chess/config');
      $('ch-recent').innerHTML = c.recent && c.recent.length ? `<div class="sub-head" style="margin-top:12px">Последние партии</div><div class="ch-hist">${c.recent.map((g) => `<div><span>${g.result === 'win' ? '🏆' : g.result === 'draw' ? '🤝' : '💀'} ${esc(g.result_ru)}${g.reason_ru ? ' · ' + esc(g.reason_ru) : ''} <small>ур. ${g.level}</small></span><b class="${g.result === 'win' ? 'gold' : ''}">${g.result === 'win' ? '+' + fmt(g.payout - g.bet) : g.result === 'draw' ? '±0' : '−' + fmt(g.bet)}</b></div>`).join('')}</div>` : '';
    } catch (_) { /* не важно */ }
  }

  function finish(r) {
    CH.over = r; CH.st = null; CH.sel = null;
    CH.fen = r.state.fen; CH.last = r.state.last; CH.clk = r.state.clock_ms != null ? r.state.clock_ms : CH.clk;
    const why = r.reason_ru ? ` (${r.reason_ru})` : '';
    if (r.result === 'win') { res('win', `🏆 Победа${why}! +${fmt(r.payout)} PTS (${x(r.mult)})`); haptic('success'); }
    else if (r.result === 'draw') { res('', `🤝 Ничья${why} — ставка ${fmt(r.payout)} PTS возвращена`); haptic('medium'); }
    else if (r.reason === 'time') { res('lose', '⏱ Время вышло — поражение, ставка сгорела'); haptic('error'); }
    else { res('lose', `💀 Поражение${why} — ставка сгорела`); haptic('error'); }
    U.after(r); loadRecent();
  }

  M.tabs.chess = async () => {
    document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'games'));
    try { const d = await api('/api/v2/chess/state'); CH.st = d.active ? d : null; } catch (_) { CH.st = null; }
    setClock(CH.st);
    CH.over = null; CH.sel = null; CH.fen = null; CH.last = CH.st ? CH.st.last : null; res('', '');
    if (!CH.st) CH.fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
    render(); loadRecent();
  };
  M.actions['ch-level'] = (el) => {
    CH.level = Number(el.dataset.v);
    document.querySelectorAll('#ch-levels .ch-lv').forEach((b) => b.classList.toggle('active', b === el));
    haptic('light'); render();
  };
  M.actions['ch-color'] = (el) => {
    CH.color = el.dataset.v;
    document.querySelectorAll('#ch-colors .ch-col').forEach((b) => b.classList.toggle('active', b === el));
    haptic('light');
  };
  M.actions['ch-start'] = async () => {
    if (CH.busy) return; CH.busy = true;
    try {
      const r = await post('/api/v2/chess/start', { bet: U.bet('ch-bet'), level: CH.level, color: CH.color });
      CH.st = r.state; setClock(r.state); CH.over = null; CH.sel = null; CH.fen = null; CH.last = r.state.last; res('', ''); U.after(r); haptic('medium');
    } catch (e) { fail(e); } finally { CH.busy = false; render(); }
  };
  M.actions['ch-again'] = () => { CH.over = null; CH.st = null; CH.fen = null; CH.last = null; res('', ''); render(); };

  function localMove(fen, u) {
    // только для мгновенной отрисовки, пока сервер считает ответ бота (рокировка — двигаем и ладью)
    const b = parseFen(fen); const a = u.slice(0, 2), t = u.slice(2, 4); const p = b[a];
    delete b[a]; b[t] = u.length > 4 ? (p === p.toUpperCase() ? u[4].toUpperCase() : u[4]) : p;
    if (p && p.toLowerCase() === 'k' && Math.abs(FILES.indexOf(a[0]) - FILES.indexOf(t[0])) === 2) {
      const r = t[1], kside = t[0] === 'g'; const rf = (kside ? 'h' : 'a') + r, rt = (kside ? 'f' : 'd') + r;
      b[rt] = b[rf]; delete b[rf];
    }
    let out = '';
    for (let rank = 8; rank >= 1; rank--) {
      let e = 0;
      for (let f = 0; f < 8; f++) { const c = b[FILES[f] + rank]; if (c) { if (e) out += e; e = 0; out += c; } else e++; }
      if (e) out += e; if (rank > 1) out += '/';
    }
    return out + ' ' + fen.split(' ').slice(1).join(' ');
  }

  async function send(u) {
    if (CH.busy || !CH.st) return;
    CH.clk = clockLeft(); CH.clkAt = Date.now();  // часы на экране замирают, пока ход у сервера и бота
    CH.busy = true; CH.sel = null;
    CH.fen = localMove(CH.st.fen, u); CH.last = u; render();
    try {
      const r = await post('/api/v2/chess/move', { move: u });
      haptic('light');
      CH.fen = r.mine.fen; CH.last = r.mine.move; renderBoard();
      if (r.bot) { await M.sleep(250); CH.last = r.bot.move; }
      if (r.over) { CH.busy = false; finish(r); render(); return; }
      CH.st = r.state; setClock(r.state); CH.fen = null; CH.last = r.state.last;
      if (r.state.check) haptic('warning');
    } catch (e) {
      fail(e); CH.fen = null; CH.last = CH.st && CH.st.last;
      try { const d = await api('/api/v2/chess/state'); CH.st = d.active ? d : null; setClock(CH.st); } catch (_) { /* ignore */ }
    } finally { CH.busy = false; render(); }
  }

  M.actions['ch-sq'] = (el) => {
    const st = CH.st; if (!st || CH.busy || !st.my_turn) return;
    const sq = el.dataset.sq;
    const lm = legalMap();
    if (CH.sel) {
      const opts = (lm[CH.sel] || []).filter((u) => u.slice(2, 4) === sq);
      if (opts.length > 1 || (opts.length === 1 && opts[0].length > 4)) { showPromo(opts); return; }
      if (opts.length === 1) { send(opts[0]); return; }
    }
    CH.sel = lm[sq] ? (CH.sel === sq ? null : sq) : null;
    if (CH.sel) haptic('light');
    renderBoard();
  };

  function showPromo(opts) {
    const box = $('ch-promo'); const white = CH.st.color === 'w';
    box.innerHTML = `<div><b>Превратить в</b><div>${['q', 'r', 'b', 'n'].map((p) => { const u = opts.find((o) => o.endsWith(p)); return u ? `<button type="button" data-action="ch-promo" data-u="${u}"><span class="ch-pc ${white ? 'w' : 'b'}">${GLYPH[p]}${VS}</span></button>` : ''; }).join('')}</div><button type="button" class="btn btn-ghost btn-sm" data-action="ch-promo" data-u="">Отмена</button></div>`;
    box.classList.remove('hidden');
  }
  M.actions['ch-promo'] = (el) => {
    $('ch-promo').classList.add('hidden');
    if (el.dataset.u) send(el.dataset.u); else { CH.sel = null; renderBoard(); }
  };
  M.actions['ch-resign'] = async () => {
    if (!CH.st || CH.busy) return;
    const yes = await dialog({ title: '🏳️ Сдаться?', text: `Партия закончится поражением, ставка ${fmt(CH.st.bet)} PTS сгорит.`, okText: 'Сдаться', danger: true });
    if (!yes) return;
    CH.busy = true;
    try { const r = await post('/api/v2/chess/resign'); CH.busy = false; finish(r); } catch (e) { fail(e); } finally { CH.busy = false; render(); }
  };

  // ---- режимы: с ботом / с другом ----
  function setMode(m) {
    CH.mode = m;
    document.querySelectorAll('.ch-mode .seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.v === m));
    $('ch-bot').classList.toggle('hidden', m !== 'bot');
    $('ch-pvp').classList.toggle('hidden', m !== 'pvp');
    window.dispatchEvent(new CustomEvent('msp-chess-mode', { detail: m }));
  }
  M.actions['ch-mode'] = (el) => { haptic('light'); setMode(el.dataset.v); };
  window.MSP_CHESS = { boardHTML, parseFen, localMove, mmss, GLYPH, VS, FILES, setMode, mode: () => CH.mode || 'bot' };

  CH.fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
  render();
})();
