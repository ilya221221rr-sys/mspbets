/* ==========================================================
   Сезонные темы. Подключается в <head>, чтобы не было «мигания».

   ❄️ ЗИМА 2026/27 — «Новогодняя»: с 30 ноября 2026 по 28 февраля 2027 включительно (последний день зимы).
      После 1 марта 2027 тема сама выключается. Стили — web/winter.css, снег/гирлянда/отсчёт — web/winter.js.
   🌆 GTA VI (Vice City) — 20–27 ноября 2026, уже закончилась; осталась для ручной проверки (?theme=gta6).

   Как поменять период — правьте даты ниже (локальное время устройства игрока; месяцы с 0: 10 = ноябрь, 2 = март).
   Как выключить совсем — поставьте WINTER_TO в прошлое (или удалите строки со скриптами winter в index.html).
   Для проверки в любой день: ?theme=winter (включить) · ?theme=gta6 · ?theme=default (выключить).
   ========================================================== */
(function () {
  var WINTER_FROM = new Date(2026, 10, 30, 0, 0, 0);  // 30 ноября 2026 — старт зимней темы
  var WINTER_TO = new Date(2027, 2, 1, 0, 0, 0);      // до 1 марта 2027 00:00 → последний день зимы — 28 февраля
  var GTA6_FROM = new Date(2026, 10, 20, 0, 0, 0);
  var GTA6_TO = new Date(2026, 10, 27, 0, 0, 0);

  var name = 'default';
  try {
    var q = new URLSearchParams(location.search).get('theme');
    var valid = { winter: 1, gta6: 1, 'default': 1 };
    if (q && valid[q]) { name = q; try { sessionStorage.setItem('msp_theme', q); } catch (e) {} }
    else {
      var saved = null; try { saved = sessionStorage.getItem('msp_theme'); } catch (e) {}
      if (saved && valid[saved]) name = saved;
      else {
        var now = new Date();
        if (now >= WINTER_FROM && now < WINTER_TO) name = 'winter';
        else if (now >= GTA6_FROM && now < GTA6_TO) name = 'gta6';
      }
    }
  } catch (e) {}

  var BGS = { winter: '#07111F', gta6: '#12061F', 'default': '#090A12' };
  var BG = BGS[name];
  window.MSP_THEME = { name: name, bg: BG };
  if (name !== 'default') {
    document.documentElement.setAttribute('data-theme', name);
    document.addEventListener('DOMContentLoaded', function () {
      var m = document.querySelector('meta[name="theme-color"]');
      if (m) m.setAttribute('content', BG);
    });
  }
})();
