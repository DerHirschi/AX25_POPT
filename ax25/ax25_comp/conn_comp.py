"""
Online compression in one AX.25 connection (COMP step 3): the glue between CompLink and ax25Connection.

ax25Connection keeps one ConnComp per connection and calls it at these places:
    tx_waiting()                  part of '_is_tx_buffer': control lines or carried user text wait to be sent
    payload(paclen, read_plain)   instead of reading the TX buffer directly; packs when TX is on
    rx(data)                      first in '_process_recv_data' for PID F0 text: unpacks when RX is on
    pending_bytes(), clear()      for '_tx_pending_bytes' and 'clear_tx_buff'
Everything else (switching, families, PACLEN, notices) is here. No Tk.

Families: SP //COMP and TOP #HUF#, at most one active per connection. Control lines of either family are looked
for while none is active; the one that switches on first wins. Local switching: start(family) / stop().

Peer requests (allow_peer): global ft_cfg 'comp_allow_peer' (default on), per station the UserDB field
'comp_peer' ('on' / 'off' / '' = global). Switching off by the peer always acts. While a pipe, a BBS forward or a
file transfer runs on the connection (busy), received text is not even looked at for requests (DEV-Koordination
after PLAN-PROTOKOLL>KOORDINATION-65): a quoted //COMP or #HUF# line there never switches.

Filling (COMP-FILL, PLAN-PROTOKOLL>FILETRANSFER-5): while TX is on, payload() takes what user text is there now (up
to 255 bytes, it never waits for more) and sends one whole unit with as many bytes as fit packed in PACLEN; the rest
is carried as plain text to the next frame. There is a carry only while TX sends packed. It goes out before any
control line, in its own frames: packed while our TX is on or when we switch off ourselves (the off line comes
after it), plain when the peer switched our TX off.

Threads (Security PRIO 92a): payload/rx run in the port thread, start/stop may come from the core tasker (S2 facade
conn.comp_set). One RLock per connection makes a switch and its control line atomic: no packed frame goes out
before '//COMP 1' is queued, none plain after '//COMP 0'.
"""
import logging
import functools
import re
import threading
import time
from collections import deque

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

from ax25.ax25_comp.comp_link import CompLink, FAMILY_SP, FAMILIES, limit_paclen, sid_family
from ax25.ax25_comp.huff_comp import SP_MAX, TOP_PACLEN_MIN

PEER_ON, PEER_OFF, PEER_GLOBAL = 'on', 'off', ''
# a line that is only a SID: '[' ... ']' (bbs_forward.md 2.3), or the station ID of PoPT '{' ... '}'
_SID_LINE = re.compile(rb'\[[^\[\]\r\n]+\]|\{[^{}\r\n]+\}')
PEER_OFFER = 'offer'                # policy: allowed when the peer offered COMP in the SID of this connection
PEER_PERSON = 'person'              # policy: a station of an explicit person type, allowed without a SID offer
PERSON_TYPES = frozenset(('SYSOP',))    # UserDB TYP of a station run by a person (cfg.constant.STATION_TYPS)
COMP_LOG_THROTTLE = Throttle()      # errors reading the settings, per place and kind
OUT_MAX = 8                         # control lines waiting to be sent (PLAN-PROTOKOLL>FILETRANSFER-7, Security B2)
SID_LINE_MAX = 80                   # a SID line is short; the first line is read up to this
NOTICE_GAP = 5.0                    # s: at most one state notice per connection; flapping is told once (Security B3)
FILL_MAX = SP_MAX                   # plain bytes per unit / frame when filling (SP and TOP: 255)


def allow_peer(cfg: dict, user_db_ent=None) -> bool:
    """ may the peer switch compression on: the station's UserDB value, else the global setting """
    value = getattr(user_db_ent, 'comp_peer', PEER_GLOBAL) if user_db_ent is not None else PEER_GLOBAL
    if value == PEER_ON:
        return True
    if value == PEER_OFF:
        return False
    return bool((cfg or {}).get('comp_allow_peer', True))


def _ft_cfg() -> dict:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg       # late: the config is loaded when a connection uses it
    return load_ft_cfg()


def _log_error(where: str, ex: Exception):
    log_throttled(logger, logging.ERROR, ('comp', where, type(ex).__name__),
                  f'COMP: settings not readable ({where}): {type(ex).__name__}: {ex}', throttle=COMP_LOG_THROTTLE)


def peer_policy(cfg: dict, user_db_ent=None) -> str:
    """ when may the peer switch compression on (Security review R42 B1, DEV-Koordination): PEER_ON (the station
        is set to 'on' in the UserDB: always), PEER_OFF (set to 'off', or the global setting off: never), PEER_OFFER
        (the global setting on: only after an offer in the peer's SID on this connection), PEER_PERSON (the global
        setting on and the station has an explicit person type in the UserDB, TYP SYSOP: its text is its own, a
        LinKT user keeps COMP without a UserDB setting; DEV-Koordination, SECURITY>FILETRANSFER-13). Empty, unknown
        or other types and stations not in the UserDB count as 'not a person': BBS, nodes and digis pass someone
        else's text. A //COMP or #HUF# line of the peer is no offer: it may come from such a text. """
    value = getattr(user_db_ent, 'comp_peer', PEER_GLOBAL) if user_db_ent is not None else PEER_GLOBAL
    if value == PEER_ON:
        return PEER_ON
    if value == PEER_OFF:
        return PEER_OFF
    if not bool((cfg or {}).get('comp_allow_peer', True)):
        return PEER_OFF
    typ = str(getattr(user_db_ent, 'TYP', '') or '').strip().upper() if user_db_ent is not None else ''
    return PEER_PERSON if typ in PERSON_TYPES else PEER_OFFER


def station_allows(user_db_ent) -> str:
    """ peer_policy() with the current settings, for one connection (ConnComp peer_allowed) """
    return peer_policy(_ft_cfg(), user_db_ent)


def offers_comp(user_db_ent) -> bool:
    """ the flag 'C' in our station ID {PoPT-...} for this station (DEV-CLI, PLAN-PROTOKOLL>FILETRANSFER-10):
        only when it may switch on after the offer, so not with comp_peer 'off' or the global setting off.
        Never raises; unreadable settings: no 'C' (fail-closed) """
    try:
        return station_allows(user_db_ent) != PEER_OFF
    except Exception as ex:
        _log_error('offer', ex)
        return False


def default_family() -> str:
    """ the family for COMP without a name (ft_cfg comp_family) """
    try:
        family = _ft_cfg().get('comp_family', FAMILY_SP)
    except Exception as ex:     # the connection is built in any case (DEV-Security): SP
        _log_error('family', ex)
        return FAMILY_SP
    return family if family in FAMILIES else FAMILY_SP


BUSY_REASON = 'a pipe, a BBS forward or a file transfer runs on this connection'


def _locked(fnc):
    """ under the connection's lock; notices collected inside go out after the lock is free (Security KANN 2:
        the notice logs and writes to the QSO window, never while the port thread waits for the lock) """
    @functools.wraps(fnc)
    def wrapper(self, *args, **kwargs):
        notes = []
        try:
            with self._lock:
                self._depth += 1
                try:
                    return fnc(self, *args, **kwargs)
                finally:
                    self._depth -= 1
                    if not self._depth:
                        notes, self._notes = self._notes, []
        finally:
            for text in notes:
                self._emit(text)
    return wrapper


class ConnComp:
    """ compression of one connection """

    def __init__(self, peer_allowed=lambda: True, notice=lambda text: None, family_default: str = FAMILY_SP,
                 clock=None, busy=lambda: False, outgoing=lambda: False):
        """ peer_allowed: called when a peer request comes (settings may change during the connection);
            notice: one line for the user (QSO window / log); busy: pipe, BBS forward or FT on the connection;
            outgoing: we called (the SID is then read only before our first text) """
        self._peer_allowed = peer_allowed
        self._busy = busy
        self._outgoing = outgoing
        self._notice = notice
        self.family_default = family_default if family_default in FAMILIES else FAMILY_SP
        kw = {} if clock is None else {'clock': clock}
        self._clock = clock or time.monotonic
        self.links = {f: CompLink(f, **kw) for f in FAMILIES}
        self._out = deque()             # (family, Out) control lines to send, before any user data (at most OUT_MAX)
        self.out_dropped = 0            # control lines not queued: the same one waits already, or the queue was full
        self._carry = bytearray()       # user text read while TX was on, not yet sent (COMP-FILL)
        self._carry_family = ''
        self._carry_packed = False      # we switched off ourselves: the carry still goes packed, then the off line
        self._mid_line = False          # the user text sent last did not end with CR/LF
        self._paclen_told = False
        self._was = ''
        self._told_at = None            # time of the last state notice
        self._changes = 0               # state changes since the last notice (flapping peer)
        self._seen = ''
        self._offered = set()           # families the peer offered in its SID on this connection (Security B1)
        self._head = bytearray()        # the peer's first line until it is complete (None: read)
        self._lock = threading.RLock()  # switch + control line atomic against payload/rx (port thread)
        self._depth = 0                 # nesting of locked calls in the thread holding the lock
        self._notes = []                # notices to send once the lock is free

    # -- state
    @_locked
    def active(self):
        """ the CompLink that is switched on (or switching), None if none """
        for link in self.links.values():
            if link.tx or link.rx or link.pending:
                return link
        return None

    @_locked
    def snapshot(self) -> dict:
        """ comp_snapshot() for the GUI: the active family, else the default one (peer_can of either) """
        link = self.active() or self.links[self.family_default]
        snap = link.snapshot()
        snap['peer_can'] = any(x.peer_can for x in self.links.values())
        return snap

    # -- local commands
    @_locked
    def start(self, family: str = '', force: bool = False, refuse_busy: bool = False) -> str:
        """ switch on; '' or a reason why not. force: SP also when the peer has not offered //COMP. refuse_busy:
            not while a pipe, a BBS forward or a file transfer runs (S2 facade; checked under the same lock) """
        if refuse_busy and self._is_busy():
            return BUSY_REASON
        family = family or self.family_default
        if family not in FAMILIES:
            return f'unknown compression {family!r}'
        act = self.active()
        if act is not None and act.family != family:
            return f'{act.family.upper()} compression is on; switch it off first'
        link = self.links[family]
        outs = link.start(force)
        if not outs and link.error:
            return link.error
        self._queue(family, outs)
        self._tell()
        return ''

    @_locked
    def stop(self, before_disconnect: bool = False) -> str:
        act = self.active()
        if act is None:
            return ''
        if self._carry and act.tx:
            self._carry_packed = True   # the peer's RX is on until our off line, which comes after the carry
        outs = act.stop(before_disconnect)
        if not outs and act.error:
            return act.error
        self._queue(act.family, outs)
        self._tell()
        return ''

    @_locked
    def peer_offers(self, sid) -> bool:
        """ the SID of the peer on this connection: an offer of COMP lets it switch on (policy PEER_OFFER) """
        family = sid_family(sid)
        if family:
            self._offered.add(family)
        for link in self.links.values():
            link.peer_offers(sid)
        return bool(family)

    def _first_line(self, data: bytes):
        """ only the first complete line the peer sends on this connection is read for a SID, and only when it is a
            SID on its own (PLAN-PROTOKOLL>FILETRANSFER-8): its first input when it called us, the first line of its
            greeting when we called. Never again later: a SID in a bulletin or a forwarded text offers nothing. """
        self._head += data
        head = bytes(self._head).lstrip(b'\r\n')
        cut = min((i for i in (head.find(b'\r'), head.find(b'\n')) if i >= 0), default=-1)
        if cut < 0:
            if len(head) > SID_LINE_MAX:
                self._head = None               # a long first line: no SID
            return
        self._head = None
        line = head[:cut].strip(b' ')
        if len(line) <= SID_LINE_MAX and _SID_LINE.fullmatch(line):
            self.peer_offers(line)

    # -- the three hooks
    @_locked
    def tx_waiting(self) -> bool:
        return bool(self._out or self._carry)

    @_locked
    def pending_bytes(self) -> int:
        """ bytes still to send here (carry and control lines), for the disconnect progress """
        return len(self._carry) + sum(len(out.text) for _family, out in self._out)

    @_locked
    def clear(self):
        """ the TX buffer of the connection is cleared: the carried user text goes with it. Control lines stay: the
            state has switched already, without its line the peer would stay on (or off) against us """
        self._carry = bytearray()
        self._carry_packed = False

    @_locked
    def holding(self) -> bool:
        """ TOP: our #HUF:ON# waits for its answer, the user text waits too (a peer without TOP sees no packed
            byte). It keeps waiting after ASK_TIMEOUT s (check: a notice only); //COMP OFF or the disconnect
            gives it up. """
        for link in self.links.values():
            link.check()
        self._tell()
        return any(link.pending == 'on' for link in self.links.values())

    @_locked
    def payload(self, paclen: int, read_plain) -> bytearray:
        """ the info field of the next I frame. read_plain(n) gives up to n bytes of the normal TX data. """
        paclen = int(paclen)
        if self._carry:
            return self._send_carry(paclen, read_plain)
        if self._out:
            family, out = self._out.popleft()       # a control line goes alone in its frame
            text = out.text
            if family == FAMILY_SP and self._mid_line:
                # the peer joins lines over frames (COMP_REINRAUM.md 2.8): after a frame that ended inside a line,
                # //COMP 0/1 would be the end of that line and not seen; a CR first ends it (TOP lines have one)
                text = b'\r' + text
            self._mid_line = False
            if out.packed:
                limit = max(limit_paclen(paclen)[0], TOP_PACLEN_MIN)
                return bytearray(self.links[family].pack(text, limit)[0])
            return bytearray(text)
        if self.holding():
            return bytearray()                      # not reached: _is_tx_buffer is False while holding
        act = self.active()
        if act is None or not act.tx:
            return self._sent(read_plain(paclen))
        limit, lowered = limit_paclen(paclen)
        limit = max(limit, TOP_PACLEN_MIN)          # a PACLEN below 4 is no real setting; one frame of 4 then
        if lowered and not self._paclen_told:
            self._paclen_told = True
            self._note(f'COMP: PACLEN {paclen} -> {limit} while compression is on')
        plain = read_plain(FILL_MAX)        # what is there now: never wait for more (SOLL 2)
        if not plain:
            return plain
        frame, n = act.fill(bytes(plain), limit)
        self._carry = bytearray(plain[n:])
        self._carry_family = act.family
        self._sent(plain[:n])
        return bytearray(frame)

    def _sent(self, text):
        """ user text that goes out now: remember whether it ended inside a line """
        if text:
            self._mid_line = text[-1:] not in (b'\r', b'\n')
            if self._head is not None and self._we_called():
                self._head = None           # we called and sent first: the peer's next line may answer our text
        return text

    def _we_called(self) -> bool:
        try:
            return bool(self._outgoing())
        except Exception as e:      # fail-closed: unknown direction counts as 'we called'
            log_throttled(logger, logging.WARNING, ('comp', 'outgoing', type(e).__name__),
                          f"COMP: connection direction unknown ({e})", throttle=COMP_LOG_THROTTLE)
            return True

    def _send_carry(self, paclen: int, read_plain) -> bytearray:
        """ the next frame of the carry, before any control line (PLAN-PROTOKOLL>FILETRANSFER-5 (b), SOLL 1) """
        link = self.links[self._carry_family]
        if link.tx or self._carry_packed:
            if link.tx and not self._carry_packed and not self._out:
                self._carry += read_plain(FILL_MAX - len(self._carry))     # top up: TX on, nothing waits before
            limit = max(limit_paclen(paclen)[0], TOP_PACLEN_MIN)
            frame, n = link.fill(bytes(self._carry), limit)
        else:
            n = min(len(self._carry), paclen)           # the peer switched our TX off: plain
            frame = bytes(self._carry[:n])
        self._sent(bytes(self._carry[:n]))
        del self._carry[:n]
        if not self._carry:
            self._carry_packed = False
        return bytearray(frame)

    @_locked
    def rx(self, data, requests: bool = True) -> bytes:
        """ the text of a received info field (PID F0); answers go to the control line queue. requests False
            (GCV-61): the peer's text is in a state where no request is expected (mail text, Converse, chat, game):
            it is not read for one, like busy - unpacking and switching off of an active family still act. The SID
            of the first line (BBS forward, comp.md 7) is no request of a text state: it stays as before """
        data = bytes(data)
        act = self.active() or next((x for x in self.links.values() if x.declining()), None)
        pipe_fwd_ft = self._is_busy()
        busy = pipe_fwd_ft or not requests
        if self._head is not None:
            if pipe_fwd_ft or act is not None:
                self._head = None               # a pipe, forward or FT first, or switched by us: no SID read
            else:
                self._first_line(data)
        if act is not None:
            self._permit(act, busy)                     # switching off still acts
            text, answers = act.receive(data)
            self._queue(act.family, answers)
        elif busy:
            text = data                             # no request is read; a line split over frames starts anew
            for link in self.links.values():
                link.reset_lines()
        else:
            text = data
            policy = None
            for link in self.links.values():
                if self.active() is not None:
                    break                           # one family switched on: the other one stays off
                if policy is None:
                    policy = self._policy()
                self._permit(link, False, policy)
                self._queue(link.family, link.feed(text))
        self._tell()
        return text

    # -- helpers
    def _note(self, text: str):
        if self._depth:
            self._notes.append(text)
        else:
            self._emit(text)

    def _emit(self, text: str):
        try:
            self._notice(text)
        except Exception as ex:     # the notice must never break the connection
            _log_error('notice', ex)

    def is_busy(self) -> bool:
        """ a pipe, a BBS forward or a file transfer runs (unknown: True) - the facade refuses to switch on """
        return self._is_busy()

    def _is_busy(self) -> bool:
        try:
            return bool(self._busy())
        except Exception as ex:     # unknown: take it as busy, no request is read (fail-closed)
            _log_error('busy', ex)
            return True

    def _policy(self):
        try:
            return self._peer_allowed()
        except Exception as ex:     # a broken setting or UserDB: fail-closed, the frame still goes on (B-0318)
            _log_error('allow_peer', ex)
            return PEER_OFF

    def _permit(self, link, busy: bool, policy=None):
        """ allow_peer and answer_decline of a link for the frame now. policy: PEER_ON / PEER_OFF / PEER_OFFER, or a
            bool of an older caller (True = may switch) """
        policy = self._policy() if policy is None else policy
        offered = link.family in self._offered
        if policy is True or policy in (PEER_ON, PEER_PERSON):
            allowed = True
        elif policy == PEER_OFFER:
            allowed = offered
        else:
            allowed = False
        link.allow_peer = bool(allowed) and not busy
        link.answer_decline = offered or policy is True or policy in (PEER_ON, PEER_PERSON)

    def _queue(self, family: str, outs):
        """ control lines to send: the same line is not queued twice while it waits (one answer tells the peer
            the same); at most OUT_MAX, then the oldest of the same family gives way, else the line is dropped """
        for out in outs:
            item = (family, out)
            if item in self._out:
                self._dropped(item, 'the same line waits already')
                continue
            if len(self._out) >= OUT_MAX:
                old = next((x for x in self._out if x[0] == family), None)
                if old is None:
                    self._dropped(item, 'queue full')
                    continue
                self._out.remove(old)
                self._dropped(old, 'queue full, replaced by a newer line')
            self._out.append(item)

    def _dropped(self, item, why: str):
        self.out_dropped += 1
        logger.debug(f'COMP: control line {item[1].text!r} ({item[0]}) not sent: {why} ({self.out_dropped})')

    def _tell(self):
        """ one notice when the state changes (on / off / error) """
        act = self.active()
        now = f'{act.family}:{act.state()}' if act is not None else ''
        if act is not None and act.state() == 'ask' and act.slow:
            now += ':slow'
        err = next((x.error for x in self.links.values() if x.error), '')
        if err:
            now = f'err:{err}'
        if now != self._seen:
            self._seen = now
            self._changes += 1
        if now == self._was:
            return
        t = self._clock()
        if self._told_at is not None and t - self._told_at < NOTICE_GAP:
            return                                  # told with the next call after the gap (holding() polls)
        self._told_at = t
        changes, self._changes = self._changes, 0
        self._was = now
        if changes > 1:
            self._note(f'COMP: {changes} switches within {NOTICE_GAP:.0f} s')
        if err:
            self._note(f'COMP: {err}')
        elif act is None:
            self._note('COMP: off')
        elif act.state() == 'on':
            self._note(f'COMP: on ({act.family.upper()})')
        elif act.state() == 'ask' and act.slow:
            self._note('COMP: no answer to #HUF:ON# yet, the text waits; COMP OFF gives up')
