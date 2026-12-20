// PoPT System-Web (W0 placeholder). Data only via textContent, never as HTML.
'use strict';
(function () {
  const state = document.getElementById('state');
  const msg = document.getElementById('msg');
  fetch('/api/health', { credentials: 'same-origin', cache: 'no-store' })
    .then(function (r) { return r.json(); })
    .then(function (d) { state.textContent = d.ok ? 'online' : 'offline'; msg.textContent = 'System-Web folgt nach C2 (W4).'; })
    .catch(function () { state.textContent = 'offline'; });
}());
