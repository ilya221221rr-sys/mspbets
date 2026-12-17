/* ==========================================================
   MSPBETS — 🩺 «Здоровье сервера» в админ-панели (extras/health.py).
   Память процесса (сейчас / пик / график за сутки / загрузки линии Fonbet, кнопка «Освободить память»)
   и 🐢 База: SQLITE_BUSY за час и сутки с «виновниками», долгие транзакции, функции, которые дольше всех держат запись.
   Данные грузятся только когда блок открыт; пока открыт — обновление раз в 15 секунд.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  const adm = document.getElementById('admin');
  if (!M || !adm) return;
  const { api, post, ok, fail, fmt, esc } = M;
  const $ = (id) => document.getElementById(id);
  let timer = null;

  const box = document.createElement('details');
  box.className = 'acc'; box.id = 'hl-acc';
  box.innerHTML = `<summary>🩺 Здоровье сервера <span class="hlt-badge" id="hlt-badge"></span></summary>
    <div class="acc-body"><div id="hlt-out" class="hlt-out"><div class="skeleton"></div></div></div>`;
  const anchor = adm.querySelector('details.acc');
  if (anchor) anchor.before(box); else adm.appendChild(box);

  const ago = (t, now) => { const s = Math.max(0, now - t); return s < 90 ? `${Math.round(s)} с` : s < 5400 ? `${Math.round(s / 60)} мин` : `${Math.round(s / 3600)} ч`; };
  const up = (s) => (s < 3600 ? `${Math.round(s / 60)} мин` : s < 172800 ? `${Math.floor(s / 3600)} ч ${Math.round((s % 3600) / 60)} мин` : `${Math.round(s / 86400)} дн`);
  const sec = (x) => (x >= 10 ? Math.round(x) + ' с' : x >= 1 ? x.toFixed(1) + ' с' : Math.round(x * 1000) + ' мс');
  const mb = (x) => (x == null ? '—' : `${Math.round(x)} МБ`);
  const lvl = (rss, lim) => (rss >= lim * 0.82 ? 'bad' : rss >= lim * 0.6 ? 'warn' : 'good');
  const WHO = { 'fonodds.discover': 'лайв-кэфы', 'esmarkets.discover': 'прематч / доп. рынки', 'esmarkets.probe': 'админская проба' };

  function spark(samples, lim) {
    if (samples.length < 2) return '<small class="hlt-hint">График появится через 5–10 минут после запуска (точка раз в 5 минут).</small>';
    const w = 300, h = 60, t0 = samples[0].t, t1 = samples[samples.length - 1].t || t0 + 1;
    const top = Math.max(lim, ...samples.map((s) => s.mb));
    const pts = samples.map((s) => `${((s.t - t0) / (t1 - t0 || 1) * w).toFixed(1)},${(h - s.mb / top * h).toFixed(1)}`).join(' ');
    const limY = (h - lim / top * h).toFixed(1);
    return `<svg class="hlt-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Память за сутки">
      <line x1="0" x2="${w}" y1="${limY}" y2="${limY}" class="lim"/><polyline points="${pts}"/></svg>
      <small class="hlt-hint">Память за ${up(t1 - t0)}: от ${mb(Math.min(...samples.map((s) => s.mb)))} до ${mb(Math.max(...samples.map((s) => s.mb)))} · линия — лимит ${lim} МБ</small>`;
  }

  function render(d) {
    const m = d.mem, b = d.db, now = d.now;
    const pct = Math.min(100, Math.round(m.rss / m.limit * 100));
    $('hlt-badge').textContent = `${mb(m.rss)}${b.busy_hour ? ' · BUSY ' + b.busy_hour : ''}`;
    $('hlt-badge').className = 'hlt-badge ' + (b.busy_hour ? 'bad' : lvl(m.rss, m.limit));
    $('hlt-out').innerHTML = `
      <div class="hlt-sec">🧠 Память</div>
      <div class="hlt-mem"><div class="hlt-big ${lvl(m.rss, m.limit)}">${mb(m.rss)} <small>из ${m.limit}</small></div>
        <div class="hlt-bar"><i class="${lvl(m.rss, m.limit)}" style="width:${pct}%"></i></div>
        <small class="hlt-hint">Пик с запуска ${mb(m.peak)} · потоков ${m.threads ?? '—'} · работает ${up(m.uptime)}${m.uptime < 900 ? ' (недавно перезапускался)' : ''}</small></div>
      ${spark(m.samples, m.limit)}
      <button class="btn btn-ghost hlt-btn" type="button" data-action="hlt-trim">🧹 Освободить память</button>
      <div class="hlt-sub">Загрузки полной линии Fonbet (самый тяжёлый момент)</div>
      ${m.lines.length ? `<table class="hlt-t"><tr><th>когда</th><th>кто</th><th>размер</th><th>время</th><th>память</th></tr>${m.lines.map((x) => `<tr>
        <td>${ago(x.t, now)} назад</td><td>${esc(WHO[x.who] || x.who)}</td><td>${x.err ? '⚠ ' + esc(x.err) : (x.size / 1048576).toFixed(1) + ' МБ'}</td>
        <td>${sec(x.sec)}</td><td>${mb(x.before)} → <b class="${x.after - x.before > 40 ? 'bad' : ''}">${mb(x.after)}</b></td></tr>`).join('')}</table>`
        : '<small class="hlt-hint">С запуска линия ещё не скачивалась.</small>'}

      <div class="hlt-sec">🐢 База</div>
      ${b.tracking ? '' : '<div class="hlt-warn">Учёт транзакций выключен (HEALTH_TRACK=0).</div>'}
      <div class="hlt-kpi"><div class="${b.busy_hour ? 'bad' : ''}"><b>${b.busy_hour}</b><small>BUSY за час</small></div>
        <div class="${b.busy_day ? 'warn' : ''}"><b>${b.busy_day}</b><small>BUSY за сутки</small></div>
        <div><b>${fmt(b.total.tx)}</b><small>транзакций</small></div><div><b>${fmt(b.total.stmts)}</b><small>запросов</small></div></div>
      <small class="hlt-hint">С запуска сервера. «Долгая» транзакция — держала запись ≥ ${b.slow_hold} с или была открыта ≥ ${b.slow_dur} с.
        Пока одна транзакция пишет, остальные ждут, а потом получают SQLITE_BUSY.</small>
      ${b.open.length ? `<div class="hlt-sub">Открыты прямо сейчас</div>${b.open.map((o) => `<div class="hlt-row"><code>${esc(o.caller)}</code><span>${o.held ? '✍️ ' + sec(o.held) : 'открыта ' + sec(o.open)} · ${o.n} запр.</span></div>`).join('')}` : ''}
      <div class="hlt-sub">Последние SQLITE_BUSY</div>
      ${b.busy.length ? b.busy.map((x) => `<div class="hlt-busy"><div><b>${ago(x.t, now)} назад</b> · упал <code>${esc(x.caller)}</code></div>
        <small>${esc(x.sql)}</small>
        <small>Запись держали: ${x.holders.length ? x.holders.map((h) => `<code>${esc(h.caller)}</code> ${sec(h.held)} (${h.n} запр.)`).join(', ') : 'не видно — возможно, другой процесс'}</small></div>`).join('')
        : '<small class="hlt-hint">Ошибок BUSY не было 👍</small>'}
      <div class="hlt-sub">Самые долгие транзакции за сутки</div>
      ${b.slow.length ? `<table class="hlt-t"><tr><th>функция</th><th>запись</th><th>всего</th><th>запр.</th><th>когда</th></tr>${b.slow.map((x) => `<tr>
        <td><code>${esc(x.caller)}</code></td><td class="${x.hold >= 2 ? 'bad' : x.hold >= 0.5 ? 'warn' : ''}">${sec(x.hold)}</td><td>${sec(x.dur)}</td><td>${x.n}</td><td>${ago(x.t, now)}</td></tr>`).join('')}</table>`
        : '<small class="hlt-hint">Долгих транзакций не было.</small>'}
      <div class="hlt-sub">Кто дольше всех держит запись (с запуска)</div>
      ${b.callers.length ? `<table class="hlt-t"><tr><th>функция</th><th>раз</th><th>запись Σ</th><th>макс.</th><th>запр. ср./макс.</th></tr>${b.callers.map((x) => `<tr>
        <td><code>${esc(x.caller)}</code></td><td>${fmt(x.n)}</td><td>${sec(x.hold)}</td><td class="${x.max_hold >= 2 ? 'bad' : x.max_hold >= 0.5 ? 'warn' : ''}">${sec(x.max_hold)}</td><td>${x.avg_stmts} / ${x.max_stmts}</td></tr>`).join('')}</table>`
        : '<small class="hlt-hint">Пока нет данных.</small>'}
      <button class="btn btn-ghost hlt-btn" type="button" data-action="hlt-refresh">🔄 Обновить</button>`;
  }

  async function load() {
    try { render(await api('/api/v2/health/stats')); } catch (e) { $('hlt-out').innerHTML = `<small class="hlt-hint">${esc(e.message)}</small>`; }
  }
  box.addEventListener('toggle', () => {
    clearInterval(timer); timer = null;
    if (box.open) { load(); timer = setInterval(() => { if (!document.hidden && box.open) load(); }, 15000); }
  });
  M.actions['hlt-refresh'] = () => load();
  M.actions['hlt-trim'] = async () => {
    try { const r = await post('/api/v2/health/trim', {}); ok(`Память: ${mb(r.before)} → ${mb(r.after)} (освобождено ${mb(r.freed)})`); load(); } catch (e) { fail(e); }
  };
})();
