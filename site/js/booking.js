(function () {
  'use strict';
  // Server is the single source of truth. The browser never treats availability as permanently valid:
  //  * polls while the tab is visible AND the booking block is on screen (interval + backoff on failure),
  //  * refetches on tab focus / visibility / online / entering the block / after any booking attempt,
  //  * drops out-of-order responses (request sequence + monotonically increasing server revision),
  //  * if refreshing keeps failing, says so and disables slot selection instead of showing stale slots.
  var CFG = Object.assign({ pollMs: 8000, maxBackoffMs: 30000, staleSoftAfter: 2, staleHardMs: 45000, timeoutMs: 8000 }, window.BOOKING_CONFIG || {});
  var CONSENT_VERSION = 'consent-2026-10-21';
  var $ = function (id) { return document.getElementById(id); };
  var el = {
    banner: $('syncBanner'), month: $('monthLabel'), prev: $('prevMonth'), next: $('nextMonth'), daysHead: $('calDays'),
    cal: $('calendar'), slotsTitle: $('slotsTitle'), slots: $('slots'), form: $('bookingForm'), info: $('selectedInfo'),
    err: $('formError'), submit: $('submitBtn'), ok: $('success'), section: $('booking')
  };
  var S = { days: null, rev: 0, today: null, seq: 0, applied: 0, inflight: 0, fails: 0, lastOk: 0, view: null,
            sel: null, idem: null, inView: false, timer: null, submitting: false };

  function lang() { return window.SITE_LANG === 'en' ? 'en' : 'ru'; }
  function T(key, vars) {
    var s = window.I18N_RT[lang()][key];
    Object.keys(vars || {}).forEach(function (k) { s = s.replace('{' + k + '}', vars[k]); });
    return s;
  }
  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    var a = new Uint8Array(16); (window.crypto || {}).getRandomValues ? crypto.getRandomValues(a) : a.forEach(function (_, i) { a[i] = Math.random() * 256; });
    return Array.prototype.map.call(a, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
  }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function key(y, m, d) { return y + '-' + pad(m + 1) + '-' + pad(d); }
  function human(dateKey) {
    var p = dateKey.split('-'); return p[2] + ' ' + T('months')[+p[1] - 1].toLowerCase() + ' ' + p[0];
  }

  // Scroll that keeps the element clear of the floating header (which is fixed on every screen).
  function headerOffset() {
    var nav = document.querySelector('.nav-wrap');
    var b = nav ? nav.getBoundingClientRect() : null;
    return (b && b.height ? b.bottom : 72) + 12;
  }
  function ensureVisible(node) {
    if (!node) return;
    var off = headerOffset(), r = node.getBoundingClientRect();
    if (r.top >= off && r.bottom <= window.innerHeight - 8) return;   // already on screen
    var y = r.top + (window.pageYOffset || document.documentElement.scrollTop) - off;
    var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({ top: Math.max(0, y), behavior: reduce ? 'auto' : 'smooth' });
  }

  // ---------------------------------------------------------------- availability sync
  function fetchAvailability(reason) {
    var seq = ++S.seq, ctl = window.AbortController ? new AbortController() : null;
    var to = setTimeout(function () { if (ctl) ctl.abort(); }, CFG.timeoutMs);
    S.inflight++;
    return fetch('api/availability.php', { cache: 'no-store', headers: { 'Accept': 'application/json' }, signal: ctl && ctl.signal })
      .then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function (d) {
        if (!d || typeof d.rev !== 'number' || typeof d.days !== 'object') throw new Error('bad payload');
        if (seq < S.applied || d.rev < S.rev) return;                 // stale / out-of-order response: ignore
        S.applied = seq; S.rev = d.rev; S.days = d.days; S.fails = 0; S.lastOk = Date.now();
        S.today = (d.serverTime || '').slice(0, 10) || S.today;
        if (!S.view) { var t = new Date(); S.view = { y: t.getFullYear(), m: t.getMonth() }; if (S.today) { S.view = { y: +S.today.slice(0, 4), m: +S.today.slice(5, 7) - 1 }; } }
        reconcileSelection(); render();
      })
      .catch(function () { S.fails++; render(); })
      .then(function () { clearTimeout(to); S.inflight--; });
  }
  function reconcileSelection() {
    if (!S.sel) return;
    var list = (S.days[S.sel.date] || []), hit = list.filter(function (s) { return s.t === S.sel.time && s.free; })[0];
    if (!hit && !S.submitting) { S.sel = null; S.idem = null; showNotice(T('selGone')); }
  }
  function schedule() {
    clearTimeout(S.timer);
    var wait = Math.min(CFG.pollMs * Math.pow(2, Math.max(0, S.fails - 1)), CFG.maxBackoffMs);
    S.timer = setTimeout(function () {
      if (!document.hidden && S.inView && !S.inflight) fetchAvailability('poll');
      else render();      // keeps stale-detection ticking
      schedule();
    }, S.fails ? wait : CFG.pollMs);
  }
  function refreshNow(reason) { if (!S.inflight || reason === 'force') fetchAvailability(reason); }

  function staleness() {
    if (!S.lastOk) return S.fails >= CFG.staleSoftAfter ? 'hard' : 'loading';
    if (Date.now() - S.lastOk > CFG.staleHardMs && S.fails > 0) return 'hard';
    return S.fails >= CFG.staleSoftAfter ? 'soft' : 'ok';
  }

  // ---------------------------------------------------------------- rendering
  function showNotice(msg) { el.err.hidden = !msg; el.err.textContent = msg || ''; }
  function render() {
    var st = staleness();
    el.banner.hidden = st === 'ok';
    el.banner.className = 'banner' + (st === 'hard' ? ' banner-hard' : '');
    el.banner.textContent = st === 'loading' ? T('loading') : st === 'soft' ? T('stale') : st === 'hard' ? T('staleHard') : '';
    if (st === 'loading' && !S.days) { el.cal.textContent = ''; }
    el.daysHead.textContent = '';
    T('days').forEach(function (d) { var s = document.createElement('span'); s.className = 'dow'; s.textContent = d; el.daysHead.appendChild(s); });
    if (!S.days || !S.view) return;
    var y = S.view.y, m = S.view.m, first = new Date(y, m, 1), lead = (first.getDay() + 6) % 7, n = new Date(y, m + 1, 0).getDate();
    el.month.textContent = T('months')[m] + ' ' + y;
    var cur = S.today ? { y: +S.today.slice(0, 4), m: +S.today.slice(5, 7) - 1 } : { y: y, m: m };
    el.prev.disabled = (y === cur.y && m === cur.m) || (y < cur.y);
    el.next.disabled = (y * 12 + m) >= (cur.y * 12 + cur.m + 2);
    el.cal.textContent = '';
    for (var i = 0; i < lead; i++) el.cal.appendChild(document.createElement('span'));
    for (var d = 1; d <= n; d++) {
      var k = key(y, m, d), list = S.days[k] || [], free = list.filter(function (s) { return s.free; }).length;
      var b = document.createElement('button'); b.type = 'button'; b.textContent = d; b.dataset.date = k;
      b.className = 'day' + (free ? ' has' : '') + (S.sel && S.sel.date === k ? ' sel' : '') + (S.view.date === k ? ' open' : '');
      b.disabled = !free || st === 'hard';
      b.setAttribute('aria-label', human(k) + (free ? '' : ' — ' + T('taken')));
      el.cal.appendChild(b);
    }
    renderSlots(st);
  }
  function renderSlots(st) {
    el.slots.textContent = '';
    var date = S.view && S.view.date;
    if (!date) { el.slotsTitle.textContent = Object.keys(S.days || {}).length ? T('pick') : T('noDays'); }
    else {
      var list = S.days[date] || [], anyFree = list.some(function (s) { return s.free; });
      el.slotsTitle.textContent = anyFree ? T('slots') : T('full');
      list.forEach(function (s) {
        var b = document.createElement('button'); b.type = 'button'; b.dataset.time = s.t; b.dataset.date = date;
        b.className = 'slot' + (s.free ? '' : ' taken') + (S.sel && S.sel.date === date && S.sel.time === s.t ? ' sel' : '');
        b.textContent = s.t + (s.free ? '' : ' · ' + T('taken')); b.disabled = !s.free || st === 'hard';
        b.setAttribute('aria-pressed', String(!!(S.sel && S.sel.date === date && S.sel.time === s.t)));
        el.slots.appendChild(b);
      });
    }
    el.form.hidden = !S.sel;
    if (S.sel) el.info.textContent = T('selected', { date: human(S.sel.date), time: S.sel.time });
    el.submit.textContent = S.submitting ? T('sending') : T('submit');
    el.submit.disabled = S.submitting || st === 'hard';
  }

  // ---------------------------------------------------------------- interaction
  el.cal.addEventListener('click', function (e) {
    var b = e.target.closest('button.day'); if (!b || b.disabled) return;
    S.view.date = b.dataset.date; el.ok.hidden = true; showNotice(''); render(); refreshNow('select');   // fresh data when opening a day
    // on phones the slots sit under the calendar — bring them into view if they are off-screen
    if (el.slots.getBoundingClientRect().top > el.cal.getBoundingClientRect().bottom) ensureVisible(el.slotsTitle);
  });
  el.slots.addEventListener('click', function (e) {
    var b = e.target.closest('button.slot'); if (!b || b.disabled) return;
    S.sel = { date: b.dataset.date, time: b.dataset.time }; S.idem = uuid(); el.ok.hidden = true; showNotice(''); render();
    ensureVisible(el.form);
    refreshNow('select');
  });
  el.prev.addEventListener('click', function () { S.view.m--; if (S.view.m < 0) { S.view.m = 11; S.view.y--; } S.view.date = null; render(); refreshNow('nav'); });
  el.next.addEventListener('click', function () { S.view.m++; if (S.view.m > 11) { S.view.m = 0; S.view.y++; } S.view.date = null; render(); refreshNow('nav'); });

  function validate() {
    var name = $('fName').value.trim(), phone = $('fPhone').value.trim(), social = $('fSocial').value.trim();
    if (!name) return T('nameReq');
    if (!phone && !social) return T('contactReq');
    if (phone && (!/^[0-9+()\-\s]{5,30}$/.test(phone) || phone.replace(/\D/g, '').length < 7)) return T('phoneBad');
    if (!$('fConsent').checked) return T('consentReq');
    return '';
  }
  el.form.addEventListener('submit', function (e) {
    e.preventDefault(); if (S.submitting || !S.sel) return;
    var bad = validate(); if (bad) { showNotice(bad); return; }
    showNotice(''); S.submitting = true; render();
    var sel = S.sel, payload = {
      date: sel.date, time: sel.time, name: $('fName').value.trim(), surname: $('fSurname').value.trim(), phone: $('fPhone').value.trim(),
      social: $('fSocial').value.trim(), lang: lang(), consent: $('fConsent').checked, consentVersion: CONSENT_VERSION,
      idempotencyKey: S.idem, website: el.form.elements.website.value
    };
    fetch('api/book.php', { method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { status: r.status, body: b }; }); })
      .then(function (r) {
        S.submitting = false;
        var booked = false;
        if (r.body.ok) {                                   // persisted server-side BEFORE we say so
          el.ok.hidden = false; el.ok.textContent = T('ok', { date: human(sel.date), time: sel.time, ref: r.body.ref });
          S.sel = null; S.idem = null; el.form.reset(); booked = true;
        } else if (r.status === 409 && r.body.error === 'consent_outdated') showNotice(T('outdated'));
        else if (r.status === 409) { S.sel = null; S.idem = null; showNotice(T('gone')); }
        else if (r.status === 422) showNotice(r.body.fields && r.body.fields.consent ? T('consentReq') : r.body.fields && r.body.fields.phone ? T('phoneBad') : r.body.fields && r.body.fields.contact ? T('contactReq') : T('nameReq'));
        else if (r.status === 429) showNotice(T('rate'));
        else showNotice(T('srvErr'));
        render(); refreshNow('force');                      // always re-sync after an attempt
        if (booked) ensureVisible(el.ok);                   // only after render(): the form collapses and moves the message
      })
      .catch(function () { S.submitting = false; showNotice(T('netErr')); render(); refreshNow('force'); });   // idempotency key kept: a retry cannot double-book
  });

  // ---------------------------------------------------------------- lifecycle
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refreshNow('visible'); });
  window.addEventListener('focus', function () { refreshNow('focus'); });
  window.addEventListener('online', function () { refreshNow('online'); });
  window.addEventListener('pageshow', function (e) { if (e.persisted) refreshNow('bfcache'); });   // back/forward cache restores old DOM
  document.addEventListener('langchange', function () { render(); if (!el.ok.hidden) el.ok.hidden = true; });
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (en) {
      var was = S.inView; S.inView = en[0].isIntersecting; if (S.inView && !was) refreshNow('enter');
    }, { rootMargin: '200px' }).observe(el.section);
  } else { S.inView = true; }
  render(); fetchAvailability('init'); schedule();
})();
