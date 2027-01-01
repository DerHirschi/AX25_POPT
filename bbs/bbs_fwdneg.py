""" PRIO 58e: FWDNEG, the forward negotiation between two PoPT BBS (doc/protokolle/bbs_fwdneg.md, version 1).

Line parser, offer, both state machines, access check, rate and one-time codes. No Tk, no network, no DB and no
config writes: the caller feeds received lines and the clock in and sends what comes back.
  - NegB (answerer, cliBOX): FWDNEG -> HELLO/NO, access, offer -> ACCEPT/COUNTER/NO, summary
  - NegA (initiator, bbs_main): after the PoPT SID: FWDNEG, access answer, offer, summary, then disconnect
At the end each side holds .draft (a dict for the partner dialog). Nothing is stored here; storing is the click of
the sysop of that side (spec 6.2). Neither the S&F password nor the one-time code is ever sent or logged here:
only MD5(challenge + secret) leaves the box, and .log_lines never holds the answer.
"""
import re
import secrets
import string
import time

from bbs.bbs_charset import prop_addr_ok
from bbs.bbs_cfg_check import check_call
from cli.cli_main.login_pw import md5_challenge, md5_check, md5_response

VERSION         = 1
LINE_MAX        = 200
BLOCK_MAX       = 40
STEP_S          = 120
TOTAL_S         = 600
STEP_HARD_S     = 3 * STEP_S    # R75 (127 a F5, KOORDINATION decision a): a step waiting for L2 at most this long
RATE_PER_DAY    = 3
RATE_TOTAL_DAY  = 30          # R44 (SECURITY>BBS-33 c): all calls together per UTC day
RATE_IP_DAY     = 3           # R44: per IP (Telnet / AXIP) and UTC day; radio has no IP
AUTH_QUIET_S    = 3600
CODE_LEN        = 8
CODE_TTL_S      = 15 * 60

R_OFF, R_AUTH, R_RATE, R_DIGI, R_PROTO = 'off', 'auth', 'rate', 'digi', 'proto'
R_TIMEOUT, R_VERSION, R_BUSY, R_SYSOP = 'timeout', 'version', 'busy', 'sysop'
REASONS = (R_OFF, R_AUTH, R_RATE, R_DIGI, R_PROTO, R_TIMEOUT, R_VERSION, R_BUSY, R_SYSOP)
R_ERROR = 'error'               # an internal error (not a NEG NO reason, nothing is sent)
R_FOREIGN = 'foreign'           # A only: B is no PoPT BBS or answered like to an unknown command; nothing is sent

BIN_CAPS        = ('B', 'B1', 'B2')
OFFER_KEYS      = ('HADDR', 'PATH', 'BIN', 'PN', 'BL', 'DIST', 'TOPIC', 'WINDOW', 'LOC', 'NETX')
_KNOWN          = frozenset(OFFER_KEYS + ('HELLO', 'AUTH', 'CODE', 'ACCEPT', 'COUNTER', 'NO', 'SUMMARY', 'END'))

_SID_RE         = re.compile(r'\[PoPTBOX-[^\[\]\s]*\$\]')
_WINDOW_RE      = re.compile(r'^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d\Z')
_HEX32_RE       = re.compile(r'^[0-9a-f]{32}\Z')
# T4 (bbs_netx.md 3.11.4, SECURITY>BBS-117 SOLL 3): Maidenhead, 6 characters, else dropped; NETX: information only
_LOC_RE         = re.compile(r'^[A-R]{2}[0-9]{2}[A-X]{2}\Z')
_NETX_RE        = re.compile(r'^[a-z]{1,12}\Z')
NETX_MAX        = 8
_CODE_CHARS     = ''.join(ch for ch in string.ascii_uppercase + string.digits if ch not in 'O0I1L')

# states (spec 4)
S_CONNECT, S_HELLO, S_AUTH, S_OFFER, S_DECIDE = 'CONNECT', 'HELLO', 'AUTH', 'OFFER', 'DECIDE'
S_COUNTER, S_SUMMARY, S_DONE, S_ABORT = 'COUNTER', 'SUMMARY', 'DONE', 'ABORT'


class NegError(Exception):
    """ ends the negotiation with NEG NO <reason> """
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------------------------------------- lines
def line_ok(line) -> bool:
    """ ASCII 0x20-0x7E, at most LINE_MAX characters (the CR is cut by the caller) """
    return isinstance(line, str) and len(line) <= LINE_MAX and all(' ' <= ch <= '~' for ch in line)


def is_popt_sid(text) -> bool:
    """ the greeting of B holds the PoPT SID '[PoPTBOX-<version>-<features>$]' (spec 3.1) """
    return bool(_SID_RE.search(str(text or '')))


def split_neg(line: str):
    """ 'NEG BIN B,B1' -> ('BIN', 'B,B1'); None if the line is no NEG line """
    if line == 'NEG' or not line.startswith('NEG '):
        return None
    rest = line[4:]
    key, _, value = rest.partition(' ')
    return key.upper(), value.strip()


def _list(value: str) -> list:
    return [x for x in value.split(',') if x] if value else []


def _yes_no(value: str) -> bool:
    low = value.lower()
    if low not in ('yes', 'no'):
        raise NegError(R_PROTO)
    return low == 'yes'


def _call_ok(call: str) -> bool:
    return prop_addr_ok(call) and not check_call(call, ssid=True)[1]


def call_ok(call: str) -> bool:
    """ a call (SSID allowed) as NEG PATH takes it: what B checks, A sends (KOORDINATION>BBS-249) """
    return _call_ok(call)


def _haddr_ok(haddr: str) -> bool:
    return prop_addr_ok(haddr) and _call_ok(haddr.split('.')[0])


BADDR_MAX = 64              # PRIO 127 a F5: the H address B names after NEG ACCEPT


def baddr_of(value: str, call_b: str) -> str:
    """ F5 (bbs_netx.md 3.1): the H address in 'NEG BADDR' if it is one of B (at most BADDR_MAX characters, an
        H address, first label = the call of B), else '' """
    haddr = str(value or '').strip().upper()
    base = str(call_b or '').upper().split('-')[0]
    if not haddr or len(haddr) > BADDR_MAX or not _haddr_ok(haddr) or haddr.split('.')[0] != base:
        return ''
    return haddr


# ---------------------------------------------------------------------------------------------------------- offer
def loc_of(value) -> str:
    """ the locator of 'NEG LOC' upper case if it is a 6-character Maidenhead locator, else '' """
    loc = str(value or '').strip().upper()
    return loc if _LOC_RE.match(loc) else ''


def netx_of(value) -> list:
    """ the NETX kinds of 'NEG NETX' (lower case words, at most NETX_MAX, each once); others dropped """
    out = []
    for kind in _list(str(value or '').strip().lower()):
        if _NETX_RE.match(kind) and kind not in out and len(out) < NETX_MAX:
            out.append(kind)
    return out


def new_offer(haddr='', path=(), bin_caps=(), pn=False, bl=False, dist=(), topic=(), window='', loc='',
              netx=()) -> dict:
    return dict(haddr=str(haddr or '').upper(), path=[str(c).upper() for c in path or ()],
                bin=[b for b in BIN_CAPS if b in set(bin_caps or ())], pn=bool(pn), bl=bool(bl),
                dist=[str(d).upper() for d in dist or ()], topic=[str(t).upper() for t in topic or ()],
                window=str(window or ''), loc=loc_of(loc), netx=netx_of(','.join(netx or ())))


def encode_offer(offer: dict, send_path: bool = True) -> list:
    """ the offer block (spec 2.4) with NEG END; PATH only while the switch 'send PATH' is on (10.2) """
    lines = [f"NEG HADDR {offer['haddr']}"]
    if send_path and offer.get('path'):
        lines.append(f"NEG PATH {','.join(offer['path'])}")
    lines.append(f"NEG BIN {','.join(offer.get('bin') or ())}".rstrip())
    lines.append(f"NEG PN {'yes' if offer.get('pn') else 'no'}")
    lines.append(f"NEG BL {'yes' if offer.get('bl') else 'no'}")
    if offer.get('dist'):
        lines.append(f"NEG DIST {','.join(offer['dist'])}")
    if offer.get('topic'):
        lines.append(f"NEG TOPIC {','.join(offer['topic'])}")
    if offer.get('window'):
        lines.append(f"NEG WINDOW {offer['window']}")
    if loc_of(offer.get('loc')):
        lines.append(f"NEG LOC {loc_of(offer['loc'])}")
    if netx_of(','.join(offer.get('netx') or ())):
        lines.append(f"NEG NETX {','.join(netx_of(','.join(offer['netx'])))}")
    lines.append('NEG END')
    for line in lines:
        if not line_ok(line):
            raise ValueError(f'FWDNEG offer line not sendable: {line[:40]!r}')
    return lines


class OfferBlock:
    """ collects the lines of one offer block up to NEG END """

    def __init__(self):
        self.values = {}
        self.count = 0

    def add(self, key: str, value: str) -> bool:
        """ True when the block is complete (NEG END) """
        self.count += 1
        if self.count > BLOCK_MAX:
            raise NegError(R_PROTO)
        if key == 'END':
            return True
        if key in OFFER_KEYS:
            if key in self.values:
                raise NegError(R_PROTO)
            self.values[key] = value
        elif key in _KNOWN:
            raise NegError(R_PROTO)         # a protocol keyword inside an offer block
        return False                        # unknown keyword: ignored (spec 2.2, 7)

    def offer(self) -> dict:
        v = self.values
        haddr = v.get('HADDR', '').upper()
        if not haddr or not _haddr_ok(haddr):
            raise NegError(R_PROTO)
        path = [c.upper() for c in _list(v.get('PATH', ''))]
        if any(not _call_ok(c) for c in path):
            raise NegError(R_PROTO)
        bin_caps = [b.upper() for b in _list(v.get('BIN', ''))]
        if any(b not in BIN_CAPS for b in bin_caps):
            raise NegError(R_PROTO)
        dist = [d.upper() for d in _list(v.get('DIST', ''))]
        topic = [t.upper() for t in _list(v.get('TOPIC', ''))]
        if any(not prop_addr_ok(x) for x in dist + topic):
            raise NegError(R_PROTO)
        window = v.get('WINDOW', '')
        if window and not _WINDOW_RE.match(window):
            raise NegError(R_PROTO)
        pn = _yes_no(v['PN']) if 'PN' in v else False
        bl = _yes_no(v['BL']) if 'BL' in v else False
        loc = loc_of(v.get('LOC', ''))
        if 'LOC' in v and not loc:
            from cfg.logger_config import BBS_LOG
            BBS_LOG.info(f"BBS: FWDNEG: NEG LOC dropped, no 6-character locator: {v['LOC'][:12]!r}")
        return new_offer(haddr, path, bin_caps, pn, bl, dist, topic, window, loc, netx_of(v.get('NETX', '')))


def decide(offer: dict, caps: dict):
    """ B's answer from its own settings, no sysop dialog (spec 4): ('ACCEPT', None) if B can do everything
        offered, else ('COUNTER', counter offer seen from B: what it can do) """
    can_bin = [b for b in offer['bin'] if b in caps['bin']]
    pn = offer['pn'] and caps['pn']
    bl = offer['bl'] and caps['bl']
    if can_bin == offer['bin'] and pn == offer['pn'] and bl == offer['bl']:
        return 'ACCEPT', None
    return 'COUNTER', new_offer(caps['haddr'], caps.get('path', ()), can_bin, pn, bl,
                                caps.get('dist', ()) if bl else (), caps.get('topic', ()) if bl else (),
                                caps.get('window', ''), caps.get('loc', ''), caps.get('netx', ()))


def agreement(offer: dict, counter) -> dict:
    """ What both sides take (spec 2.5): 'a_from_b' and 'b_from_a'. Accepted offer: the offer of A for both
        directions, bulletins from B to A unrestricted. Accepted counter offer: switches and window of the counter,
        distributors/topics each from the side that sends. """
    if counter is None:
        a_from_b = dict(pn=offer['pn'], bl=offer['bl'], dist=[], topic=[], window=offer['window'])
        b_from_a = dict(pn=offer['pn'], bl=offer['bl'], dist=offer['dist'], topic=offer['topic'],
                        window=offer['window'])
    else:
        a_from_b = dict(pn=counter['pn'], bl=counter['bl'], dist=counter['dist'], topic=counter['topic'],
                        window=counter['window'])
        b_from_a = dict(pn=counter['pn'], bl=counter['bl'], dist=offer['dist'] if counter['bl'] else [],
                        topic=offer['topic'] if counter['bl'] else [], window=counter['window'])
    return dict(a_from_b=a_from_b, b_from_a=b_from_a,
                bin=list(counter['bin']) if counter is not None else list(offer['bin']))


def _summary_line(tag: str, part: dict) -> str:
    return (f"NEG SUMMARY {tag} PN={'yes' if part['pn'] else 'no'} BL={'yes' if part['bl'] else 'no'} "
            f"DIST={','.join(part['dist'])} TOPIC={','.join(part['topic'])} WINDOW={part['window']}")


def summary_lines(agreed: dict) -> list:
    return [_summary_line('A<B', agreed['a_from_b']), _summary_line('B<A', agreed['b_from_a']), 'NEG END']


# ---------------------------------------------------------------------------------------------------------- access
class RateGuard:
    """ at most RATE_PER_DAY attempts per call, RATE_IP_DAY per IP and RATE_TOTAL_DAY in all per UTC day;
        AUTH_QUIET_S of silence after a failed access """

    def __init__(self):
        self._days = {}
        self._quiet = {}

    def _count(self, key, day: int) -> int:
        seen_day, count = self._days.get(key, (day, 0))
        return count if seen_day == day else 0

    def allow(self, call: str, now: float, ip: str = '') -> bool:
        if self._quiet.get(call, 0) > now:
            return False
        day = int(now // 86400)
        keys = [(call, RATE_PER_DAY), (('*',), RATE_TOTAL_DAY)]
        if ip:
            keys.append((('ip', str(ip)), RATE_IP_DAY))
        if any(self._count(key, day) >= limit for key, limit in keys):
            return False                    # nothing counted: a refused try does not use up the others
        for key, _limit in keys:
            self._days[key] = (day, self._count(key, day) + 1)
        if len(self._days) > 1000:          # memory bound: forget other days
            self._days = {c: v for c, v in self._days.items() if v[0] == day}
        return True

    def auth_failed(self, call: str, now: float):
        self._quiet[call] = now + AUTH_QUIET_S
        if len(self._quiet) > 1000:         # memory bound (N4): forget ended silences
            self._quiet = {c: until for c, until in self._quiet.items() if until > now}


class OneTimeCodes:
    """ codes released by sysop B (spec 6.1 b): CODE_LEN characters, valid CODE_TTL_S, usable once, one call """

    def __init__(self, rng=None):
        self._rng = rng or secrets.SystemRandom()
        self._codes = {}            # call -> (code, valid_until)

    def issue(self, call: str, now: float = None) -> str:
        now = time.time() if now is None else now
        code = ''.join(self._rng.choice(_CODE_CHARS) for _ in range(CODE_LEN))
        self._codes[str(call).upper()] = (code, now + CODE_TTL_S)
        return code

    def check(self, call: str, challenge: str, answer: str, now: float) -> bool:
        """ consumes the code on success only """
        call = str(call).upper()
        code, until = self._codes.get(call, ('', 0))
        if not code or now > until:
            self._codes.pop(call, None)
            return False
        if md5_check(challenge, code, answer):
            del self._codes[call]
            return True
        return False


# ---------------------------------------------------------------------------------------------------------- transcript
TRANSCRIPT_LINES = 48       # PRIO 127 a F6: lines kept per run (a run has about 20, with a counter offer about 30)
MASK, MASK_CHALLENGE = '***', '**********'
_IPV4_LOOSE_RE = re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d)')   # also '10.0.0.5.#AB' (an H address)


def _no_addresses(text: str) -> str:
    """ SECURITY>BBS-91: an IP address in a line of the other side (HADDR, PATH ...) masked like in the log """
    from core.notify.targets import mask_ips
    from cfg.log_helpers import mask_host
    return mask_ips(_IPV4_LOOSE_RE.sub(lambda m: mask_host(m.group(0)), text))


def masked(line) -> str:
    """ F6 (bbs_netx.md 3.1): a line for the transcript - the answer of NEG AUTH / NEG CODE becomes ***, the
        challenge of NEG HELLO **********; a line that is no FWDNEG line (C-text, a prompt, the answer of a box
        without FWDNEG), an unknown keyword or a broken line is not kept, only named; NEG NO keeps only a known
        reason (else 'other'); an IP address is masked (SECURITY>BBS-91) """
    if not isinstance(line, str) or not line_ok(line):
        return '(broken line)'
    if line.upper().startswith('FWDNEG '):
        return _no_addresses(line)
    neg = split_neg(line)
    if neg is None:
        return '(other line)'
    key, value = neg
    if key not in _KNOWN:
        return '(unknown NEG line)'         # SECURITY>BBS-90 1: foreign keywords and their values never raw
    if key == 'NO':
        reason = value.split(' ')[0].lower()
        return f'NEG NO {reason if reason in REASONS else "other"}' if value else 'NEG NO'
    if key in ('AUTH', 'CODE') and value.upper() != 'OK':
        return f'NEG {key} {MASK}' if value else f'NEG {key}'
    if key == 'HELLO':
        version = value.split(' ')[0]
        return f'NEG HELLO {version} {MASK_CHALLENGE}' if ' ' in value else f'NEG HELLO {MASK_CHALLENGE}'
    return _no_addresses(line)


# ---------------------------------------------------------------------------------------------------------- base
class _Neg:
    def __init__(self, peer: str, now: float):
        self.peer = str(peer or '').upper()
        self.state = S_CONNECT
        self.reason = ''
        self.draft = None
        self.disconnect = False
        self.log_lines = []         # steps for the BBS log, never with answer or code
        self.transcript = []        # F6: (seconds since the start, '<' in / '>' out, masked line), bounded
        # R75 (decision a): with l2_wait the step time starts when our lines are acknowledged on L2 (lines_left),
        # not when they are queued - on a busy digi channel the own sending ate the step of the other side
        self.l2_wait = False
        self._queued = None         # when our lines were queued and not acknowledged yet
        self._cut = 0               # lines beyond TRANSCRIPT_LINES
        self._start = now
        self._step = now
        self._step_lines = 0        # lines within the current step (block), BLOCK_MAX at most (spec 2.2)

    @property
    def done(self) -> bool:
        return self.state in (S_DONE, S_ABORT)

    @property
    def state_since(self) -> float:
        """ PRIO 127 a F2: when the current state (step) began """
        return self._step

    on_log = None                   # P120: fnc(text) - every step also to the BBS step log (bbs.fwdneg_log)

    def _log(self, text: str):
        self.log_lines.append(text)
        if callable(self.on_log):
            try:
                self.on_log(text)
            except Exception:       # noqa: BLE001 - a view only, the negotiation goes on
                self.on_log = None

    def _rec(self, way: str, lines, now: float = None):
        """ F6: lines in ('<') or out ('>') into the transcript, masked; never the secret, never foreign text """
        for line in [lines] if isinstance(lines, str) else lines or ():
            if len(self.transcript) >= TRANSCRIPT_LINES:
                self._cut += 1
                continue
            at = max(0, int((self._step if now is None else now) - self._start))
            self.transcript.append((at, way, masked(line)))

    def transcript_lines(self) -> list:
        """ the transcript as text lines: '+12s > NEG ACCEPT' """
        out = [f'+{at}s {way} {text}' for at, way, text in self.transcript]
        if self._cut:
            out.append(f'(+{self._cut} more lines)')
        return out

    def _abort(self, reason: str, send: bool = True) -> list:
        self.state, self.reason, self.disconnect = S_ABORT, reason, True
        self._log(f'abort: {reason}')
        return [f'NEG NO {reason}'] if send and reason in REASONS else []

    def watch_l2(self, conn) -> bool:
        """ the step timer waits for L2 when the connection can tell what it still has to send """
        self.l2_wait = callable(getattr(conn, '_tx_pending_bytes', None))
        return self.l2_wait

    def l2_check(self, conn, now: float):
        """ the transport's cron: nothing left to send or unacknowledged -> the step time starts now """
        if self._queued is None or self.done:
            return
        try:
            left = conn._tx_pending_bytes()
        except Exception:           # noqa: BLE001 - not readable: as before, see below
            left = None
        if isinstance(left, bool) or not isinstance(left, (int, float)):
            self.lines_left(self._queued)   # None or no number: the step from queueing, as before (no endless wait)
        elif left <= 0:
            self.lines_left(now)

    def lines_left(self, now: float):
        """ our lines are acknowledged on L2: the step time (STEP_S) runs from now """
        if self._queued is not None:
            self._queued = None
            self._step = max(self._step, now)

    def _sent(self, out, now: float):
        if out and self.l2_wait and not self.done and self._queued is None:
            self._queued = now

    def tick(self, now: float) -> list:
        """ call regularly: 120 s per step, 10 minutes in all (spec 4); with l2_wait a step with our lines not
            acknowledged yet waits, at most STEP_HARD_S from queueing them (spec 5.2) """
        if self.done:
            return []
        if self._queued is not None and self.state != S_CONNECT:
            if now - self._queued > STEP_HARD_S or now - self._start > TOTAL_S:
                out = self._abort(R_TIMEOUT)
                self._rec('>', out, now)
                return out
            return []
        if self.state == S_CONNECT:         # no PoPT SID within a step: end without a word (spec 3.1, FWD-F1)
            return self._abort(R_TIMEOUT, send=False) if now - self._step > STEP_S else []
        if now - self._step > STEP_S or now - self._start > TOTAL_S:
            out = self._abort(R_TIMEOUT)
            self._rec('>', out, now)
            return out
        return []

    def feed(self, line: str, now: float) -> list:
        if self.done:
            return []
        self._rec('<', line, now)
        if self._queued is not None:        # the other side answers: it has our lines
            self.lines_left(now)
        out = self._feed_checked(line, now)
        self._rec('>', out, now)
        self._sent(out, now)
        return out

    def _feed_checked(self, line: str, now: float) -> list:
        if not line_ok(line):
            return self._broken(line)
        state = self.state
        if state not in (S_CONNECT, S_HELLO):
            self._step_lines += 1
            if self._step_lines > BLOCK_MAX:    # spec 2.2: every block, unknown keywords count too (S7b)
                return self._abort(R_PROTO)
        try:
            out = self._feed(line, now)
        except NegError as ex:
            return self._abort(ex.reason)
        except Exception as ex:
            # R44 (SECURITY>BBS-33 e): an error on the way (password lookup, code store ...) refuses and ends it,
            # never an access; nothing is sent, the caller disconnects. Logged once per try, never the line.
            self._log(f'internal error ({type(ex).__name__})')
            return self._abort(R_ERROR, send=False)
        if self.state != state:
            # spec 4/5.3 (S7): 120 s per step, a block timed from its start, not from its last line
            self._step = now
            self._step_lines = 0
        return out

    def _broken(self, line) -> list:
        return self._abort(R_PROTO)

    def _feed(self, line: str, now: float) -> list:
        raise NotImplementedError

    def _peer_no(self, key: str, value: str) -> bool:
        if key == 'NO':
            self.state, self.disconnect = S_ABORT, True
            self.reason = value.split(' ')[0].lower() if value else R_PROTO
            self._log(f'peer refused: {self.reason}')
            return True
        return False


# ---------------------------------------------------------------------------------------------------------- B
class NegB(_Neg):
    """ answerer. env: dict with
          enabled      bool, switch 'Aushandlung annehmen' (default off)
          via_digi     bool, the connection came via a digipeater
          blocked      set of calls sysop B blocked for negotiation
          sf_password  callable(call) -> S&F password if B knows the call as BBS with an MD5 password, else ''
          codes        OneTimeCodes
          rate         RateGuard
          busy         set of calls with a running negotiation (shared, the caller owns it)
          caps         B's own capabilities: new_offer() form (haddr, path, bin, pn, bl, dist, topic, window)
          ip           optional, IP of the caller (Telnet / AXIP) for the rate per IP
          rng          optional, for the challenge """

    def __init__(self, peer: str, env: dict, now: float = None):
        super().__init__(peer, time.time() if now is None else now)
        self.env = env
        self._challenge = ''
        self._block = None
        self._offer = None
        self._counter = None
        self._agreed = None
        self._sent_summary = None

    def start(self, line: str, now: float = None) -> list:
        """ the FWDNEG line (the caller saw 'FWDNEG' as command) """
        now = time.time() if now is None else now
        self._start = self._step = now
        self.state = S_HELLO
        return self.feed(line, now)

    def _release(self):
        self.env.get('busy', set()).discard(self.peer)

    def close(self):
        """ the connection went away: give the call free, no draft """
        if not self.done:
            self._abort(R_TIMEOUT, send=False)

    def _abort(self, reason: str, send: bool = True) -> list:
        out = super()._abort(reason, send)
        if reason != R_BUSY:
            self._release()
        return out

    def _feed(self, line: str, now: float) -> list:
        if self.state == S_HELLO:
            return self._hello(line, now)
        neg = split_neg(line)
        if neg is None:
            raise NegError(R_PROTO)
        key, value = neg
        if self._peer_no(key, value):
            self._release()
            return []
        if self.state == S_OFFER:           # every line counts towards BLOCK_MAX, unknown keys too
            if self._block.add(key, value):
                return self._decide()
            return []
        if key not in _KNOWN:
            return []
        if self.state == S_AUTH:
            return self._auth(key, value, now)
        if self.state == S_COUNTER:
            if key != 'ACCEPT':
                raise NegError(R_PROTO)
            self._agreed = agreement(self._offer, self._counter)
            return self._summary()
        if self.state == S_SUMMARY:
            return self._peer_summary(key, value)
        raise NegError(R_PROTO)

    def _hello(self, line: str, now: float) -> list:
        parts = line.split(' ')
        if parts[0].upper() != 'FWDNEG' or len(parts) != 2 or not parts[1].isdigit():
            raise NegError(R_PROTO)
        env = self.env
        if not env.get('enabled', False):
            raise NegError(R_OFF)
        if env.get('via_digi', False):
            raise NegError(R_DIGI)
        if self.peer in (env.get('blocked') or ()):
            raise NegError(R_SYSOP)
        if not env['rate'].allow(self.peer, now, ip=env.get('ip', '')):
            raise NegError(R_RATE)
        busy = env.setdefault('busy', set())
        if self.peer in busy:
            raise NegError(R_BUSY)
        version = min(int(parts[1]), VERSION)
        if version < 1:
            raise NegError(R_VERSION)
        busy.add(self.peer)
        self._challenge = md5_challenge(rng=env.get('rng'))
        self.state = S_AUTH
        self._log(f'start, version {version}')
        return [f'NEG HELLO {version} {self._challenge}']

    def _auth(self, key: str, value: str, now: float) -> list:
        if key not in ('AUTH', 'CODE'):
            raise NegError(R_PROTO)
        ok = False
        if _HEX32_RE.match(value or ''):
            if key == 'AUTH':
                password = self.env['sf_password'](self.peer) or ''
                ok = bool(password) and md5_check(self._challenge, password, value)
            else:
                ok = self.env['codes'].check(self.peer, self._challenge, value, now)
        self._challenge = ''                # one answer per challenge
        if not ok:
            self.env['rate'].auth_failed(self.peer, now)
            self._log(f'access by {key.lower()} failed')
            raise NegError(R_AUTH)
        self._log(f'access by {key.lower()} ok')
        self.state = S_OFFER
        self._block = OfferBlock()
        return ['NEG AUTH OK']

    def _decide(self) -> list:
        self._offer = self._block.offer()
        self.state = S_DECIDE
        verdict, counter = decide(self._offer, self.env['caps'])
        self._log(f'offer received, {verdict.lower()}')
        if verdict == 'ACCEPT':
            self._agreed = agreement(self._offer, None)
            # F5: A learns our H address only here (an R74 A skips the unknown keyword, no FWDNEG 2 needed)
            haddr = str(self.env['caps'].get('haddr') or '').upper()
            baddr = [f'NEG BADDR {haddr}'] if 0 < len(haddr) <= BADDR_MAX and _haddr_ok(haddr) else []
            return ['NEG ACCEPT'] + baddr + self._summary()
        self._counter = counter
        self.state = S_COUNTER
        return ['NEG COUNTER'] + encode_offer(counter, send_path=self.env.get('send_path', True))

    def _summary(self) -> list:
        self.state = S_SUMMARY
        self._sent_summary = summary_lines(self._agreed)
        self._block = []
        return list(self._sent_summary)

    def _peer_summary(self, key: str, value: str) -> list:
        if key == 'SUMMARY':
            self._block.append(f'NEG SUMMARY {value}')
            if len(self._block) > 2:
                raise NegError(R_PROTO)
            return []
        if key != 'END':
            raise NegError(R_PROTO)
        if self._block + ['NEG END'] != self._sent_summary:
            raise NegError(R_PROTO)
        self.state = S_DONE
        self.draft = make_draft(self.peer, 'B', self._offer, self._counter, self._agreed)
        self._log('done, draft for the sysop')
        self._release()
        return []


# ---------------------------------------------------------------------------------------------------------- A
class NegA(_Neg):
    """ initiator. secret: ('AUTH', S&F password) or ('CODE', one-time code); offer: new_offer() of A. """

    def __init__(self, peer: str, offer: dict, secret: tuple, now: float = None, send_path: bool = True):
        super().__init__(peer, time.time() if now is None else now)
        self._offer = offer
        self._secret = secret
        self._send_path = send_path
        self._block = None
        self._counter = None
        self._agreed = None
        self._summary_in = []
        self._baddr = ''                    # F5: B's H address from NEG BADDR (only for the draft)
        self._baddr_seen = False
        self._noise = 0                     # lines without 'NEG ' while waiting for NEG HELLO (N3)

    def greeting(self, text: str, now: float = None) -> list:
        """ the greeting of B (may come in pieces): FWDNEG only after the PoPT SID, otherwise nothing """
        now = time.time() if now is None else now
        if self.state != S_CONNECT:
            return []
        if not is_popt_sid(text):
            return []
        self.state = S_HELLO
        self._start = self._step = now
        self._log('PoPT SID seen, start')
        self._rec('>', f'FWDNEG {VERSION}', now)
        self._sent(['FWDNEG'], now)
        return [f'FWDNEG {VERSION}']

    def no_sid(self) -> list:
        """ greeting over without the PoPT SID: disconnect, nothing sent (spec 3.1) """
        return self._abort(R_FOREIGN, send=False) if self.state == S_CONNECT else []

    def tick(self, now: float) -> list:
        if self.state == S_HELLO and self._noise and now - self._step > STEP_S:
            return self._abort(R_FOREIGN, send=False)      # answered without NEG: no FWDNEG box, without a word
        return super().tick(now)

    def feed(self, line: str, now: float) -> list:
        step = self._step
        out = super().feed(line, now)
        if self.state == S_HELLO:
            self._step = step               # C-text or an unknown command answer does not restart the step
        return out

    def _hello_noise(self) -> list:
        """ N3: the rest of the greeting (C-text, prompt) may come after FWDNEG left; lines without 'NEG ' are
            skipped until the first NEG line, BLOCK_MAX at most """
        self._noise += 1
        return self._abort(R_FOREIGN, send=False) if self._noise > BLOCK_MAX else []

    def _broken(self, line) -> list:
        if self.state == S_HELLO:
            return self._hello_noise()
        return super()._broken(line)

    def _feed(self, line: str, now: float) -> list:
        if self.state == S_CONNECT:
            return []
        neg = split_neg(line)
        if neg is None:
            if self.state == S_HELLO:           # rest of the greeting, or the unknown command answer of a box
                return self._hello_noise()      # without FWDNEG (ends after one step, tick)
            raise NegError(R_PROTO)
        key, value = neg
        if self._peer_no(key, value):
            return []
        if self.state == S_COUNTER:
            return self._counter_line(key, value)
        if key == 'BADDR':
            return self._baddr_line(value)
        if key not in _KNOWN:
            return []
        if self.state == S_HELLO:
            return self._hello(key, value)
        if self.state == S_AUTH:
            if key != 'AUTH' or value != 'OK':
                raise NegError(R_PROTO)
            self.state = S_DECIDE
            self._log('access ok, offer sent')
            return encode_offer(self._offer, send_path=self._send_path)
        if self.state == S_DECIDE:
            if key == 'ACCEPT':
                self._agreed = agreement(self._offer, None)
                self.state = S_SUMMARY
                return []
            if key == 'COUNTER':
                self.state = S_COUNTER
                self._block = OfferBlock()
                return []
            raise NegError(R_PROTO)
        if self.state == S_SUMMARY:
            return self._summary(key, value)
        raise NegError(R_PROTO)

    def _baddr_line(self, value: str) -> list:
        """ F5: only once, right after B's NEG ACCEPT and before its summary; anywhere else it is skipped like
            an unknown keyword (never an abort: an older or other B may send it elsewhere) """
        if self.state != S_SUMMARY or self._counter is not None or self._summary_in or self._baddr_seen:
            return []
        self._baddr_seen = True
        self._baddr = baddr_of(value, self.peer)
        self._log(f'H address of the partner: {self._baddr}' if self._baddr else 'H address of the partner refused')
        return []

    def _counter_line(self, key: str, value: str) -> list:
        if not self._block.add(key, value):
            return []
        self._counter = self._block.offer()
        self._agreed = agreement(self._offer, self._counter)
        self.state = S_SUMMARY
        self._log('counter offer accepted')
        return ['NEG ACCEPT']

    def _hello(self, key: str, value: str) -> list:
        parts = value.split(' ')
        if key != 'HELLO' or len(parts) != 2 or not parts[0].isdigit() or len(parts[1]) != 10 \
                or not parts[1].isdigit():
            raise NegError(R_PROTO)
        if int(parts[0]) != VERSION:
            raise NegError(R_VERSION)
        kind, secret = self._secret
        kind = 'CODE' if str(kind).upper() == 'CODE' else 'AUTH'
        self.state = S_AUTH
        self._log(f'access by {kind.lower()}')
        return [f'NEG {kind} {md5_response(parts[1], str(secret or ""))}']

    def _summary(self, key: str, value: str) -> list:
        if key == 'SUMMARY':
            self._summary_in.append(f'NEG SUMMARY {value}')
            if len(self._summary_in) > 2:
                raise NegError(R_PROTO)
            return []
        if key != 'END':
            raise NegError(R_PROTO)
        own = summary_lines(self._agreed)
        if self._summary_in + ['NEG END'] != own:
            raise NegError(R_PROTO)
        self.state, self.disconnect = S_DONE, True
        self.draft = make_draft(self.peer, 'A', self._offer, self._counter, self._agreed, baddr=self._baddr)
        self._log('done, draft for the sysop')
        return own


# ---------------------------------------------------------------------------------------------------------- result
RESULT_DONE, RESULT_TIMEOUT, RESULT_FOREIGN, RESULT_NO_CONN = 'done', 'timeout', 'foreign', 'no connection'
R_OTHER = 'other'           # a reason in a received NEG NO that is not in REASONS (foreign text, never kept raw)


def result_of(neg, lost: bool = False) -> str:
    """ PRIO 127 a F2 (bbs_netx.md 3.1): the result of a negotiation for the status and the file - 'done',
        'NO <reason>' (sent or received), 'timeout', 'foreign' (A: no FWDNEG box), 'no connection' (the link went
        before the end) """
    if neg is None:
        return RESULT_NO_CONN
    if neg.state == S_DONE:
        return RESULT_DONE
    if not neg.done:
        return RESULT_NO_CONN if lost else ''
    reason = str(neg.reason or '').lower()
    if reason == R_FOREIGN:
        return RESULT_FOREIGN
    if reason == R_TIMEOUT:
        return RESULT_TIMEOUT
    return f'NO {reason if reason in REASONS or reason == R_ERROR else R_OTHER}'


def checked_call(call) -> str:
    """ a peer call for the status and the file: a valid call without SSID (at most 6+3 characters), else '' """
    base = str(call or '').strip().upper().split('-')[0]
    return base if 0 < len(base) <= 9 and _call_ok(base) else ''


# ---------------------------------------------------------------------------------------------------------- draft
def make_draft(peer: str, side: str, offer: dict, counter, agreed: dict, baddr: str = '') -> dict:
    """ the draft for the partner dialog of this side (BS3, pre-filled like 58c). Never stored here.
        side 'A': partner is B (H address only from a counter offer), 'B': partner is A (H address and path from
        the offer; F5: after NEG ACCEPT the checked NEG BADDR, `baddr`). pn/bl: exchange switched on;
        dist_out/topic_out: bulletins this side sends to the partner. """
    mine, theirs = ('a_from_b', 'b_from_a') if side == 'A' else ('b_from_a', 'a_from_b')
    if side == 'B':
        haddr, path = offer['haddr'], list(offer['path'])
        loc = offer.get('loc', '')
    else:
        haddr = counter['haddr'] if counter is not None else baddr
        path = list(counter['path']) if counter is not None else []
        loc = counter.get('loc', '') if counter is not None else ''     # B names its LOC only in a counter
    return dict(call=peer, side=side, haddr=haddr, path=path, bin=list(agreed['bin']),
                pn=agreed[mine]['pn'], bl=agreed[mine]['bl'],
                dist_out=list(agreed[theirs]['dist']), topic_out=list(agreed[theirs]['topic']),
                window=agreed[mine]['window'], source='fwdneg', loc=loc_of(loc))
