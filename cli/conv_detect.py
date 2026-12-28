"""
PRIO 113 (R75, DEV-TNC): is the remote station in a converse? One detector per connection, fed with the QSO
text of the connection (RX and our TX). Sketch DEV-TNC/berichte/SKIZZE_P113_CONVERSE_ERKENNEN.md.

Two cases (conv_state):
    'detected'  case A: on a connection we built, the remote node has us in its converse (guessed from the text)
    'here'      case B: the remote station is in OUR converse (cli_type CONV, known, nothing guessed)
    ''          nothing to show

States of the detector (case A):
    OFF    start; a strong line (patterns STRONG) -> CONV, a medium line (MEDIUM) -> MAYBE
    MAYBE  internal, never shown: a second medium line within MAYBE_S -> CONV; a prompt, MAYBE_S without a
           hit or the end of the connection -> OFF
    CONV   shown; 'Converse session terminated', the node prompt or the end of the connection -> OFF.
           No time out: a converse can be silent for hours.
A prompt is the part of a frame after its last line end ('MD0XAA (01:12:36)>'): short, ends with '>' and holds a
call of the connection, or has the shape of the prompt seen last before the converse. A prompt in the same frame
as a strong line undoes the entry (a help page, a quote). With a BBS as the remote station (SID '[...]') nothing
enters CONV without our own 'conv' line in the last CONV_CMD_S (a bulletin that quotes a converse).

Display only: the detector never sends, never runs a command, never changes the CLI. Tk free, no core access,
Python >= 3.8. Text from the air: control characters out, lines over LINE_MAX dropped, anchored patterns.
"""
import re
import time
from typing import Iterable, List, Optional, Tuple

from cfg.constant import CLI_TYP_CONVERSE
from cfg.logger_config import logger
from cli.conv_detect_const import (CALL_TOKEN, CONV_CMD, CONV_CMD_S, CONV_DETECTED, CONV_HERE, CONV_OFF, CTRL, EXIT,
                                   LINE_MAX, MAYBE_S, MEDIUM, PROMPT_MAX, STRONG)

OFF = 'off'
MAYBE = 'maybe'
CONV = 'conv'

_LINE_END = re.compile(r'[\r\n]')
_DIGITS = re.compile(r'\d')


def _text(data) -> str:
    """ bytes of the air -> str, every byte one character (latin-1); the patterns are ASCII """
    if isinstance(data, str):
        text = data
    else:
        text = bytes(data or b'').decode('latin-1')
    return CTRL.sub('', text)


def _prompt_like(rest: str) -> bool:
    """ the form of a prompt: short, ends with '>', no chat or system line """
    line = rest.strip()
    return bool(line) and len(line) <= PROMPT_MAX and line.endswith('>') and line[0] not in '<*'


def _shape(line: str) -> str:
    return _DIGITS.sub('9', line.strip())


class ConvDetect:
    """ the converse state of one connection (case A), from its QSO text """

    def __init__(self):
        self.state = OFF
        self._rest = ''                 # start of a line cut by the frame end
        self._maybe_since = 0.0
        self._conv_cmd_at = None        # our last 'conv' line (time)
        self._prompt_shape = ''         # shape of the last prompt seen while OFF

    # ------------------------------------------------------------------ input
    def feed_rx(self, data, now: Optional[float] = None, calls: Iterable[str] = (), is_bbs: bool = False) -> bool:
        """ text of the remote station; True if shown() changed """
        now = time.time() if now is None else now
        before = self.shown()
        lines, rest = self._split(_text(data))
        prompt = self._is_prompt(rest, calls)
        if self.state == MAYBE and now - self._maybe_since > MAYBE_S:
            self.state = OFF
        conv_cmd = self._conv_cmd_at is not None and now - self._conv_cmd_at <= CONV_CMD_S
        strong = medium = exit_ = False
        for line in lines:
            if any(p.match(line) for p in EXIT):
                exit_ = True
                strong = medium = False         # what came before the exit line is over
            elif any(p.match(line) for p in STRONG) and (not line.startswith('conversd') or '/HELP' in line):
                strong = True
                exit_ = False
            elif any(p.match(line) for p in MEDIUM):
                medium = True
        if exit_ or prompt:
            self.state = OFF
        elif strong and not (is_bbs and not conv_cmd):
            self.state = CONV
        elif strong or medium:
            if self.state == OFF:
                if conv_cmd and not is_bbs:
                    self.state = CONV
                else:
                    self.state = MAYBE
                    self._maybe_since = now
            elif self.state == MAYBE and (not is_bbs or conv_cmd):
                self.state = CONV
        if self.state == OFF and _prompt_like(rest):
            self._prompt_shape = _shape(rest)       # the node's prompt, also one without a call of the connection
        self._rest = '' if prompt else rest
        return self.shown() != before

    def feed_tx(self, data, now: Optional[float] = None) -> bool:
        """ our own text to the remote station: a 'conv' line only helps the next RX (never a change itself) """
        now = time.time() if now is None else now
        for line in _LINE_END.split(_text(data)):
            if CONV_CMD.match(line.strip()):
                self._conv_cmd_at = now
        return False

    def set_conv_station(self) -> bool:
        """ the remote station is a converse server (SID {...-Conv-...}): there is only converse """
        before = self.shown()
        self.state = CONV
        return self.shown() != before

    def reset(self) -> bool:
        before = self.shown()
        self.state = OFF
        self._rest = ''
        self._conv_cmd_at = None
        return self.shown() != before

    def shown(self) -> bool:
        return self.state == CONV

    # ------------------------------------------------------------------ lines
    def _split(self, text: str) -> Tuple[List[str], str]:
        """ whole lines of this frame (with the rest of the last one) and the rest after the last line end """
        parts = _LINE_END.split(self._rest + text)
        rest = parts.pop()
        if len(rest) > LINE_MAX:
            rest = ''
        return [p for p in parts if p and len(p) <= LINE_MAX], rest

    def _is_prompt(self, rest: str, calls: Iterable[str]) -> bool:
        if not _prompt_like(rest):
            return False
        line = rest.strip()
        if self._prompt_shape and _shape(line) == self._prompt_shape:
            return True
        tokens = {t.upper() for t in CALL_TOKEN.findall(line.upper())}
        bases = {t.split('-')[0] for t in tokens}
        for call in calls or ():
            call = str(call or '').upper()
            if call and (call in tokens or call.split('-')[0] in bases):
                return True
        return False


# ---------------------------------------------------------------------- the connection side
def conv_state(conn) -> str:
    """ for the channel snapshot (chan_port.state_row 'conv'): CONV_HERE, CONV_DETECTED or CONV_OFF """
    try:
        if str(getattr(conn, 'cli_type', '') or '') == CLI_TYP_CONVERSE:
            return CONV_HERE
        det = conn.__dict__.get('_conv_det')
        return CONV_DETECTED if det is not None and det.shown() else CONV_OFF
    except Exception:       # noqa: BLE001 - a display field only
        return CONV_OFF


def conv_tap(conn, direction: str, data, now: Optional[float] = None) -> None:
    """ the QSO text of a connection ('RX' / 'TX', ax25Connection and NET/ROM L4 _send_gui_QSO_*). Case A only on
        connections we built; on every connection a change of conv_state() is told to the user interface
        (channel_changed 'buttons'). Never raises into the RX/TX path """
    try:
        before = conn.__dict__.get('_conv_shown', CONV_OFF)
        if not getattr(conn, 'is_incoming_conn', False):
            det = conn.__dict__.get('_conv_det')
            if det is None:
                det = conn.__dict__['_conv_det'] = ConvDetect()
            if direction == 'TX':
                det.feed_tx(data, now)
            else:
                ident = getattr(getattr(conn, 'cli', None), 'stat_identifier', None)
                typ = str(getattr(ident, 'typ', '') or '')
                if typ == 'CONVERS':
                    det.set_conv_station()
                det.feed_rx(data, now, calls=_calls(conn), is_bbs=typ == 'BBS')
        after = conv_state(conn)
        if after != before:
            conn.__dict__['_conv_shown'] = after
            events = getattr(getattr(conn, '_popt_handler', None), 'ui_events', None)
            if events is not None:
                events.publish('channel_changed', what='buttons')
    except Exception as ex:     # noqa: BLE001 - display only, the RX/TX path goes on
        logger.debug(f"converse detection: {ex!r}")


def _calls(conn) -> List[str]:
    calls = [str(getattr(conn, 'to_call_str', '') or '')]
    calls += [str(c) for c in (getattr(conn, 'via_calls', None) or []) if isinstance(c, str)]
    return [c for c in calls if c]
