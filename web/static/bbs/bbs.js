// PoPT BBS-Web (W1: login, read mailbox and bulletins; W2: account by radio confirmation, password change).
// Every text from the server came over radio and is hostile: it only goes into the page via textContent.
'use strict';
(function () {
  const $ = function (id) { return document.getElementById(id); };
  let csrf = '';
  let box = 'P';
  let next = null;
  let pollTimer = null;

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
  const PANES = ['login', 'register', 'code', 'pwform', 'app', 'conv', 'map'];
  function only(id) { PANES.forEach(function (p) { $(p).hidden = p !== id; }); }

  function showLogin() {
    only('login'); $('nav').hidden = true; $('logout').hidden = true; $('pwbtn').hidden = true;
    $('who').textContent = '';
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    convStop('');
    $('tab-C').hidden = true;
    $('tab-M').hidden = true;
    if (window.PoptMap) { window.PoptMap.hide(); }
  }

  function showApp(user, state) {
    only('app'); $('nav').hidden = false; $('logout').hidden = false; $('pwbtn').hidden = false;
    $('who').textContent = user + (state === 'limited' ? ' (nur lesen, Freigabe steht aus)' : '');
    selectBox('P');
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

  $('pwbtn').addEventListener('click', function () { only('pwform'); status(''); $('pw-old').focus(); });
  $('pw-back').addEventListener('click', function () { status(''); only('app'); });
  $('pwform').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if ($('pw-new').value !== $('pw-new2').value) { status('Die beiden neuen Passwörter sind verschieden.'); return; }
    status('Einen Moment …');
    api('POST', '/api/password', { old: $('pw-old').value, new: $('pw-new').value }).then(function (r) {
      $('pw-old').value = ''; $('pw-new').value = ''; $('pw-new2').value = '';
      if (r.status === 200) {
        csrf = r.data.csrf || csrf;
        status('Passwort geändert.');
        only('app');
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

  // ------------------------------------------------------------------ lists
  function refreshCount() {
    api('GET', '/api/newcount').then(function (r) {
      if (r.status === 401) { showLogin(); return; }
      $('newcount').textContent = r.data.new ? '(' + r.data.new + ' neu)' : '';
    });
  }

  function selectBox(which) {
    ['P', 'B', 'O', 'C', 'M'].forEach(function (b) {
      if (b === which) { $('tab-' + b).setAttribute('aria-current', 'page'); } else { $('tab-' + b).removeAttribute('aria-current'); }
    });
    if (window.PoptMap && which !== 'M') { window.PoptMap.hide(); }
    if (which === 'C') { only('conv'); return; }
    if (which === 'M') { only('map'); window.PoptMap.show(api); return; }
    box = which;
    only('app');
    $('filter').hidden = which !== 'B';
    if (which === 'B') { loadRubrics(); }
    closeReader();
    load(true);
  }

  function loadRubrics() {
    api('GET', '/api/rubrics').then(function (r) {
      const sel = $('rubric');
      const keep = sel.value;
      while (sel.options.length > 1) { sel.remove(1); }
      (r.data.rubrics || []).forEach(function (x) {
        const o = el('option', x.rubric + ' (' + x.count + ')');
        o.value = x.rubric;
        sel.appendChild(o);
      });
      sel.value = keep;
    });
  }

  function load(reset) {
    const body = $('list').tBodies[0];
    if (reset) { clear(body); next = null; }
    let path;
    if (box === 'O') {
      path = '/api/outbox' + (next ? '?before=' + encodeURIComponent(next) : '');
    } else {
      const p = new URLSearchParams({ box: box });
      if (next) { p.set('before', next); }
      if (box === 'B') {
        if ($('rubric').value) { p.set('rubric', $('rubric').value); }
        if ($('q').value.trim()) { p.set('q', $('q').value.trim()); }
      }
      path = '/api/mail?' + p.toString();
    }
    api('GET', path).then(function (r) {
      if (r.status === 401) { showLogin(); return; }
      if (r.status !== 200) { status('Liste nicht verfügbar.'); return; }
      status('');
      (r.data.items || []).forEach(function (m) { body.appendChild(row(m)); });
      next = r.data.next;
      $('more').hidden = !next;
      $('empty').hidden = body.rows.length > 0;
    });
  }

  function row(m) {
    const tr = el('tr', null, m.new ? 'new' : '');
    tr.tabIndex = 0;
    tr.appendChild(el('td', m.mid, 'mid'));
    tr.appendChild(el('td', box === 'O' ? m.to : m.from, 'from'));
    const subj = el('td', m.subject || '(ohne Betreff)', 'subj');
    if (box === 'O') { subj.appendChild(el('div', stateText(m.state), 'mute')); }
    tr.appendChild(subj);
    if (box !== 'O') {
      tr.addEventListener('click', function () { openMail(m.mid); });
      tr.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { openMail(m.mid); } });
    }
    return tr;
  }

  function stateText(s) {
    return { waiting: 'wartet auf Weiterleitung', forwarded: 'weitergeleitet', problem: 'Problem bei der Weiterleitung' }[s] || '';
  }

  // ------------------------------------------------------------------ reader
  function openMail(mid) {
    api('GET', '/api/read?box=' + box + '&mid=' + encodeURIComponent(mid)).then(function (r) {
      if (r.status !== 200) { status('Nachricht nicht verfügbar.'); return; }
      const m = r.data;
      const head = $('head');
      clear(head);
      [['Von', m.from + (m.from_bbs ? '@' + m.from_bbs : '')], ['An', m.to + (m.to_bbs ? '@' + m.to_bbs : '')],
       ['Datum', m.time], ['Betreff', m.subject], ['Nr.', m.mid]].forEach(function (pair) {
        head.appendChild(el('dt', pair[0]));
        head.appendChild(el('dd', pair[1]));
      });
      $('rheader').textContent = m.header || '';
      $('text').textContent = m.text || '';
      $('reader').hidden = false;
      $('app').classList.add('reading');
    });
  }

  function closeReader() { $('reader').hidden = true; $('app').classList.remove('reading'); }

  function toggle(btn, fn) {
    const on = btn.getAttribute('aria-pressed') !== 'true';
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    fn(on);
  }

  $('nav').addEventListener('click', function (ev) {
    const b = ev.target.closest('button[data-box]');
    if (b) { selectBox(b.getAttribute('data-box')); }
  });
  $('more').addEventListener('click', function () { load(false); });
  $('filter').addEventListener('submit', function (ev) { ev.preventDefault(); load(true); });
  $('rubric').addEventListener('change', function () { load(true); });
  $('back').addEventListener('click', closeReader);
  $('wrap').addEventListener('click', function () { toggle($('wrap'), function (on) { $('text').classList.toggle('wrap', on); }); });
  $('rlines').addEventListener('click', function () { toggle($('rlines'), function (on) { $('rheader').hidden = !on; }); });
  $('text').classList.add('wrap');

  function showIcons() {
    if (!ICONS) { return; }
    const alt = { P: 'Eingang', B: 'Bulletins', O: 'Gesendet' };
    ['P', 'B', 'O'].forEach(function (b) {
      if (!ICONS[b]) { return; }
      const img = document.createElement('img');
      img.src = ICONS[b];
      img.alt = alt[b];
      img.className = 'tab-icon';
      img.width = 32;
      img.height = 16;
      $('tab-' + b).prepend(img);
    });
    if (ICONS.credit) {
      $('credits').textContent = ICONS.credit;
      $('credits').hidden = false;
    }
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
  start();
}());
