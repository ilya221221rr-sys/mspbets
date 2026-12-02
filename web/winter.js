/* ==========================================================
   ❄️ Зимняя тема — «живые» элементы: снегопад, отсчёт до Нового года, поздравление.
   Работает только при <html data-theme="winter"> (см. theme.js). Всё лёгкое:
   * снег — один <canvas>, ~40 снежинок, 30 кадров/с, на паузе когда вкладка скрыта;
   * на слабых телефонах (html.lite) и при «уменьшить анимацию» — лёгкий снег: меньше снежинок, медленнее, 24 кадра/с
     (раньше в этом случае снег не рисовался вовсе, а html.lite ставится почти на всех телефонах — снега там не было);
   * отсчёт обновляется раз в 30 секунд.
   Выключить снег: переключатель «❄️ Снежинки» в профиле (запоминается на устройстве, web/wave2.js)
   или ?snow=0 в адресе (на сессию). Управление из других скриптов: window.MSP_WINTER.setSnow(true/false).
   ========================================================== */
(function () {
  'use strict';
  if (document.documentElement.getAttribute('data-theme') !== 'winter') return;
  var root = document.documentElement;

  // ---------------- снегопад ----------------
  var snowOff = false;
  try {
    var qs = new URLSearchParams(location.search).get('snow');
    if (qs === '0') sessionStorage.setItem('msp_snow', '0'); else if (qs === '1') sessionStorage.removeItem('msp_snow');
    snowOff = sessionStorage.getItem('msp_snow') === '0' || localStorage.getItem('msp_snow_pref') === '0';
  } catch (e) {}
  var stopSnow = null;
  var reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  function startSnow() {
    var cv = document.createElement('canvas');
    cv.id = 'winter-snow'; cv.setAttribute('aria-hidden', 'true');
    document.body.appendChild(cv);
    var light = reduce || root.classList.contains('lite');
    var g = cv.getContext('2d'), W = 0, H = 0, dpr = light ? 1 : Math.min(window.devicePixelRatio || 1, 2), flakes = [], last = 0, raf = 0;
    var STEP = light ? 42 : 33, SPEED = reduce ? 0.45 : 1;
    function size() {
      W = window.innerWidth; H = window.innerHeight;
      cv.width = W * dpr; cv.height = H * dpr; g.setTransform(dpr, 0, 0, dpr, 0, 0);
      var n = light ? Math.max(16, Math.min(26, Math.round(W / 16))) : Math.max(22, Math.min(46, Math.round(W / 11)));
      while (flakes.length < n) flakes.push(mk(true));
      flakes.length = n;
    }
    function mk(any) {
      return { x: Math.random() * W, y: any ? Math.random() * H : -8, r: 0.8 + Math.random() * 2.2, v: (18 + Math.random() * 38) * SPEED, d: Math.random() * 6.28, s: 0.4 + Math.random() * 0.9 };
    }
    function frame(t) {
      raf = requestAnimationFrame(frame);
      if (document.hidden) return;
      if (t - last < STEP) return;
      var dt = Math.min(0.1, (t - last) / 1000 || 0.033); last = t;
      g.clearRect(0, 0, W, H);
      for (var i = 0; i < flakes.length; i++) {
        var f = flakes[i];
        f.y += f.v * dt; f.d += f.s * dt; f.x += Math.sin(f.d) * 14 * dt;
        if (f.y > H + 6) { flakes[i] = f = mk(false); }
        if (f.x < -6) f.x = W + 4; else if (f.x > W + 6) f.x = -4;
        g.globalAlpha = 0.35 + f.r * 0.22;
        g.beginPath(); g.arc(f.x, f.y, f.r, 0, 6.2832); g.fillStyle = '#EAF6FF'; g.fill();
      }
      g.globalAlpha = 1;
    }
    size(); window.addEventListener('resize', size, { passive: true });
    raf = requestAnimationFrame(frame);
    return function () { cancelAnimationFrame(raf); window.removeEventListener('resize', size); if (cv.parentNode) cv.parentNode.removeChild(cv); };
  }
  // переключатель в профиле: включить/выключить снег сразу и запомнить на устройстве
  window.MSP_WINTER = {
    snow: function () { return !!stopSnow; },
    setSnow: function (on) {
      try { localStorage.setItem('msp_snow_pref', on ? '1' : '0'); sessionStorage.removeItem('msp_snow'); } catch (e) {}
      if (on && !stopSnow) stopSnow = startSnow();
      else if (!on && stopSnow) { stopSnow(); stopSnow = null; }
      return !!stopSnow;
    },
  };

  // ---------------- отсчёт до Нового года ----------------
  var NY = new Date(2027, 0, 1, 0, 0, 0);
  function plural(n, a, b, c) { var m10 = n % 10, m100 = n % 100; return m10 === 1 && m100 !== 11 ? a : (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) ? b : c; }
  function greeting() {
    var now = new Date();
    if (now < NY) {
      var ms = NY - now, d = Math.floor(ms / 864e5), h = Math.floor(ms / 36e5) % 24, m = Math.floor(ms / 6e4) % 60;
      if (d > 0) return '🎄 До Нового года ' + d + ' ' + plural(d, 'день', 'дня', 'дней') + ' ' + h + ' ч';
      return '🎆 До Нового года ' + h + ' ч ' + m + ' мин';
    }
    if (now < new Date(2027, 0, 11)) return '🎆 С Новым 2027 годом!';
    if (now < new Date(2027, 1, 1)) return '⛄ Зимние каникулы в MSPBETS';
    return '❄️ Последние зимние деньки';
  }
  function startHero() {
    var eb = document.querySelector('.hero-eyebrow');
    if (!eb || document.getElementById('ny-chip')) return;
    var chip = document.createElement('div');
    chip.id = 'ny-chip'; chip.className = 'ny-chip';
    eb.insertAdjacentElement('afterend', chip);
    var tick = function () { if (!document.hidden) chip.textContent = greeting(); };
    tick(); setInterval(tick, 30000);
    document.addEventListener('visibilitychange', tick);
  }

  function boot() {
    startHero();
    if (!snowOff) stopSnow = startSnow();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
