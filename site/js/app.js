(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var all = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };

  // ---- language -------------------------------------------------------------
  var ru = new Map();   // original (RU) content captured from the DOM
  all('[data-i18n],[data-i18n-html],[data-i18n-alt],[data-i18n-aria]').forEach(function (el) {
    ru.set(el, { t: el.textContent, h: el.innerHTML, a: el.getAttribute('alt'), aria: el.getAttribute('aria-label') });
  });
  function setLang(lang) {
    lang = lang === 'en' ? 'en' : 'ru';
    document.documentElement.lang = lang;
    window.SITE_LANG = lang;
    all('[data-i18n],[data-i18n-html]').forEach(function (el) {
      var key = el.getAttribute('data-i18n') || el.getAttribute('data-i18n-html'), o = ru.get(el);
      if (lang === 'ru') { if (el.hasAttribute('data-i18n-html')) el.innerHTML = o.h; else el.textContent = o.t; }
      else if (window.I18N_EN[key] != null) { if (el.hasAttribute('data-i18n-html')) el.innerHTML = window.I18N_EN[key]; else el.textContent = window.I18N_EN[key]; }
    });
    all('[data-i18n-alt]').forEach(function (el) { el.setAttribute('alt', lang === 'ru' ? ru.get(el).a : window.I18N_EN[el.getAttribute('data-i18n-alt')]); });
    all('[data-i18n-aria]').forEach(function (el) {
      var key = el.getAttribute('data-i18n-aria'), o = ru.get(el);
      var v = lang === 'ru' ? o.aria : window.I18N_EN[key];
      if (v != null) el.setAttribute('aria-label', v);
    });
    all('[data-lang]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.lang === lang)); });
    document.title = lang === 'ru' ? 'Юлия Турбасова — психолог, онлайн-консультации для взрослых' : window.I18N_EN.page_title;
    var desc = document.querySelector('meta[name="description"]');
    if (desc) desc.setAttribute('content', lang === 'ru'
      ? 'Юлия Турбасова (Турбасова Юлия Игоревна) — психолог. Индивидуальные онлайн-консультации для взрослых по всему миру: тревога, отношения, поиск опор. Запись онлайн.'
      : window.I18N_EN.page_description);
    var ogTitle = document.querySelector('meta[property="og:title"]');
    var ogDesc = document.querySelector('meta[property="og:description"]');
    if (ogTitle) ogTitle.setAttribute('content', lang === 'ru' ? 'Юлия Турбасова — психолог, онлайн-консультации для взрослых' : window.I18N_EN.page_title);
    if (ogDesc) ogDesc.setAttribute('content', lang === 'ru' ? 'Индивидуальные онлайн-консультации для взрослых по всему миру. Юлия Турбасова — психолог. Запись онлайн.' : window.I18N_EN.page_description);
    store.set('lang', lang);
    document.dispatchEvent(new CustomEvent('langchange', { detail: lang }));
  }
  all('[data-lang]').forEach(function (b) { b.addEventListener('click', function () { setLang(b.dataset.lang); }); });
  var saved = store.get('lang');
  setLang(saved === 'en' || (!saved && /^en/i.test(navigator.language || '')) ? 'en' : 'ru');

  // ---- mobile nav ------------------------------------------------------------
  var tg = $('.nav-toggle'), menu = $('#menu');
  var menuOpen = false;
  function setMenu(open) {
    menuOpen = open;
    menu.classList.toggle('open', open);
    tg.setAttribute('aria-expanded', String(open));
  }
  tg.addEventListener('click', function () { setMenu(!menuOpen); });
  menu.addEventListener('click', function (e) { if (e.target.closest('a')) setMenu(false); });
  // close on Escape / on a tap outside the panel / when the layout returns to desktop
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && menuOpen) { setMenu(false); tg.focus(); } });
  document.addEventListener('click', function (e) {
    if (!menuOpen || e.target.closest('.nav')) return;
    setMenu(false);
  });
  window.addEventListener('resize', function () { if (window.innerWidth > 760 && menuOpen) setMenu(false); });

  // ---- cookies / analytics: nothing loads before an explicit choice ----------------
  var bar = $('#cookieBar'), YM_ID = 110825114;
  function loadMetrica() {
    if (window.__ym) return; window.__ym = true;
    (function (m, e, t, r, i, k, a) { m[i] = m[i] || function () { (m[i].a = m[i].a || []).push(arguments); }; m[i].l = 1 * new Date();
      k = e.createElement(t); a = e.getElementsByTagName(t)[0]; k.async = 1; k.src = r; a.parentNode.insertBefore(k, a); })
      (window, document, 'script', 'https://mc.yandex.ru/metrika/tag.js', 'ym');
    // Session recording (webvisor) and click maps are intentionally OFF: the page contains a booking form.
    window.ym(YM_ID, 'init', { webvisor: false, clickmap: false, trackLinks: false, accurateTrackBounce: false });
  }
  function applyChoice() { if (store.get('analytics') === 'yes') loadMetrica(); bar.hidden = store.get('analytics') !== null; }
  $('#cookieAccept').addEventListener('click', function () { store.set('analytics', 'yes'); applyChoice(); });
  $('#cookieDecline').addEventListener('click', function () { store.set('analytics', 'no'); applyChoice(); });
  $('#cookieSettings').addEventListener('click', function () { bar.hidden = false; });
  applyChoice();
})();
