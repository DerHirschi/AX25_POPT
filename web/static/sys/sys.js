// PoPT System-Web, stage A: read only. Sysop login (GUI role + own password), views fed by /api/<section>
// every 5 s (less often while the tab is hidden). Every text from the server goes into the page only via
// textContent - calls, log lines and reasons may come from the network.
'use strict';
(function () {
  const $ = function (id) { return document.getElementById(id); };
  const POLL_MS = 5000;
  const POLL_HIDDEN_MS = 30000;
  const VIEWS = ['overview', 'ports', 'conns', 'mh', 'bbs', 'accounts', 'security', 'rules', 'log'];
  const NA = 'nicht verfügbar';
  let csrf = '';
  let current = 'overview';
  let timer = null;
  let busy = false;
  let again = false;          // a view change while loading: load once more at the end (O-4)
  let accFilter = '';
  let logLevel = 'INFO';
  let logPaused = false;
  const cache = {};

  // longer than the converse poll waits on the server (web/conv_hub.py POLL_WAIT 20 s)
  const REQ_TIMEOUT_MS = 30000;
  function status(text) { $('status').textContent = text || ''; }
  // browser hunt: a request the network lost - say so instead of an unhandled rejection ('Anmeldung …' stayed)
  function offline() { status('Server nicht erreichbar.'); }

  // poll: the timer of the page - no activity for the idle timeout of the sysop session (hunt R42 W-H4)
  function api(method, path, body, poll) {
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

  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined && text !== null) { e.textContent = String(text); }
    if (cls) { e.className = cls; }
    return e;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function row(cells) {
    const tr = document.createElement('tr');
    cells.forEach(function (c) {
      const td = document.createElement('td');
      if (Array.isArray(c)) {
        if (c[0] instanceof Node) { td.appendChild(c[0]); } else { td.textContent = c[0] === null || c[0] === undefined ? '–' : String(c[0]); }
        td.className = c[1] || '';
      } else {
        td.textContent = c === null || c === undefined ? '–' : String(c);
      }
      tr.appendChild(td);
    });
    return tr;
  }
  function fill(tbody, rows, cols, emptyText) {
    clear(tbody);
    if (rows === null) {
      const tr = row([[NA, 'na']]); tr.firstChild.colSpan = cols; tbody.appendChild(tr); return;
    }
    if (!rows.length) {
      const tr = row([[emptyText || 'keine', 'na']]); tr.firstChild.colSpan = cols; tbody.appendChild(tr); return;
    }
    rows.forEach(function (r) { tbody.appendChild(r); });
  }

  // ------------------------------------------------------------------ formats
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function clock(ts) {
    if (!ts) { return '–'; }
    const d = new Date(ts * 1000);
    const now = new Date();
    const hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
    return d.toDateString() === now.toDateString() ? hm : pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + '. ' + hm;
  }
  function span(sec) {
    if (sec === null || sec === undefined) { return '–'; }
    const d = Math.floor(sec / 86400); const h = Math.floor(sec % 86400 / 3600); const m = Math.floor(sec % 3600 / 60);
    return d ? d + 'd ' + pad(h) + 'h' : (h ? h + 'h ' + pad(m) + 'm' : m + ' min');
  }
  function bytes(n) {
    if (!n) { return '0'; }
    if (n < 1024) { return n + ' B'; }
    if (n < 1048576) { return (n / 1024).toFixed(n < 10240 ? 1 : 0).replace('.', ',') + ' kB'; }
    return (n / 1048576).toFixed(1).replace('.', ',') + ' MB';
  }
  function pill(text, cls) { return el('span', text, 'pill' + (cls ? ' ' + cls : '')); }
  function lvl(level) {
    const map = { CRITICAL: ['KRIT', 'e'], ERROR: ['FEHLER', 'e'], WARNING: ['WARN', 'w'], INFO: ['INFO', ''], DEBUG: ['DEBUG', 'd'] };
    const m = map[level] || [level || '·', 'd'];
    return el('span', m[0], 'lvl ' + m[1]);
  }
  function spark(values, cls) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'spark' + (cls ? ' ' + cls : ''));
    svg.setAttribute('viewBox', '0 0 100 30');
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('aria-hidden', 'true');
    const v = Array.isArray(values) ? values.slice(-60) : [];
    if (v.length > 1) {
      let d = '';
      v.forEach(function (y, i) {
        const x = (i / (v.length - 1)) * 100;
        const yy = 28 - Math.max(0, Math.min(100, Number(y) || 0)) * 0.26;
        d += (i ? ' L' : 'M') + x.toFixed(1) + ' ' + yy.toFixed(1);
      });
      const p = document.createElementNS(ns, 'path');
      p.setAttribute('d', d);
      svg.appendChild(p);
    }
    return svg;
  }
  function badge(id, n, cls) {
    const b = $(id);
    b.textContent = n === null || n === undefined || n === 0 ? '' : String(n);
    b.className = 'n' + (cls && n ? ' ' + cls : '');
  }
  function tileState(id, cls) {
    const t = $(id);
    t.classList.remove('warn', 'bad');
    if (cls) { t.classList.add(cls); }
  }
  const BBS_STATE = { connected: ['verbunden', ''], waiting: ['wartet', ''], error: ['Störung', 'bad'],
    blocked: ['gesperrt', 'warn'], off: ['aus', 'off'], pms: ['PMS', 'off'] };
  const STATE_TEXT = { pending: ['wartet auf Funk', 'warn'], limited: ['nur lesen', 'warn'], full: ['voll', ''], off: ['aus', 'off'] };

  // ------------------------------------------------------------------ views
  function renderOverview(d) {
    const ok = d && d.available;
    $('t-ports').textContent = ok ? d.ports_running + ' / ' + d.ports : '–';
    $('s-ports').textContent = ok && d.ports > d.ports_running ? (d.ports - d.ports_running) + ' aus' : '';
    $('t-conns').textContent = ok ? d.conns : '–';
    $('s-conns').textContent = ok ? 'Threads ' + d.threads + (d.rss_mb ? ' · ' + d.rss_mb + ' MB' : '') : '';
    $('t-mh').textContent = ok && d.mh_1h !== null ? d.mh_1h : '–';
    $('t-bbs').textContent = ok && d.forward_waiting !== null ? d.forward_waiting : '–';
    $('s-bbs').textContent = ok && d.forward_waiting !== null ? 'wartend · ' + d.forward_errors + ' mit Störung' : NA;
    tileState('tile-bbs', ok && d.forward_errors ? 'warn' : '');
    $('t-acc').textContent = ok && d.accounts_waiting !== null ? d.accounts_waiting : '–';
    tileState('tile-acc', ok && d.accounts_waiting ? 'warn' : '');
    $('t-sec').textContent = ok && d.bans !== null ? d.bans : '–';
    tileState('tile-sec', ok && d.bans ? 'bad' : '');
    badge('n-accounts', ok ? d.accounts_waiting : null, 'warn');
    badge('n-security', ok ? d.bans : null, 'bad');
    const h = $('health');
    h.hidden = false;
    h.textContent = ok ? 'Läuft · ' + span(d.uptime) : 'Daten ' + NA;
    h.className = 'pill' + (ok ? '' : ' warn');
    $('stamp').textContent = 'aktualisiert ' + new Date().toLocaleTimeString();
    fill($('events'), ok ? d.events.map(evRow) : null, 3, 'keine Ereignisse');
  }
  function evRow(e) { return row([clock(e.t), [el('span', e.service, 'lvl'), ''], e.kind + (e.source ? ' · ' + e.source : '')]); }

  function renderPorts(d) {
    const items = d && d.available ? d.items : null;
    badge('n-ports', items ? items.length : null);
    fill($('rows-ports'), items && items.map(function (p) {
      return row([[p.id, 'num'], [p.name || ('Port ' + p.id), ''], [p.type, 'hide-s'],
        [pill(p.running ? 'läuft' : 'aus', p.running ? '' : 'warn'), ''], [p.conns, 'num'], [bytes(p.rx), 'num'],
        [bytes(p.tx), 'num'], [spark(p.load, 'cell'), 'hide-s']]);
    }), 8, 'keine Ports');
    const mini = $('ports-mini');
    clear(mini);
    if (!items) { mini.appendChild(el('p', NA, 'empty')); return; }
    if (!items.length) { mini.appendChild(el('p', 'keine Ports', 'empty')); return; }
    items.forEach(function (p) {
      const r = el('div', null, 'portrow');
      const n = el('div');
      n.appendChild(el('b', p.name || ('Port ' + p.id)));
      n.appendChild(el('div', p.type + (p.baud ? ' · ' + p.baud + ' Bd' : ''), 's'));
      r.appendChild(n);
      r.appendChild(spark(p.load));
      r.appendChild(pill(p.running ? (p.conns + ' Verb.') : 'aus', p.running ? '' : 'warn'));
      mini.appendChild(r);
    });
  }

  function renderConns(d) {
    const items = d && d.available ? d.items : null;
    badge('n-conns', items ? items.length : null);
    fill($('rows-conns'), items && items.map(function (c) {
      return row([[c.ch, 'num'], [c.peer, 'm'], [c.own, 'm hide-s'], [c.port, 'num'],
        [c.kind === 'link' ? 'Link' : 'Nutzer', 'hide-s'], clock(c.since), [bytes(c.rx), 'num'], [bytes(c.tx), 'num']]);
    }), 8, 'keine Verbindungen');
    fill($('conns-mini'), items && items.slice(0, 50).map(function (c) {
      return row([[c.peer, 'm'], c.port, [c.kind === 'link' ? 'Link' : 'Nutzer', 'hide-s'], clock(c.since),
        [bytes(c.rx) + ' / ' + bytes(c.tx), 'num']]);
    }), 5, 'keine Verbindungen');
  }

  function renderMh(d) {
    const items = d && d.available ? d.items : null;
    badge('n-mh', items ? d.total : null);
    $('mh-total').textContent = items ? d.total + ' Einträge' + (d.total > items.length ? ', die neuesten ' + items.length : '') : '';
    const q = $('mh-q').value.trim().toUpperCase();
    fill($('rows-mh'), items && items.filter(function (m) { return !q || m.call.indexOf(q) >= 0; }).map(function (m) {
      return row([[m.call, 'm'], [m.port, 'num'], clock(m.last), [m.packets, 'num'], [m.via, 'm hide-s'], [m.loc, 'm hide-s']]);
    }), 6, 'keine Einträge');
  }

  function renderBbs(d) {
    const items = d && d.available ? d.items : null;
    fill($('rows-bbs'), items && items.map(function (b) {
      const st = BBS_STATE[b.state] || [b.state || '?', 'off'];
      return row([[b.bbs, 'm'], [pill(st[0], st[1]), ''], [b.waiting, 'num'], clock(b.last), [clock(b.next), 'hide-s'],
        [b.error || '', 'hide-s']]);
    }), 6, 'keine Forward-Partner');
    if (items) { badge('n-bbs', items.reduce(function (s, b) { return s + b.waiting; }, 0), 'warn'); }
  }

  function renderAccounts(d) {
    const items = d && d.available ? d.items : null;
    const wait = items ? items.filter(function (a) { return a.state === 'pending' || a.state === 'limited'; }) : [];
    const blocked = items ? items.filter(function (a) { return a.blocked; }) : [];
    $('acc-n-all').textContent = items ? items.length : '';
    $('acc-n-wait').textContent = items ? wait.length : '';
    $('acc-n-blocked').textContent = items ? blocked.length : '';
    $('acc-notice').hidden = !wait.length;
    $('acc-notice-n').textContent = wait.length === 1 ? '1 Konto' : wait.length + ' Konten';
    const q = $('acc-q').value.trim().toUpperCase();
    const list = !items ? null : (accFilter === 'wait' ? wait : accFilter === 'blocked' ? blocked : items)
      .filter(function (a) { return !q || a.call.indexOf(q) >= 0; });
    fill($('rows-accounts'), list && list.map(function (a) {
      const st = a.blocked ? ['gesperrt', 'bad'] : (STATE_TEXT[a.state] || [a.state, 'off']);
      return row([[a.call, 'm'], [pill(st[0], st[1]), ''], [a.pw_set || '–', 'hide-s']]);
    }), 3, 'keine Konten');
  }

  function renderSecurity(d) {
    const ok = d && d.available;
    $('sv-bans').textContent = ok ? d.bans : '–';
    $('sv-fail').textContent = ok ? d.login_fail_24h : '–';
    $('sv-wait').textContent = ok ? d.login_waits : '–';
    $('sv-notes').textContent = ok ? d.notices_open : '–';
    tileState('st-bans', ok && d.bans ? 'bad' : '');
    tileState('st-notes', ok && d.notices_open ? 'warn' : '');
    const p = $('sec-pill');
    p.textContent = !ok ? NA : (!d.running ? 'läuft nicht' : (d.bans ? d.bans + ' Sperren' : 'keine Sperren'));
    p.className = 'pill' + (!ok || !d.running ? ' warn' : (d.bans ? ' bad' : ''));
    fill($('rows-bans'), ok ? d.items.map(function (b) {
      return row([[b.target + (b.net ? ' (Netz)' : ''), 'm'], [b.reason, 'hide-s'], [b.count, 'num'], b.until ? clock(b.until) : 'dauerhaft']);
    }) : null, 4, 'keine Sperren');
    fill($('secev'), ok ? d.events.map(evRow) : null, 3, 'keine Ereignisse');
  }

  // automation rules, view only (stage A): switching stays in the planner of the PoPT computer
  function renderRules(d) {
    const items = d && d.available ? d.items : null;
    fill($('rows-rules'), items && items.map(function (r) {
      const st = r.rejected ? ['abgelehnt', 'bad'] : r.imported && !r.enabled ? ['importiert, aus', 'warn']
        : r.enabled ? (r.active ? ['aktiv', ''] : ['an', '']) : ['aus', 'off'];
      const kind = (r.builtin ? 'GPIO' : 'eigen') + (r.radio ? ' · Funk' : '');
      // the short text under the name, both wrap: the table fits 1280 px and a phone without scrolling sideways
      const cell = el('div');
      cell.appendChild(el('div', r.name || r.id, 'rname'));
      cell.appendChild(el('div', r.text, 'rtext'));
      if (r.rejected) { cell.appendChild(el('div', 'abgelehnt: ' + r.rejected, 'rtext bad')); }
      return row([[cell, 'wrap'], [pill(st[0], st[1]), ''], [kind, 'hide-s']]);
    }), 3, 'keine Regeln');
    const rej = d && d.available ? d.rejected : [];
    $('rules-rej-card').hidden = !rej.length;
    fill($('rows-rules-rej'), rej.map(function (r) { return row([[r.id, 'm'], r.reason]); }), 2, '');
    if (items) { badge('n-rules', rej.length + items.filter(function (r) { return r.rejected; }).length, 'warn'); }
  }

  const LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'];
  function renderLog(d) {
    if (logPaused) { return; }
    const items = d && d.available ? d.items : null;
    const min = logLevel ? LEVELS.indexOf(logLevel) : -1;
    const q = $('log-q').value.trim().toLowerCase();
    const list = items && items.filter(function (l) {
      return (min < 0 || LEVELS.indexOf(l.level) >= min) && (!q || l.text.toLowerCase().indexOf(q) >= 0);
    }).reverse();
    fill($('rows-log'), list && list.map(function (l) { return row([[lvl(l.level), ''], l.text]); }), 2, 'keine Zeilen');
  }

  const RENDER = { overview: renderOverview, ports: renderPorts, conns: renderConns, mh: renderMh, bbs: renderBbs,
    accounts: renderAccounts, security: renderSecurity, rules: renderRules, log: renderLog };
  // what one view needs (the overview also fills its mini lists)
  const NEEDS = { overview: ['overview', 'ports', 'conns'], ports: ['ports'], conns: ['conns'], mh: ['mh'], bbs: ['bbs'],
    accounts: ['accounts'], security: ['security'], rules: ['rules'], log: ['log'] };

  function load(poll) {
    if (busy) { if (poll !== true) { again = true; } return; }
    busy = true;
    again = false;
    const want = NEEDS[current];
    Promise.all(want.map(function (s) { return api('GET', '/api/' + s, null, poll === true); })).then(function (res) {
      busy = false;
      if (res.some(function (r) { return r.status === 401 || r.status === 403; })) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
      res.forEach(function (r, i) {
        cache[want[i]] = r.status === 200 ? r.data : null;
        RENDER[want[i]](cache[want[i]]);
      });
      status('');
      if (again) { load(); }
    }).catch(function () { busy = false; again = false; status('Server nicht erreichbar.'); });
  }
  function schedule() {
    if (timer) { clearTimeout(timer); }
    timer = setTimeout(function () { load(true); schedule(); }, document.hidden ? POLL_HIDDEN_MS : POLL_MS);
  }

  function show(v) {
    if (VIEWS.indexOf(v) < 0) { v = 'overview'; }
    current = v;
    document.querySelectorAll('[data-view]').forEach(function (s) { s.hidden = s.getAttribute('data-view') !== v; });
    document.querySelectorAll('#side nav button[data-v]').forEach(function (b) {
      if (b.getAttribute('data-v') === v) { b.setAttribute('aria-current', 'page'); } else { b.removeAttribute('aria-current'); }
    });
    menu(false);
    if (cache[v] !== undefined) { RENDER[v](cache[v]); }
    load();
    schedule();
  }
  function menu(open) {
    document.body.classList.toggle('menu-open', open);
    $('menu').setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  // ------------------------------------------------------------------ session
  function shellOn(on) {
    $('shell').hidden = !on; $('login').hidden = on;
    document.body.classList.toggle('in-shell', on);
    $('menu').hidden = !on; $('logout').hidden = !on; $('who').hidden = !on;
    if (!on) { $('health').hidden = true; }
  }
  function showLogin(text) {
    if (timer) { clearTimeout(timer); timer = null; }
    Object.keys(cache).forEach(function (k) { delete cache[k]; });
    shellOn(false);
    $('who').textContent = ''; $('role').textContent = '';
    status(text || '');
    api('GET', '/api/session').then(function (s) { csrf = s.data.csrf || csrf; }).catch(function () { /* next login asks again */ });
  }
  function showApp(user, role) {
    shellOn(true);
    $('who').textContent = user;
    $('role').textContent = role ? 'Rolle: ' + role : '';
    show(current);
  }
  function start() {
    api('GET', '/api/session').then(function (r) {
      csrf = r.data.csrf || '';
      if (!r.data.user) { showLogin(); return; }
      return api('GET', '/api/me').then(function (m) {
        if (m.status === 200) { showApp(m.data.user, m.data.role); } else { showLogin(); }
      });
    }).catch(offline);
  }

  $('login').addEventListener('submit', function (ev) {
    ev.preventDefault();
    status('Anmeldung …');
    api('POST', '/api/login', { call: $('call').value.trim(), password: $('password').value }).then(function (r) {
      $('password').value = '';
      if (r.status === 200) {
        csrf = r.data.csrf || csrf;
        status('');
        showApp(r.data.user, r.data.role);
      } else if (r.status === 503) {
        status('Gerade viele Anmeldungen – bitte gleich noch einmal.');
      } else {
        status('Anmeldung fehlgeschlagen.');
        return api('GET', '/api/session').then(function (s) { csrf = s.data.csrf || csrf; });
      }
    }).catch(offline);
  });
  $('logout').addEventListener('click', function () {
    api('POST', '/api/logout').then(function () { csrf = ''; showLogin(); }).catch(offline);
  });
  $('menu').addEventListener('click', function () { menu(!document.body.classList.contains('menu-open')); });
  document.querySelectorAll('[data-v]').forEach(function (b) {
    b.addEventListener('click', function () { show(b.getAttribute('data-v')); });
  });
  document.querySelectorAll('[data-go]').forEach(function (b) {
    b.addEventListener('click', function () { show(b.getAttribute('data-go')); });
  });
  function tabs(id, set) {
    document.querySelectorAll('#' + id + ' button').forEach(function (b) {
      b.addEventListener('click', function () {
        document.querySelectorAll('#' + id + ' button').forEach(function (o) { o.classList.toggle('cur', o === b); });
        set(b.getAttribute('data-f'));
      });
    });
  }
  tabs('acc-tabs', function (f) { accFilter = f; renderAccounts(cache.accounts); });
  tabs('log-tabs', function (f) { logLevel = f; renderLog(cache.log); });
  $('acc-q').addEventListener('input', function () { renderAccounts(cache.accounts); });
  $('mh-q').addEventListener('input', function () { renderMh(cache.mh); });
  $('log-q').addEventListener('input', function () { renderLog(cache.log); });
  $('log-pause').addEventListener('click', function () {
    logPaused = !logPaused;
    $('log-pause').setAttribute('aria-pressed', logPaused ? 'true' : 'false');
    $('log-pause').textContent = logPaused ? 'Weiter' : 'Pause';
    if (!logPaused) { renderLog(cache.log); }
  });
  document.addEventListener('visibilitychange', function () { if (!document.hidden && timer) { load(); schedule(); } });
  start();
}());
