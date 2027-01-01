// PoPT System-Web, stage A: read only. Sysop login (GUI role + own password), views fed by /api/<section>
// every 5 s (less often while the tab is hidden). Every text from the server goes into the page only via
// textContent - calls, log lines and reasons may come from the network.
// W1 (PRIO 100): the views of the facade (/api/ui/*): rows of text from the server, a long poll for new versions and
// for job_done of slow queries; the page asks only for the view it shows and never sends a command by itself.
'use strict';
(function () {
  const $ = function (id) { return document.getElementById(id); };
  const POLL_MS = 5000;
  const POLL_HIDDEN_MS = 30000;
  const VIEWS = ['overview', 'ports', 'conns', 'mh', 'bbs', 'accounts', 'security', 'rules', 'rights', 'log', 'ui'];
  const NA = 'nicht verfügbar';
  let csrf = '';
  let current = 'overview';
  let timer = null;
  let busy = false;
  let again = false;          // a view change while loading: load once more at the end (O-4)
  let accFilter = '';
  let logLevel = 'INFO';
  let logPaused = false;
  let bbsPart = 'overview';   // BBS area tab: overview, partners, queue, hold, P (PN), B (bulletins)
  let bbsBefore = null;       // mail page: older than this mid (null = newest)
  let bbsNext = null;
  let actions = [];           // stage B: the actions /api/me offers this role now (switch on)
  let sel = {};               // hold, P, B: selected BID -> fp of its row (kept over the poll, dropped when it changes)
  let secMsg = 'ban-msg';     // the list of the security view whose action answered last
  let pending = null;         // an action waiting for the password (sudo window)
  let pendingWay = '/api/sudo';   // W2: '/api/ui/step_up' when the facade asked for the step-up
  let selMsg = '';            // result of the last action: stays in the action bar (the reload clears status)
  // stage B: the action of the rows of a BBS tab (B2 release held mails, B3 incoming mails to the trash)
  const SEL_ACT = { hold: ['bbs_hold_release', 'Freigeben', 'Mails auswählen, die weitergeleitet werden sollen'],
    P: ['bbs_mail_trash', 'In den Papierkorb', 'Mails auswählen, die in den Papierkorb sollen'],
    B: ['bbs_mail_trash', 'In den Papierkorb', 'Mails auswählen, die in den Papierkorb sollen'] };
  const HOLD_BATCH_MAX = 50;  // web/sys_actions_bbs.py
  const cache = {};

  // longer than the converse poll waits on the server (web/conv_hub.py POLL_WAIT 20 s)
  const REQ_TIMEOUT_MS = 30000;
  const ACT_WAYS = ['/api/ui/call', '/api/ui/form', '/api/ui/step_up'];   // W2: X-Act like the actions
  function status(text) { $('status').textContent = text || ''; }
  // browser hunt: a request the network lost - say so instead of an unhandled rejection ('Anmeldung …' stayed)
  function offline() { status('Server nicht erreichbar.'); }

  // poll: the timer of the page - no activity for the idle timeout of the sysop session (hunt R42 W-H4)
  function api(method, path, body, poll) {
    const opt = { method: method, credentials: 'same-origin', cache: 'no-store', headers: {} };
    if (poll) { opt.headers['X-Poll'] = '1'; }      // also on POST /api/ui/query: a poll is no activity (W1)
    if (method !== 'GET') {
      opt.headers['X-CSRF'] = csrf;
      if (path.indexOf('/api/act/') === 0) { opt.headers['X-Act'] = '1'; }   // stage B
      if (ACT_WAYS.indexOf(path) >= 0) { opt.headers['X-Act'] = '1'; }      // W2: the facade ways too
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
    badge('n-bbs', ok ? d.forward_errors : null, 'warn');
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

  // ------------------------------------------------------------------ BBS area (R43 stage A, DEV-BBS read facade)
  const BBS_PART = { overview: ['Übersicht', [['', ''], ['', '']]],
    partners: ['Forward-Partner', [['Partner', ''], ['Zustand', ''], ['PN/BL', 'num'], ['Zuletzt ok', ''], ['Nächster Versuch', 'hide-s'], ['Grund', 'hide-s']]],
    queue: ['Warteschlange', [['BID', 'm hide-s'], ['Partner', ''], ['Typ', ''], ['An', ''], ['Betreff', ''], ['Größe', 'num hide-s'], ['Flag', 'hide-s']]],
    hold: ['Gehaltene Mails', [['', 'sel'], ['BID', 'm hide-s'], ['Typ', ''], ['Von → An', ''], ['Betreff', ''], ['Grund', ''], ['Seit', 'hide-s']]],
    P: ['Persönliche Nachrichten (nur Kopfdaten)', [['', 'sel'], ['Zeit', ''], ['Von', ''], ['An', ''], ['Betreff', ''], ['Größe', 'num hide-s']]],
    B: ['Bulletins', [['', 'sel'], ['Zeit', ''], ['Von', ''], ['An', ''], ['Betreff', ''], ['Größe', 'num hide-s']]] };
  function bbsPath() {
    if (bbsPart === 'P' || bbsPart === 'B') {
      return '/api/bbs/mail?typ=' + bbsPart + (bbsBefore ? '&before=' + bbsBefore : '');
    }
    return '/api/bbs/' + bbsPart;
  }
  function subj(r) { return r.subject_hidden ? ['(privat)', 'priv wrap'] : [r.subject || '', 'wrap']; }
  function addr(call, bbs) { return (call || '?') + (bbs ? '@' + bbs : ''); }      // one word: wraps only at ' → '
  function bbsHead() {
    const tr = $('bbs-head');
    clear(tr);
    const cols = BBS_PART[bbsPart][1];
    if (bbsPart !== 'overview') {
      cols.forEach(function (c) {
        if (c[1] === 'sel' && !canAct()) { return; }
        tr.appendChild(el('th', c[0], c[1]));
      });
    }
    $('bbs-title').firstChild.textContent = BBS_PART[bbsPart][0];
  }
  function bbsRows(d) {
    const q = $('bbs-q').value.trim().toUpperCase();
    const hit = function () {
      if (!q) { return true; }
      for (let i = 0; i < arguments.length; i += 1) { if (String(arguments[i] || '').indexOf(q) >= 0) { return true; } }
      return false;
    };
    if (bbsPart === 'overview') {
      const kv = function (k, v) { return row([k, [v, 'm']]); };
      return [kv('BBS', d.bbs_call), kv('H-Adresse', d.h_addr || '–'),
        kv('Forward', d.fwd_on ? (d.fwd_paused ? 'angehalten' : 'an') : 'aus'), kv('Laufende Sitzungen', d.active),
        kv('Neue Mails', d.new), kv('Gehalten (Hold)', d.hold), kv('In der Warteschlange', d.queue),
        kv('Partner', d.partners), kv('Fehler', d.errors)];
    }
    if (bbsPart === 'partners') {
      return d.items.filter(function (p) { return hit(p.call); }).map(function (p) {
        const st = BBS_STATE[p.state] || [p.state || '?', 'off'];
        return row([[p.call, 'm'], [pill(st[0], st[1]), ''], [p.q_pn + ' / ' + p.q_bl, 'num'], clock(p.last_ok),
          [clock(p.next_ts), 'hide-s'], [p.reason || '', 'hide-s wrap']]);
      });
    }
    if (bbsPart === 'queue') {
      return d.items.filter(function (m) { return hit(m.partner, m.to_call, m.from_call); }).map(function (m) {
        return row([[m.bid, 'm hide-s'], [m.partner, 'm'], m.typ, [addr(m.to_call, m.to_bbs), 'm brk'], subj(m),
          [bytes(m.size), 'num hide-s'], [m.flag, 'hide-s']]);
      });
    }
    if (SEL_ACT[bbsPart]) {
      const seen = {};
      d.items.forEach(function (m) { seen[m.bid] = m.fp; });
      Object.keys(sel).forEach(function (b) { if (seen[b] !== sel[b]) { delete sel[b]; } });
    }
    const box = function (m) {
      if (!canAct()) { return []; }
      const b = el('input');
      b.type = 'checkbox';
      b.checked = Object.prototype.hasOwnProperty.call(sel, m.bid);
      b.setAttribute('aria-label', 'BID ' + m.bid + ' auswählen');
      b.addEventListener('click', function (ev) { ev.stopPropagation(); });        // not the bulletin reader
      b.addEventListener('keydown', function (ev) { ev.stopPropagation(); });
      b.addEventListener('change', function () {
        selMsg = '';
        if (b.checked) { sel[m.bid] = m.fp; } else { delete sel[m.bid]; }
        selBar();
      });
      return [[b, 'sel']];
    };
    if (bbsPart === 'hold') {
      return d.items.filter(function (m) { return hit(m.frm, m.to); }).map(function (m) {
        return row(box(m).concat([[m.bid, 'm hide-s'], m.typ, [(m.frm || '?') + ' → ' + (m.to || '?'), 'm brk'], subj(m),
          [m.reason + (m.reason_arg ? ' (' + m.reason_arg + ')' : ''), 'wrap'], [clock(m.rx_ts), 'hide-s']]));
      });
    }
    return d.items.filter(function (m) { return hit(m.from_call, m.to_call); }).map(function (m) {
      const s = subj(m);
      if (m.new) { s[0] = s[0] + ' •'; }
      const tr = row(box(m).concat([[clock(m.rx_ts), 'tm'], [m.from_call, 'm'], [addr(m.to_call, m.to_bbs), 'm brk'], s, [bytes(m.size), 'num hide-s']]));
      if (bbsPart === 'B') {
        tr.className = 'click';
        tr.tabIndex = 0;
        tr.addEventListener('click', function () { readBulletin(m.mid); });
        tr.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { readBulletin(m.mid); } });
      }
      return tr;
    });
  }
  // ------------------------------------------------------------------ stage B2/B3: release held mails, mails to the trash
  function canAct() { return !!SEL_ACT[bbsPart] && actions.indexOf(SEL_ACT[bbsPart][0]) >= 0; }
  function selBar() {
    const on = canAct();
    $('sel-acts').hidden = !on;
    if (!on) { return; }
    const n = Object.keys(sel).length;
    $('sel-go').disabled = n === 0 || n > HOLD_BATCH_MAX;
    $('sel-go').textContent = SEL_ACT[bbsPart][1];
    $('sel-n').textContent = n > HOLD_BATCH_MAX ? n + ' ausgewählt – höchstens ' + HOLD_BATCH_MAX + ' auf einmal' :
      (n ? n + ' ausgewählt' : (selMsg || SEL_ACT[bbsPart][2]));
  }
  function say(text) {                     // the result stays at its list: the next poll clears the status line
    selMsg = text; status(text); selBar();
    if (current === 'security') { $(secMsg).textContent = text; }
    if (current === 'rules') { $('rule-msg').textContent = text; }
    if (current === 'accounts') { $('acc-msg').textContent = text; }
  }
  function sudoOff() { $('sudo').hidden = true; $('sudo-pw').value = ''; pending = null; pendingWay = '/api/sudo'; }
  function act(name, target, fp, done) {
    status('Aktion läuft …');
    api('POST', '/api/act/' + name, { target: target, fp: fp }).then(function (r) {
      const key = r.data && r.data.key;
      if (r.status === 200) { done(r.data); return; }
      if (r.status === 401 || (r.status === 403 && (!key || key === 'local'))) {
        showLogin('Sitzung beendet – bitte neu anmelden.'); return;
      }
      if (r.status === 403 && key === 'sudo') {
        pending = function () { act(name, target, fp, done); };
        $('sudo').hidden = false; $('sudo-pw').value = ''; $('sudo-pw').focus();
        status('Bitte das Passwort noch einmal eingeben.'); return;
      }
      const why = { changed: 'Hat sich inzwischen geändert – die Liste ist neu geladen, bitte noch einmal prüfen.',
        rate: 'Zu viele Aktionen – bitte eine Minute warten.', role: 'Nur für eine höhere Rolle.',
        target: 'Diese Auswahl geht nicht.', act: 'Abgelehnt.', remote_lock: 'Fernsteuerung ist gesperrt.',
        action_failed: 'Fehlgeschlagen – nichts wurde als erledigt gemeldet, siehe Log.' };
      say(why[key] || ('Abgelehnt (' + r.status + ').'));
      if (key === 'changed') { sel = {}; selBar(); load(); }
    }).catch(offline);
  }
  $('sel-go').addEventListener('click', function () {
    const bids = Object.keys(sel);
    if (!bids.length || bids.length > HOLD_BATCH_MAX) { return; }
    const fps = bids.map(function (b) { return sel[b]; }).join(',');
    if (bbsPart === 'P' || bbsPart === 'B') {
      const ask = bids.length + (bids.length === 1 ? ' Mail' : ' Mails') + ' in den Papierkorb verschieben?\n' +
        'Sie verschwinden aus der Liste, nichts wird endgültig gelöscht.\n\nBID: ' + bids.join(', ');
      if (!window.confirm(ask)) { return; }
      act('bbs_mail_trash', { typ: bbsPart, before: bbsBefore, bids: bids }, fps, function (d) {
        sel = {};
        say('Im Papierkorb: ' + d.trashed.length + (d.skipped ? ', ' + d.skipped + ' nicht verschoben (gehalten oder schon dort)' : '') + '.');
        load();
      });
      return;
    }
    const text = bids.length + (bids.length === 1 ? ' gehaltene Mail' : ' gehaltene Mails') + ' freigeben?\n' +
      'Sie gehen in die Weiterleitung und damit auf Funk. Das lässt sich nicht zurückholen.\n\nBID: ' + bids.join(', ');
    if (!window.confirm(text)) { return; }
    act('bbs_hold_release', bids, fps, function (d) {
      sel = {};
      say('Freigegeben: ' + d.released.length + (d.skipped ? ', ' + d.skipped + ' schon nicht mehr gehalten' : '') + '.');
      load();
    });
  });
  $('sudo').addEventListener('submit', function (ev) {
    ev.preventDefault();
    const pw = $('sudo-pw').value;
    $('sudo-pw').value = '';
    api('POST', pendingWay, { password: pw }).then(function (r) {
      if (r.status === 200) {
        $('sudo').hidden = true;
        const again = pending; pending = null; pendingWay = '/api/sudo';
        if (again) { again(); }
        return;
      }
      if (r.status === 403) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
      status(r.status === 401 ? 'Passwort falsch.' : 'Gerade nicht möglich, bitte gleich noch einmal.');
    }).catch(offline);
  });
  $('sudo-cancel').addEventListener('click', function () { sudoOff(); status(''); });

  function renderBbs(d) {
    bbsHead();
    selBar();
    const ok = d && d.available;
    const cols = BBS_PART[bbsPart][1].length - (SEL_ACT[bbsPart] && !canAct() ? 1 : 0);
    fill($('rows-bbs'), ok ? bbsRows(d) : (d === undefined || (d && d.denied) ? [] : null), cols,
      d === undefined ? 'lädt …' : (d && d.denied ? 'nur für eine höhere Rolle' : 'keine Einträge'));
    bbsNext = ok && (bbsPart === 'P' || bbsPart === 'B') ? d.next : null;
    $('bbs-more').hidden = !bbsNext;
    $('bbs-note').textContent = ok && bbsPart === 'queue' && d.total > d.items.length ? d.total + ' insgesamt' :
      (bbsPart === 'P' ? 'Text nur in Stufe B (admin)' : '');
  }
  function readBulletin(mid) {
    api('GET', '/api/bbs/bulletin?mid=' + encodeURIComponent(mid)).then(function (r) {
      if (r.status !== 200 || !r.data.available) { status('Bulletin ' + NA + '.'); return; }
      const b = r.data;
      $('bbs-read-title').textContent = b.subject || '(ohne Betreff)';
      $('bbs-read-meta').textContent = addr(b.from_call, b.from_bbs) + ' → ' + addr(b.to_call, b.to_bbs) + ' · ' + clock(b.rx_ts) + ' · ' + b.bid;
      $('bbs-read-body').textContent = b.body;
      $('bbs-read').hidden = false;
      $('bbs-read').scrollIntoView({ block: 'nearest' });
    }).catch(offline);
  }

  // ------------------------------------------------------------------ rights (admin only, RECHTE>WEB-1 L-W1)
  function yes(v) { return v ? 'ja' : 'nein'; }
  function renderRights(d) {
    const ok = d && d.available;
    fill($('rows-rights-base'), ok ? [row(['Standard-Stufe', [d.default_level, 'm']]),
      row(['Fernsperre', d.remote_locked ? [pill('an', 'bad'), ''] : 'aus']),
      row(['Fernzugriff erlaubt', yes(d.remote_access_allowed)]),
      row(['Login für erweiterte Rechte', yes(d.login_required_for_extended)]),
      row(['Sperrliste', [d.block_list.length ? d.block_list.join(', ') : 'leer', 'm wrap']])] : (d && d.denied ? [] : null), 2,
      'nur für die Rolle admin');
    const q = $('rights-q').value.trim().toUpperCase();
    const calls = ok ? d.calls.filter(function (c) { return !q || c.call.indexOf(q) >= 0; }) : null;
    $('rights-n').textContent = ok ? d.calls.length + (d.more ? ' (+' + d.more + ' weitere)' : '') : '';
    fill($('rows-rights'), calls && calls.map(function (c) {
      const rights = c.rights === 'custom' ? 'eigene (' + (c.custom_all ? 'alles' : c.custom_no_login + ' / ' + c.custom_with_login) + ')' : (c.rights || '–');
      const tn = c.tn_mode === 'off' ? '–' : c.tn_mode + (c.tn_pw ? ' · Passwort' : '');
      const gui = c.gui_role ? c.gui_role + (c.gui_pw ? '' : ' (ohne Passwort)') : '–';
      return row([[c.call, 'm'], rights, c.blocked ? [pill('gesperrt', 'bad'), ''] : '–', [c.prp_pw ? 'Passwort' : '–', 'hide-s'],
        [tn, 'hide-s'], gui]);
    }), 6, d && d.denied ? 'nur für die Rolle admin' : 'keine');
    fill($('rows-levels'), ok ? d.levels.map(function (l) {
      return row([[l.name, 'm'], [l.no_login, 'num'], [l.with_login, 'num'], l.all ? 'ja' : '–', [l.protected ? 'ja' : '–', 'hide-s']]);
    }) : (d && d.denied ? [] : null), 5, d && d.denied ? 'nur für die Rolle admin' : 'keine Stufen');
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
    // C2: an account only downwards (operator): full -> nur lesen / aus, limited and pending -> aus
    const down = actions.indexOf('web_account_down') >= 0;
    $('th-acc-down').hidden = !down;
    fill($('rows-accounts'), list && list.map(function (a) {
      const st = a.blocked ? ['gesperrt', 'bad'] : (STATE_TEXT[a.state] || [a.state, 'off']);
      const cells = [[a.call, 'm'], [pill(st[0], st[1]), ''], [a.pw_set || '–', 'hide-s']];
      if (down) {
        cells.push([a.fp && a.call !== $('who').textContent ? accountButtons(a)
          : el('span', a.sysweb ? 'System-Web: nur am Gerät' : '', 'mute small'), 'act']);
      }
      return row(cells);
    }), down ? 4 : 3, 'keine Konten');
  }
  function accountButtons(a) {
    const box = el('span', null, 'btns');
    const to = { full: ['limited', 'off'], limited: ['off'], pending: ['off'] }[a.state] || [];
    to.forEach(function (state) {
      const btn = el('button', state === 'off' ? 'Aus' : 'Nur lesen');
      btn.type = 'button';
      btn.addEventListener('click', function () {
        const what = state === 'off' ? 'ausschalten? Offene Web-Sitzungen enden sofort.' : 'auf „nur lesen“ setzen?';
        if (!window.confirm('Web-Konto ' + a.call + ' ' + what + '\nWieder freigeben geht nur in der GUI oder mit WEBUSER.')) {
          return;
        }
        act('web_account_down', { call: a.call, state: state }, a.fp, function (res) {
          say(res.done ? 'Web-Konto ' + a.call + ': ' + (state === 'off' ? 'aus.' : 'nur lesen.')
            : 'Web-Konto ' + a.call + ' wurde nicht geändert' +
              (res.why === 'not_running' ? ' (BBS-Web läuft nicht) – bitte in der GUI.' : '.'));
          load();
        });
      });
      box.appendChild(btn);
    });
    return box;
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
    // B4: lift one ban (admin, sudo); the page knows only the masked address, id and fp come from the server
    const lift = actions.indexOf('sec_unban') >= 0;
    $('th-unban').hidden = !lift;
    fill($('rows-bans'), ok ? d.items.map(function (b) {
      const name = b.target + (b.net ? ' (Netz)' : '');
      const cells = [[name, 'm tm'], [b.reason, 'hide-s'], [b.count, 'num'], b.until ? clock(b.until) : 'dauerhaft'];
      if (lift) { cells.push(b.id ? [unbanButton(b, name), 'act'] : [el('span', 'nur am Gerät', 'mute small'), 'act']); }
      return row(cells);
    }) : null, lift ? 5 : 4, 'keine Sperren');
    fill($('secev'), ok ? d.events.map(evRow) : null, 3, 'keine Ereignisse');
    // C3: lift a login wait (admin, sudo); only a call row has an fp
    const waits = ok && Array.isArray(d.waits) ? d.waits : [];
    const unlock = actions.indexOf('login_unlock') >= 0;
    $('waits-card').hidden = !waits.length;
    $('th-unlock').hidden = !unlock;
    fill($('rows-waits'), waits.map(function (w) {
      const cells = [[w.call, 'm'], [w.service, 'hide-s'], [w.fails, 'num'], [w.left + ' s', 'num']];
      if (unlock) { cells.push([w.fp ? unlockButton(w) : '', 'act']); }
      return row(cells);
    }), unlock ? 5 : 4, '');
  }

  function unbanButton(b, name) {
    const btn = el('button', 'Aufheben');
    btn.type = 'button';
    btn.addEventListener('click', function () {
      secMsg = 'ban-msg';
      if (!window.confirm('Sperre für ' + name + ' aufheben?\nDie Adresse kommt sofort wieder herein. ' +
        'Das Security-System kann sie bei neuen Angriffen wieder sperren.')) { return; }
      act('sec_unban', b.id, b.fp, function (r) {
        say(r.unbanned ? 'Sperre für ' + name + ' aufgehoben.' : 'Diese Sperre war schon nicht mehr da.');
        load();
      });
    });
    return btn;
  }

  function unlockButton(w) {
    const btn = el('button', 'Freigeben');
    btn.type = 'button';
    btn.addEventListener('click', function () {
      secMsg = 'wait-msg';
      if (!window.confirm('Login-Wartezeit für ' + w.call + ' (' + w.service + ') aufheben?\n' +
        'Das Rufzeichen darf sofort wieder ein Passwort probieren.')) { return; }
      act('login_unlock', { service: w.service, call: w.call }, w.fp, function (r) {
        say(r.unlocked ? 'Wartezeit für ' + w.call + ' aufgehoben.' : 'Für ' + w.call + ' gab es keine Wartezeit mehr.');
        load();
      });
    });
    return btn;
  }

  // automation rules, view only (stage A): switching stays in the planner of the PoPT computer
  function renderRules(d) {
    const items = d && d.available ? d.items : null;
    // C1: switch an own rule off (operator); switching on stays at the planner
    const off = actions.indexOf('rule_off') >= 0;
    const offGuarded = actions.indexOf('rule_off_guarded') >= 0;     // alarm/protection rules: admin with sudo
    $('th-rule-off').hidden = !off;
    $('rules-note').textContent = off ? 'ausschalten hier – einschalten am PoPT-Rechner (Planer)'
      : 'nur ansehen – schalten am PoPT-Rechner (Planer)';
    fill($('rows-rules'), items && items.map(function (r) {
      const st = r.rejected ? ['abgelehnt', 'bad'] : r.imported && !r.enabled ? ['importiert, aus', 'warn']
        : r.enabled ? (r.active ? ['aktiv', ''] : ['an', '']) : ['aus', 'off'];
      const kind = (r.builtin ? 'GPIO' : 'eigen') + (r.radio ? ' · Funk' : '');
      // the short text under the name, both wrap: the table fits 1280 px and a phone without scrolling sideways
      const cell = el('div');
      cell.appendChild(el('div', r.name || r.id, 'rname'));
      cell.appendChild(el('div', r.text, 'rtext'));
      if (r.rejected) { cell.appendChild(el('div', 'abgelehnt: ' + r.rejected, 'rtext bad')); }
      const cells = [[cell, 'wrap'], [pill(st[0], st[1]), ''], [kind, 'hide-s']];
      if (off) {
        const may = r.fp && (!r.guarded || offGuarded);
        cells.push([may ? ruleOffButton(r) : (r.fp ? el('span', 'nur Admin', 'mute small') : ''), 'act']);
      }
      return row(cells);
    }), off ? 4 : 3, 'keine Regeln');
    const rej = d && d.available ? d.rejected : [];
    $('rules-rej-card').hidden = !rej.length;
    fill($('rows-rules-rej'), rej.map(function (r) { return row([[r.id, 'm'], r.reason]); }), 2, '');
    if (items) { badge('n-rules', rej.length + items.filter(function (r) { return r.rejected; }).length, 'warn'); }
  }

  function ruleOffButton(r) {
    const btn = el('button', 'Aus');
    btn.type = 'button';
    btn.addEventListener('click', function () {
      const name = r.name || r.id;
      if (!window.confirm('Regel „' + name + '“ ausschalten?\nEinschalten geht danach nur am PoPT-Rechner (Planer).')) {
        return;
      }
      act(r.guarded ? 'rule_off_guarded' : 'rule_off', r.id, r.fp, function (res) {
        say(res.off ? 'Regel „' + name + '“ ist aus.'
          : (res.why === 'changed' ? 'Die Regel hat sich inzwischen geändert – bitte noch einmal prüfen.'
            : 'Die Regel gibt es so nicht mehr.'));
        load();
      });
    });
    return btn;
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

  // ------------------------------------------------------------------ W1 (PRIO 100): views of the facade
  const UI_WAIT_S = 20;           // web/sys_bridge.py WAIT_MAX
  const UI_RETRY_MS = 10000;
  let uiViews = [];               // GET /api/ui/views: [{name, title, group, queries}]
  let uiName = '';
  let uiOffset = {};              // query name -> first row of the page shown
  let uiCursor = {};              // W2-5: query name -> the core's cursor of an archive view (older pages)
  let uiJobs = {};                // job id -> query name: a slow query, its rows come with job_done
  let uiSeq = 0;
  let uiVersions = {};
  let uiLoop = 0;                 // generation of the long poll: a new login or the logout ends the old one
  let uiBusy = false;
  let uiCalls = {};               // W2: job id -> form name: a save, its end comes with job_done
  let uiForm = null;              // W2: the form shown {form, version, fields}

  function uiView() { return uiViews.filter(function (v) { return v.name === uiName; })[0] || null; }
  function uiNav() {
    const nav = $('nav-ui');
    clear(nav);
    let group = '';
    uiViews.forEach(function (v) {
      if (v.group !== group) { group = v.group; nav.appendChild(el('h3', 'Fassade · ' + group)); }
      const b = el('button');
      b.type = 'button';
      b.appendChild(el('span', '▤', 'i'));
      b.appendChild(document.createTextNode(v.title));
      b.addEventListener('click', function () { uiName = v.name; uiOffset = {}; uiCursor = {}; show('ui'); });
      nav.appendChild(b);
    });
    nav.hidden = !uiViews.length;
  }
  function uiCard(name) {
    let card = document.querySelector('#ui-tables [data-q="' + name + '"]');
    if (!card) {
      card = el('div', null, 'card');
      card.setAttribute('data-q', name);
      $('ui-tables').appendChild(card);
    }
    return card;
  }
  function uiText(name, text) {
    const card = uiCard(name);
    if (card.getAttribute('data-k') === 'text:' + text) { return; }
    card.setAttribute('data-k', 'text:' + text);
    clear(card); card.appendChild(el('p', text, 'mute'));
  }
  function uiTable(name, t) {
    const card = uiCard(name);
    const key = JSON.stringify(t);           // the same rows as shown: nothing to do (no jump, no flicker)
    if (card.getAttribute('data-k') === key) { return; }
    card.setAttribute('data-k', key);
    clear(card);
    if (!t || !Array.isArray(t.cols) || !Array.isArray(t.rows)) { card.appendChild(el('p', NA, 'na')); return; }
    const wrap = el('div', null, 'scroll');
    const table = document.createElement('table');
    const head = document.createElement('tr');
    t.cols.forEach(function (c) { head.appendChild(el('th', c)); });
    // W2-3: row actions - per row its key and fingerprint from the bridge; the bridge reads the row again
    const acts = Array.isArray(t.acts) && Array.isArray(t.row_acts) && t.row_acts.length === t.rows.length ? t.acts : null;
    if (acts) { head.appendChild(el('th', 'Aktion')); }
    const thead = document.createElement('thead');
    thead.appendChild(head);
    const tbody = document.createElement('tbody');
    fill(tbody, t.rows.map(function (cells, i) {
      const tr = row(cells.map(function (c) { return String(c); }));
      if (acts) { tr.appendChild(rowActCell(name, t, acts, t.row_acts[i], cells)); }
      return tr;
    }), t.cols.length + (acts ? 1 : 0), 'keine Einträge');
    table.appendChild(thead); table.appendChild(tbody); wrap.appendChild(table); card.appendChild(wrap);
    const from = t.total ? t.offset + 1 : 0;
    const foot = el('p', from + '–' + (t.offset + t.rows.length) + ' von ' + t.total, 'mute small');
    if (t.offset > 0) {
      const back = el('button', 'zurück', 'link');
      back.type = 'button';
      back.addEventListener('click', function () { uiOffset[name] = Math.max(t.offset - (t.page || t.rows.length), 0); loadUi(); });
      foot.appendChild(back);
    }
    if (t.more) {
      const next = el('button', 'weiter', 'link');
      next.type = 'button';
      next.addEventListener('click', function () { uiOffset[name] = t.offset + t.rows.length; loadUi(); });
      foot.appendChild(next);
    }
    if (t.cursor && typeof t.cursor === 'object') {       // W2-5: older entries - the core's next page
      const older = el('button', 'ältere', 'link');
      older.type = 'button';
      older.addEventListener('click', function () {
        uiCursor[name] = { until: t.cursor.until, skip: t.cursor.skip }; uiOffset[name] = 0; loadUi();
      });
      foot.appendChild(older);
    }
    if (uiCursor[name]) {
      const newest = el('button', 'neueste', 'link');
      newest.type = 'button';
      newest.addEventListener('click', function () { delete uiCursor[name]; uiOffset[name] = 0; loadUi(); });
      foot.appendChild(newest);
    }
    card.appendChild(foot);
  }
  function rowActCell(name, t, acts, ra, cells) {
    const td = document.createElement('td');
    if (!ra || !ra.key || !Array.isArray(ra.acts)) { return td; }
    acts.forEach(function (a) {
      if (ra.acts.indexOf(a.id) < 0) { return; }
      const b = el('button', a.label, 'link');
      b.type = 'button';
      b.addEventListener('click', function () { rowSend(name, t, a, ra, cells); });
      td.appendChild(b);
    });
    return td;
  }
  function rowSend(name, t, a, ra, cells) {
    const what = Object.keys(ra.key).map(function (k) { return k + ' = ' + fieldText(ra.key[k]); }).join(', ');
    if (!window.confirm(a.label + ' (' + a.command + ')?\n\n' + what + '\n' + cells.slice(0, 4).join(' · '))) { return; }
    const send = function () {
      $('ui-msg').textContent = a.label + ': wird gesendet …';
      api('POST', '/api/ui/row', { query: name, act: a.id, key: ra.key, fp: ra.fp, offset: t.offset || 0 })
        .then(function (r) { rowAnswer(a, r, send); }).catch(offline);
    };
    send();
  }
  function rowAnswer(a, r, again) {
    const d = r.data || {};
    if (r.status === 200 && d.job_id !== undefined && d.job_id !== null) {
      uiCalls[String(d.job_id)] = 'row:' + a.label; $('ui-msg').textContent = a.label + ': gesendet, warte auf den Kern …';
      return;
    }
    if (r.status === 401) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
    if (r.status === 403 && d.error === 'StepUpRequired') {
      pending = again; pendingWay = '/api/ui/step_up';
      $('sudo').hidden = false; $('sudo-pw').value = ''; $('sudo-pw').focus();
      $('ui-msg').textContent = 'Bitte das Passwort noch einmal eingeben.'; return;
    }
    if (r.status === 403 && typeof d.error === 'number' && (!d.key || d.key === 'local')) {
      showLogin('Sitzung beendet – bitte neu anmelden.'); return;
    }
    const why = { changed: 'Die Zeile hat sich inzwischen geändert – neu geladen, bitte noch einmal prüfen.',
      target: 'Diese Zeile gibt es so nicht mehr – neu geladen.', rate: 'Zu viele Aktionen – bitte eine Minute warten.',
      role: 'Nicht für deine Rolle.', call: 'Nicht verfügbar (Schalter System-Web-Aktionen in der GUI).',
      body: 'Ungültige Eingabe.', row: 'Die Zeile ließ sich nicht neu lesen.' };
    $('ui-msg').textContent = a.label + ': ' + (why[d.key] || ('abgelehnt' + (d.msg ? ': ' + d.msg : ' (' + r.status + ')') + '.'));
    if (d.key === 'changed' || d.key === 'target') { loadUi(); }
  }
  // one answer of POST /api/ui/query: false when the session ended
  function uiAnswer(name, r) {
    const d = r.data || {};
    if (r.status === 401) { showLogin('Sitzung beendet – bitte neu anmelden.'); return false; }
    if (r.status === 200 && d.view) { uiTable(name, d.view); return true; }
    if (r.status === 200 && d.job_id !== undefined && d.job_id !== null) {
      uiJobs[String(d.job_id)] = name; uiText(name, 'wird geladen …'); return true;
    }
    if (r.status === 413) {         // P131: never dropped silently
      uiText(name, 'Antwort zu groß (' + Math.round((d.size || 0) / 1024) + ' KiB) – bitte blättern oder filtern.');
      return true;
    }
    // 403 of the web layer (a number: remote lock, csrf, session) ends the session; 403 of the facade (a class name)
    // is a question of rights for this one query
    if (r.status === 403 && typeof d.error === 'number' && d.key !== 'role') {
      showLogin('Sitzung beendet – bitte neu anmelden.'); return false;
    }
    if (r.status === 403) { uiText(name, 'Nicht für deine Rolle' + (d.msg ? ': ' + d.msg : '.')); return true; }
    if (r.status === 503) { uiText(name, 'Die Fassade ist für diese Anmeldung nicht verfügbar.'); return true; }
    uiText(name, NA + (d.msg ? ': ' + d.msg : ''));
    return true;
  }
  function loadUi(poll) {
    const view = uiView();
    if (!view) { $('ui-title').textContent = 'Fassade'; $('ui-msg').textContent = NA; return; }
    if (view.form) { if (poll !== true) { loadForm(view); } return; }   // W2: a form only on open and after a save
    if (view.cmds) { if (poll !== true) { loadCmds(view); } return; }   // W2-2: commands only on open, never in a beat
    if (uiBusy) { return; }
    uiBusy = true;
    $('ui-title').textContent = view.title;
    $('ui-msg').textContent = '';
    Array.prototype.slice.call($('ui-tables').children).forEach(function (c) {
      if (view.queries.indexOf(c.getAttribute('data-q')) < 0) { $('ui-tables').removeChild(c); }
    });
    Promise.all(view.queries.map(function (q) {
      const body = { name: q, offset: uiOffset[q] || 0 };
      if (uiCursor[q]) { body.args = uiCursor[q]; }
      return api('POST', '/api/ui/query', body, poll === true);
    })).then(function (res) {
      uiBusy = false;
      for (let i = 0; i < res.length; i += 1) { if (!uiAnswer(view.queries[i], res[i])) { return; } }
      $('ui-stamp').textContent = 'Stand ' + new Date().toLocaleTimeString();
      status('');
    }).catch(function () { uiBusy = false; offline(); });
  }
  function uiEvents(gen) {
    if (gen !== uiLoop) { return; }
    api('GET', '/api/ui/events?seq=' + uiSeq + '&wait=' + UI_WAIT_S, null, true).then(function (r) {
      if (gen !== uiLoop) { return; }
      if (r.status === 401) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
      if (r.status !== 200) { setTimeout(function () { uiEvents(gen); }, UI_RETRY_MS); return; }
      const d = r.data || {};
      uiSeq = typeof d.seq === 'number' ? d.seq : uiSeq;
      (Array.isArray(d.events) ? d.events : []).forEach(function (e) {
        const f = e && e.f;
        if (e && e.kind === 'job_done' && f && f.call === true && uiCalls[String(f.id)] !== undefined) {
          const form = uiCalls[String(f.id)];
          delete uiCalls[String(f.id)];
          if (form.indexOf('cmd:') === 0) { cmdDone(form.slice(4), f.ok === true, f.error, f.view); return; }
          if (form.indexOf('row:') === 0) {         // W2-3: a row action ended - say so, show the rows anew
            $('ui-msg').textContent = form.slice(4) + ': ' + (f.ok === true ? 'erledigt.' : 'fehlgeschlagen' + (f.error ? ': ' + f.error : '.'));
            if (current === 'ui') { loadUi(); }
            return;
          }
          formDone(form, f.ok === true, f.error);
          return;
        }
        if (!e || e.kind !== 'job_done' || !f || uiJobs[String(f.id)] === undefined) { return; }
        const name = uiJobs[String(f.id)];
        delete uiJobs[String(f.id)];
        if (current !== 'ui') { return; }
        if (f.ok && f.view) { uiTable(name, f.view); } else { uiText(name, NA + (f.error ? ': ' + f.error : '')); }
      });
      const versions = d.versions && typeof d.versions === 'object' ? d.versions : {};
      const view = uiView();
      const changed = view && view.queries.some(function (q) {
        return versions[q] !== undefined && versions[q] !== uiVersions[q];
      });
      uiVersions = versions;
      if (changed && current === 'ui' && !document.hidden) { loadUi(true); }
      if (d.ended) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
      setTimeout(function () { uiEvents(gen); }, 0);
    }).catch(function () { setTimeout(function () { uiEvents(gen); }, UI_RETRY_MS); });
  }
  function uiStart() {
    uiLoop += 1;
    uiViews = []; uiJobs = {}; uiSeq = 0; uiVersions = {};
    uiNav();
    const gen = uiLoop;
    api('GET', '/api/ui/views').then(function (r) {
      if (gen !== uiLoop || r.status !== 200 || !r.data.available) { return; }
      uiViews = Array.isArray(r.data.views) ? r.data.views : [];
      (Array.isArray(r.data.forms) ? r.data.forms : []).forEach(function (f) {    // W2: settings forms
        uiViews.push({ name: 'form:' + f.name, title: f.title, group: 'Einstellungen', queries: [], form: f.name });
      });
      (Array.isArray(r.data.command_areas) ? r.data.command_areas : []).forEach(function (a) {   // W2-1/2: commands
        if (!Array.isArray(a) || typeof a[0] !== 'string') { return; }
        uiViews.push({ name: 'cmd:' + a[0], title: a[0] + ' (' + a[1] + ')', group: 'Befehle', queries: [], cmds: a[0] });
      });
      uiNav();
      if (current === 'ui') { loadUi(); }
      uiEvents(gen);
    }).catch(function () { /* without the facade the old views stay */ });
  }
  function uiStop() { uiLoop += 1; uiViews = []; uiJobs = {}; uiCalls = {}; uiForm = null; uiNav(); clear($('ui-tables')); }

  // ------------------------------------------------------------------ W2 (PRIO 100): settings forms
  // fields from the config schema (server), values of the facade; a save sends only the changed fields. rule:
  // 'free' as the schema allows (W2-4: the core decides as for the remote GUI), 'fixed' shown only; the old
  // 'off' (a switch only off) and 'down' (a number only smaller) are still understood (the server checks again)
  function loadForm(view) {
    $('ui-title').textContent = 'Einstellungen: ' + view.title;
    $('ui-msg').textContent = '';
    clear($('ui-tables'));
    uiText('form', 'wird geladen …');
    api('GET', '/api/ui/form?form=' + encodeURIComponent(view.form)).then(function (r) {
      const d = r.data || {};
      if (r.status === 200 && Array.isArray(d.fields)) { uiForm = d; renderForm(d); return; }
      uiForm = null;
      uiAnswer('form', r);
    }).catch(offline);
  }
  function fieldText(v) {
    if (v === null || v === undefined || v === '') { return '–'; }
    if (typeof v === 'boolean') { return v ? 'an' : 'aus'; }
    if (typeof v === 'object') { return JSON.stringify(v); }
    return String(v);
  }
  function fieldInput(f) {
    if (f.rule === 'off' && f.type === 'bool') {
      const box = document.createElement('input');
      box.type = 'checkbox'; box.checked = f.value === true; box.disabled = f.value !== true;   // only off from here
      return box;
    }
    if (f.rule === 'down' && (f.type === 'int' || f.type === 'float') && typeof f.value === 'number') {
      const num = document.createElement('input');
      num.type = 'number'; num.value = String(f.value); num.max = String(f.value);
      if (Array.isArray(f.range)) { num.min = String(f.range[0]); }
      num.step = f.type === 'float' ? 'any' : '1';
      num.className = 'num';
      return num;
    }
    if (f.rule === 'free' && freeShown(f)) { return freeInput(f); }
    return null;
  }
  // W2-4 review: a field missing from the stored area (null), a bool not stored as true/false or a number stored
  // as text gets no input - an untouched input would else send a change (or refuse the whole form)
  function freeShown(f) {
    if (f.value === null || f.value === undefined) { return false; }
    if (f.type === 'bool') { return typeof f.value === 'boolean'; }
    if (f.type === 'int' || f.type === 'float') { return typeof f.value === 'number'; }
    if (Array.isArray(f.choices) && f.choices.length) {
      return f.choices.some(function (c) { return JSON.stringify(c[0]) === JSON.stringify(f.value); });
    }
    return true;
  }
  // W2-4: an input for every type of the schema; the value comes back by the field's type (fieldValue)
  function freeInput(f) {
    let input;
    if (f.type === 'bool') {
      input = document.createElement('input');
      input.type = 'checkbox'; input.checked = f.value === true;
      return input;
    }
    if (Array.isArray(f.choices) && f.choices.length) {
      input = document.createElement('select');
      f.choices.forEach(function (c) {
        const o = el('option', String(c[1] !== undefined && c[1] !== '' ? c[1] : c[0])); o.value = JSON.stringify(c[0]);
        input.appendChild(o);
      });
      input.value = JSON.stringify(f.value);
      return input;
    }
    if (f.type === 'list' || (f.value !== null && typeof f.value === 'object')) {
      input = document.createElement('textarea');
      input.rows = 2; input.maxLength = 8000; input.placeholder = 'JSON';
      input.value = f.value === null || f.value === undefined ? '' : JSON.stringify(f.value);
      return input;
    }
    input = document.createElement('input');
    if (f.type === 'int' || f.type === 'float') {
      input.type = 'number'; input.className = 'num'; input.step = f.type === 'float' ? 'any' : '1';
      if (Array.isArray(f.range)) { input.min = String(f.range[0]); input.max = String(f.range[1]); }
    } else {
      input.type = 'text'; input.maxLength = 2000;
    }
    input.value = f.value === null || f.value === undefined ? '' : String(f.value);
    return input;
  }
  function fieldValue(f, input) {
    if (input.type === 'checkbox') { return input.checked; }
    if (input.tagName === 'SELECT') {
      try { return JSON.parse(input.value); } catch (ex) { return f.value; }    // no choice: unchanged
    }
    if (input.tagName === 'TEXTAREA') {
      if (input.value === '') { return f.value; }
      try { return JSON.parse(input.value); } catch (ex) { return input.value; }   // the server refuses it (400)
    }
    if (f.type === 'int' || f.type === 'float') {
      const n = Number(input.value);
      return input.value === '' || isNaN(n) ? input.value : n;
    }
    return input.value;
  }
  function renderForm(d) {
    clear($('ui-tables'));
    const card = uiCard('form');
    card.setAttribute('data-k', 'form');
    const table = document.createElement('table');
    table.className = 'form';
    const inputs = [];
    let group = '';
    d.fields.forEach(function (f) {
      if (f.group !== group) {
        group = f.group;
        const h = document.createElement('tr');
        const th = el('th', f.group_label || f.group); th.colSpan = 2; h.appendChild(th); table.appendChild(h);
      }
      const tr = document.createElement('tr');
      const label = el('td', f.label + (f.unit ? ' (' + f.unit + ')' : ''));
      if (f.help) { label.title = f.help; }
      tr.appendChild(label);
      const cell = document.createElement('td');
      const input = d.writable ? fieldInput(f) : null;
      if (input) { input.setAttribute('aria-label', f.label); cell.appendChild(input); inputs.push([f, input]); }
      else {
        cell.appendChild(el('span', f.redacted ? '*** (geschwärzt)' : fieldText(f.value), 'mute'));
        if (f.system && !f.redacted) { cell.appendChild(el('span', ' – nur mit „Shell, Rechner und Dateien fern erlauben“', 'mute')); }
      }
      tr.appendChild(cell);
      table.appendChild(tr);
    });
    const wrap = el('div', null, 'scroll');
    wrap.appendChild(table);
    card.appendChild(wrap);
    if (!d.writable) {
      card.appendChild(el('p', 'Nur lesen: Speichern geht nur für admin mit eingeschalteten System-Web-Aktionen.', 'mute'));
      return;
    }
    card.appendChild(el('p', 'Der Kern prüft jede Änderung wie bei der Fern-GUI: manche Felder gehen nur am PoPT-Rechner, ' +
      'Programme und Dateien nur mit dem Schalter „Shell, Rechner und Dateien fern erlauben“, heikle Felder fragen das ' +
      'Passwort noch einmal. Geheimnisse und geschwärzte Werte bleiben hier unverändert.', 'mute'));
    const save = el('button', 'Speichern');
    save.type = 'button';
    save.addEventListener('click', function () { formSave(d, inputs); });
    card.appendChild(save);
  }
  function formSave(d, inputs) {
    const changes = {};
    const lines = [];
    let restart = false;
    inputs.forEach(function (p) {
      const v = fieldValue(p[0], p[1]);
      if (v === p[0].value || (typeof v === 'object' && JSON.stringify(v) === JSON.stringify(p[0].value))) { return; }
      changes[p[0].path] = v;
      lines.push(p[0].label + ': ' + fieldText(p[0].value) + ' → ' + fieldText(v));
      restart = restart || p[0].restart;
    });
    if (!lines.length) { $('ui-msg').textContent = 'Nichts geändert.'; return; }
    const ask = 'Einstellungen „' + d.title + '“ ändern?\n\n' + lines.join('\n') +
      (restart ? '\n\nWirksam erst nach dem Neustart des Listeners.' : '');
    if (!window.confirm(ask)) { return; }
    const send = function () {
      $('ui-msg').textContent = 'Wird gespeichert …';
      api('POST', '/api/ui/form', { form: d.form, version: d.version, changes: changes }).then(function (r) {
        formAnswer(d, r, send);
      }).catch(offline);
    };
    send();
  }
  function formAnswer(d, r, again) {
    const a = r.data || {};
    if (r.status === 200 && a.unchanged) { $('ui-msg').textContent = 'Nichts geändert.'; return; }
    if (r.status === 200 && a.job_id !== undefined && a.job_id !== null) {
      uiCalls[String(a.job_id)] = d.form; $('ui-msg').textContent = 'Gesendet, warte auf den Kern …'; return;
    }
    if (r.status === 401) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
    if (r.status === 403 && a.error === 'StepUpRequired') {
      pending = again; pendingWay = '/api/ui/step_up';
      $('sudo').hidden = false; $('sudo-pw').value = ''; $('sudo-pw').focus();
      $('ui-msg').textContent = 'Bitte das Passwort noch einmal eingeben.'; return;
    }
    if (r.status === 403 && typeof a.error === 'number' && (!a.key || a.key === 'local')) {
      showLogin('Sitzung beendet – bitte neu anmelden.'); return;
    }
    const why = { changed: 'Inzwischen anders gespeichert – das Formular ist neu geladen, bitte noch einmal.',
      rule: 'Dieses Feld geht von hier nicht so' + (a.path ? ' (' + a.path + ')' : '') + '.',
      value: 'Ungültiger Wert' + (a.path ? ' (' + a.path + ')' : '') + '.', rate: 'Zu viele Aktionen – bitte eine Minute warten.',
      role: 'Nur für admin.', act: 'Abgelehnt.', call: 'Speichern ist aus (Schalter System-Web-Aktionen in der GUI).' };
    $('ui-msg').textContent = why[a.key] || ('Abgelehnt' + (a.msg ? ': ' + a.msg : ' (' + r.status + ')') + '.');
    if (a.key === 'changed') { const v = uiView(); if (v && v.form) { loadForm(v); } }
  }
  function formDone(form, ok, error) {
    const v = uiView();
    if (!v || v.form !== form || current !== 'ui') { return; }
    if (ok) { loadForm(v); $('ui-msg').textContent = 'Gespeichert.'; return; }
    $('ui-msg').textContent = 'Nicht gespeichert' + (error ? ': ' + error : '.');
  }

  // ------------------------------------------------------------------ W2-2 (PRIO 100): commands of an area
  // the forms come from the facade's argument check (GET /api/ui/commands); a command goes only on a click, after
  // the question; the step-up only when the core asks for it. A secret field is never shown in the question and
  // is cleared after the send. The core decides (role, remote system switch, step-up) and writes its audit.
  function loadCmds(view) {
    $('ui-title').textContent = 'Befehle: ' + view.cmds;
    $('ui-msg').textContent = '';
    clear($('ui-tables'));
    uiText('cmds', 'wird geladen …');
    api('GET', '/api/ui/commands?area=' + encodeURIComponent(view.cmds)).then(function (r) {
      const d = r.data || {};
      if (r.status === 200 && Array.isArray(d.commands)) { renderCmds(d.commands); return; }
      uiAnswer('cmds', r);
    }).catch(offline);
  }
  function cmdInput(a) {
    let input;
    if (Array.isArray(a.choices) && a.choices.length) {
      input = document.createElement('select');
      if (!a.required) { const o = el('option', '–'); o.value = ''; input.appendChild(o); }
      a.choices.forEach(function (c) {
        const o = el('option', String(c)); o.value = JSON.stringify(c); input.appendChild(o);
      });
      if (a.default !== null && a.default !== undefined) { input.value = JSON.stringify(a.default); }
      return input;
    }
    if (a.type === 'bool') {
      input = document.createElement('input');
      input.type = 'checkbox'; input.checked = a.default === true;
      return input;
    }
    if (a.type === 'json') {
      input = document.createElement('textarea');
      input.rows = 2; input.maxLength = 8000; input.placeholder = 'JSON';
      if (a.default !== null && a.default !== undefined) { input.value = JSON.stringify(a.default); }
      return input;
    }
    input = document.createElement('input');
    input.type = a.secret ? 'password' : (a.type === 'int' || a.type === 'float' ? 'number' : 'text');
    if (a.secret) { input.autocomplete = 'off'; }
    if (input.type === 'number') { input.step = a.type === 'float' ? 'any' : '1'; input.className = 'num'; }
    input.maxLength = 2000;
    if (!a.secret && a.default !== null && a.default !== undefined && a.default !== '') { input.value = String(a.default); }
    return input;
  }
  // [ok, value]: an empty optional field is left out (the core takes its default)
  function cmdValue(a, input) {
    if (input.tagName === 'SELECT') {
      if (input.value === '') { return [!a.required, undefined]; }
      return [true, JSON.parse(input.value)];
    }
    if (input.type === 'checkbox') { return [true, input.checked]; }
    if (input.value === '') { return [!a.required, undefined]; }
    if (a.type === 'int' || a.type === 'float') {
      const n = Number(input.value);
      return [!isNaN(n) && (a.type === 'float' || Math.floor(n) === n), n];
    }
    if (a.type === 'json') {
      try { return [true, JSON.parse(input.value)]; } catch (ex) { return [false, undefined]; }
    }
    return [true, input.value];
  }
  function renderCmds(list) {
    clear($('ui-tables'));
    if (!list.length) { uiText('cmds', 'Keine Befehle für deine Rolle (oder System-Web-Aktionen aus).'); return; }
    list.forEach(function (c) {
      const card = uiCard('cmd:' + c.name);
      card.setAttribute('data-k', 'cmd');
      card.appendChild(el('h3', c.name));
      if (c.doc) { card.appendChild(el('p', c.doc, 'mute small')); }
      if (c.remote_system) { card.appendChild(el('p', 'Braucht am PoPT-Rechner den Schalter „Shell, Rechner und Dateien fern erlauben“.', 'warn small')); }
      const table = document.createElement('table');
      table.className = 'form';
      const inputs = [];
      c.args.forEach(function (a) {
        const tr = document.createElement('tr');
        tr.appendChild(el('td', a.name + (a.required ? ' *' : '')));
        const cell = document.createElement('td');
        const input = cmdInput(a);
        input.setAttribute('aria-label', c.name + ' ' + a.name);
        cell.appendChild(input); tr.appendChild(cell); table.appendChild(tr);
        inputs.push([a, input]);
      });
      if (inputs.length) { card.appendChild(table); }
      const go = el('button', 'Ausführen');
      go.type = 'button';
      go.addEventListener('click', function () { cmdSend(c, inputs); });
      card.appendChild(go);
      card.appendChild(el('p', '', 'mute small cmd-res'));
    });
  }
  function cmdSay(name, text) {
    const card = document.querySelector('#ui-tables [data-q="cmd:' + name + '"]');
    const p = card && card.querySelector('.cmd-res');
    if (p) { p.textContent = text; }
    $('ui-msg').textContent = name + ': ' + text;
  }
  function cmdSend(c, inputs) {
    const args = {};
    const lines = [];
    for (let i = 0; i < inputs.length; i += 1) {
      const a = inputs[i][0];
      const got = cmdValue(a, inputs[i][1]);
      if (!got[0]) { cmdSay(c.name, 'Ungültig oder fehlt: ' + a.name); return; }
      if (got[1] === undefined) { continue; }
      args[a.name] = got[1];
      lines.push(a.name + ' = ' + (a.secret ? '***' : fieldText(got[1])));
    }
    const ask = 'Befehl ' + c.name + ' senden?' + (lines.length ? '\n\n' + lines.join('\n') : '');
    if (!window.confirm(ask)) { return; }
    inputs.forEach(function (p) { if (p[0].secret) { p[1].value = ''; } });
    const send = function () {
      cmdSay(c.name, 'Wird gesendet …');
      api('POST', '/api/ui/call', { name: c.name, args: args }).then(function (r) { cmdAnswer(c, r, send); }).catch(offline);
    };
    send();
  }
  function cmdAnswer(c, r, again) {
    const a = r.data || {};
    if (r.status === 200 && a.job_id !== undefined && a.job_id !== null) {
      uiCalls[String(a.job_id)] = 'cmd:' + c.name; cmdSay(c.name, 'Gesendet, warte auf den Kern …'); return;
    }
    if (r.status === 401) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
    if (r.status === 403 && a.error === 'StepUpRequired') {
      pending = again; pendingWay = '/api/ui/step_up';
      $('sudo').hidden = false; $('sudo-pw').value = ''; $('sudo-pw').focus();
      cmdSay(c.name, 'Bitte das Passwort noch einmal eingeben.'); return;
    }
    if (r.status === 403 && typeof a.error === 'number' && (!a.key || a.key === 'local')) {
      showLogin('Sitzung beendet – bitte neu anmelden.'); return;
    }
    const why = { rate: 'Zu viele Aktionen – bitte eine Minute warten.', role: 'Nicht für deine Rolle.',
      act: 'Abgelehnt.', call: 'Nicht verfügbar (Schalter System-Web-Aktionen in der GUI).', body: 'Ungültige Eingabe.' };
    cmdSay(c.name, why[a.key] || ('Abgelehnt' + (a.msg ? ': ' + a.msg : ' (' + r.status + ')') + '.'));
  }
  function cmdDone(name, ok, error, view) {
    if (current !== 'ui' || !uiView() || uiView().cmds !== name.split('.')[0]) { return; }
    cmdSay(name, ok ? 'Erledigt.' : 'Fehlgeschlagen' + (error ? ': ' + error : '.'));
    if (ok && view) { uiTable('cmd-res:' + name, view); }
  }

  const RENDER = { overview: renderOverview, ports: renderPorts, conns: renderConns, mh: renderMh, bbs: renderBbs,
    accounts: renderAccounts, security: renderSecurity, rules: renderRules, rights: renderRights, log: renderLog };
  // what one view needs (the overview also fills its mini lists)
  const NEEDS = { overview: ['overview', 'ports', 'conns'], ports: ['ports'], conns: ['conns'], mh: ['mh'], bbs: ['bbs'],
    accounts: ['accounts'], security: ['security'], rules: ['rules'], rights: ['rights'], log: ['log'] };
  function path(s) { return s === 'bbs' ? bbsPath() : '/api/' + s; }

  function load(poll) {
    if (current === 'ui') { loadUi(poll); return; }       // W1: the facade view asks by itself
    if (busy) { if (poll !== true) { again = true; } return; }
    busy = true;
    again = false;
    const want = NEEDS[current];
    Promise.all(want.map(function (s) { return api('GET', path(s), null, poll === true); })).then(function (res) {
      busy = false;
      // 403 'role': this section is not for the role of the session - no reason to end it (R43 rights, BBS)
      const denied = function (r) { return r.status === 403 && r.data && r.data.key === 'role'; };
      if (res.some(function (r) { return r.status === 401 || (r.status === 403 && !denied(r)); })) { showLogin('Sitzung beendet – bitte neu anmelden.'); return; }
      res.forEach(function (r, i) {
        cache[want[i]] = r.status === 200 ? r.data : (denied(r) ? { denied: true } : null);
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
    if (v !== current) {                    // a waiting action and the last result belong to their view
      sudoOff();
      ['ban-msg', 'wait-msg', 'rule-msg', 'acc-msg'].forEach(function (id) { $(id).textContent = ''; });
    }
    current = v;
    document.querySelectorAll('[data-view]').forEach(function (s) { s.hidden = s.getAttribute('data-view') !== v; });
    document.querySelectorAll('#side nav button[data-v]').forEach(function (b) {
      if (b.getAttribute('data-v') === v) { b.setAttribute('aria-current', 'page'); } else { b.removeAttribute('aria-current'); }
    });
    menu(false);
    if (v !== 'ui' && cache[v] !== undefined) { RENDER[v](cache[v]); }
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
  function plainNet() {
    // PRIO 100 W3-2: plain http to an address outside loopback (web.sys.net home or public, no TLS)
    var h = String(location.hostname || '').replace(/^\[|\]$/g, '').toLowerCase();
    var loop = h === 'localhost' || h === '::1' || /^127\./.test(h);
    return location.protocol === 'http:' && !loop;
  }
  function showLogin(text) {
    if (timer) { clearTimeout(timer); timer = null; }
    uiStop();
    Object.keys(cache).forEach(function (k) { delete cache[k]; });
    shellOn(false);
    $('pw-short').hidden = true;
    $('plain-warn').hidden = !plainNet();   // W3-2: the login warning outside loopback without TLS
    sudoOff();                     // the form sits outside the shell: hide it with the shell
    $('who').textContent = ''; $('role').textContent = '';
    status(text || '');
    api('GET', '/api/session').then(function (s) { csrf = s.data.csrf || csrf; }).catch(function () { /* next login asks again */ });
  }
  function showApp(user, role) {
    shellOn(true);
    actions = [];
    sel = {};
    selMsg = '';
    $('mode-note').textContent = 'Nur lesen.';
    api('GET', '/api/me').then(function (m) {               // stage B: which actions this role may use now
      actions = m.status === 200 && Array.isArray(m.data.actions) ? m.data.actions : [];
      $('mode-note').textContent = actions.length ? 'Aktionen eingeschaltet (mit Rückfrage und Audit).' : 'Nur lesen.';
      if (current === 'bbs' && cache.bbs !== undefined) { renderBbs(cache.bbs); }
    }).catch(function () { actions = []; });
    $('who').textContent = user;
    $('role').textContent = role ? 'Rolle: ' + role : '';
    $('nav-rights').hidden = role !== 'admin';           // the server answers 403 'role' to anyone else anyway
    if (current === 'rights' && role !== 'admin') { current = 'overview'; }
    if (current === 'ui') { current = 'overview'; }
    uiStart();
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
        $('pw-short').hidden = r.data.pw_short !== true;     // an admin password set before the 12-character rule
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
  tabs('bbs-tabs', function (f) {
    bbsPart = f; bbsBefore = null; bbsNext = null; sel = {}; selMsg = ''; sudoOff();
    delete cache.bbs;
    $('bbs-read').hidden = true;
    renderBbs(undefined);
    load();
  });
  $('bbs-more').addEventListener('click', function () { if (bbsNext) { bbsBefore = bbsNext; load(); } });
  $('bbs-q').addEventListener('input', function () { if (cache.bbs) { renderBbs(cache.bbs); } });
  $('bbs-read-close').addEventListener('click', function () { $('bbs-read').hidden = true; });
  $('rights-q').addEventListener('input', function () { renderRights(cache.rights); });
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
