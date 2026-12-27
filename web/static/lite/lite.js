'use strict';
// PoPT BBS over the NET/ROM IP (PRIO 105): the slim page. Data only by textContent, never as HTML.
(function () {
  var csrf = '', box = 'P', next = null, me = null;
  function $(id) { return document.getElementById(id); }
  function show(id, on) { $(id).hidden = !on; }
  function say(text) { $('msg').textContent = text || ''; }
  var ERR = {401: 'Anmeldung fehlgeschlagen.', 403: 'Sitzung abgelaufen, bitte neu laden.',
    429: 'Zu viele Anfragen, bitte warten.', 503: 'Die Mailbox ist gerade nicht da.'};
  function api(method, path, body) {
    var opt = {method: method, credentials: 'same-origin', headers: {}};
    if (method !== 'GET') { opt.headers['X-CSRF'] = csrf; }
    if (body) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    return fetch(path, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) { var e = new Error(ERR[r.status] || ('Fehler ' + r.status)); e.status = r.status; throw e; }
        return d;
      });
    });
  }
  function fail(e) { say(e.message); if (e.status === 401) { start(); } }
  function start() {
    api('GET', '/api/session').then(function (d) {
      csrf = d.csrf || '';
      if (d.user) { return enter(); }
      show('app', false); show('login', true);
    }).catch(fail);
  }
  function enter() {
    return api('GET', '/api/me').then(function (d) {
      me = d; show('login', false); show('app', true);
      $('who').textContent = d.user + ' ';
      show('bw', !!(d.mail && d.mail.send));
      list('P', null);
    }).catch(fail);
  }
  function list(b, before) {
    box = b; show('read', false); show('write', false); say('Lade …');
    var q = '/api/mail?box=' + b + (before ? '&before=' + before : '');
    api('GET', q).then(function (d) {
      var ul = $('list');
      if (!before) { ul.textContent = ''; }
      (d.items || []).forEach(function (m) {
        var li = document.createElement('li'), bt = document.createElement('button');
        bt.type = 'button';
        bt.textContent = (m.time || '') + '  ' + (b === 'P' ? m.from : m.to) + '  ' + (m.subject || '');
        if (m['new']) { bt.textContent = '* ' + bt.textContent; }
        bt.onclick = function () { read(m.mid); };
        li.appendChild(bt); ul.appendChild(li);
      });
      next = d.next; show('more', !!next);
      say((d.items || []).length ? '' : 'Keine Nachrichten.');
    }).catch(fail);
  }
  function read(mid) {
    say('Lade …');
    api('GET', '/api/read?box=' + box + '&mid=' + mid).then(function (m) {
      $('subj').textContent = m.subject || '';
      $('meta').textContent = 'Von ' + m.from + (m.from_bbs ? ' @' + m.from_bbs : '') + ' an ' + m.to +
        (m.to_bbs ? ' @' + m.to_bbs : '') + ', ' + (m.time || '');
      $('text').textContent = m.text || '';
      show('read', true); say('');
    }).catch(fail);
  }
  function token() {
    var a = new Uint8Array(18), s = '';
    crypto.getRandomValues(a);
    a.forEach(function (x) { s += 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'[x & 63]; });
    return s;
  }
  $('login').onsubmit = function (ev) {
    ev.preventDefault(); say('Anmelden …');
    api('POST', '/api/login', {call: $('call').value.trim().toUpperCase(), password: $('pw').value})
      .then(function (d) { $('pw').value = ''; csrf = d.csrf || csrf; say(''); return enter(); })
      .catch(function (e) { $('pw').value = ''; say(e.message); });
  };
  $('bp').onclick = function () { list('P', null); };
  $('bb').onclick = function () { list('B', null); };
  $('more').onclick = function () { list(box, next); };
  $('bw').onclick = function () { show('read', false); show('write', true); $('write').dataset.t = token(); };
  $('bo').onclick = function () {
    api('POST', '/api/logout', {}).then(function () { say('Abgemeldet.'); start(); }).catch(fail);
  };
  $('write').onsubmit = function (ev) {
    ev.preventDefault(); say('Sende …');
    api('POST', '/api/mail/send', {typ: $('bul').checked ? 'B' : 'P', to: $('to').value.trim().toUpperCase(),
      at: $('at').value.trim().toUpperCase(), subject: $('sub').value, text: $('body').value,
      token: $('write').dataset.t})
      .then(function () { say('Gesendet.'); $('body').value = ''; $('sub').value = ''; show('write', false); })
      .catch(fail);
  };
  start();
}());
