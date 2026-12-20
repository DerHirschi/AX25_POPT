// PoPT BBS-Web (W1: login, read mailbox and bulletins).
// Every text from the server came over radio and is hostile: it only goes into the page via textContent.
'use strict';
(function () {
  const $ = function (id) { return document.getElementById(id); };
  let csrf = '';
  let box = 'P';
  let next = null;
  let pollTimer = null;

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
  function showLogin() {
    $('login').hidden = false; $('app').hidden = true; $('nav').hidden = true; $('logout').hidden = true;
    $('who').textContent = '';
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  function showApp(user, state) {
    $('login').hidden = true; $('app').hidden = false; $('nav').hidden = false; $('logout').hidden = false;
    $('who').textContent = user + (state === 'limited' ? ' (nur lesen, Freigabe steht aus)' : '');
    selectBox('P');
    refreshCount();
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

  // ------------------------------------------------------------------ lists
  function refreshCount() {
    api('GET', '/api/newcount').then(function (r) {
      if (r.status === 401) { showLogin(); return; }
      $('newcount').textContent = r.data.new ? '(' + r.data.new + ' neu)' : '';
    });
  }

  function selectBox(which) {
    box = which;
    ['P', 'B', 'O'].forEach(function (b) {
      if (b === which) { $('tab-' + b).setAttribute('aria-current', 'page'); } else { $('tab-' + b).removeAttribute('aria-current'); }
    });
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

  start();
}());
