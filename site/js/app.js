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
  var queryLang = null;
  try {
    var q = new URLSearchParams(window.location.search).get('lang');
    if (q === 'en' || q === 'ru') queryLang = q;
  } catch (e) {}
  var saved = store.get('lang');
  setLang(queryLang || (saved === 'en' || (!saved && /^en/i.test(navigator.language || '')) ? 'en' : 'ru'));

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
  window.addEventListener('resize', function () { if (window.innerWidth > 900 && menuOpen) setMenu(false); });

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
  window.trackGoal = function (name) {
    try { if (typeof window.ym === 'function') window.ym(YM_ID, 'reachGoal', name); } catch (e) {}
  };
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest ? e.target.closest('a[href="#booking"]') : null;
    if (a) window.trackGoal('book_click');
  });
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
      if (el.classList.contains('blob-panel')) el.classList.add('words-in');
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
      }, { threshold: 0.15, rootMargin: '0px 0px 15% 0px' });
      revealEls.forEach(function (el) { io.observe(el); });
    } else {
      revealEls.forEach(show);
    }

    var finePointer = !!(window.matchMedia && window.matchMedia('(pointer:fine)').matches);
    var pxEls = (finePointer ? all('[data-parallax]') : []).map(function (el) {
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
        var y = Math.round(-delta * item.speed);
        item.img.style.transform = 'translate3d(0,' + y.toFixed(1) + 'px,0) scale(1.08)';
      });
      if (navEl) navEl.classList.toggle('scrolled', window.scrollY > 24);
      // Fast scrolls/jumps can skip a section entirely: anything already
      // above the viewport must be visible, not stuck at opacity 0.
      revealEls.forEach(function (el) {
        if (!el.classList.contains('inview') && el.getBoundingClientRect().bottom < 0) show(el);
      });
    }
    function requestScrollFrame() {
      if (!ticking) { ticking = true; window.requestAnimationFrame(onScrollFrame); }
    }
    window.addEventListener('scroll', requestScrollFrame, { passive: true });
    onScrollFrame();

    // Statement: reveal word by word; re-split after a language switch.
    var statementEl = $('.blob-panel p');
    function splitWords() {
      if (!statementEl) return;
      var words = statementEl.textContent.trim().split(/\s+/).filter(Boolean);
      statementEl.innerHTML = words.map(function (w, i) {
        return '<span class="w" style="transition-delay:' + Math.min(i * 45, 630) + 'ms">' + w + '</span>';
      }).join(' ');
      var panel = statementEl.closest('.blob-panel');
      if (panel && panel.classList.contains('inview')) panel.classList.add('words-in');
    }
    // Initial split and language re-split are handled by applyStatement below.

    // Rotating statement: a phrase per day (or per load) instead of one fixed line.
    var STATEMENT_PHRASES = {
      ru: [
        'Помогаю находить опоры внутри себя и постепенно выстраивать жизнь, в которой вам будет легче дышать.',
        'Создаю пространство, чтобы вы смогли услышать себя и двигаться в своём собственном темпе.',
        'Вместе разберём, что мешает дышать, и найдём опоры, которые уже есть в вас.',
        'Не спешу с готовыми ответами: сначала понять вас, и только потом идти вперёд вместе.',
        'Помогу вернуть ощущение опор и уверенности в собственных шагах.',
        'Буду рядом, чтобы разложить сложное по частям и выдохнуть.'
      ],
      en: [
        'I help you find inner anchors and gradually build a life where you can breathe easier.',
        'I offer space to hear yourself and move at your own pace.',
        'Together we will unpack what holds your breath and find the anchors already within you.',
        'I do not rush to ready answers: first understand you, then move forward together.',
        'I will help you regain a sense of anchors and confidence in your own steps.',
        'I will be here to break the complex down into parts and let you exhale.'
      ]
    };
    var ROTATE_MODE = 'daily'; // 'daily' = one phrase per calendar day; 'reload' = random on each load
    function statementPool() { return STATEMENT_PHRASES[document.documentElement.lang === 'en' ? 'en' : 'ru']; }
    function statementIndex() {
      var pool = statementPool();
      if (ROTATE_MODE === 'reload') return Math.floor(Math.random() * pool.length);
      var d = new Date();
      var day = Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86400000);
      return day % pool.length;
    }
    function dayKey() {
      var d = new Date();
      return d.getFullYear() + '-' + (d.getMonth() + 1) + '-' + d.getDate();
    }
    var statementSwapped = false;
    var statementSwapToken = 0;
    function applyStatement(animate) {
      if (!statementEl) return;
      if (reducedMotion) animate = false;
      var phrase = statementPool()[statementIndex()];
      if (!animate || !statementSwapped) {
        statementEl.textContent = phrase;
        splitWords();
        statementSwapped = true;
        return;
      }
      var token = ++statementSwapToken;
      var out = statementEl.animate(
        [{ opacity: 1, transform: 'translateY(0)' }, { opacity: 0, transform: 'translateY(-10px)' }],
        { duration: 220, easing: 'ease-in' });
      out.onfinish = function () {
        if (token !== statementSwapToken) return;
        statementEl.textContent = phrase;
        splitWords();
        statementEl.animate(
          [{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'translateY(0)' }],
          { duration: 340, easing: 'ease-out' });
      };
    }
    applyStatement(false);
    document.addEventListener('langchange', function () { applyStatement(true); });
    if (ROTATE_MODE === 'daily') {
      var lastDay = dayKey();
      window.setInterval(function () {
        if (dayKey() !== lastDay) { lastDay = dayKey(); applyStatement(true); }
      }, 30000);
    }

    // Language wave: headings/leads reassemble word by word on language change.
    document.addEventListener('langchange', function () {
      all('h1,h2,h3,.sub,.hero-copy p').forEach(function (he) {
        if (!he || he.children.length || !he.textContent.trim()) return;
        var words = he.textContent.trim().split(/\s+/).filter(Boolean);
        he.textContent = '';
        words.forEach(function (w, i) {
          var s = document.createElement('span');
          s.className = 'w';
          s.textContent = w;
          s.style.transitionDelay = Math.min(i * 35, 700) + 'ms';
          he.appendChild(s);
          he.appendChild(document.createTextNode(' '));
        });
        window.requestAnimationFrame(function () {
          window.requestAnimationFrame(function () { he.classList.add('words-in'); });
        });
        window.setTimeout(function () {
          he.textContent = words.join(' ');
          he.classList.remove('words-in');
        }, 1600);
      });
    });

    // FAQ: animate open/close height instead of the native jump.
    all('details').forEach(function (d) {
      var sum = d.querySelector('summary');
      if (!sum) return;
      sum.addEventListener('click', function (e) {
        e.preventDefault();
        if (d.open) {
          d.style.height = d.offsetHeight + 'px';
          d.style.overflow = 'hidden';
          window.requestAnimationFrame(function () {
            d.style.transition = 'height .35s var(--ease)';
            d.style.height = sum.offsetHeight + 'px';
            window.setTimeout(function () {
              d.open = false;
              d.style.height = ''; d.style.overflow = ''; d.style.transition = '';
            }, 380);
          });
        } else {
          d.open = true;
          var target = d.offsetHeight;
          d.style.height = sum.offsetHeight + 'px';
          d.style.overflow = 'hidden';
          window.requestAnimationFrame(function () {
            d.style.transition = 'height .45s var(--ease)';
            d.style.height = target + 'px';
            window.setTimeout(function () {
              d.style.height = ''; d.style.overflow = ''; d.style.transition = '';
            }, 480);
          });
        }
      });
    });

    // Portrait tilt (fine pointers only) + strip phrase rotation.
    var tiltEl = $('.blob-c');
    if (tiltEl && window.matchMedia('(hover:hover) and (pointer:fine)').matches) {
      tiltEl.addEventListener('mousemove', function (e) {
        var r = tiltEl.getBoundingClientRect();
        var x = (e.clientX - r.left) / r.width - 0.5;
        var y = (e.clientY - r.top) / r.height - 0.5;
        tiltEl.style.transform = 'perspective(900px) rotateY(' + (x * 6).toFixed(2) + 'deg) rotateX(' + (-y * 6).toFixed(2) + 'deg)';
      });
      tiltEl.addEventListener('mouseleave', function () { tiltEl.style.transform = ''; });
    }

    var stripEl = $('.strip');
    if (stripEl) {
      var PHRASES = {
        ru: ['Без оценок.', 'Без спешки.', 'В вашем темпе.'],
        en: ['No judgement.', 'No rush.', 'At your pace.']
      };
      var stripIdx = 0;
      function currentPhrases() { return PHRASES[document.documentElement.lang === 'en' ? 'en' : 'ru']; }
      stripEl.textContent = currentPhrases()[0];
      window.setInterval(function () {
        stripEl.classList.add('hide');
        window.setTimeout(function () {
          stripIdx = (stripIdx + 1) % currentPhrases().length;
          stripEl.textContent = currentPhrases()[stripIdx];
          stripEl.classList.remove('hide');
        }, 460);
      }, 3400);
      document.addEventListener('langchange', function () {
        stripIdx = 0;
        stripEl.textContent = currentPhrases()[0];
      });
    }
  }

  // Scrollspy: highlight the nav link of the section currently in view.
  var spyLinks = {};
  all('.menu a[href^="#"]:not(.btn)').forEach(function (a) {
    var id = a.getAttribute('href').slice(1);
    if (id && document.getElementById(id)) spyLinks[id] = a;
  });
  function setActiveSection(id) {
    Object.keys(spyLinks).forEach(function (k) {
      spyLinks[k].classList.toggle('active', k === id);
    });
  }
  var spySections = Object.keys(spyLinks).map(function (id) { return document.getElementById(id); }).filter(Boolean);
  function updateSpy() {
    var line = window.scrollY + window.innerHeight * 0.4;
    var current = null;
    var best = -1;
    spySections.forEach(function (s) {
      if (s.offsetTop <= line && s.offsetTop >= best) { best = s.offsetTop; current = s.id; }
    });
    setActiveSection(current);
  }
  if (spySections.length) {
    var spyTicking = false;
    window.addEventListener('scroll', function () {
      if (spyTicking) return;
      spyTicking = true;
      window.requestAnimationFrame(function () { spyTicking = false; updateSpy(); });
    }, { passive: true });
    updateSpy();
  }
})();
