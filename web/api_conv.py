"""
Converse over the BBS web page (PRIO 42, scaffold): HTTP endpoints over web/conv_hub.py.

Sketch: DEV-Web/berichte/SKIZZE_CONVERSE_WEB.md. Only installed when the BBS area has the switch 'converse'
on (DEV-Config, default off) - not wired into web/service.py yet.

    POST /api/conv/join   {channel}     -> {ok} | 403 denied | 409 twice/refused | 503 off/full
    POST /api/conv/say    {line}        -> {ok} | 409 not joined | 410 gone | 429 too fast
    GET  /api/conv/poll?after=n         -> {lines: [[n, text]], next, gone}   (waits up to POLL_WAIT)
    POST /api/conv/leave                -> {ok}

All under the BBS user role; POST with the CSRF header like every other POST (server). handle = random id of
the web session (never the cookie or its hash). say/poll/leave without join: 409. Every say/poll rechecks
account, block list and security allow of the IP (SECURITY>WEB-6).
The web session ending (logout, expiry, password change, drop_user) takes the member out of the converse
within a second (listener tick -> hub.reap); stopping the listener lets everybody leave.
"""
import secrets
import threading
import time

from web.api_bbs import _int, _query
from web.app import error_response, json_response
from web.conv_hub import (JOIN_DENIED, JOIN_FULL, JOIN_OFF, JOIN_OK, JOIN_REFUSED, JOIN_TWICE, LINE_MAX, ConvHub,
                           clean_input)

ROLE_BBS_USER = 'bbs_user'
SAY_PER_SEC = 5                 # converse lines per second and web session (not requests: one POST may carry lines)
SAY_LINES = 3                   # lines of one say request; more -> 400 conv_lines, nothing is sent

_JOIN_STATUS = {JOIN_OFF: 503, JOIN_FULL: 503, JOIN_DENIED: 403, JOIN_TWICE: 409, JOIN_REFUSED: 409}


class ConvApi:
    def __init__(self, listener, hub: ConvHub, clock=time.monotonic):
        self.listener = listener
        self.hub = hub
        self._clock = clock
        self._said = {}             # handle -> [second, count]
        self._lock = threading.Lock()
        cfg = getattr(listener, 'cfg', None) or {}
        hub.set_wait_limits(cfg.get('max_conn', 16), cfg.get('max_conn_ip', 4))    # W-H11
        app = listener.app
        app.route('POST', '/api/conv/join', self.join, role=ROLE_BBS_USER)
        app.route('POST', '/api/conv/say', self.say, role=ROLE_BBS_USER)
        app.route('GET', '/api/conv/poll', self.poll, role=ROLE_BBS_USER)
        app.route('POST', '/api/conv/leave', self.leave, role=ROLE_BBS_USER)
        listener.tick_hooks.append(hub.reap)            # ended web sessions / idle members leave (1 s)
        listener.stop_hooks.append(hub.close_all)       # listener stops: everybody leaves, long-polls end

    @staticmethod
    def _handle(req):
        """ Random id per web session - never the cookie or a hash of it (SECURITY>WEB-6 SOLL-3). """
        handle = req.session.data.get('conv_id')
        if not handle:
            handle = 'web-' + secrets.token_hex(8)
            req.session.data['conv_id'] = handle
        return handle

    def _member(self, req):
        """ handle of a joined session that still passes the recheck, else None (NIT-1, SOLL-1). """
        handle = req.session.data.get('conv_id')
        if not handle or self.hub.member(handle) is None:
            return None
        return handle if self.hub.recheck(handle) else None

    def _too_fast(self, handle, lines: int) -> bool:
        """ Charge lines (at least 1 per request) to the current second; True: over SAY_PER_SEC, send nothing. """
        sec = int(self._clock())
        cost = max(1, lines)
        with self._lock:
            entry = self._said.get(handle)
            if entry is None or entry[0] != sec:
                if len(self._said) > 4 * self.hub.max_users:
                    self._said = {h: e for h, e in self._said.items() if e[0] == sec}
                entry = self._said[handle] = [sec, 0]
            entry[1] += cost
            return entry[1] > SAY_PER_SEC

    def join(self, req):
        self.hub.reap()
        if self._member(req) is not None:
            # this session is in the converse already (page reloaded, second tab of the same browser): go on
            # with it instead of 409 'twice' and a user stuck outside until the idle reap (hunt R42 W-H3)
            return json_response({'ok': True, 'resumed': True})
        data = req.json()
        data = data if isinstance(data, dict) else {}
        try:
            channel = int(data.get('channel', 0))
        except (TypeError, ValueError, OverflowError):
            channel = 0                     # 1e400, Infinity, 'x': channel 0, never a 500 (W-H6)
        sessions, sid = self.listener.sessions, req.session.sid_hash
        result = self.hub.join(self._handle(req), req.session.user, req.ip, channel if 0 <= channel < 32768 else 0,
                               alive=lambda: sessions.alive(sid))
        if result == JOIN_OK:
            return json_response({'ok': True})
        return json_response({'error': _JOIN_STATUS.get(result, 403), 'key': result}, _JOIN_STATUS.get(result, 403))

    def say(self, req):
        handle = self._member(req)
        if handle is None:
            return json_response({'error': 409, 'key': 'not_joined'}, 409)
        data = req.json() or {}
        line = data.get('line')
        if not isinstance(line, str):
            return error_response(400)
        # empty lines are dropped: a POST of 800 newlines must not become 800 converse (radio) lines
        raw = line[:SAY_LINES * (LINE_MAX + 2) + 1].splitlines()
        parts = [p for p in (clean_input(x) for x in raw) if p.strip()]
        # spec web_json_api 2.5: at most SAY_LINES lines of at most LINE_MAX characters - a longer line is
        # refused whole (400 conv_lines), never cut and sent (KOORDINATION>WEB-10, S14)
        if (len(parts) > SAY_LINES or len(line) > SAY_LINES * (LINE_MAX + 2)
                or any(len(x) > LINE_MAX for x in raw)):
            return error_response(400, 'conv_lines')
        if self._too_fast(handle, len(parts)):
            return error_response(429, 'conv_rate')     # counted by the security system as http_bad
        for part in parts:
            if not self.hub.say(handle, part):
                return json_response({'error': 410, 'key': 'gone'}, 410)
        return json_response({'ok': True, 'sent': len(parts)})

    def poll(self, req):
        self.hub.reap()
        handle = self._member(req)
        if handle is None:
            return json_response({'error': 409, 'key': 'not_joined'}, 409)
        after = _int(_query(req).get('after'))
        lines, gone = self.hub.poll(handle, after, req.ip)
        nxt = lines[-1][0] if lines else after
        return json_response({'lines': [[n, t] for n, t in lines], 'next': nxt, 'gone': gone})

    def leave(self, req):
        handle = req.session.data.get('conv_id')
        if not handle or self.hub.member(handle) is None:
            return json_response({'error': 409, 'key': 'not_joined'}, 409)
        self.hub.leave(handle)
        return json_response({'ok': True})


def install_conv_api(listener, hub: ConvHub) -> ConvApi:
    return ConvApi(listener, hub)
