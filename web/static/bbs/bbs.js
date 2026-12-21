// PoPT BBS-Web (W1: login, read mailbox and bulletins; W2: account by radio confirmation, password change;
// webmail stage 1: folders, list with pages, reading pane, keys - the frame never scrolls).
// Every text from the server came over radio and is hostile: it only goes into the page via textContent.
'use strict';
(function () {
  const $ = function (id) { return document.getElementById(id); };
  let csrf = '';
  let box = 'P';                // P | B | O
  let rubric = '';              // bulletins: '' = all
  let pollTimer = null;
  const page = { cursors: [null], idx: 0, next: null, total: null, offsets: [0], items: [] };
  let shown = [];               // items of the page after filter and sort, as rows
  let sel = -1;                 // index in shown

  // Icons on the tabs (KOORDINATION, logo task): bbs_rx/bbs_tx of data/image/gui_png, cut by the user from
  // the APRS symbol set github.com/hessu/aprs-symbols (cleared with the user). 64x32 copies in
  // web/static/common/; the page loads nothing from outside. Set ICONS = null to switch them off.
  const ICONS = { P: '/icon_in.png', O: '/icon_out.png',
    credit: 'Icons: APRS symbol set by OH7LZB and contributors, github.com/hessu/aprs-symbols (licenses per symbol)' };

  function status(text) { $('status').textContent = text || ''; }

  function api(method, path, body) {
    const opt = { method: method, credentials: 'same-origin', cache: 'no-store', headers: {} };
    if (method !== 'GET') {
      opt.headers['X-CSRF'] = csrf;
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body || {});
    }
    return fetch(path, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) { return { status: r.status, data: data }; });
    });
  }

  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined && text !== null) { e.textContent = String(text); }
    if (cls) { e.className = cls; }
    return e;
  }

  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }

  // ------------------------------------------------------------------ session
  // Top level: one of the forms (login, register, code) or the shell. In the shell: one view in the content.
  const PANES = ['login', 'register', 'code', 'shell'];
  const VIEWS = ['app', 'pwform', 'conv', 'map'];
  function only(id) {
    PANES.forEach(function (p) { $(p).hidden = p !== id; });
    const inShell = id === 'shell';
    document.body.classList.toggle('in-shell', inShell);
    $('menu').hidden = !inShell; $('search').hidden = !inShell; $('logout').hidden = !inShell;
    menu(false);
  }
  function view(id) {
    only('shell');
    VIEWS.forEach(function (v) { $(v).hidden = v !== id; });
    $('search').hidden = id !== 'app';
  }
  function menu(open) {
    document.body.classList.toggle('menu-open', open);
    $('menu').setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function showLogin() {
    only('login');
    $('who').textContent = '';
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    convStop('');
    $('tab-C').hidden = true;
    $('tab-M').hidden = true;
    if (window.PoptMap) { window.PoptMap.hide(); }
  }

  function showApp(user, state) {
    $('who').textContent = user + (state === 'limited' ? ' (nur lesen, Freigabe steht aus)' : '');
    selectBox('P', '');
    loadRubrics();
    refreshCount();
    api('GET', '/api/me').then(function (m) {
      $('tab-C').hidden = !(m.status === 200 && m.data.converse === true);
      $('tab-M').hidden = !(m.status === 200 && m.data.aprs_map === true && window.PoptMap);
    });
    if (!pollTimer) { pollTimer = setInterval(refreshCount, 60000); }   // no push before C2
  }

  function start() {
    api('GET', '/api/session').then(function (r) {
      csrf = r.data.csrf || '';
      if (r.data.user) {
        api('GET', '/api/me').then(function (m) {
          if (m.status === 200) { showApp(m.data.user, m.data.state); } else { showLogin(); }
        });
      } else {
        showLogin();
      }
    }).catch(function () { status('Server nicht erreichbar.'); });
  }

  $('login').addEventListener('submit', function (ev) {
    ev.preventDefault();
    status('Anmeldung …');
    api('POST', '/api/login', { call: $('call').value.trim(), password: $('password').value }).then(function (r) {
      $('password').value = '';
      if (r.status === 200) {
        csrf = r.data.csrf || csrf;
        status('');
        showApp(r.data.user, r.data.state);
      } else if (r.status === 503) {
        status('Gerade viele Anmeldungen – bitte gleich noch einmal.');
      } else {
        status('Anmeldung fehlgeschlagen.');
        api('GET', '/api/session').then(function (s) { csrf = s.data.csrf || csrf; });
      }
    });
  });

  $('logout').addEventListener('click', function () {
    api('POST', '/api/logout').then(function () { csrf = ''; start(); });
  });

  // ------------------------------------------------------------------ account (W2)
  const PW_TEXT = {
    web_pw_short: 'Das Passwort ist zu kurz (mindestens 10 Zeichen).',
    web_pw_call: 'Das Passwort darf das Rufzeichen nicht enthalten.',
    web_pw_old: 'Das bisherige Passwort stimmt nicht.',
    web_pw_empty: 'Bitte ein Passwort eingeben.',
    web_pw_long: 'Das Passwort ist zu lang.',
    web_pw_ctrl: 'Das Passwort enthält Steuerzeichen.',
    web_pw_space: 'Das Passwort darf nicht mit Leerzeichen beginnen oder enden.',
    web_pw_chars: 'Das Passwort enthält ungültige Zeichen.',
    bad_call: 'Das ist kein gültiges Rufzeichen.',
    owner: 'Bitte bestätige, dass du Inhaber des Rufzeichens bist.',
    pending: 'Für dieses Rufzeichen läuft schon ein Code (höchstens 30 Minuten). Bitte später erneut versuchen.'
  };
  function pwError(key) { return PW_TEXT[key] || 'Das Passwort ist nicht erlaubt (' + key + ').'; }

  function showRegister(forgot) {
    only('register');
    status('');
    $('reg-title').textContent = forgot ? 'Passwort vergessen: neues Passwort über Funk bestätigen' : 'Web-Zugang einrichten';
    $('reg-call').value = $('call').value.trim();
    $('reg-call').focus();
  }
  $('toreg').addEventListener('click', function () { showRegister(false); });
  $('toforgot').addEventListener('click', function () { showRegister(true); });
  $('reg-back').addEventListener('click', function () { status(''); showLogin(); });
  $('code-done').addEventListener('click', function () { status(''); showLogin(); });

  $('register').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if ($('reg-pw').value !== $('reg-pw2').value) { status('Die beiden Passwörter sind verschieden.'); return; }
    status('Einen Moment …');
    const call = $('reg-call').value.trim().toUpperCase();
    api('POST', '/api/register', { call: call, password: $('reg-pw').value, owner: $('reg-owner').checked }).then(function (r) {
      if (r.status === 200) {
        $('reg-pw').value = ''; $('reg-pw2').value = '';
        status('');
        $('code-call').textContent = call;
        $('code-cmd').textContent = r.data.cmd;
        $('code-min').textContent = String(Math.round((r.data.valid || 1800) / 60));
        only('code');
      } else if (r.status === 400) {
        status(pwError(r.data.key));
      } else if (r.status === 429) {
        status('Zu viele Anmeldungen von hier – bitte später noch einmal.');
      } else if (r.status === 404) {
        status('Die Einrichtung über Funk ist bei dieser Mailbox abgeschaltet. Bitte an den Sysop wenden.');
      } else if (r.status === 503) {
        status('Gerade viel los – bitte gleich noch einmal.');
      } else {
        status('Das hat nicht geklappt.');
      }
    });
  });

  $('pwbtn').addEventListener('click', function () { mark('pw'); view('pwform'); menu(false); status(''); $('pw-old').focus(); });
  $('pw-back').addEventListener('click', function () { status(''); selectBox(box, rubric); });
  $('pwform').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if ($('pw-new').value !== $('pw-new2').value) { status('Die beiden neuen Passwörter sind verschieden.'); return; }
    status('Einen Moment …');
    api('POST', '/api/password', { old: $('pw-old').value, new: $('pw-new').value }).then(function (r) {
      $('pw-old').value = ''; $('pw-new').value = ''; $('pw-new2').value = '';
      if (r.status === 200) {
        csrf = r.data.csrf || csrf;
        status('Passwort geändert.');
        selectBox(box, rubric);
      } else if (r.status === 400) {
        status(pwError(r.data.key));
      } else if (r.status === 401) {
        showLogin();
      } else if (r.status === 503) {
        status('Gerade nicht möglich – bitte später noch einmal. Das alte Passwort gilt weiter.');
      } else {
        status('Das hat nicht geklappt.');
      }
    });
  });

  // ------------------------------------------------------------------ folders
  function refreshCount() {
    api('GET', '/api/newcount').then(function (r) {
      if (r.status === 401) { showLogin(); return; }
      $('newcount').textContent = r.data.new ? String(r.data.new) : '';
      $('newcount').classList.toggle('new', !!r.data.new);
    });
  }

  function mark(key) {      // highlight the current folder
    $('nav').querySelectorAll('button').forEach(function (b) {
      const k = b.id === 'pwbtn' ? 'pw' : b.getAttribute('data-box') + (b.getAttribute('data-box') === 'B' ? ':' + (b.getAttribute('data-rubric') || '') : '');
      if (k === key) { b.setAttribute('aria-current', 'page'); } else { b.removeAttribute('aria-current'); }
    });
  }

  function selectBox(which, rub) {
    mark(which === 'B' ? 'B:' + (rub || '') : which);
    menu(false);
    if (window.PoptMap && which !== 'M') { window.PoptMap.hide(); }
    if (which === 'C') { view('conv'); return; }
    if (which === 'M') { view('map'); window.PoptMap.show(api); return; }
    box = which;
    rubric = which === 'B' ? (rub || '') : '';
    view('app');
    $('box-title').textContent = which === 'P' ? 'Postfach' : which === 'O' ? 'Gesendet' : (rubric || 'Alle Rubriken');
    $('col-from').textContent = which === 'O' ? 'An' : 'Von';
    $('col-size').textContent = which === 'O' ? 'Status' : 'Größe';
    $('show').hidden = which !== 'P';
    if (which !== 'P') { $('show').value = ''; }
    closeReader();
    load(null);
  }

  function loadRubrics() {
    api('GET', '/api/rubrics').then(function (r) {
      const list = $('rubrics');
      clear(list);
      (r.data.rubrics || []).forEach(function (x) {
        const b = el('button', null, 'sub');
        b.type = 'button';
        b.setAttribute('data-box', 'B');
        b.setAttribute('data-rubric', x.rubric);
        b.appendChild(el('span', x.rubric));
        b.appendChild(el('span', x.count, 'n'));
        list.appendChild(b);
      });
      if (box === 'B') { mark('B:' + rubric); }
    });
  }

  // ------------------------------------------------------------------ list (pages of 50, newest first)
  // The server pages by cursor (MSGID of the last row); 'back' walks the cursors seen so far. Sorting and the
  // 'unread' filter work inside the page; the search asks the server (subject).
  function load(dir) {
    if (dir === null) { page.cursors = [null]; page.offsets = [0]; page.idx = 0; page.total = null; }
    else if (dir === 1 && page.next) {
      page.offsets[page.idx + 1] = page.offsets[page.idx] + page.items.length;
      page.idx += 1;
      page.cursors[page.idx] = page.next;
    } else if (dir === -1 && page.idx > 0) { page.idx -= 1; }
    else if (dir !== 0) { return; }
    const before = page.cursors[page.idx];
    const q = $('q').value.trim();
    let path;
    if (box === 'O') {
      path = '/api/outbox' + (before ? '?before=' + encodeURIComponent(before) : '');
    } else {
      const p = new URLSearchParams({ box: box });
      if (before) { p.set('before', before); }
      if (box === 'B' && rubric) { p.set('rubric', rubric); }
      if (q) { p.set('q', q); }
      path = '/api/mail?' + p.toString();
    }
    api('GET', path).then(function (r) {
      if (r.status === 401) { showLogin(); return; }
      if (r.status !== 200) { status('Liste nicht verfügbar.'); return; }
      status('');
      page.items = r.data.items || [];
      page.next = r.data.next || null;
      if (page.idx === 0 && typeof r.data.total === 'number') { page.total = r.data.total; }
      render(null);
      $('list-scroll').scrollTop = 0;
    });
  }

  function cmpText(a, b) { return String(a || '').localeCompare(String(b || ''), 'de', { sensitivity: 'base' }); }

  function render(keepMid) {
    const q = $('q').value.trim().toLowerCase();
    let items = page.items.slice();
    if (box === 'P' && $('show').value === 'new') { items = items.filter(function (m) { return m.new; }); }
    if (box === 'O' && q) {                // the outbox has no server search: inside the page
      items = items.filter(function (m) { return String(m.subject || '').toLowerCase().indexOf(q) >= 0 || String(m.to || '').toLowerCase().indexOf(q) >= 0; });
    }
    const key = $('sort').value;
    const who = function (m) { return box === 'O' ? m.to : m.from; };
    if (key === 'old') { items.reverse(); }
    else if (key === 'from') { items.sort(function (a, b) { return cmpText(who(a), who(b)); }); }
    else if (key === 'subject') { items.sort(function (a, b) { return cmpText(stripRe(a.subject), stripRe(b.subject)); }); }
    else if (key === 'size') { items.sort(function (a, b) { return (Number(b.size) || 0) - (Number(a.size) || 0); }); }
    shown = items;
    const body = $('list').tBodies[0];
    clear(body);
    items.forEach(function (m, i) { body.appendChild(row(m, i)); });
    $('empty').hidden = items.length > 0;
    const from = page.offsets[page.idx] + 1;
    const to = page.offsets[page.idx] + page.items.length;
    $('range').textContent = page.items.length
      ? from + '–' + to + (page.total !== null ? ' von ' + page.total : '') : '';
    $('prev').disabled = page.idx === 0;
    $('nextp').disabled = !page.next;
    sel = -1;
    if (keepMid !== null) {
      shown.forEach(function (m, i) { if (m.mid === keepMid) { sel = i; } });
      highlight(false);
    }
  }

  function stripRe(subject) { return String(subject || '').replace(/^(\s*(re|aw|fwd?|wg)\s*:\s*)+/i, ''); }

  function shortTime(t) {       // 'YYYY-MM-DD HH:MM[:SS]' (DB) -> today 'HH:MM', this year 'DD.MM.', else 'DD.MM.YY'
    const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(t || ''));
    if (!m) { return String(t || ''); }
    const now = new Date();
    const pad = function (n) { return (n < 10 ? '0' : '') + n; };
    const today = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
    if (m[1] + '-' + m[2] + '-' + m[3] === today) { return m[4] + ':' + m[5]; }
    if (Number(m[1]) === now.getFullYear()) { return m[3] + '.' + m[2] + '.'; }
    return m[3] + '.' + m[2] + '.' + m[1].slice(2);
  }

  function size(n) {
    n = Number(n);
    if (!isFinite(n) || n < 0) { return ''; }
    return n < 1024 ? n + ' B' : (n / 1024).toFixed(1).replace('.', ',') + ' kB';
  }

  function row(m, i) {
    const tr = el('tr', null, m.new ? 'new' : '');
    tr.tabIndex = -1;
    tr.setAttribute('aria-selected', 'false');
    const subj = el('td', m.subject || '(ohne Betreff)', 'subj');
    subj.title = m.subject || '';
    tr.appendChild(subj);
    tr.appendChild(el('td', box === 'O' ? m.to : m.from, 'from'));
    const d = el('td', shortTime(m.time), 'date');
    d.title = m.time || '';
    tr.appendChild(d);
    tr.appendChild(el('td', box === 'O' ? stateText(m.state) : size(m.size), 'num'));
    tr.addEventListener('click', function () { choose(i, true); });
    return tr;
  }

  function stateText(s) {
    return { waiting: 'wartet', forwarded: 'weitergel.', problem: 'Problem' }[s] || '';
  }

  function highlight(focus) {
    const rows = $('list').tBodies[0].rows;
    for (let k = 0; k < rows.length; k++) {
      rows[k].setAttribute('aria-selected', k === sel ? 'true' : 'false');
      rows[k].tabIndex = k === sel ? 0 : -1;
    }
    if (sel >= 0 && rows[sel]) {
      rows[sel].scrollIntoView({ block: 'nearest' });
      if (focus) { rows[sel].focus({ preventScroll: true }); }
    }
  }

  function choose(i, open) {
    if (i < 0 || i >= shown.length) { return; }
    sel = i;
    highlight(true);
    if (open) { openMail(shown[i]); }
  }

  // ------------------------------------------------------------------ reader
  let readGen = 0;
  function openMail(item) {
    const gen = ++readGen;
    if (box === 'O') {                    // the outbox has no text route: what the list knows
      showMail({ from: '', to: item.to, to_bbs: item.to_bbs, time: item.time, subject: item.subject, mid: item.mid,
        bid: item.bid, state: item.state, text: '', header: '' });
      return;
    }
    api('GET', '/api/read?box=' + box + '&mid=' + encodeURIComponent(item.mid)).then(function (r) {
      if (gen !== readGen) { return; }
      if (r.status === 401) { showLogin(); return; }
      if (r.status !== 200) { status('Nachricht nicht verfügbar.'); return; }
      showMail(r.data);
    });
  }

  function showMail(m) {
    $('r-subj').textContent = m.subject || '(ohne Betreff)';
    const head = $('head');
    clear(head);
    const pairs = [];
    if (m.from) { pairs.push(['Von', m.from + (m.from_bbs ? '@' + m.from_bbs : '')]); }
    pairs.push(['An', (m.to || '') + (m.to_bbs ? '@' + m.to_bbs : '')]);
    pairs.push(['Datum', m.time || '']);
    if (m.state) { pairs.push(['Status', { waiting: 'wartet auf Weiterleitung', forwarded: 'weitergeleitet', problem: 'Problem bei der Weiterleitung' }[m.state] || '']); }
    pairs.push(['Nr.', String(m.mid) + (m.bid ? '  ·  BID ' + m.bid : '')]);
    pairs.forEach(function (pair) { head.appendChild(el('dt', pair[0])); head.appendChild(el('dd', pair[1])); });
    $('rheader').textContent = m.header || '';
    $('rlines').hidden = !m.header;
    $('text').textContent = box === 'O' ? 'Den Text gesendeter Nachrichten zeigt die Webseite noch nicht.' : (m.text || '');
    $('reader-empty').hidden = true;
    $('reader-mail').hidden = false;
    $('app').classList.add('reading');
    $('text').parentNode.scrollTop = 0;
  }

  function closeReader() {
    readGen += 1;
    $('reader-mail').hidden = true;
    $('reader-empty').hidden = false;
    $('app').classList.remove('reading');
  }

  function backToList() {
    $('app').classList.remove('reading');
    highlight(true);
  }

  function toggle(btn, fn) {
    const on = btn.getAttribute('aria-pressed') !== 'true';
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    fn(on);
  }

  $('nav').addEventListener('click', function (ev) {
    const b = ev.target.closest('button[data-box]');
    if (b) { selectBox(b.getAttribute('data-box'), b.getAttribute('data-rubric') || ''); }
  });
  $('menu').addEventListener('click', function () { menu(!document.body.classList.contains('menu-open')); });
  $('prev').addEventListener('click', function () { load(-1); });
  $('nextp').addEventListener('click', function () { load(1); });
  $('search').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (box === 'O') { render(null); } else { load(null); }
    closeReader();
  });
  $('q').addEventListener('search', function () { if (!$('q').value) { $('search').requestSubmit(); } });
  $('sort').addEventListener('change', function () { render(sel >= 0 ? shown[sel].mid : null); });
  $('show').addEventListener('change', function () { render(sel >= 0 ? shown[sel].mid : null); });
  $('back').addEventListener('click', backToList);
  $('wrap').addEventListener('click', function () { toggle($('wrap'), function (on) { $('text').classList.toggle('wrap', on); }); });
  $('rlines').addEventListener('click', function () { toggle($('rlines'), function (on) { $('rheader').hidden = !on; }); });
  $('text').classList.add('wrap');
  $('keyhelp').addEventListener('click', function () { $('keys').showModal(); });

  // ------------------------------------------------------------------ keys (like common webmail)
  let gPrefix = 0;
  document.addEventListener('keydown', function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey || $('shell').hidden || $('keys').open) { return; }
    const t = ev.target;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) {
      if (ev.key === 'Escape' && t === $('q')) { t.blur(); }
      return;
    }
    if (Date.now() - gPrefix < 1500) {
      gPrefix = 0;
      const go = { i: ['P', ''], s: ['O', ''], b: ['B', ''] }[ev.key];
      if (go) { ev.preventDefault(); selectBox(go[0], go[1]); }
      return;
    }
    if (ev.key === '?') { ev.preventDefault(); $('keys').showModal(); return; }
    if (ev.key === 'g') { gPrefix = Date.now(); return; }
    if ($('app').hidden) { return; }
    const reading = $('app').classList.contains('reading');
    switch (ev.key) {
      case 'j': case 'ArrowDown': ev.preventDefault(); choose(Math.min(sel + 1, shown.length - 1), true); break;
      case 'k': case 'ArrowUp': ev.preventDefault(); choose(Math.max(sel - 1, 0), true); break;
      case 'Enter': if (sel >= 0) { ev.preventDefault(); openMail(shown[sel]); } break;
      case 'u': case 'Escape': if (reading) { ev.preventDefault(); backToList(); } menu(false); break;
      case 'n': ev.preventDefault(); load(1); break;
      case 'p': ev.preventDefault(); load(-1); break;
      case '/': ev.preventDefault(); $('q').focus(); $('q').select(); break;
      default: break;
    }
  });

  function showIcons() {
    if (!ICONS) { return; }
    const alt = { P: 'Eingang', O: 'Gesendet' };
    ['P', 'O'].forEach(function (b) {
      if (!ICONS[b]) { return; }
      const img = document.createElement('img');
      img.src = ICONS[b];
      img.alt = alt[b];
      img.className = 'tab-icon';
      img.width = 32;
      img.height = 16;
      const label = document.createElement('span');
      label.prepend(img);
      const btn = $('tab-' + b);
      label.appendChild(document.createTextNode(btn.firstChild.textContent.trim()));
      btn.replaceChild(label, btn.firstChild);
    });
    if (ICONS.credit) {
      $('credits').textContent = ICONS.credit;
      $('credits').hidden = false;
    }
  }

  function sideAbout() {        // phone: the footer is hidden in the shell, the same notes stand in the menu
    ['about', 'credits'].forEach(function (id) {
      if (!$(id).hidden && $(id).textContent) { $('side-about').appendChild(el('span', $(id).textContent)); }
    });
  }

  // ------------------------------------------------------------------ converse (PRIO 42)
  // Long-poll: the server answers at once when lines are there, else after at most 20 s. Everything from the
  // converse came over radio or the network and is hostile: textContent only.
  let convOn = false;
  let convNext = 0;
  let convGen = 0;
  const CONV_KEEP = 1000;
  const CONV_TEXT = {
    denied: 'Kein Zugang zum Converse (Konto nicht freigegeben oder gesperrt).',
    twice: 'Du bist schon im Converse.',
    refused: 'Der Converse lehnt ab: Das Rufzeichen ist schon angemeldet oder gesperrt.',
    off: 'Der Converse läuft gerade nicht.',
    full: 'Der Converse ist über die Webseite gerade voll.',
  };

  function convLine(text, cls) {
    const log = $('conv-log');
    const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
    log.appendChild(el('div', text, cls));
    while (log.childNodes.length > CONV_KEEP) { log.removeChild(log.firstChild); }
    if (stick) { log.scrollTop = log.scrollHeight; }
  }

  function convState(on) {
    convOn = on;
    $('conv-join').hidden = on;
    $('conv-ch').disabled = on;
    $('conv-leave').hidden = !on;
    $('conv-form').hidden = !on;
    if (on) { $('conv-line').focus(); }
  }

  function convStop(text) {
    convGen += 1;
    if (convOn && text) { convLine(text, 'sys'); }
    convState(false);
  }

  function convPoll(gen) {
    if (gen !== convGen) { return; }
    const started = Date.now();
    api('GET', '/api/conv/poll?after=' + convNext).then(function (r) {
      if (gen !== convGen) { return; }
      if (r.status !== 200) { convStop('Verbindung verloren – neu verbinden.'); return; }
      (r.data.lines || []).forEach(function (x) { convLine(x[1]); });
      convNext = r.data.next || convNext;
      if (r.data.gone) { convStop('Verbindung verloren – neu verbinden.'); return; }
      const quick = !(r.data.lines || []).length && Date.now() - started < 1000;   // no wait slot: poll slower
      setTimeout(function () { convPoll(gen); }, quick ? 2000 : 0);
    }).catch(function () {
      if (gen === convGen) { setTimeout(function () { convPoll(gen); }, 3000); }
    });
  }

  $('conv-join').addEventListener('click', function () {
    api('POST', '/api/conv/join', { channel: parseInt($('conv-ch').value, 10) || 0 }).then(function (r) {
      if (r.status === 200) {
        convNext = 0;
        convGen += 1;
        convState(true);
        convPoll(convGen);
      } else if (r.status === 401) {
        showLogin();
      } else {
        convLine(CONV_TEXT[r.data.key] || 'Betreten hat nicht geklappt.', 'sys');
      }
    });
  });

  $('conv-leave').addEventListener('click', function () {
    api('POST', '/api/conv/leave').then(function () { convStop('Converse verlassen.'); });
  });

  $('conv-form').addEventListener('submit', function (ev) {
    ev.preventDefault();
    const line = $('conv-line').value;
    if (!line) { return; }
    api('POST', '/api/conv/say', { line: line }).then(function (r) {
      if (r.status === 200) { $('conv-line').value = ''; }
      else if (r.status === 429) { status('Zu schnell – bitte kurz warten.'); }
      else if (r.status === 400) { status('Höchstens 3 Zeilen auf einmal.'); }
      else { convStop('Verbindung verloren – neu verbinden.'); }
    });
  });

  showIcons();
  sideAbout();
  start();
}());
