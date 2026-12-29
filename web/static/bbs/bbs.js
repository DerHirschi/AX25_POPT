// PoPT BBS-Web (W1: login, read mailbox and bulletins; W2: account by radio confirmation, password change;
// webmail stage 1: folders, list with pages, reading pane, keys - the frame never scrolls; stages 2/3: read mark,
// delete own PN, write and answer - the server checks everything again, the page only offers).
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
  let mailFlags = { manage: false, send: false, send_bulletins: false };   // from /api/me
  let current = null;           // mail in the reading pane

  // Icons on the tabs (KOORDINATION, logo task): bbs_rx/bbs_tx of data/image/gui_png, cut by the user from
  // the APRS symbol set github.com/hessu/aprs-symbols (cleared with the user). 64x32 copies in
  // web/static/common/; the page loads nothing from outside. Set ICONS = null to switch them off.
  const ICONS = { P: '/icon_in.png', O: '/icon_out.png',
    credit: 'Icons: APRS symbol set by OH7LZB and contributors, github.com/hessu/aprs-symbols (licenses per symbol)' };

  // longer than the converse poll waits on the server (web/conv_hub.py POLL_WAIT 20 s)
  const REQ_TIMEOUT_MS = 30000;
  function status(text) { $('status').textContent = text || ''; }
  // browser hunt: a request the network lost (server stopped, Wi-Fi gone) - say so instead of an unhandled
  // rejection; 'Einen Moment …' never stays for good
  function offline() { status('Server nicht erreichbar.'); }

  // poll: a background request of the page (count, converse, map) - no activity for the idle timeout (W-H4)
  function send(method, path, body, poll) {
    const opt = { method: method, credentials: 'same-origin', cache: 'no-store', headers: {} };
    if (poll && method === 'GET') { opt.headers['X-Poll'] = '1'; }
    if (method !== 'GET') {
      opt.headers['X-CSRF'] = csrf;
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body || {});
    }
    // hunt O-3: a half open connection (Wi-Fi gone, NAT dropped) never answers - after REQ_TIMEOUT_MS the request
    // ends as a network error, the .catch of the caller frees the page (busy) and says so
    let ctl = null;
    let stop = null;
    if (typeof AbortController === 'function') {
      ctl = new AbortController();
      opt.signal = ctl.signal;
      stop = setTimeout(function () { ctl.abort(); }, REQ_TIMEOUT_MS);
    }
    const done = function () { if (stop) { clearTimeout(stop); } };
    return fetch(path, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) { done(); return { status: r.status, data: data }; });
    }, function (err) { done(); throw err; });
  }

  // A stale token (the session ended: idle, logout or login in another tab) is no reason to fail: fetch the
  // token of the session the browser has now and ask once more (hunt R42 W-H1). Logged out by then: 401 for
  // everything but the routes of the login screen, so the page shows the login and keeps a draft.
  const OPEN_ROUTES = ['/api/login', '/api/register', '/api/logout'];
  function api(method, path, body, poll) {
    return send(method, path, body, poll).then(function (r) {
      if (method === 'GET' || r.status !== 403 || ['session', 'csrf'].indexOf(r.data.key) < 0) { return r; }
      return send('GET', '/api/session').then(function (s) {
        if (s.status !== 200) { return r; }
        csrf = s.data.csrf || '';
        if (!s.data.user && OPEN_ROUTES.indexOf(path) < 0) { return { status: 401, data: { error: 401 } }; }
        return send(method, path, body);
      });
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

  // Hunt R42 W-H2: a mail being written when the session ends is kept and comes back after the login of the same
  // call (never for another call, never after a logout by click).
  let me = '';                  // call of the logged-in user
  let draft = null;             // { user, typ, to, at, subject, text, token }

  function keepDraft() {
    if (!me || $('compose').hidden) { return false; }
    const d = { user: me, typ: ctyp(), to: $('c-to').value, at: $('c-at').value, subject: $('c-subj').value,
      text: $('c-text').value, token: token };
    if (!(d.to.trim() || d.subject.trim() || d.text.trim())) { return false; }
    draft = d;
    return true;
  }

  function restoreDraft() {
    const d = draft;
    draft = null;
    if (!d || d.user !== me || !mailFlags.send) { return; }
    openCompose({ typ: d.typ === 'B' && mailFlags.send_bulletins ? 'B' : 'P', to: d.to, at: d.at,
      subject: d.subject, text: d.text });
    token = d.token;            // the same mail: a send that did arrive is answered, not sent twice
    status('Dein Entwurf ist wieder da.');
  }

  function showLogin(byClick) {
    const kept = !byClick && keepDraft();
    if (byClick) { draft = null; }
    only('login');
    if (byClick) { status(''); }
    else if (draft) { status('Die Sitzung ist abgelaufen – bitte neu anmelden. Deine angefangene Nachricht bleibt erhalten.'); }
    else if (me || kept) { status('Die Sitzung ist abgelaufen – bitte neu anmelden.'); }
    me = '';
    $('who').textContent = '';
    $('compose').hidden = true;
    $('compose-btn').hidden = true;
    mailFlags = { manage: false, send: false, send_bulletins: false };
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    convStop('');
    clear($('conv-log'));                     // nothing of the last user stays on the page (W-H5)
    clear($('list').tBodies[0]);
    shown = []; sel = -1; current = null;
    page.items = [];
    $('q').value = '';
    closeReader();
    $('tab-C').hidden = true;
    $('tab-M').hidden = true;
    if (window.PoptMap) { window.PoptMap.hide(); }
  }

  function showApp(user, state) {
    me = user;
    $('who').textContent = user + (state === 'limited' ? ' (nur lesen, Freigabe steht aus)' : '');
    selectBox('P', '');
    loadRubrics();
    refreshCount();
    api('GET', '/api/me').then(function (m) {
      const f = m.status === 200 && m.data.mail ? m.data.mail : {};
      mailFlags = { manage: f.manage === true, send: f.send === true, send_bulletins: f.send_bulletins === true };
      $('compose-btn').hidden = !mailFlags.send;
      $('c-typ-b').hidden = !mailFlags.send_bulletins;
      $('tab-C').hidden = !(m.status === 200 && m.data.converse === true);
      $('tab-M').hidden = !(m.status === 200 && m.data.aprs_map === true && window.PoptMap);
      restoreDraft();
    }).catch(offline);
    if (!pollTimer) { pollTimer = setInterval(function () { refreshCount(true); }, 60000); }   // no push before C2
  }

  function start() {
    api('GET', '/api/session').then(function (r) {
      csrf = r.data.csrf || '';
      if (r.data.user) {
        return api('GET', '/api/me').then(function (m) {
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
        return api('GET', '/api/session').then(function (s) { csrf = s.data.csrf || csrf; });
      }
    }).catch(function () { status('Server nicht erreichbar.'); });
  });

  $('logout').addEventListener('click', function () {
    api('POST', '/api/logout').then(function () { csrf = ''; showLogin(true); start(); }).catch(offline);
  });

  // ------------------------------------------------------------------ account (W2)
  const PW_TEXT = {
    web_pw_short: 'Das Passwort ist zu kurz (mindestens 10 Zeichen).',
    web_pw_call: 'Das Passwort darf das Rufzeichen nicht enthalten.',
    web_pw_old: 'Das bisherige Passwort stimmt nicht.',
    web_pw_wait: 'Zu viele falsche Versuche – bitte später noch einmal.',
    web_pw_empty: 'Bitte ein Passwort eingeben.',
    web_pw_long: 'Das Passwort ist zu lang.',
    web_pw_ctrl: 'Das Passwort enthält Steuerzeichen.',
    web_pw_space: 'Das Passwort darf nicht mit Leerzeichen beginnen oder enden.',
    web_pw_chars: 'Das Passwort enthält ungültige Zeichen.',
    bad_call: 'Das ist kein gültiges Rufzeichen.',
    owner: 'Bitte bestätige, dass du Inhaber des Rufzeichens bist.',
    pending: 'Für dieses Rufzeichen läuft schon ein Code (höchstens 30 Minuten). Bitte später erneut versuchen.',
    // PRIO 175: telnet password forgotten (rules of the telnet login, UserDB.rights_manager)
    tn_pw_empty: 'Bitte ein Passwort eingeben.',
    tn_pw_short: 'Das Passwort ist zu kurz (mindestens 6 Zeichen).',
    tn_pw_long: 'Das Passwort ist zu lang.',
    tn_pw_ctrl: 'Das Passwort enthält Steuerzeichen.',
    tn_pw_space: 'Das Passwort darf nicht mit Leerzeichen beginnen oder enden.',
    tn_pw_call: 'Das Passwort darf das Rufzeichen nicht enthalten.',
    tn_err_call: 'Für dieses Rufzeichen geht das hier nicht. Bitte an den Sysop wenden.',
    telnet_reset_off: 'Der Telnet-Zugang dieses Rufzeichens ist abgeschaltet. Bitte an den Sysop wenden.',
    telnet_reset_sysop: 'Für dieses Rufzeichen setzt der Sysop das Telnet-Passwort.',
    telnet_reset_invalid: 'Das hat nicht geklappt. Bitte neu anfordern.',
    telnet_reset_login: 'Bestätigen geht nur nach Anmeldung mit dem BBS-Passwort. Ohne BBS-Passwort setzt es der Sysop.',
    bad_target: 'Das hat nicht geklappt.'
  };
  function pwError(key) { return PW_TEXT[key] || 'Das Passwort ist nicht erlaubt (' + key + ').'; }

  let regTarget = 'web';         // PRIO 175: 'telnet' = telnet password forgotten
  function showRegister(forgot, target) {
    only('register');
    status('');
    regTarget = target === 'telnet' ? 'telnet' : 'web';
    const telnet = regTarget === 'telnet';
    $('reg-title').textContent = telnet ? 'Telnet-Passwort vergessen: neues Telnet-Passwort über Funk bestätigen'
      : (forgot ? 'Passwort vergessen: neues Passwort über Funk bestätigen' : 'Web-Zugang einrichten');
    $('reg-pw-label').textContent = telnet ? 'Neues Telnet-Passwort (mindestens 6 Zeichen)' : 'Neues Passwort (mindestens 10 Zeichen)';
    $('reg-pw').minLength = telnet ? 6 : 10;
    $('reg-pw2').minLength = telnet ? 6 : 10;
    $('reg-telnet-note').hidden = !telnet;
    $('reg-call').value = $('call').value.trim();
    $('reg-call').focus();
  }
  $('toreg').addEventListener('click', function () { showRegister(false); });
  $('toforgot').addEventListener('click', function () { showRegister(true); });
  $('totelnet').addEventListener('click', function () { showRegister(true, 'telnet'); });
  $('reg-back').addEventListener('click', function () { status(''); showLogin(); });
  $('code-done').addEventListener('click', function () { status(''); showLogin(); });

  $('register').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if ($('reg-pw').value !== $('reg-pw2').value) { status('Die beiden Passwörter sind verschieden.'); return; }
    status('Einen Moment …');
    const call = $('reg-call').value.trim().toUpperCase();
    const target = regTarget;
    api('POST', '/api/register', { call: call, password: $('reg-pw').value, owner: $('reg-owner').checked, target: target }).then(function (r) {
      if (r.status === 200) {
        $('reg-pw').value = ''; $('reg-pw2').value = '';
        status('');
        $('code-web').hidden = target === 'telnet';
        $('code-telnet').hidden = target !== 'telnet';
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
    }).catch(offline);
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
        // after the list: load() clears the status line on success (hunt R42 W-H9)
        Promise.resolve(selectBox(box, rubric)).then(function () { status('Passwort geändert.'); });
      } else if (r.status === 400) {
        status(pwError(r.data.key));
      } else if (r.status === 401) {
        showLogin();
      } else if (r.status === 503) {
        status('Gerade nicht möglich – bitte später noch einmal. Das alte Passwort gilt weiter.');
      } else {
        status('Das hat nicht geklappt.');
      }
    }).catch(offline);
  });

  // ------------------------------------------------------------------ folders
  function refreshCount(poll) {
    api('GET', '/api/newcount', null, poll === true).then(function (r) {
      if (r.status === 401) { showLogin(); return; }
      if (r.status !== 200) { return; }        // 429/503: keep the last count
      $('newcount').textContent = r.data.new ? String(r.data.new) : '';
      $('newcount').classList.toggle('new', !!r.data.new);
    }).catch(function () { /* background poll: keep the last count, the next one tries again */ });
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
    return load(null);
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
    }).catch(function () { /* the list stays; the next login loads it */ });
  }

  // ------------------------------------------------------------------ list (pages of 50, newest first)
  // The server pages by cursor (MSGID of the last row); 'back' walks the cursors seen so far. Sorting and the
  // 'unread' filter work inside the page; the search asks the server (subject).
  // Hunt R42 W-H7: only the answer of the newest request fills the list (a slow bulletin page must not land
  // under the title Postfach), and no second page step while one runs (double click on ›).
  let listGen = 0;
  let listBusy = false;
  function load(dir) {
    if ((dir === 1 || dir === -1) && listBusy) { return Promise.resolve(); }
    if (dir === null) { page.cursors = [null]; page.offsets = [0]; page.idx = 0; page.total = null; }
    else if (dir === 1 && page.next) {
      page.offsets[page.idx + 1] = page.offsets[page.idx] + page.items.length;
      page.idx += 1;
      page.cursors[page.idx] = page.next;
    } else if (dir === -1 && page.idx > 0) { page.idx -= 1; }
    else if (dir !== 0) { return Promise.resolve(); }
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
    const gen = ++listGen;
    listBusy = true;
    return api('GET', path).then(function (r) {
      if (gen !== listGen) { return; }
      listBusy = false;
      if (r.status === 401) { showLogin(); return; }
      if (r.status !== 200) {
        if (dir === 1) { page.idx -= 1; }      // the step did not happen
        status(r.status === 429 ? 'Zu viele Anfragen – bitte kurz warten.' : 'Liste nicht verfügbar.');
        return;
      }
      status('');
      page.items = r.data.items || [];
      page.next = r.data.next || null;
      if (page.idx === 0 && typeof r.data.total === 'number') { page.total = r.data.total; }
      render(null);
      $('list-scroll').scrollTop = 0;
    }).catch(function () {
      if (gen === listGen) { listBusy = false; status('Server nicht erreichbar.'); }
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
    }).catch(function () { if (gen === readGen) { offline(); } });
  }

  function showMail(m) {
    current = m;
    $('r-reply').hidden = !mailFlags.send || box === 'O' || !m.from;
    $('r-del').hidden = !mailFlags.manage || box !== 'P';
    if (box === 'P' && mailFlags.manage && sel >= 0 && shown[sel] && shown[sel].mid === m.mid && shown[sel].new) {
      markRead(shown[sel]);
    }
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
    current = null;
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

  // ------------------------------------------------------------------ stage 2: read mark, delete own PN
  function markRead(item) {
    api('POST', '/api/mail/mark', { mid: item.mid }).then(function (r) {
      if (r.status !== 200) { return; }
      item.new = false;
      const rows = $('list').tBodies[0].rows;
      shown.forEach(function (m, i) { if (m === item && rows[i]) { rows[i].classList.remove('new'); } });
      refreshCount();
    }).catch(function () { /* stays unread, marked on the next read */ });
  }

  function deleteCurrent() {
    if (!current || box !== 'P' || !mailFlags.manage) { return; }
    if (!window.confirm('Nachricht „' + (current.subject || '') + '“ löschen? Sie wird nur hier gelöscht, nicht bei anderen Mailboxen.')) { return; }
    api('POST', '/api/mail/delete', { mid: current.mid }).then(function (r) {
      if (r.status === 200) {
        closeReader();
        load(0).then(function () { status('Gelöscht.'); });
        refreshCount();
      } else if (r.status === 401) { showLogin(); }
      else { status(mailError(r.data.key, r.data.args) || 'Löschen hat nicht geklappt.'); }
    }).catch(offline);
  }

  // ------------------------------------------------------------------ stage 3: write, answer
  // Texts of the error keys (server: web/api_mail.py, BBS: cfg/string_tab_bbs.py). {0}, {1}: args.
  const MAIL_TEXT = {
    bbs_err_invalid_call: 'Das ist kein gültiges Rufzeichen.',
    bbs_err_invalid_bbs_call: 'Das BBS-Rufzeichen ist ungültig.',
    bbs_err_address: 'Die Zieladresse ist ungültig.',
    box_error_invalid_dist: 'Unbekannter Verteiler – bitte die volle Adresse angeben (z. B. MD1BBS.#HES.DEU.EU).',
    bbs_err_msg_type: 'Unbekannte Nachrichtenart.',
    bbs_err_no_user_db: 'Die Mailbox ist gerade nicht bereit.',
    bbs_err_no_subject: 'Bitte einen Betreff eingeben.',
    bbs_err_subject_ctrl: 'Der Betreff enthält Steuerzeichen.',
    bbs_err_text_ctrl: 'Der Text enthält Steuerzeichen.',
    bbs_err_text_long: 'Der Text ist zu lang ({0} Bytes, höchstens {1}).',
    bbs_err_text_eom: 'Zeile {0}: Eine Zeile nur mit /EX (oder ein Strg-Z) würde die Nachricht beim Weiterleiten beenden. Bitte die Zeile ändern.',
    bbs_err_store: 'Die Nachricht konnte nicht gespeichert werden. Bitte den Sysop informieren.',
    bbs_err_fwd: 'Gespeichert, aber nicht weitergeleitet. Bitte den Sysop informieren.',
    bbs_err_web_bl_dist: 'In den Verteiler „{0}“ darf über die Webseite nicht geschrieben werden.',
    mail_rate: 'Zu viele Nachrichten in kurzer Zeit – bitte später noch einmal.',
    mail_pending: 'Die Nachricht wird schon gesendet.',
    mail_charset: 'Das Zeichen „{0}“ gibt es im Zeichensatz deines Kontos ({1}) nicht.',
    mail_subject_long: 'Der Betreff ist zu lang (höchstens {0} Zeichen).',
    mail_field: 'Ungültige Anfrage.',
    mail_token: 'Ungültige Anfrage – bitte die Seite neu laden.',
    mail_typ: 'Unbekannte Nachrichtenart.',
    read_only: 'Dein Konto darf nicht senden (Freigabe durch den Sysop fehlt).',
    off: 'Senden über die Webseite ist abgeschaltet.',
    denied: 'Kein Zugang.',
    mail_unavailable: 'Die Mailbox ist gerade nicht erreichbar.'
  };
  function mailError(key, args) {
    let t = MAIL_TEXT[key];
    if (!t) { return key ? 'Nicht möglich (' + key + ').' : ''; }
    (args || []).forEach(function (a, i) { t = t.split('{' + i + '}').join(String(a)); });
    return t;
  }

  let token = '';
  let checkTimer = null;
  function newToken() {
    const b = new Uint8Array(18);
    window.crypto.getRandomValues(b);
    return btoa(String.fromCharCode.apply(null, b)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function ctyp() { return document.querySelector('input[name="c-typ"]:checked').value; }

  function openCompose(pre) {
    if (!mailFlags.send) { return; }
    pre = pre || {};
    token = newToken();
    $('c-title').textContent = pre.title || 'Neue Nachricht';
    document.querySelector('input[name="c-typ"][value="' + (pre.typ || 'P') + '"]').checked = true;
    $('c-to').value = pre.to || '';
    $('c-at').value = pre.at || '';
    $('c-subj').value = pre.subject || '';
    $('c-text').value = pre.text || '';
    $('c-msg').textContent = '';
    typChanged();
    count();
    $('compose').hidden = false;
    menu(false);
    (pre.to ? $('c-text') : $('c-to')).focus();
    if (pre.to) { $('c-text').setSelectionRange(0, 0); $('c-text').scrollTop = 0; checkAddress(); }
  }

  function closeCompose(ask) {
    if (ask && $('c-text').value.trim() && !window.confirm('Die Nachricht verwerfen?')) { return; }
    $('compose').hidden = true;
  }

  function typChanged() {
    const bl = ctyp() === 'B';
    $('c-to-lbl').textContent = bl ? 'Rubrik' : 'An';
    $('c-at').placeholder = bl ? 'Verteiler' : 'BBS (optional)';
    $('c-route').textContent = '';
    $('c-route').className = 'wide route';
  }

  function count() {
    const n = new Blob([$('c-text').value]).size;
    $('c-count').textContent = n + ' / 32768 Bytes';
  }

  function checkAddress() {
    if (checkTimer) { clearTimeout(checkTimer); }
    checkTimer = setTimeout(function () {
      const to = $('c-to').value.trim();
      if (!to) { $('c-route').textContent = ''; return; }
      api('POST', '/api/mail/check', { typ: ctyp(), to: to, at: $('c-at').value.trim() }).then(function (r) {
        const el2 = $('c-route');
        if (r.status === 200 && r.data.ok) {
          el2.textContent = r.data.route === 'fwd' ? '✓ wird weitergeleitet' : '✓ bleibt in dieser Mailbox';
          el2.className = 'wide route ok';
        } else if (r.status === 200) {
          el2.textContent = '✕ ' + mailError(r.data.key, r.data.args);
          el2.className = 'wide route bad';
        } else {
          el2.textContent = r.status === 429 ? '' : mailError(r.data.key, r.data.args);
          el2.className = 'wide route';
        }
      }).catch(function () { $('c-route').textContent = ''; });
    }, 400);
  }

  function quote(text) {
    return String(text || '').split('\n').map(function (l) { return '> ' + l; }).join('\n');
  }

  function replyCurrent() {
    if (!current || !mailFlags.send || box === 'O' || !current.from) { return; }
    const subj = String(current.subject || '');
    openCompose({
      title: 'Antwort',
      typ: 'P',                                                   // to a bulletin: PN to its author (like SR)
      to: current.from,
      at: current.from_bbs || '',
      subject: (/^\s*re\s*:/i.test(subj) ? subj : 'Re: ' + subj).slice(0, 79),
      text: '\n\n' + current.from + ' schrieb am ' + (current.time || '') + ':\n' + quote(current.text)
    });
  }

  $('compose').addEventListener('submit', function (ev) {
    ev.preventDefault();
    $('c-msg').textContent = '';
    $('c-send').disabled = true;
    api('POST', '/api/mail/send', { typ: ctyp(), to: $('c-to').value.trim(), at: $('c-at').value.trim(),
      subject: $('c-subj').value, text: $('c-text').value, token: token }).then(function (r) {
      $('c-send').disabled = false;
      if (r.status === 200 && r.data.ok) {
        closeCompose(false);
        const done = 'Nachricht angenommen (Nr. ' + r.data.mid + '). Die Weiterleitung folgt in wenigen Sekunden – siehe „Gesendet“.';
        if (box === 'O') { load(null).then(function () { status(done); }); } else { status(done); }
      } else if (r.status === 401) {
        showLogin();
      } else {
        $('c-msg').textContent = mailError(r.data.key, r.data.args) || 'Senden hat nicht geklappt.';
      }
    }).catch(function () { $('c-send').disabled = false; $('c-msg').textContent = 'Server nicht erreichbar.'; });
  });
  $('compose-btn').addEventListener('click', function () { openCompose(null); });
  $('c-close').addEventListener('click', function () { closeCompose(true); });
  $('c-to').addEventListener('input', checkAddress);
  $('c-at').addEventListener('input', checkAddress);
  $('c-typ').addEventListener('change', function () { typChanged(); checkAddress(); });
  $('c-text').addEventListener('input', count);
  $('compose').addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') { ev.preventDefault(); closeCompose(true); }
    if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); $('compose').requestSubmit(); }
  });
  $('r-reply').addEventListener('click', replyCurrent);
  $('r-del').addEventListener('click', deleteCurrent);

  // ------------------------------------------------------------------ keys (like common webmail)
  let gPrefix = 0;
  document.addEventListener('keydown', function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey || $('shell').hidden || $('keys').open || !$('compose').hidden) { return; }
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
      case 'Enter':
        // a focused button or link keeps its own Enter (Antworten, Löschen, Abmelden ...) - hunt R42 W-H8
        if (t && (t.tagName === 'BUTTON' || t.tagName === 'A' || t.getAttribute('role') === 'button')) { break; }
        if (sel >= 0) { ev.preventDefault(); openMail(shown[sel]); }
        break;
      case 'u': case 'Escape': if (reading) { ev.preventDefault(); backToList(); } menu(false); break;
      case 'n': ev.preventDefault(); load(1); break;
      case 'p': ev.preventDefault(); load(-1); break;
      case '/': ev.preventDefault(); $('q').focus(); $('q').select(); break;
      case 'c': if (mailFlags.send) { ev.preventDefault(); openCompose(null); } break;
      case 'r': if (reading || current) { ev.preventDefault(); replyCurrent(); } break;
      case '#': ev.preventDefault(); deleteCurrent(); break;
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
    api('GET', '/api/conv/poll?after=' + convNext, null, true).then(function (r) {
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
        if (r.data.resumed) { convLine('Du warst noch im Converse – es geht weiter.', 'sys'); }
        convPoll(convGen);
      } else if (r.status === 401) {
        showLogin();
      } else {
        convLine(CONV_TEXT[r.data.key] || 'Betreten hat nicht geklappt.', 'sys');
      }
    }).catch(offline);
  });

  $('conv-leave').addEventListener('click', function () {
    // left here in any case: without the network the server ends the converse session itself (idle)
    api('POST', '/api/conv/leave').catch(function () { return null; }).then(function () { convStop('Converse verlassen.'); });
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
    }).catch(offline);
  });

  showIcons();
  sideAbout();
  start();
}());
