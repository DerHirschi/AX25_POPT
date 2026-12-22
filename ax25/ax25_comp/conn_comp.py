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
"""
import logging
from collections import deque

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

from ax25.ax25_comp.comp_link import CompLink, FAMILY_SP, FAMILIES, limit_paclen
from ax25.ax25_comp.huff_comp import SP_MAX, TOP_PACLEN_MIN

PEER_ON, PEER_OFF, PEER_GLOBAL = 'on', 'off', ''
COMP_LOG_THROTTLE = Throttle()      # errors reading the settings, per place and kind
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


def station_allows(user_db_ent) -> bool:
    """ allow_peer() with the current settings, for one connection """
    return allow_peer(_ft_cfg(), user_db_ent)


def default_family() -> str:
    """ the family for COMP without a name (ft_cfg comp_family) """
    try:
        family = _ft_cfg().get('comp_family', FAMILY_SP)
    except Exception as ex:     # the connection is built in any case (DEV-Security): SP
        _log_error('family', ex)
        return FAMILY_SP
    return family if family in FAMILIES else FAMILY_SP


class ConnComp:
    """ compression of one connection """

    def __init__(self, peer_allowed=lambda: True, notice=lambda text: None, family_default: str = FAMILY_SP,
                 clock=None, busy=lambda: False):
        """ peer_allowed: called when a peer request comes (settings may change during the connection);
            notice: one line for the user (QSO window / log); busy: pipe, BBS forward or FT on the connection """
        self._peer_allowed = peer_allowed
        self._busy = busy
        self._notice = notice
        self.family_default = family_default if family_default in FAMILIES else FAMILY_SP
        kw = {} if clock is None else {'clock': clock}
        self.links = {f: CompLink(f, **kw) for f in FAMILIES}
        self._out = deque()             # (family, Out) control lines to send, before any user data
        self._carry = bytearray()       # user text read while TX was on, not yet sent (COMP-FILL)
        self._carry_family = ''
        self._carry_packed = False      # we switched off ourselves: the carry still goes packed, then the off line
        self._mid_line = False          # the user text sent last did not end with CR/LF
        self._paclen_told = False
        self._was = ''

    # -- state
    def active(self):
        """ the CompLink that is switched on (or switching), None if none """
        for link in self.links.values():
            if link.tx or link.rx or link.pending:
                return link
        return None

    def snapshot(self) -> dict:
        """ comp_snapshot() for the GUI: the active family, else the default one (peer_can of either) """
        link = self.active() or self.links[self.family_default]
        snap = link.snapshot()
        snap['peer_can'] = any(x.peer_can for x in self.links.values())
        return snap

    # -- local commands
    def start(self, family: str = '', force: bool = False) -> str:
        """ switch on; '' or a reason why not. force: SP also when the peer has not offered //COMP """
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

    def peer_offers(self, sid):
        for link in self.links.values():
            link.peer_offers(sid)

    # -- the three hooks
    def tx_waiting(self) -> bool:
        return bool(self._out or self._carry)

    def pending_bytes(self) -> int:
        """ bytes still to send here (carry and control lines), for the disconnect progress """
        return len(self._carry) + sum(len(out.text) for _family, out in self._out)

    def clear(self):
        """ the TX buffer of the connection is cleared: the carried user text goes with it """
        self._carry = bytearray()
        self._carry_packed = False

    def holding(self) -> bool:
        """ TOP: our #HUF:ON# waits for its answer, the user text waits too (a peer without TOP sees no packed
            byte). It keeps waiting after ASK_TIMEOUT s (check: a notice only); //COMP OFF or the disconnect
            gives it up. """
        for link in self.links.values():
            link.check()
        self._tell()
        return any(link.pending == 'on' for link in self.links.values())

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
            self._notice(f'COMP: PACLEN {paclen} -> {limit} while compression is on')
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
        return text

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

    def rx(self, data) -> bytes:
        """ the text of a received info field (PID F0); answers go to the control line queue """
        data = bytes(data)
        act = self.active() or next((x for x in self.links.values() if x.declining()), None)
        busy = self._is_busy()
        if act is not None:
            act.allow_peer = not busy and self._allowed()  # switching off still acts
            text, answers = act.receive(data)
            self._queue(act.family, answers)
        elif busy:
            text = data                             # no request is read; a line split over frames starts anew
            for link in self.links.values():
                link.reset_lines()
        else:
            text = data
            allowed = None
            for link in self.links.values():
                if self.active() is not None:
                    break                           # one family switched on: the other one stays off
                if allowed is None:
                    allowed = self._allowed()
                link.allow_peer = allowed
                self._queue(link.family, link.feed(text))
        self._tell()
        return text

    # -- helpers
    def _is_busy(self) -> bool:
        try:
            return bool(self._busy())
        except Exception as ex:     # unknown: take it as busy, no request is read (fail-closed)
            _log_error('busy', ex)
            return True

    def _allowed(self) -> bool:
        try:
            return bool(self._peer_allowed())
        except Exception as ex:     # a broken setting or UserDB: fail-closed, the frame still goes on (B-0318)
            _log_error('allow_peer', ex)
            return False

    def _queue(self, family: str, outs):
        for out in outs:
            self._out.append((family, out))

    def _tell(self):
        """ one notice when the state changes (on / off / error) """
        act = self.active()
        now = f'{act.family}:{act.state()}' if act is not None else ''
        if act is not None and act.state() == 'ask' and act.slow:
            now += ':slow'
        err = next((x.error for x in self.links.values() if x.error), '')
        if err:
            now = f'err:{err}'
        if now == self._was:
            return
        self._was = now
        if err:
            self._notice(f'COMP: {err}')
        elif act is None:
            self._notice('COMP: off')
        elif act.state() == 'on':
            self._notice(f'COMP: on ({act.family.upper()})')
        elif act.state() == 'ask' and act.slow:
            self._notice('COMP: no answer to #HUF:ON# yet, the text waits; COMP OFF gives up')
