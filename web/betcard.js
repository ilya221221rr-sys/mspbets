/* ==========================================================
   MSPBETS — дизайнерская карточка ставки (web/betcard.js)
   • Арт по виду спорта в шапке карточки: футбол — мяч, CS2 — АК-47, Dota 2 — Пудж с клавиатурой (web/betart/*.webp).
   • «Билет»: перфорация между шапкой и телом, плитки с акцентом на кэф.
   • Live: если матч ставки идёт (Dota 2 Live / CS2 live) — блок «Движение кэфов»: у кого кэф упал, у кого вырос,
     «при ставке → сейчас», шансы полосой; обновление раз в 5 с, пока карточка открыта (/api/v2/betview/move).
   app.js и wave1.js не трогаем: смотрим за открытием #bet-modal и дорисовываем.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M) return;
  const { api, esc } = M;
  const $ = (id) => document.getElementById(id);
  const modal = $('bet-modal'), card = $('bet-card');
  if (!modal || !card) return;
  const ART = { football: 'Футбол', cs2: 'CS2', dota: 'Dota 2' };
  const LIVE_KINDS = ['single', 'dotalive', 'cslive', 'esm'];
  const BC = { key: '', timer: 0, art: null };

  const artOf = (s) => {
    s = String(s || '');
    if (/футбол|soccer|football/i.test(s)) return 'football';
    if (/dota/i.test(s)) return 'dota';
    if (/(^|[^a-zа-я])cs\s?2|counter|cs:?go|(^|[^a-zа-я])cs([^a-zа-я]|$)/i.test(s)) return 'cs2';
    return null;
  };
  function sportArt(h) {
    const legs = (h.legs || []).map((l) => artOf(l.sport)).filter(Boolean);
    const own = artOf(h.sport);
    if (own) return own;
    if (h.kind === 'express' || h.kind === 'mx' || /экспресс/i.test(h.sport || '')) {
      const u = [...new Set(legs)];
      return u.length === 1 ? u[0] : null;       // смешанный экспресс — без арта
    }
    return legs[0] || null;
  }

  function setArt(kind) {
    const banner = $('bet-card-banner');
    let img = banner.querySelector('.bc-art');
    card.classList.toggle('bc-art-on', !!kind);
    card.dataset.art = kind || '';
    if (!kind) { if (img) img.remove(); return; }
    if (!img) {
      banner.insertAdjacentHTML('afterbegin', '<img class="bc-art" alt="" decoding="async">');
      img = banner.querySelector('.bc-art');
    }
    img.className = `bc-art ${kind}`;
    img.alt = ART[kind];
    const src = `/web/betart/${kind}.webp?v=1`;
    if (img.getAttribute('src') !== src) img.setAttribute('src', src);
  }

  // ---------------- движение кэфов ----------------
  const o2 = (x) => (x ? Number(x).toFixed(2) : '—');
  const clock = (t) => { t = Math.max(0, Math.round(t || 0)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
  function scoreLine(d) {
    const s = d.score || {}, parts = [];
    if (s.series) parts.push(`Карты <b>${s.series[0]}:${s.series[1]}</b>`);
    if (s.map_no) parts.push(`идёт ${s.map_no}-я`);
    if (s.rounds) parts.push(`раунды <b>${s.rounds[0]}:${s.rounds[1]}</b>`);
    if (s.kills) parts.push(`убийства <b>${s.kills[0]}:${s.kills[1]}</b>${s.time > 0 ? ' · ' + clock(s.time) : ''}`);
    return parts.join(' · ');
  }
  function teamRow(side, sideKey, pick) {
    const then = side.then, now = side.now;
    const dir = then && now ? (now < then - 0.004 ? 'down' : now > then + 0.004 ? 'up' : 'same') : 'none';
    const diff = then && now ? now - then : 0;
    const tag = dir === 'down' ? `<em class="down">▼ ${Math.abs(diff).toFixed(2)}</em>` : dir === 'up' ? `<em class="up">▲ ${diff.toFixed(2)}</em>` : dir === 'same' ? '<em class="same">＝</em>' : '';
    return `<div class="bc-mv-row ${dir}${pick === sideKey ? ' mine' : ''}">
        <span class="bc-mv-n">${pick === sideKey ? '<i class="bc-star">★</i>' : ''}${esc(side.name || (sideKey === 'home' ? 'Хозяева' : 'Гости'))}</span>
        <span class="bc-mv-o">${then ? `<s>${o2(then)}</s><span class="bc-arr">→</span>` : ''}<b>${o2(now)}</b>${tag}</span>
      </div>`;
  }
  function renderMove(d) {
    let box = $('bc-move');
    if (!d || !d.live) { if (box) box.remove(); return; }
    if (!box) {
      const grid = card.querySelector('.bet-grid');
      if (!grid) return;
      grid.insertAdjacentHTML('afterend', '<div id="bc-move" class="bc-move"></div>');
      box = $('bc-move');
    }
    const mk = d.markets.map((m) => `
      <div class="bc-mv-mk${m.open ? '' : ' closed'}">
        <div class="bc-mv-t"><span>${esc(m.title)}</span><small>${m.then_label ? esc(m.then_label) + ' → сейчас' : 'сейчас'}</small></div>
        ${teamRow(m.home, 'home', m.pick)}${teamRow(m.away, 'away', m.pick)}
        <div class="bc-mv-bar" title="Шансы по линии сейчас"><i style="width:${Math.max(3, Math.min(97, m.home.p))}%"></i><span>${m.home.p}%</span><span>${m.away.p}%</span></div>
        ${m.open ? '' : `<div class="bc-mv-cl">⏸ ${esc(m.reason || 'Рынок закрыт')} — кэфы ориентировочные</div>`}
      </div>`).join('');
    const my = d.my && d.my.then ? `<div class="bc-mv-my ${d.my.dir}">${d.my.dir === 'down'
      ? `📉 Кэф на <b>${esc(d.my.name)}</b> упал: ${o2(d.my.then)} → ${o2(d.my.now)}. Шансы твоего исхода выросли`
      : d.my.dir === 'up' ? `📈 Кэф на <b>${esc(d.my.name)}</b> вырос: ${o2(d.my.then)} → ${o2(d.my.now)}. Шансы твоего исхода упали`
        : `Кэф на <b>${esc(d.my.name)}</b> почти не изменился: ${o2(d.my.now)}`}</div>` : '';
    box.innerHTML = `
      <div class="bc-mv-head"><span class="bc-live"><i></i>LIVE</span><span class="bc-mv-title">Движение кэфов</span></div>
      <div class="bc-mv-score">${scoreLine(d)}</div>${my}${mk}
      <div class="bc-mv-note">Кэф упал — шансы команды выросли, вырос — упали. Обновляется каждые 5 с.</div>`;
  }
  async function poll(key, h) {
    if (BC.key !== key || modal.classList.contains('hidden')) return;
    try {
      const d = await api(`/api/v2/betview/move?kind=${encodeURIComponent(h.kind)}&id=${encodeURIComponent(h.id)}`);
      if (BC.key !== key) return;
      renderMove(d);
      if (!d.live) return;
    } catch (_) { if (BC.key !== key) return; }
    clearTimeout(BC.timer);
    BC.timer = setTimeout(() => { if (!document.hidden) poll(key, h); else BC.timer = setTimeout(() => poll(key, h), 5000); }, 5000);
  }

  // ---------------- открытие карточки ----------------
  function decorate() {
    const h = M.state && M.state.bet;
    card.classList.add('bc-x');
    if (!h) return;
    const key = `${h.kind}:${h.id}`;
    const art = sportArt(h);
    setArt(art);
    if (BC.key === key) return;
    BC.key = key;
    clearTimeout(BC.timer);
    renderMove(null);
    if (h.status === 'pending' && LIVE_KINDS.includes(h.kind) && (art === 'dota' || art === 'cs2')) poll(key, h);
  }
  new MutationObserver(() => {
    if (modal.classList.contains('hidden')) { BC.key = ''; clearTimeout(BC.timer); return; }
    setTimeout(decorate, 0);
  }).observe(modal, { attributes: true, attributeFilter: ['class'] });
  // повторное открытие той же карточки без смены класса (другая ставка поверх открытой) — по смене заголовка
  const title = $('bet-card-title');
  if (title) new MutationObserver(() => { if (!modal.classList.contains('hidden')) setTimeout(decorate, 0); }).observe(title, { childList: true, characterData: true, subtree: true });
  M.betcard = { decorate, artOf, sportArt, state: BC };
})();
