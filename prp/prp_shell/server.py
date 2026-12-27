"""
PRIO 104 K3: server side of the shell, one ShellServer per PRP admin connection (plan §2/§4, SECURITY>PRP-29).

Admin sub-op SHELL (18), JSON, op 'open' | 'line' | 'intr' | 'close' | 'poll':
    request  {"op": .., "c": counter, "t": tag (hex), ...data}         data: "d" = line for 'line'
    answer   {"status": "ok" | "error", ..., "c": counter, "rc": request counter, "t": tag (hex)}
The tag covers the canonical JSON of the data fields (all but op/c/t, resp. c/rc/t), see sig.py.

Check order (fixed, fail-closed): 1 admin_shell on, 2 Linux, 3 not root, 4 login + admin + signed admin
request - then the shell tag (needs the shell key of the pair; without a valid tag the answer is only
"refused", unsigned) - then for 'open' 5 call in admin_shell_calls, 7 password >= 10 characters, 9 no other shell.
After SIG_MAX_FAILS wrong tags in one login the shell and the admin login end.
"""
import hashlib
import json
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_shell import call_allowed, limits, password_state, root_allowed, shell_enabled, transcript_on
from prp.prp_shell import audit, host, rate
from prp.prp_shell.brake import get_brake
from prp.prp_shell.session import END_CLOSE, END_ERROR, END_LOGOUT, END_REVOKED, END_SIG, ShellSession
from prp.prp_shell.sig import CTR_MAX, TAG_LEN, open_signer

SUB_OP_SHELL = 18
OPS = {'open': 1, 'line': 2, 'intr': 3, 'close': 4, 'poll': 5}
REFUSED = 'refused'
COLLECT_S = 2.0          # line/poll: wait at most this long for output before answering
COLLECT_STEP_S = 0.1
OUT_MIN = 32             # bytes of output (encoded) per answer at least
FRAME_OVERHEAD = 40      # admin flag/seq, PRP and AX.25 headers around the JSON answer (estimate, K4)
END_OFF = 'off'
RECHECK_S = 5.0          # SECURITY>PRP-64 SOLL 1: the task checks the conditions again at least this often

_ACTIVE_LOCK = threading.Lock()
_ACTIVE = None           # the ShellServer that runs the one shell of this PoPT instance


def canonical(fields: dict, skip) -> bytes:
    return json.dumps({k: v for k, v in fields.items() if k not in skip}, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def utf8_cut(raw: bytes) -> int:
    """ length of raw without an incomplete UTF-8 character at its end """
    for back in range(1, min(4, len(raw)) + 1):
        byte = raw[-back]
        if byte & 0xC0 != 0x80:                     # lead byte or ASCII
            need = 1 if byte < 0x80 else 2 if byte >> 5 == 0b110 else 3 if byte >> 4 == 0b1110 \
                else 4 if byte >> 3 == 0b11110 else 1
            return len(raw) - back if need > back else len(raw)
    return len(raw)


def active_server():
    with _ACTIVE_LOCK:
        return _ACTIVE


def _prp_cfg() -> dict:
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_CFG_by_key('prp_cfg') or {}


class ShellServer:
    def __init__(self, admin_handler, cfg_getter=_prp_cfg, store=None, clock=time.monotonic, brake=None,
                 sec_getter=None):
        self._admin = admin_handler
        self._cfg = cfg_getter
        self._store = store
        self._brake = brake or get_brake()
        self._sec = sec_getter              # K5: the security API (tests); None = core.security.get_security
        self._notice_id = 0                 # prp_shell_open of the running shell (done at its end)
        self._transcript = None
        self._clock = clock
        self._lock = threading.RLock()
        self._send_lock = threading.Lock()  # A8: sign and hand over as one step - answers leave in counter order
        self._signer = None
        self._signer_login = None       # the login material the signer belongs to
        self._key_fp = None             # SHA-256 of the shell key the signer was made with (SOLL 1: key changed)
        self._next_check = 0.0
        self.session = None
        self._end_login = None          # the login material of the last shell opened (A1, A5)
        self._last_end = ''             # A1: the end reason of the last shell of this login, for the next request
        self._busy = False              # one line/poll answer in work (answers leave in counter order)
        self._next_send = 0.0           # K4: no output answer before this time (air time share)
        self.client = self.server = ''

    # ------------------------------------------------------------------ checks
    def _calls(self):
        auth = getattr(self._admin.prp_root, 'prp_auth', None)
        own, peer, _digis = auth._link_calls()
        return peer, own

    def _base_refusal(self, signed: bool) -> str:
        """ checks 1-5 of spec D.5; '' when passed """
        cfg = self._cfg()
        if not shell_enabled(cfg):
            return 'shell off'
        if not host.platform_ok():
            return 'no console on this platform'
        if host.is_root() and not root_allowed(cfg):
            return 'PoPT runs as root, see settings'
        if not self._admin.remote_logged_in:
            return 'login required'
        if not signed:
            return 'signed admin request required'
        if not self._admin.has_admin_access:
            return 'no admin right'             # check 5: the answer says only 'refused' (passed_4 is False)
        return ''

    def _revoked(self) -> str:
        """ SECURITY>PRP-64 SOLL 1 (spec D.5): '' while every condition of the open shell still holds, else the
        end reason. Any error: revoked (fail-closed). """
        try:
            cfg = self._cfg()
            if not shell_enabled(cfg):
                return END_OFF
            if not host.platform_ok() or (host.is_root() and not root_allowed(cfg)):
                return END_REVOKED
            if not self._admin.remote_logged_in or self._current_login() != self._signer_login:
                return END_LOGOUT               # login ended, replaced, or its PRP password changed (login_valid)
            if not self._admin.has_admin_access:
                return END_REVOKED
            if not call_allowed(cfg, self.client):
                return END_REVOKED
            if self._key_fp is None or self._shell_key_fp(self.client, self.server) != self._key_fp:
                return END_REVOKED              # the pair's key was changed or removed
            return ''
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_recheck', type(ex).__name__),
                          f"PRP shell: conditions not checked ({type(ex).__name__}), shell ends")
            return END_REVOKED

    def _shell_key_fp(self, client, server):
        store = self._store
        if store is None:
            from prp.prp_shell.keys import get_shell_store
            store = get_shell_store()
        key = store.key(client, server)
        return hashlib.sha256(key).digest() if key else None

    def _current_login(self):
        admin_sig = getattr(getattr(self._admin.prp_root, 'prp_auth', None), 'admin_sig', None)
        return admin_sig.shell_login('server') if admin_sig is not None else None

    def _signer_for_login(self, client, server):
        """ one signer per login: counters never start again within a login """
        admin_sig = getattr(getattr(self._admin.prp_root, 'prp_auth', None), 'admin_sig', None)
        login = admin_sig.shell_login('server') if admin_sig is not None else None
        if not login:
            self._signer, self._signer_login = None, None
            return None
        if self._signer is None or self._signer_login != login:
            self._signer = open_signer(admin_sig, 'server', client, server, self._store)
            self._signer_login = login if self._signer is not None else None
            self._key_fp = self._shell_key_fp(client, server) if self._signer is not None else None
        return self._signer

    # ------------------------------------------------------------------ requests
    def handle(self, req: dict, signed: bool, reply):
        """ reply(dict) sends the answer (also later, from a thread). Never raises. """
        try:
            self._handle(req, signed, reply)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_shell_handle', type(ex).__name__),
                          f"PRP shell: request failed ({type(ex).__name__}), refused")
            reply({'status': 'error', 'reason': REFUSED})

    def _handle(self, req, signed, reply):
        with self._lock:
            reason = self._base_refusal(signed)
            if reason:
                self._log_refusal(reason)
                # SOLL-2: only local state ends a running shell - one forged frame must not. Besides the switch,
                # every condition of the open shell is checked again (SECURITY>PRP-64 SOLL 1); _revoked reads
                # local state only, nothing of the frame
                if self.session is not None:
                    why = END_OFF if reason == 'shell off' else self._revoked()
                    if why:
                        self.close(why)
                # SOLL-1: the reason (root, not Linux, off) only after check 4 passed, else just 'refused'
                passed_4 = self._admin.remote_logged_in and self._admin.has_admin_access and signed
                if self._admin.remote_logged_in and signed:
                    # K5: audited only for a logged-in, signed peer (a forger before the login floods nothing)
                    op = req.get('op')
                    self._audit_refusal(reason, op, count=reason == 'no admin right' and op == 'open')
                reply({'status': 'error', 'reason': reason if passed_4 else REFUSED})
                return
            op = req.get('op')
            code = OPS.get(op)
            client, server = self._calls()
            signer = self._signer_for_login(client, server) if code and client and server else None
            counter, tag = req.get('c'), req.get('t')
            try:
                tag_b = bytes.fromhex(tag) if isinstance(tag, str) else b''
            except ValueError:
                tag_b = b''
            if signer is None or not isinstance(counter, int) \
                    or not signer.verify(code, counter, canonical(req, ('op', 'c', 't')), tag_b):
                self._log_refusal('no shell key or wrong tag')
                # D.8 / SECURITY>PRP-65 KANN 1: only an 'open' without an open shell counts in the brake
                self._audit_refusal('no shell key or wrong tag', op, count=op == 'open' and self.session is None)
                if signer is not None and signer.closed:
                    self._bad_tags()
                reply({'status': 'error', 'reason': REFUSED})
                return
            answer = self._signed_reply(signer, code, counter, reply)
            if op == 'open':
                self._open(client, server, answer)
                return
            if self.session is None:
                if self._last_end and self._last_login_same():
                    # A1 (R72 bug hunt): the shell ended between two requests (idle, time, exit, off, revoked):
                    # the client gets the reason as D.6 'end' and stops (before: 'no shell' and polls forever)
                    end = END_CLOSE if op == 'close' else self._last_end
                    answer({'status': 'ok', 'end': end} if op == 'close' else
                           {'status': 'ok', 'd': '', 'more': False, 'end': end})
                    return
                answer({'status': 'error', 'reason': 'no shell'})
                return
            if op != 'close':
                why = self._revoked()           # SOLL 1: before every line, poll and intr
                if why:
                    self.close(why)
                    answer({'status': 'ok', 'd': '', 'more': False, 'end': why})
                    return
            if op == 'close':
                self.close(END_CLOSE)
                answer({'status': 'ok', 'end': END_CLOSE})
                return
            if op == 'intr':
                n = self.session.interrupt()
                answer({'status': 'ok', 'n': n})
                return
            if self._busy:
                answer({'status': 'error', 'reason': 'busy'})
                return
            if op == 'line':
                line = req.get('d')
                # D.9 fail-closed: a line that is not in the audit does not reach the shell
                if not self._audit('shell_line', line=audit.mask_line(line)):
                    self._audit_lost()
                    answer({'status': 'error', 'reason': 'audit unavailable'})
                    return
                why = self.session.write_line(line)
                if why:
                    answer({'status': 'error', 'reason': why})
                    return
                if self._transcript is not None:
                    self._transcript.write('>', audit.mask_line(line))
            self._busy = True
            session = self.session
        try:
            threading.Thread(target=self._collect, args=(session, answer), name='PRP-Shell-Out',
                             daemon=True).start()
        except RuntimeError as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_thread', type(ex).__name__),
                          f"PRP shell: no output thread ({type(ex).__name__})")
            with self._lock:
                self._busy = False
            answer({'status': 'error', 'reason': 'busy'})

    def _signed_reply(self, signer, code, req_counter, reply):
        def answer(body):
            with self._send_lock:           # A8: the output thread and the receive thread both answer
                try:
                    counter, tag = signer.sign(code, canonical(body, ('c', 'rc', 't')), req_counter=req_counter)
                except RuntimeError as ex:
                    log_throttled(logger, logging.WARNING, ('prp_shell_sign', type(ex).__name__),
                                  f"PRP shell: answer not signed ({ex}), not sent")
                    return
                out = dict(body, c=counter, rc=req_counter, t=tag.hex())
                reply(out)
            return len(json.dumps(out, separators=(',', ':')).encode('utf-8')) + FRAME_OVERHEAD
        return answer

    def _open(self, client, server, answer):
        global _ACTIVE
        cfg = self._cfg()
        if self._brake.blocked(client):
            self._log_refusal('brake')
            self._audit_refusal('brake', 'open', count=False)       # waiting itself does not lengthen it
            answer({'status': 'error', 'reason': REFUSED})
            return
        if not call_allowed(cfg, client):
            self._audit_refusal('call not released for the shell', 'open', count=True)
            reason = 'call not released for the shell'
        elif self.session is not None and not self._same_owner(client):
            reason = 'shell already open'
        else:
            reason = ''
        if not reason and self.session is not None:
            # A5 (R72 bug hunt): the same signed-in owner opens again - its open answer got lost and the client
            # cannot close what it does not know: the old shell ends, a fresh one starts
            self.close(END_CLOSE)
        if reason:
            self._log_refusal(reason)
            answer({'status': 'error', 'reason': reason})
            return
        with _ACTIVE_LOCK:
            if _ACTIVE is not None:
                reason = 'another shell is open'
            else:
                _ACTIVE = self
        if reason:
            self._log_refusal(reason)
            answer({'status': 'error', 'reason': reason})
            return
        lim = limits(cfg)
        session = ShellSession(client, lim['admin_shell_idle_min'] * 60, lim['admin_shell_session_h'] * 3600,
                               lim['admin_shell_out_kb'] * 1024, clock=self._clock)
        try:
            session.start()
        except Exception as ex:             # A9: any error, not only OSError, frees the one shell slot
            log_throttled(logger, logging.WARNING, ('prp_shell_start', type(ex).__name__),
                          f"PRP shell: shell not started ({type(ex).__name__})")
            try:
                session.close(END_ERROR)    # a process already started does not stay behind
            except Exception as ex2:        # nothing started: nothing to end
                logger.debug(f"PRP shell: nothing to end after the failed start ({type(ex2).__name__})")
            self._release()
            answer({'status': 'error', 'reason': 'shell not started'})
            return
        self.session, self.client, self.server = session, client, server
        self._last_end, self._end_login = '', self._signer_login
        try:
            body = self._opened(client, server, cfg, lim)
        except Exception as ex:             # a started shell never stays without its audit and notice
            log_throttled(logger, logging.ERROR, ('prp_shell_opened', type(ex).__name__),
                          f"PRP shell: opening not finished ({type(ex).__name__}), shell ends")
            body = None
        if body is None:
            self.close(END_ERROR, audited=False)
            answer({'status': 'error', 'reason': 'audit unavailable'})
            return
        answer(body)

    def _opened(self, client, server, cfg, lim):
        """ after the start: audit (fail-closed, None), notices, transcript; -> the answer """
        if not self._audit('shell_open', **self._peer()):
            self._audit_lost()
            return None
        self._notice_id = audit.notice(audit.N_OPEN, client, sec_getter=self._sec_get, **self._peer())
        if host.is_root():
            audit.notice(audit.N_ROOT, client, sec_getter=self._sec_get)
        self._transcript = audit.Transcript(client) if transcript_on(cfg) else None
        logger.warning(f"PRP shell: opened for {client} on {server}")
        body = {'status': 'ok', 'idle_min': lim['admin_shell_idle_min'], 'session_h': lim['admin_shell_session_h'],
                'out_kb': lim['admin_shell_out_kb'], 'rate': int(self.rate_plan()[0])}     # D.6: bytes per answer
        pw = password_state(self._admin.prp_root.prp_rights, client)
        if pw != 'ok':                          # K-4: a short or unknown password warns, never bans (spec D.5)
            what = 'shorter than 10 characters' if pw == 'short' else 'of unknown length'
            logger.warning(f"PRP shell: PRP password of {client} {what} (warning only, K-4)")
            body['warn'] = 'pw_short' if pw == 'short' else 'pw_unknown'
        return body

    def _collect(self, session, answer):
        try:
            chunk, pause = self.rate_plan()
            while self._clock() < self._next_send and not session.ended:
                time.sleep(COLLECT_STEP_S)      # K4: the last answer's share of air time is not used up yet
            deadline = self._clock() + COLLECT_S
            while self._clock() < deadline and not session.ended:
                if session.buffered() >= chunk:
                    break
                time.sleep(COLLECT_STEP_S)
            body = self._fit(session, chunk)
            sent = answer(body)
            self._next_send = self._clock() + pause(sent or 0)     # first: nothing below may skip the pause
            self._after_output(body)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_collect', type(ex).__name__),
                          f"PRP shell: output not sent ({type(ex).__name__})")
        finally:
            with self._lock:
                self._busy = False

    @staticmethod
    def _fit(session, chunk) -> dict:
        """ the output answer whose ENCODED size fits into chunk (escapes of binary output may be 6x the raw
        bytes, SECURITY>PRP-32 SOLL-1); takes only what goes out """
        # the largest answer around the output: highest counters, tag, drop count, end reason
        widest = {'status': 'ok', 'd': '', 'more': True, 'drop': CTR_MAX, 'end': 'signature',
                  'c': CTR_MAX, 'rc': CTR_MAX, 't': '0' * 2 * TAG_LEN}
        # at least OUT_MIN bytes of output per answer (slow ports); the pause after it follows what went on air
        budget = max(OUT_MIN, chunk - FRAME_OVERHEAD - len(json.dumps(widest, separators=(',', ':')).encode('utf-8')))
        n = budget
        while True:
            raw = session.peek(n)
            size = len(json.dumps(raw.decode('utf-8', 'replace')).encode('utf-8')) - 2     # without the quotes
            if size <= budget or n <= 1:
                break
            n = max(1, min(n - 1, n * budget // size))
        raw = raw[:utf8_cut(raw)] or raw       # NIT (SECURITY>PRP-34): no character split; the rest comes next
        data, more, dropped = session.take(len(raw))
        body = {'status': 'ok', 'd': data.decode('utf-8', 'replace'), 'more': more, 'drop': dropped}
        if session.ended:
            body['end'] = session.ended
        return body

    def rate_plan(self) -> tuple:
        """ (bytes on air per answer, pause(n)) from the port of this connection, K4 """
        pct = limits(self._cfg())['admin_shell_rate_pct']
        return rate.plan(rate.port_of(self._admin.prp_root), pct)

    # ------------------------------------------------------------------ end
    def _release(self):
        global _ACTIVE
        with _ACTIVE_LOCK:
            if _ACTIVE is self:
                _ACTIVE = None

    def close(self, reason=END_CLOSE, audited=True):
        """ end the shell (SIGKILL to its group); idempotent, never raises """
        with self._lock:
            session, self.session = self.session, None
            nid, self._notice_id, self._transcript = self._notice_id, 0, None
            if session is not None:
                self._last_end = reason
        if session is not None:
            try:
                session.close(reason)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('prp_shell_close', type(ex).__name__),
                              f"PRP shell: closing failed ({type(ex).__name__})")
            logger.warning(f"PRP shell: closed for {session.owner} ({reason})")
            if audited:
                self._audit('shell_end', end=reason, peer=session.owner)
            audit.notice_done(nid, sec_getter=self._sec_get)
        self._release()

    # ------------------------------------------------------------------ K5: audit, notices, brake
    def _sec_get(self):
        return self._sec() if self._sec is not None else audit._security()

    def _conn(self):
        return getattr(self._admin.prp_root, 'connection', None)

    def _ip(self) -> str:
        try:
            from core.security import conn_ip
            return conn_ip(self._conn()) or ''
        except Exception as ex:             # no IP is the safe side: radio, nothing reported to the security system
            log_throttled(logger, logging.WARNING, ('prp_shell_ip', type(ex).__name__),
                          f"PRP shell: peer address not read ({type(ex).__name__})")
            return ''

    def _peer(self) -> dict:
        """ D.9 shell_open: call with SSID, port, way, peer version (never a secret) """
        out = {'peer': self.client or self._calls()[0]}
        try:
            port = rate.port_of(self._admin.prp_root)
            out['port'] = getattr(port, 'port_id', '')
            out['way'] = str(getattr(port, 'port_typ', '') or '')
            get_remote = getattr(getattr(self._admin.prp_root, 'prp_state_manager', None), 'get_remote', None)
            out['ver'] = str(get_remote('stat_identy') or '')[:40] if callable(get_remote) else ''
        except Exception as ex:             # the audit line still goes, without these fields
            log_throttled(logger, logging.WARNING, ('prp_shell_peer', type(ex).__name__),
                          f"PRP shell: peer data not read ({type(ex).__name__})")
        return out

    def _after_output(self, body):
        """ D.9 shell_out (bytes, dropped) and the transcript; the output is already sent: never fail-closed """
        try:
            if body.get('d') or body.get('drop'):
                self._audit('shell_out', n=len(body.get('d', '').encode('utf-8')), drop=int(body.get('drop') or 0))
            transcript = self._transcript
            if transcript is not None and body.get('d'):
                transcript.write('<', body['d'])
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_out_audit', type(ex).__name__),
                          f"PRP shell: output not audited ({type(ex).__name__})")

    def _audit(self, action, **detail) -> bool:
        """ True only when written; any error (also reading the calls): False """
        try:
            call = self.client or self._calls()[0]
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_audit_call', type(ex).__name__),
                          f"PRP shell: calls not read for the audit ({type(ex).__name__})")
            return False
        return audit.audit(action, call, self._ip(), sec_getter=self._sec_get, **detail)

    def _audit_lost(self):
        logger.error(f"PRP shell: audit not written, line refused ({self._admin.remote_key})")
        audit.notice(audit.N_AUDIT, self.client or self._calls()[0], severity='alarm', sec_getter=self._sec_get)

    def _audit_refusal(self, reason, op, count: bool):
        """ every refusal of a logged-in peer with its real reason; count: a refused 'open' for the brake """
        try:
            client = self._calls()[0]
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_calls', type(ex).__name__),
                          f"PRP shell: calls not read ({type(ex).__name__})")
            return
        self._audit('shell_refused', why=str(reason), op=str(op or ''))
        if not count:
            return
        if self._brake.refused(client):
            logger.warning(f"PRP shell: {client}: too many refused opens, shell blocked (brake)")
            audit.notice(audit.N_BRAKE, client, sec_getter=self._sec_get, **self._brake.state())
            if self._ip():                  # K-6: only with an IP (AXIP, Telnet); on radio the notice alone
                try:
                    from core.security import report_conn
                    report_conn(self._conn(), 'prp', 'prp_shell', reason='brake')
                except Exception as ex:
                    log_throttled(logger, logging.WARNING, ('prp_shell_report', type(ex).__name__),
                                  f"PRP shell: brake not reported ({type(ex).__name__})")

    def logout(self):
        """ the admin login ended: shell and session key go """
        self.close(END_LOGOUT)
        with self._lock:
            self._signer, self._signer_login = None, None

    def _bad_tags(self):
        logger.warning(f"PRP shell: {self._admin.remote_key}: wrong tags, shell and login end")
        audit.notice(audit.N_BAD_TAG, self.client or self._calls()[0], sec_getter=self._sec_get)
        self.close(END_SIG)
        auth = getattr(self._admin.prp_root, 'prp_auth', None)
        if auth is not None:
            auth.revoke_admin_login()

    def _same_owner(self, client) -> bool:
        """ A5: the running shell belongs to this call and to the login that signed this request """
        session = self.session
        return session is not None and session.owner == client and self._end_login == self._signer_login

    def _last_login_same(self) -> bool:
        """ A1: the ended shell was opened by the login that signs now (a new login has no shell to end) """
        return self._end_login is not None and self._end_login == self._signer_login

    def task(self):
        """ idle, session length, shell gone, switched off locally """
        session = self.session
        if session is None:
            return
        try:
            reason = session.timeouts() or ('' if shell_enabled(self._cfg()) else END_OFF)
            if not reason and self._current_login() != self._signer_login:
                reason = END_LOGOUT                 # login ended or replaced: its session key is gone
            now = self._clock()
            if not reason and now >= self._next_check:
                self._next_check = now + RECHECK_S
                reason = self._revoked()            # SOLL 1: also without requests, at least every RECHECK_S
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_shell_task', type(ex).__name__),
                          f"PRP shell: limits not checked ({type(ex).__name__}), shell ends")
            reason = END_ERROR
        if reason:
            self.close(reason)

    def _log_refusal(self, reason):
        log_throttled(logger, logging.WARNING, ('prp_shell_refused', reason),
                      f"PRP shell: {self._admin.remote_key}: refused ({reason})")
