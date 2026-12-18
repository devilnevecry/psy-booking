(function () {
  'use strict';
  // The website only shows the schedule. Booking is confirmed inside a bot, so the
  // browser never writes anything and never treats a slot as reserved.
  // Availability is still polled: the calendar must not show stale free slots.
  var CFG = Object.assign({ pollMs: 8000, maxBackoffMs: 30000, staleSoftAfter: 2, staleHardMs: 45000, timeoutMs: 8000 }, window.BOOKING_CONFIG || {});
  var $ = function (id) { return document.getElementById(id); };
  var el = {
    banner: $('syncBanner'), month: $('monthLabel'), prev: $('prevMonth'), next: $('nextMonth'), daysHead: $('calDays'),
    cal: $('calendar'), slotsTitle: $('slotsTitle'), slots: $('slots'), pick: $('channelPick'), info: $('selectedInfo'),
    err: $('formError'), note: $('channelNote'), tg: $('botTg'), section: $('booking'),
    nextSlot: $('nextSlot'), formatChip: $('formatChip')
  };
  var S = { days: null, rev: 0, today: null, seq: 0, applied: 0, inflight: 0, fails: 0, lastOk: 0, view: null,
            sel: null, inView: false, timer: null, links: null, linksFailed: false, format: null, renderSig: null };

  function lang() { return window.SITE_LANG === 'en' ? 'en' : 'ru'; }
  function T(key, vars) {
    var s = window.I18N_RT[lang()][key] || '';
    Object.keys(vars || {}).forEach(function (k) { s = s.replace('{' + k + '}', vars[k]); });
    return s;
  }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function key(y, m, d) { return y + '-' + pad(m + 1) + '-' + pad(d); }
  function human(dateKey) {
    return new Intl.DateTimeFormat(lang() === 'en' ? 'en-GB' : 'ru-RU', {
      day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC'
    }).format(new Date(dateKey + 'T00:00:00Z'));
  }
  function applyFormat() {
    if (!S.source) return;
    S.days = {};
    Object.keys(S.source).forEach(function (date) {
      S.days[date] = S.source[date].map(function (slot) {
        return S.format === 'extended'
          ? { t: slot.t, free: slot.free && (S.extended[date] || []).includes(slot.t) }
          : slot;
      });
    });
    if (S.view.date && !(S.days[S.view.date] || []).some(slot => slot.free)) S.view.date = null;
    reconcileSelection();
    render();
    updateNextSlot();
  }
  function tgPayload(dateKey, time, fmt) {
    var payload = 'book_' + dateKey.replace(/-/g, '') + '_' + time.replace(':', '');
    return fmt ? payload + '_' + fmt : payload;
  }
  function withStart(base, payload) {
    if (!base) return '';
    var sep = base.indexOf('?') === -1 ? '?' : '&';
    return base + sep + 'start=' + encodeURIComponent(payload);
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
    if (r.top >= off && r.bottom <= window.innerHeight - 8) return;
    var y = r.top + (window.pageYOffset || document.documentElement.scrollTop) - off;
    var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({ top: Math.max(0, y), behavior: reduce ? 'auto' : 'smooth' });
  }

  // ---------------------------------------------------------------- bot links
  function loadLinks() {
    return fetch('api/links.php', { cache: 'no-store', headers: { 'Accept': 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function (d) {
        S.links = { telegram: d.telegram || '' };
        S.linksFailed = false;
        render();
      })
      .catch(function () {
        S.linksFailed = true;
        // Keep the Telegram button usable even if the link endpoint is down.
        S.links = { telegram: el.tg ? (el.tg.getAttribute('href') || '') : '' };
        render();
      });
  }

  function channelUrl(channel) {
    if (!S.links || !S.links[channel] || !S.sel) return '';
    // Telegram accepts a start payload with the preselected slot and format.
    return withStart(S.links.telegram, tgPayload(S.sel.date, S.sel.time, S.format));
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
        if (seq < S.applied || d.rev < S.rev) return;
        S.applied = seq; S.rev = d.rev; S.source = d.days; S.extended = d.extended || {}; S.zone = d.tz || 'Europe/Moscow'; S.fails = 0; S.lastOk = Date.now();
        S.today = (d.serverTime || '').slice(0, 10) || S.today;
        if (!S.view) { var t = new Date(); S.view = { y: t.getFullYear(), m: t.getMonth() }; if (S.today) { S.view = { y: +S.today.slice(0, 4), m: +S.today.slice(5, 7) - 1 }; } }
        applyFormat();
      })
      .catch(function () { S.fails++; render(); })
      .then(function () { clearTimeout(to); S.inflight--; });
  }
  function reconcileSelection() {
    if (!S.sel) return;
    var list = (S.days[S.sel.date] || []), hit = list.filter(function (s) { return s.t === S.sel.time && s.free; })[0];
    if (!hit) { S.sel = null; showNotice(T('selGone')); }
  }
  function schedule() {
    clearTimeout(S.timer);
    var wait = Math.min(CFG.pollMs * Math.pow(2, Math.max(0, S.fails - 1)), CFG.maxBackoffMs);
    S.timer = setTimeout(function () {
      if (!document.hidden && (S.inView || (el.nextSlot && !el.nextSlot.hidden)) && !S.inflight) fetchAvailability('poll');
      else render();
      schedule();
    }, S.fails ? wait : CFG.pollMs);
  }
  function refreshNow(reason) { if (!S.inflight || reason === 'force') fetchAvailability(reason); }

  function staleness() {
    if (!S.lastOk) return S.fails >= CFG.staleSoftAfter ? 'hard' : 'loading';
    if (Date.now() - S.lastOk > CFG.staleHardMs) return 'hard';
    return S.fails >= CFG.staleSoftAfter ? 'soft' : 'ok';
  }

  // ---------------------------------------------------------------- rendering
  function showNotice(msg) { el.err.hidden = !msg; el.err.textContent = msg || ''; }
  function captureFocus() {
    var a = document.activeElement;
    if (!a || !a.dataset) return null;
    if (a.dataset.time && a.dataset.date) return { kind: 'slot', date: a.dataset.date, time: a.dataset.time };
    if (a.dataset.date) return { kind: 'day', date: a.dataset.date };
    return null;
  }
  function restoreFocus(f) {
    if (!f) return;
    var node = null;
    if (f.kind === 'slot') node = el.slots.querySelector('button[data-date="' + f.date + '"][data-time="' + f.time + '"]');
    else node = el.cal.querySelector('button[data-date="' + f.date + '"]');
    if (node && !node.disabled) node.focus();
  }
  function render() {
    var st = staleness();
    if (st === 'hard' && el.nextSlot) el.nextSlot.hidden = true;
    el.banner.hidden = st === 'ok';
    el.banner.className = 'banner' + (st === 'hard' ? ' banner-hard' : '');
    el.banner.textContent = st === 'loading' ? T('loading') : st === 'soft' ? T('stale') : st === 'hard' ? T('staleHard') : '';
    if (S.view && S.today && S.view.y * 12 + S.view.m < +S.today.slice(0, 4) * 12 + +S.today.slice(5, 7) - 1) {
      S.view = { y: +S.today.slice(0, 4), m: +S.today.slice(5, 7) - 1 };
      S.sel = null;
    }
    if (st === 'loading' && !S.days) { el.cal.textContent = ''; }
    if (!S.days || !S.view) return;
    var sig = JSON.stringify([S.rev, S.today, S.days, S.zone, lang(), st, S.view.y, S.view.m, S.view.date || '', S.sel, S.format, S.linksFailed, S.links ? S.links.telegram : '']);
    if (sig === S.renderSig) return;
    S.renderSig = sig;
    var focusKey = captureFocus();
    el.daysHead.textContent = '';
    T('days').forEach(function (d) { var s = document.createElement('span'); s.className = 'dow'; s.textContent = d; el.daysHead.appendChild(s); });
    var y = S.view.y, m = S.view.m, first = new Date(y, m, 1), lead = (first.getDay() + 6) % 7, n = new Date(y, m + 1, 0).getDate();
    el.month.textContent = T('months')[m] + ' ' + y;
    var cur = S.today ? { y: +S.today.slice(0, 4), m: +S.today.slice(5, 7) - 1 } : { y: y, m: m };
    el.prev.disabled = (y === cur.y && m === cur.m) || (y < cur.y);
    var maxIdx = -1;
    Object.keys(S.days).forEach(function (k) { var idx = (+k.slice(0, 4)) * 12 + (+k.slice(5, 7) - 1); if (idx > maxIdx) maxIdx = idx; });
    el.next.disabled = maxIdx < 0 || (y * 12 + m) >= maxIdx;
    el.cal.textContent = '';
    for (var i = 0; i < lead; i++) el.cal.appendChild(document.createElement('span'));
    for (var d = 1; d <= n; d++) {
      var k = key(y, m, d), list = S.days[k] || [], free = list.filter(function (s) { return s.free; }).length;
      var b = document.createElement('button'); b.type = 'button'; b.textContent = d; b.dataset.date = k;
      b.className = 'day' + (free ? ' has' : '') + (S.sel && S.sel.date === k ? ' sel' : '') + (S.view.date === k ? ' open' : '');
      b.setAttribute('aria-pressed', String(S.view.date === k));
      b.disabled = !free || st === 'hard';
      b.setAttribute('aria-label', human(k) + (free ? '' : ' — ' + T('taken')));
      el.cal.appendChild(b);
    }
    renderSlots(st);
    restoreFocus(focusKey);
  }
  var animatedSlotsFor = null;
  function updateNextSlot() {
    var node = el.nextSlot;
    if (!node || staleness() === 'hard') return;
    var dates = Object.keys(S.days || {}).sort();
    for (var i = 0; i < dates.length; i++) {
      var list = S.days[dates[i]] || [];
      for (var j = 0; j < list.length; j++) {
        if (list[j].free) {
          node.textContent = T('next_free', { date: human(dates[i]), time: list[j].t }) + ' (' + S.zone + ')';
          node.hidden = false;
          return;
        }
      }
    }
    node.hidden = true;
  }
  function updateFormatChip() {
    var node = el.formatChip;
    if (!node) return;
    if (!S.format) { node.hidden = true; return; }
    node.textContent = T('format_selected', { format: T('fmt_' + S.format) }) + ' ✕';
    node.hidden = false;
  }
  function renderSlots(st) {
    el.slots.textContent = '';
    var date = S.view && S.view.date;
    if (!date) { el.slotsTitle.textContent = Object.values(S.days).some(list => list.some(slot => slot.free)) ? T('pick') : T('noDays'); }
    else {
      var list = S.days[date] || [], anyFree = list.some(function (s) { return s.free; });
      el.slotsTitle.textContent = anyFree ? T('slots') : T('full');
      var animateSlots = animatedSlotsFor !== date;
      list.forEach(function (s, i) {
        var b = document.createElement('button'); b.type = 'button'; b.dataset.time = s.t; b.dataset.date = date;
        b.className = 'slot' + (s.free ? '' : ' taken') + (S.sel && S.sel.date === date && S.sel.time === s.t ? ' sel' : '');
        b.textContent = s.t + (s.free ? '' : ' · ' + T('taken')); b.disabled = !s.free || st === 'hard';
        b.setAttribute('aria-pressed', String(!!(S.sel && S.sel.date === date && S.sel.time === s.t)));
        if (animateSlots && s.free) {
          b.classList.add('slot-in');
          b.style.animationDelay = Math.min(i * 45, 400) + 'ms';
        }
        el.slots.appendChild(b);
      });
      if (animateSlots) animatedSlotsFor = date;
    }
    renderPicker(st);
  }
  function renderPicker(st) {
    el.pick.hidden = !S.sel || st === 'hard';
    if (!S.sel) return;
    el.info.textContent = T('selected', { date: human(S.sel.date), time: S.sel.time }) + ' (' + S.zone + ')';

    var urls = { telegram: st === 'hard' ? '' : channelUrl('telegram') };
    var map = { telegram: el.tg };
    Object.keys(map).forEach(function (channel) {
      var node = map[channel];
      if (!node) return;
      var url = urls[channel];
      node.hidden = !url;
      if (url) { node.href = url; node.removeAttribute('aria-disabled'); }
      else { node.removeAttribute('href'); }
    });

    el.note.hidden = false;
    el.note.textContent = (S.linksFailed ? T('linksFailed') + ' ' : '') + T('botNotHeld');
  }

  // ---------------------------------------------------------------- interaction
  el.cal.addEventListener('click', function (e) {
    var b = e.target.closest('button.day'); if (!b || b.disabled) return;
    if (S.view.date !== b.dataset.date) S.sel = null;
    S.view.date = b.dataset.date; showNotice(''); render(); refreshNow('select');
    if (el.slots.getBoundingClientRect().top > el.cal.getBoundingClientRect().bottom) ensureVisible(el.slotsTitle);
  });
  el.slots.addEventListener('click', function (e) {
    var b = e.target.closest('button.slot'); if (!b || b.disabled) return;
    S.sel = { date: b.dataset.date, time: b.dataset.time }; showNotice('');
    if (window.trackGoal) window.trackGoal('slot_selected');
    render();
    ensureVisible(el.pick);
    refreshNow('select');
  });
  el.prev.addEventListener('click', function () { S.view.m--; if (S.view.m < 0) { S.view.m = 11; S.view.y--; } S.view.date = null; S.sel = null; render(); refreshNow('nav'); });
  el.next.addEventListener('click', function () { S.view.m++; if (S.view.m > 11) { S.view.m = 0; S.view.y++; } S.view.date = null; S.sel = null; render(); refreshNow('nav'); });

  // ---------------------------------------------------------------- lifecycle
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refreshNow('visible'); });
  window.addEventListener('focus', function () { refreshNow('focus'); });
  window.addEventListener('online', function () { refreshNow('online'); });
  window.addEventListener('pageshow', function (e) { if (e.persisted) refreshNow('bfcache'); });
  document.addEventListener('langchange', function () { render(); updateNextSlot(); updateFormatChip(); });
  document.querySelectorAll('[data-format]').forEach(function (a) {
    a.addEventListener('click', function () { S.format = a.dataset.format; updateFormatChip(); applyFormat(); if (window.trackGoal) window.trackGoal('format_selected'); });
  });
  if (el.formatChip) el.formatChip.addEventListener('click', function () { S.format = null; updateFormatChip(); applyFormat(); });
  if (el.tg) el.tg.addEventListener('click', function () { if (window.trackGoal) window.trackGoal('bot_click'); });
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (en) {
      var was = S.inView; S.inView = en[0].isIntersecting; if (S.inView && !was) refreshNow('enter');
    }, { rootMargin: '200px' }).observe(el.section);
  } else { S.inView = true; }
  render(); fetchAvailability('init'); loadLinks(); schedule();
})();
