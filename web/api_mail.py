"""
Webmail stages 2/3 of BBS-Web (user order 21.12., sketch DEV-Web/berichte/SKIZZE_WEBMAIL.md, DEV-Security
SECURITY>WEB-12 M1-M5). Every write goes through the BBS functions of DEV-Bbs (bbs/bbs_submit.py, BBS>WEB-7/-8);
the web never writes the database itself.

    POST /api/mail/mark    {"mid"}                      -> {"ok"} | 404      own PN read (like R at the prompt)
    POST /api/mail/delete  {"mid"}                      -> {"ok"} | 404      own PN deleted, local only (like K)
    POST /api/mail/check   {"typ", "to", "at"}          -> {"ok", "route"} | {"ok": false, "key"}
    POST /api/mail/send    {"typ", "to", "at", "subject", "text", "token"}
                                                        -> {"ok", "mid", "queued", "size"} | 400 {"key", "args"}
                                                           409 mail_pending: the same token is still running

Rules (DEV-Security):
* M1 the sender is the logged-in call (session), never a field of the request; the BID is the BBS's.
* M2 header fields without control characters, the call syntax of the BBS, subject <= SUBJECT_MAX; the text
  rules (/EX, Ctrl-Z, size) are the BBS's (check_text), nothing of our own.
* M3 on every write the state is read fresh: account 'full' and not blocked, the switch on, the IP allowed.
  Anything that throws refuses (fail closed, log_throttled).
* M4 ownership in the BBS query: foreign or unknown mid -> 404.
* Rates per account (MAIL_RATES); repeated 429 -> one report http_abuse 'mail_rate' per window.
* The address check only says yes/no and local/forward - no address of the account (no call oracle).
* Audit with call and IP, never subject or text.
Switches (web.bbs, local only, default off): send (PN), send_bulletins (bulletins, into the sysop list
web_bl_dist of the BBS only). mark/delete need no switch: the owner's own mailbox, like R/K at the prompt.
"""
import logging
import re
import secrets
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from web.api_bbs import ROLE_BBS_USER
from web.app import error_response, json_response
from web.auth import STATE_FULL
from web.text import FALLBACK, _codec

SUBJECT_MAX = 79                # the BBS cuts at 79 (prompt); longer is refused here (M2: never cut silently)
TO_MAX = 12                     # CALL-SSID
AT_MAX = 40                     # whole hierarchical address (bbs_submit.ADDRESS_MAX)
TEXT_MAX = 32768                # bytes in the account's charset (WEB>BBS-6 b)
TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{16,64}\Z')      # \Z: '$' lets a trailing '\n' through
FIELD_RE = re.compile(r'^[A-Za-z0-9.#@ -]*\Z')
TOKENS_KEEP = 20                # per account: answers of the last sends (a repeated token gets the same answer)

# (key, window s, limit): per account
MAIL_RATES = {
    'send': ((600, 5), (86400, 30)),
    'send_bl': ((86400, 3),),
    'check': ((60, 30),),
}
ABUSE_429 = (600, 10)           # ten 429 in ten minutes -> one report (SECURITY>WEB-12 answer 1)
REFUSED_AUDIT = (600, 10)       # audit lines of refused sends per account and window; the rest is counted (WEB-13)
_PENDING = object()             # token of a send that is still running (SECURITY>WEB-13 SOLL-2)


class _Refused(Exception):
    """ A write is refused; status and key for the answer. """
    def __init__(self, status: int, key: str = '', args=()):
        super().__init__(key)
        self.status, self.key, self.args = status, key, tuple(args)


def _clean(value, limit: int) -> str:
    """ Header field: str, at most limit, only the characters of a call or an address, else ''. """
    value = value if isinstance(value, str) else ''
    if _has_ctrl(value):                                    # M2: never strip a CR/LF away and go on
        return ''
    value = value.strip()
    if len(value) > limit or not FIELD_RE.match(value):
        return ''
    return value.upper()


# C1 controls and the bidi embeddings/overrides/isolates: they reach radio readers as raw bytes or turn the
# shown text around (SECURITY>WEB-23 N1)
# C1, bidi overrides/isolates (SECURITY>WEB-23 N1) and the marks LRM, RLM, ALM (W-24 NIT)
_BAD_WIDE = frozenset(list(range(0x80, 0xA0)) + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))
                      + [0x200E, 0x200F, 0x061C])


def _has_ctrl(text: str, allowed: str = '') -> bool:
    return any((ord(c) < 32 and c not in allowed) or ord(c) == 0x7F or ord(c) in _BAD_WIDE for c in text)


class MailApi:
    def __init__(self, listener, accounts, get_bbs, clock=time.monotonic):
        """ get_bbs: callable -> the BBS (check_address, submit_user_msg, mark_read, delete_own) or None. """
        self.listener = listener
        self.accounts = accounts
        self._get_bbs = get_bbs
        self._clock = clock
        self._lock = threading.Lock()
        self._hits = {}                 # (call, key) -> deque of times
        self._429 = {}                  # call -> deque of times
        self._reported = {}             # call -> time of the last abuse report
        self._tokens = {}               # call -> {token: answer or _PENDING}
        self._refused = {}              # call -> [window start, audited, suppressed]
        app = listener.app
        app.route('POST', '/api/mail/mark', self.mark, role=ROLE_BBS_USER)
        app.route('POST', '/api/mail/delete', self.delete, role=ROLE_BBS_USER)
        app.route('POST', '/api/mail/check', self.check, role=ROLE_BBS_USER)
        app.route('POST', '/api/mail/send', self.send, role=ROLE_BBS_USER)

    # ------------------------------------------------------------------ switches and state (M3)
    def switches(self) -> dict:
        cfg = getattr(self.listener, 'cfg', None) or {}
        send = cfg.get('send') is True
        # bulletins come on top of PN (schema help): send_bulletins alone switches nothing on
        return {'send': send, 'send_bulletins': send and cfg.get('send_bulletins') is True}

    def _bbs(self):
        bbs = self._get_bbs() if callable(self._get_bbs) else None
        if bbs is None:
            raise _Refused(503, 'mail_unavailable')
        return bbs

    def _fresh(self, req, switch: str = ''):
        """ M3: account full and not blocked, the switch on, the IP allowed - read now, not at login.
        Raises _Refused; anything that throws refuses too (B-0318). """
        call = req.session.user
        try:
            if switch and not self.switches().get(switch):
                raise _Refused(404, 'off')
            if not self.listener.security.allow(req.ip):
                raise _Refused(403, 'denied')
            account = self.accounts.lookup(call)
            if account is None or account.state != STATE_FULL or account.blocked:
                raise _Refused(403, 'read_only')
            return call, account
        except _Refused:
            raise
        except Exception as ex:     # noqa: BLE001 - fail closed
            log_throttled(logger, logging.ERROR, ('web_mail', 'state', ex.__class__.__name__),
                          f'Web mail: state check failed for {call} ({ex.__class__.__name__}) - refused')
            raise _Refused(503, 'mail_unavailable')

    def _answer(self, ex: _Refused, req):
        if ex.status == 429:
            self._count_429(req)
        body = {'error': ex.status, 'key': ex.key}
        if ex.args:
            body['args'] = [str(a)[:60] for a in ex.args]
        return json_response(body, status=ex.status)

    # ------------------------------------------------------------------ rates
    def _rate(self, call: str, key: str):
        now = self._clock()
        try:
            with self._lock:
                for window, limit in MAIL_RATES[key]:
                    hits = self._hits.setdefault((call, key, window), deque())
                    while hits and now - hits[0] >= window:
                        hits.popleft()
                    if len(hits) >= limit:
                        raise _Refused(429, 'mail_rate', (window,))
                for window, _limit in MAIL_RATES[key]:
                    self._hits[(call, key, window)].append(now)
        except _Refused:
            raise
        except Exception as ex:     # noqa: BLE001 - rate store broken: refuse (B-0318)
            log_throttled(logger, logging.ERROR, ('web_mail', 'rate', ex.__class__.__name__),
                          f'Web mail: rate store failed ({ex.__class__.__name__}) - refused')
            raise _Refused(503, 'mail_unavailable')

    def _count_429(self, req):
        call, now = req.session.user, self._clock()
        window, limit = ABUSE_429
        with self._lock:
            times = self._429.setdefault(call, deque())
            times.append(now)
            while times and now - times[0] >= window:
                times.popleft()
            due = len(times) >= limit and now - self._reported.get(call, -window) >= window
            if due:
                self._reported[call] = now
        if due:
            self.listener.security.abuse(req.ip, call, 'mail_rate')

    def _audit_refused(self, req, call: str, why: str):
        """ web_mail_refused, at most REFUSED_AUDIT per account and window (SECURITY>WEB-13 SOLL-1: the audit
        archive must not grow with a loop of refused requests); the suppressed ones as one line with
        suppressed=n at the next refusal after the window, and one http_abuse report when suppressing starts. """
        window, limit = REFUSED_AUDIT
        now = self._clock()
        with self._lock:
            state = self._refused.get(call)
            summary = 0
            if state is None or now - state[0] >= window:
                summary = state[2] if state else 0
                state = self._refused[call] = [now, 0, 0]
            write = state[1] < limit
            if write:
                state[1] += 1
            else:
                state[2] += 1
            first_suppressed = not write and state[2] == 1
        sec = self.listener.security
        if summary:
            sec.audit('web_mail_refused', call, req.ip, why='suppressed', suppressed=summary)
        if write:
            sec.audit('web_mail_refused', call, req.ip, why=str(why)[:32])
        elif first_suppressed:
            sec.abuse(req.ip, call, 'mail_refused')

    # ------------------------------------------------------------------ stage 2: read mark, delete (M4)
    def _own(self, req, fn_name: str, audit: str = ''):
        try:
            call, _account = self._fresh(req)
            data = req.json()
            mid = data.get('mid') if isinstance(data, dict) else None
            if isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0:
                return error_response(400)
            done = getattr(self._bbs(), fn_name)(call, mid)
        except _Refused as ex:
            return self._answer(ex, req)
        except Exception as ex:     # noqa: BLE001 - BBS broken: refuse, nothing claimed
            log_throttled(logger, logging.ERROR, ('web_mail', fn_name, ex.__class__.__name__),
                          f'Web mail: {fn_name} failed ({ex.__class__.__name__})')
            return error_response(503)
        if done is not True:
            return error_response(404)                  # foreign, deleted or unknown: says nothing more
        if audit:
            self.listener.security.audit(audit, call, req.ip, mid=mid)
        return json_response({'ok': True})

    def mark(self, req):
        return self._own(req, 'mark_read')

    def delete(self, req):
        return self._own(req, 'delete_own', 'web_mail_delete')

    # ------------------------------------------------------------------ stage 3: address check, send
    def _address(self, data) -> tuple:
        """ M2: typ, to, at from the request, checked; raises _Refused(400). """
        typ = data.get('typ') if isinstance(data, dict) else None
        if typ not in ('P', 'B'):
            raise _Refused(400, 'mail_typ')
        to = _clean(data.get('to'), TO_MAX)
        at = _clean(data.get('at', ''), AT_MAX)
        if not to or '@' in to or ' ' in to:
            raise _Refused(400, 'bbs_err_invalid_call')
        if data.get('at') and not at or '@' in at or ' ' in at:
            raise _Refused(400, 'bbs_err_address')
        return typ, to, at

    def check(self, req):
        try:
            call, _account = self._fresh(req)
            typ, to, at = self._address(req.json())
            if not self.switches()['send' if typ == 'P' else 'send_bulletins']:
                raise _Refused(404, 'off')
            self._rate(call, 'check')
            res = self._bbs().check_address(typ, to, at)
        except _Refused as ex:
            return self._answer(ex, req)
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('web_mail', 'check', ex.__class__.__name__),
                          f'Web mail: address check failed ({ex.__class__.__name__})')
            return error_response(503)
        if not res.get('ok'):
            return json_response({'ok': False, 'key': str(res.get('text_key', ''))[:40]})
        return json_response({'ok': True, 'route': 'fwd' if res.get('route') == 'fwd' else 'local'})

    def send(self, req):
        claim = []                      # (call, token) once this request holds the token as _PENDING
        try:
            return self._send(req, claim)
        finally:
            if claim:                   # refused or failed: the token is free again (success replaced it)
                call, token = claim
                with self._lock:
                    kept = self._tokens.get(call, {})
                    if kept.get(token) is _PENDING:
                        kept.pop(token, None)

    def _send(self, req, claim: list):
        data = req.json()
        data = data if isinstance(data, dict) else {}
        call = req.session.user
        try:
            typ = data.get('typ')
            call, account = self._fresh(req, 'send' if typ != 'B' else 'send_bulletins')
            if 'from' in data or 'sender' in data or 'bid' in data:
                raise _Refused(400, 'mail_field')                       # M1: never from the request
            token = data.get('token')
            if not isinstance(token, str) or not TOKEN_RE.match(token):
                raise _Refused(400, 'mail_token')
            with self._lock:
                kept = self._tokens.setdefault(call, {})
                done = kept.get(token)
                if done is None:
                    kept[token] = _PENDING                              # claimed before the BBS is asked
                    claim.extend((call, token))
            if done is _PENDING:
                raise _Refused(409, 'mail_pending')                     # the same send is running (double click)
            if done is not None:
                return json_response(done)                              # the same send again: same answer
            typ, to, at = self._address(data)
            subject = data.get('subject')
            text = data.get('text')
            if not isinstance(subject, str) or not subject.strip() or _has_ctrl(subject):
                raise _Refused(400, 'bbs_err_subject_ctrl' if isinstance(subject, str) and subject.strip()
                               else 'bbs_err_no_subject')
            if len(subject) > SUBJECT_MAX:
                raise _Refused(400, 'mail_subject_long', (SUBJECT_MAX,))
            if not isinstance(text, str):
                raise _Refused(400, 'mail_text')
            if _has_ctrl(text, '\r\n\t'):
                raise _Refused(400, 'bbs_err_text_ctrl')
            enc = _codec(account.encoding) or FALLBACK
            try:
                body = text.replace('\r\n', '\n').encode(enc)
                subject.encode(enc)
            except UnicodeEncodeError as ex:
                bad = ex.object[ex.start:ex.end][:5]
                raise _Refused(400, 'mail_charset', (bad, enc))
            if len(body) > TEXT_MAX:
                raise _Refused(400, 'bbs_err_text_long', (len(body), TEXT_MAX))
            self._rate(call, 'send')
            if typ == 'B':
                self._rate(call, 'send_bl')
            res = self._bbs().submit_user_msg(call, typ, to, at, subject, body, max_bytes=TEXT_MAX)
        except _Refused as ex:
            if ex.status in (400, 403, 404):
                self._audit_refused(req, call, ex.key)
            return self._answer(ex, req)
        except Exception as ex:     # noqa: BLE001 - nothing claimed as sent
            log_throttled(logger, logging.ERROR, ('web_mail', 'send', ex.__class__.__name__),
                          f'Web mail: send failed ({ex.__class__.__name__})')
            return error_response(503)
        if not res.get('ok'):
            key = str(res.get('text_key', ''))[:40]
            self._audit_refused(req, call, key)
            return json_response({'error': 400, 'key': key, 'args': [str(a)[:60] for a in res.get('args', ())]},
                                 status=400)
        answer = {'ok': True, 'mid': res.get('mid'), 'queued': bool(res.get('queued')), 'size': res.get('size', 0)}
        with self._lock:
            kept = self._tokens.setdefault(call, {})
            kept[token] = answer
            while len(kept) > TOKENS_KEEP:
                old = next((t for t, a in kept.items() if a is not _PENDING), None)
                if old is None:
                    break
                kept.pop(old)
        self.listener.security.audit('web_mail_send', call, req.ip, typ=typ, to=to[:12], at=at[:40],
                                     mid=res.get('mid'))
        return json_response(answer)


def new_token() -> str:
    """ For tests and the page's fallback: the page makes its own (crypto.getRandomValues). """
    return secrets.token_urlsafe(18)


def install_mail_api(listener, accounts, get_bbs) -> MailApi:
    return MailApi(listener, accounts, get_bbs)
