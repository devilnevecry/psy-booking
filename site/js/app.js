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

  // ---- motion: reveals, parallax, header state (skipped for reduced motion) ----
  var reducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  if (!reducedMotion) {
    var revealEls = all('[data-reveal]');
    revealEls.forEach(function (el) { el.classList.add('reveal'); });
    // Stagger siblings inside the same parent (cards in a grid, steps, FAQ items).
    var counters = new Map();
    revealEls.forEach(function (el) {
      var idx = counters.get(el.parentElement) || 0;
      counters.set(el.parentElement, idx + 1);
      el.style.setProperty('--reveal-delay', Math.min(idx * 90, 450) + 'ms');
      el.dataset.revealDelay = String(Math.min(idx * 90, 450));
    });
    function show(el) {
      el.classList.add('inview');
      var delay = parseInt(el.dataset.revealDelay || '0', 10);
      window.setTimeout(function () {
        el.classList.remove('reveal', 'inview');
        el.style.removeProperty('--reveal-delay');
      }, 1000 + delay);
    }
    if ('IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) { show(entry.target); io.unobserve(entry.target); }
        });
      }, { threshold: 0.15, rootMargin: '0px 0px -8% 0px' });
      revealEls.forEach(function (el) { io.observe(el); });
    } else {
      revealEls.forEach(show);
    }

    var pxEls = all('[data-parallax]').map(function (el) {
      return { el: el, img: el.querySelector('img'), speed: parseFloat(el.getAttribute('data-parallax')) || 0.06 };
    });
    var navEl = $('.nav');
    var ticking = false;
    function onScrollFrame() {
      ticking = false;
      var vh = window.innerHeight;
      pxEls.forEach(function (item) {
        if (!item.img) return;
        var rect = item.el.getBoundingClientRect();
        if (rect.bottom < 0 || rect.top > vh) return;
        var delta = (rect.top + rect.height / 2) - vh / 2;
        var y = -delta * item.speed;
        item.img.style.transform = 'translate3d(0,' + y.toFixed(1) + 'px,0) scale(1.08)';
      });
      if (navEl) navEl.classList.toggle('scrolled', window.scrollY > 24);
    }
    function requestScrollFrame() {
      if (!ticking) { ticking = true; window.requestAnimationFrame(onScrollFrame); }
    }
    window.addEventListener('scroll', requestScrollFrame, { passive: true });
    onScrollFrame();
  }
})();
