/* ==========================================================
   MSPBETS — 🔎 «Разбор ставки» в админ-панели (extras/betcheck.py).
   Поиск матча Dota 2 / CS2 → источники расчёта (PandaScore, пара в линии Fonbet, итоги карт) и все ставки на матч
   с вердиктом по PandaScore. Кнопки «Засчитать выигрыш» / «Вернуть ставку» — только в пользу игрока.
   app.js не трогаем: блок добавляется в #admin, обработчики — через MSP.actions.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  const adm = document.getElementById('admin');
  if (!M || !adm) return;
  const { api, post, ok, fail, fmt, esc, dialog } = M;
  const $ = (id) => document.getElementById(id);
  const ST = { pending: '⏳ в игре', won: '✅ выигрыш', lost: '❌ проигрыш', refund: '↩️ возврат', cashed: '💸 выкуп' };
  const side = (s, ev) => (s === 'home' ? ev.home : s === 'away' ? ev.away : s || '—');
  let cur = 0;

  const box = document.createElement('details');
  box.className = 'acc'; box.id = 'bck-acc';
  box.innerHTML = `<summary>🔎 Разбор ставки (live CS2 / Dota 2, доп. рынки)</summary>
    <div class="acc-body">
      <div class="bck-row"><input id="bck-q" class="input" placeholder="Команда, например: magic" aria-label="Поиск матча">
        <button class="btn btn-primary" type="button" data-action="bck-search">Найти</button></div>
      <div id="bck-out" class="bck-out"><small class="bck-hint">Матчи за 14 дней. Видно, откуда взят итог каждой карты, и можно пересчитать ставку в пользу игрока.</small></div>
    </div>`;
  const anchor = adm.querySelector('details.acc');
  if (anchor) anchor.before(box); else adm.appendChild(box);
  box.addEventListener('keydown', (e) => { if (e.target.id === 'bck-q' && e.key === 'Enter') { e.preventDefault(); M.actions['bck-search'](); } });

  M.actions['bck-search'] = async () => {
    const out = $('bck-out');
    out.innerHTML = '<div class="skeleton"></div>';
    try {
      const d = await api('/api/v2/betcheck/search?q=' + encodeURIComponent($('bck-q').value || ''));
      if (!d.events.length) { out.innerHTML = '<div class="empty">Матчей не найдено</div>'; return; }
      out.innerHTML = d.events.map((e) => {
        const n = Object.values(e.bets || {}).reduce((a, b) => a + b, 0);
        return `<button type="button" class="bck-ev" data-action="bck-open" data-id="${e.id}"><b>${esc(e.title)}</b>
          <small>${esc(e.sport)} · ${esc((e.starts_at || '').slice(0, 16).replace('T', ' '))} · ${e.status === 'settled' ? `итог ${esc(e.result || '—')}` : esc(e.status)} · ставок: ${n}</small></button>`;
      }).join('');
    } catch (e) { out.innerHTML = ''; fail(e); }
  };

  function render(d) {
    const ev = d.event, p = d.panda;
    const mapsTbl = (d.maps || []).map((m) => `<tr><td>Карта ${m.map_no}</td><td><b>${esc(side(m.winner, ev))}</b></td><td>${esc(m.source)}</td><td>${esc((m.at || '').slice(11, 19))}</td></tr>`).join('');
    const pm = p ? (p.games || []).map((g) => `<tr><td>Карта ${g.n ?? '?'}</td><td><b>${esc(side(g.winner, ev))}</b></td><td>${esc(g.status || '')}</td><td></td></tr>`).join('') : '';
    const diff = p && p.complete ? (d.maps || []).filter((m) => p.maps[m.map_no] && p.maps[m.map_no] !== m.winner) : [];
    const panda = p
      ? `<div class="bck-src"><b>PandaScore</b> · ${esc(p.status || '')} · BO${p.bo || '?'} · победитель: <b>${esc(side(p.winner, ev))}</b>${p.complete ? '' : ' · <em>карты не сходятся с итогом / неполные</em>'}
          <small>Порядок соперников: ${p.opponents.map((o, i) => `${i ? 'гость' : 'хозяин'} = ${esc(o.name)}`).join(', ')}${p.opponents[0] && p.opponents[0].name !== ev.home ? ' ⚠️ имя хозяина в ленте: ' + esc(ev.home) : ''}</small>
          ${pm ? `<table class="bck-t">${pm}</table>` : ''}</div>`
      : `<div class="bck-src"><b>PandaScore</b> · ${d.panda_error ? '⚠️ ' + esc(d.panda_error) : ev.ext ? 'нет данных' : 'матч создан вручную'}</div>`;
    const fon = d.fonbet
      ? `<div class="bck-src"><b>Линия Fonbet</b> · привязан матч «${esc(d.fonbet.t1)} — ${esc(d.fonbet.t2)}»${d.fonbet.swap ? ' (команды в обратном порядке)' : ''} · id ${esc(String(d.fonbet.fid))}</div>`
      : '<div class="bck-src"><b>Линия Fonbet</b> · сейчас не привязан (пара хранится, пока матч в линии)</div>';
    const bets = (d.bets || []).map((b) => {
      const can = b.status !== 'pending' && b.status !== 'cashed';
      const btns = can ? `${b.status !== 'won' ? `<button class="chip" type="button" data-action="bck-fix" data-k="${b.kind}" data-id="${b.id}" data-r="won">✅ Засчитать выигрыш</button>` : ''}${b.status === 'lost' ? `<button class="chip" type="button" data-action="bck-fix" data-k="${b.kind}" data-id="${b.id}" data-r="refund">↩️ Вернуть</button>` : ''}` : '';
      return `<div class="bck-bet${b.mismatch ? ' bad' : ''}"><div><b>${esc(b.label)}</b><small>${esc(b.kind_title)} #${b.id} · ${esc(b.user)} · ${fmt(b.amount)} × ${Number(b.odds).toFixed(2)} · ${esc((b.created_at || '').slice(5, 16).replace('T', ' '))}</small></div>
        <div class="bck-st"><span>${ST[b.status] || esc(b.status)}${b.payout ? ' · ' + fmt(b.payout) : ''}</span>${b.expect ? `<small>по PandaScore: ${ST[b.expect] || b.expect}${b.mismatch ? ' ⚠️' : ' ✓'}</small>` : ''}</div>
        ${btns ? `<div class="bck-btns">${btns}</div>` : ''}</div>`;
    }).join('') || '<div class="empty">Ставок на матч нет</div>';
    const chk = d.check ? `<div class="bck-src"><b>Автосверка карт</b> · ${esc(d.check.status)}${d.check.fixed ? ` · доплачено ставок: ${d.check.fixed}` : ''}${d.check.note ? ' · ' + esc(d.check.note) : ''}</div>` : '';
    $('bck-out').innerHTML = `<button type="button" class="bck-back" data-action="bck-search">← К списку</button>
      <div class="bck-head"><b>${esc(ev.title)}</b><small>${esc(ev.sport)} · ${esc(ev.status)}${ev.result ? ' · итог ' + esc(ev.result) : ''} · хозяин ленты: ${esc(ev.home)}</small>
        <button type="button" class="chip" data-action="bck-open" data-id="${ev.id}" data-fresh="1">↻ Обновить с PandaScore</button></div>
      ${diff.length ? `<div class="bck-warn">⚠️ Итог карт по линии расходится с PandaScore: ${diff.map((m) => `карта ${m.map_no}`).join(', ')}</div>` : ''}
      <div class="bck-sub">Итоги карт по линии (как считали ставки)</div>
      ${mapsTbl ? `<table class="bck-t">${mapsTbl}</table>` : '<small class="bck-hint">Нет записей</small>'}
      ${panda}${fon}${chk}
      <div class="bck-sub">Ставки на матч</div>${bets}`;
  }

  M.actions['bck-open'] = async (el) => {
    cur = Number(el.dataset.id);
    $('bck-out').innerHTML = '<div class="skeleton"></div>';
    try { render(await api(`/api/v2/betcheck/event/${cur}${el.dataset.fresh ? '?fresh=1' : ''}`)); } catch (e) { fail(e); }
  };
  M.actions['bck-fix'] = async (el) => {
    const what = el.dataset.r === 'won' ? 'засчитать выигрыш' : 'вернуть ставку';
    const yes = dialog ? await dialog({ title: 'Пересчитать ставку?', text: `Точно ${what}? Игроку доплатим разницу и напишем в бота.`, okText: 'Да' }) : true;
    if (!yes) return;
    try {
      const r = await post('/api/v2/betcheck/fix', { kind: el.dataset.k, id: Number(el.dataset.id), result: el.dataset.r });
      ok(r.message);
      render(await api(`/api/v2/betcheck/event/${cur}`));
    } catch (e) { fail(e); }
  };
})();
