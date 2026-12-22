"""
TF 2.7 command interpreter (spec §5, §7).

execute() takes the command text (hostmode: data of a command block; terminal mode: the line after ESC)
and returns a Result. The poll command 'G' and the mode switches are carried out by the session
(Result.action), everything else is done here. Own implementation of the documented TF behaviour.
"""
from .channels import ChannelTable, Channel, INFO, STATUS
from .tf_text import (
    R_OK, R_MSG, R_ERR, INVALID_COMMAND, INVALID_EXT_COMMAND, INVALID_VALUE, INVALID_PARAMETER,
    INVALID_CALLSIGN, NO_SOURCE_CALL, CHANNEL_NOT_CONNECTED, CHANNEL_ALREADY, STATION_ALREADY,
    NOT_WHILE_CONNECTED, LINE_IGNORED, MESSAGE_TOO_LONG, NO_MESSAGE, path_text, stamp_text, ctrl_text,
)
from .tfparse import Cursor, TRUE, ERROR, call_base, ascii_upper

UTEXT_MAX = 72
TIMER_MAX = 65535                # [PoPT] @T2/@T3 in 10 ms: a 16-bit word (the TF manuals give no limit, D5)
MON_FILTER_MAX = 8
CH_BUF_LIMIT = 8192             # [PoPT] bytes per channel (spec §7.3), basis for @B

# actions for the session
A_POLL = 'poll'
A_HOST_ON = 'host_on'
A_HOST_OFF = 'host_off'
A_KISS = 'kiss'
A_QRES = 'qres'

# TF defaults (spec §5, Tab. 5); keys of the 'tf_defaults' port config
TF_DEFAULTS = {
    'A': 1, 'E': 1, 'F': 500, 'K': 0, 'M': '', 'N': 10, 'O': 2, 'P': 32, 'R': 1, 'T': 25, 'U': 0,
    'W': 10, 'X': 1, 'Z': 3, '@D': 0, '@F': 0, '@I': 60, '@T2': 150, '@T3': 18000, '@U': 0, '@V': 0,
}


class Result:
    __slots__ = ('code', 'text', 'action', 'arg', 'raw')

    def __init__(self, code=R_OK, text='', action=None, arg=None, raw=None):
        self.code = code
        self.text = text
        self.action = action
        self.arg = arg
        self.raw = raw      # terminal mode: output as is (L listing)

    def __repr__(self):
        return f'Result({self.code}, {self.text!r}, {self.action})'


def ok():
    return Result(R_OK)


def msg(text):
    return Result(R_MSG, str(text))


def err(text):
    return Result(R_ERR, str(text))


def _token(cur: Cursor, limit: int = 12) -> str:
    """ the refused word for the error line: printable ASCII only, at most limit characters """
    start = cur.pos
    while cur.peek() is not None and cur.peek() != 0x20 and cur.pos - start < limit:
        cur.pos += 1
    return ''.join(chr(b) if 0x21 <= b <= 0x7E else '?' for b in cur.data[start:cur.pos])


class TFState:
    """ All TF parameters of one emulator (reset by QRES). """

    def __init__(self, channels: int, defaults=None):
        values = dict(TF_DEFAULTS)
        values.update(defaults or {})
        self.v = values
        self.v.setdefault('Y', channels)
        self.v['Y'] = min(int(self.v['Y']), channels)
        self.mycall = ''
        self.ch0_dest = 'CQ'
        self.ch0_digis = []
        self.utext = b''
        self.european = True
        self.mon_flags = ''             # subset of 'IUSC'
        self.mon_filter = 0             # 0 off, 1 '+' only these, 2 '-' never these
        self.mon_calls = []
        self._set_monitor(str(values.get('M', '')))

    def _set_monitor(self, flags: str):
        self.mon_flags = ''.join(c for c in 'IUSC' if c in flags.upper())

    def link_params(self) -> dict:
        return {'n2': self.v['N'], 'maxframe': self.v['O'], 'irtt': self.v['F'],
                't2': self.v['@T2'], 't3': self.v['@T3']}


class TFCommands:
    def __init__(self, state: TFState, table: ChannelTable, adapter, cfg=None, clock=None):
        self.st = state
        self.table = table
        self.adapter = adapter
        cfg = cfg or {}
        self.version = cfg.get('version', 'PoPT TNC2-EMU (TF2.7 compatible)')
        mycalls = cfg.get('mycalls') or []
        self.allowed_calls = {str(c).upper() for c in mycalls}
        self.radio_params = cfg.get('radio_params', 'virtual')
        self.clock = clock or table.clock
        self.selected = 0               # terminal mode: channel chosen with S
        self.rps = 0                    # loops per second of the port thread (B)
        self.on_radio_param = None      # callback(name, value) if radio_params == 'port'

    # ---------------------------------------------------------------- helpers
    def effective_call(self, ch: Channel) -> str:
        return ch.mycall or self.st.mycall

    def reset_channel(self, ch: Channel):
        ch.reset('', self.st.link_params())

    def init_links(self):
        """ After a change of the channel 0 values: free channels take them over. """
        for ch in self.table.channels:
            if not ch.active:
                self.reset_channel(ch)

    def _call_allowed(self, call: str) -> bool:
        return not self.allowed_calls or call.upper() in self.allowed_calls

    def _set_number(self, cur: Cursor, key: str, low: int, high: int, radio=False) -> Result:
        value = cur.get_number()
        if not low <= value <= high:
            return err(INVALID_VALUE + str(value))
        self.st.v[key] = value
        if radio and self.radio_params == 'port' and self.on_radio_param:
            self.on_radio_param(key, value)
        return ok()

    def _number_cmd(self, cur: Cursor, key: str, low: int, high: int, radio=False) -> Result:
        if not cur.skip_spaces():
            return msg(self.st.v[key])
        return self._set_number(cur, key, low, high, radio)

    # ---------------------------------------------------------------- entry points
    def execute(self, channel: int, line: bytes, hostmode: bool) -> Result:
        cur = Cursor(line)
        if not cur.skip_spaces():
            return ok()
        byte = cur.take()
        letter = ascii_upper(byte)
        cur.skip_spaces()
        if not ('@' <= letter <= 'Z'):
            return err(INVALID_COMMAND + ctrl_text(byte))
        handler = getattr(self, f'cmd_{letter}' if letter != '@' else 'cmd_ext', None)
        if handler is None:
            return err(INVALID_COMMAND + ctrl_text(ord(letter)))
        ch = self.table.get(channel) if channel else None
        return handler(cur, channel, ch, hostmode)

    def data(self, channel: int, payload: bytes) -> Result:
        """ Info (not a command) for a channel (spec §7.3). """
        if not channel:
            if not self.st.mycall:
                return err(NO_SOURCE_CALL)
            if not self.st.v['X']:
                return err(LINE_IGNORED)
            if not self.adapter.send_ui(self.st.mycall, self.st.ch0_dest, list(self.st.ch0_digis), payload):
                return err(LINE_IGNORED)
            return ok()
        ch = self.table.get(channel)
        if not ch.active:
            return ok()                 # TF: dropped silently
        if not self.st.v['X'] or not self.adapter.send(channel, payload):
            return err(LINE_IGNORED)
        return ok()

    # ---------------------------------------------------------------- A..Z
    def cmd_A(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'A', 0, 1)

    def cmd_B(self, cur, channel, ch, host):
        return msg(self.rps)

    def cmd_C(self, cur, channel, ch, host):
        check = bool(self.st.v['@V'])
        if not cur.left():
            return self.channel_path(channel)
        if not channel:
            state, dest = cur.get_call(False)
            if state == TRUE:
                vstate, digis = cur.get_via_list(check)
                if vstate != ERROR:
                    self.st.ch0_dest, self.st.ch0_digis = dest, digis
                    return ok()
            return err(INVALID_CALLSIGN)
        own = self.effective_call(ch)
        if not own:
            return err(NO_SOURCE_CALL)
        state, dest = cur.get_call(check)
        if state != TRUE:
            return err(INVALID_CALLSIGN)
        for other in self.table.channels:
            if not other.active:
                continue
            if other.dest == dest:
                if other is not ch and self.effective_call(other) == own:
                    return err(STATION_ALREADY)
            elif other is ch:
                return err(CHANNEL_ALREADY)
        vstate, digis = cur.get_via_list(check)
        if vstate == ERROR:
            return err(INVALID_CALLSIGN)
        if not self.st.v['X']:
            return err(LINE_IGNORED)
        params = dict(ch.params) or self.st.link_params()
        params['t2'], params['t3'] = self.st.v['@T2'], self.st.v['@T3']
        problem = self.adapter.connect(channel, own, dest, list(digis), params)
        if problem:
            return err(problem)         # [PoPT] the core refused (e.g. no free SSID, port down)
        ch.mycall = own
        ch.dest, ch.digis, ch.active, ch.up = dest, list(digis), True, False
        return ok()

    def channel_path(self, channel) -> Result:
        if not channel:
            return msg(path_text(self.st.ch0_dest, self.st.ch0_digis))
        ch = self.table.get(channel)
        if ch.active:
            return msg(path_text(ch.dest, ch.digis))
        return msg(CHANNEL_NOT_CONNECTED)

    def cmd_D(self, cur, channel, ch, host):
        if not channel:
            return err(INVALID_COMMAND + 'D')
        if ch.active:
            self.adapter.disconnect(channel)
            return ok()
        self.reset_channel(ch)
        return msg(CHANNEL_NOT_CONNECTED)

    def cmd_E(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'E', 0, 1)

    def cmd_F(self, cur, channel, ch, host):
        if not cur.skip_spaces():
            return msg(self.st.v['F'] if not channel else ch.params.get('irtt', self.st.v['F']))
        value = cur.get_number()
        if not value or value > 65535:
            return err(INVALID_VALUE + str(value))
        if value < 16:
            value *= 50                 # seconds -> 10 ms steps / 2 (as TF)
        return self._set_link_param(channel, ch, 'F', 'irtt', value)

    def _set_link_param(self, channel, ch, key, pkey, value) -> Result:
        if not channel:
            self.st.v[key] = value
            self.init_links()
        else:
            ch.params[pkey] = value
            if ch.active:
                self.adapter.set_link_params(channel, {pkey: value})
        return ok()

    def cmd_G(self, cur, channel, ch, host):
        if not host:
            return err(INVALID_COMMAND + 'G')
        if not cur.skip_spaces():
            return Result(R_OK, action=A_POLL, arg=None)
        value = cur.get_number()
        if value > 1:
            return err(INVALID_VALUE + str(value))
        return Result(R_OK, action=A_POLL, arg=value)

    def cmd_H(self, cur, channel, ch, host):
        return err(INVALID_COMMAND + 'H')

    def cmd_I(self, cur, channel, ch, host):
        check = bool(self.st.v['@V'])
        if not cur.skip_spaces():
            return msg(self.st.mycall if not channel else self.effective_call(ch))
        if channel and ch.active:
            return err(NOT_WHILE_CONNECTED)
        state, call = cur.get_call(check)
        if state != TRUE or not self._call_allowed(call):
            return err(INVALID_CALLSIGN)
        if not channel:
            self.st.mycall = call
            self.init_links()
        else:
            ch.mycall = call
            if not self.st.mycall:
                self.st.mycall = call
                self.init_links()
                ch.mycall = call
        return ok()

    def cmd_J(self, cur, channel, ch, host):
        word = cur.rest()[:4].upper()
        if word != b'HOST':
            return err(INVALID_COMMAND + 'J')
        cur.pos += 4
        if not cur.skip_spaces():
            return msg(1 if host else 0)
        value = cur.get_number()
        if value > 1:
            return err(INVALID_VALUE + str(value))
        if bool(value) == host:
            return ok()
        return Result(R_OK, action=A_HOST_ON if value else A_HOST_OFF)

    def cmd_K(self, cur, channel, ch, host):
        if not cur.skip_spaces():
            return msg(f"{self.st.v['K']} {stamp_text(self.clock(), self.st.european)}")
        start = cur.pos
        value = cur.get_number()
        if not cur.left():
            if value > 2:
                return err(INVALID_VALUE + str(value))
            self.st.v['K'] = value
            return ok()
        sep = cur.peek()
        cur.pos = start
        if sep == ord('.'):
            self.st.european = True
        elif sep == ord('/'):
            self.st.european = False
        # [PoPT] date/time are acknowledged, the clock is the system clock (spec §5 K)
        return ok()

    def cmd_L(self, cur, channel, ch, host):
        if host:
            return msg(self.link_numbers(channel))
        if not cur.skip_spaces():
            numbers = range(0, self.table.count + 1)
        else:
            value = cur.get_number()
            if value > self.table.count:
                return err(INVALID_VALUE + str(value))
            numbers = [value]
        return Result(R_OK, raw=b''.join(self.list_line(n) for n in numbers))

    def link_numbers(self, channel) -> str:
        if not channel:
            return f'{self.table.ch0_status.count()} {len(self.table.monitor)}'
        ch = self.table.get(channel)
        info = self.adapter.link_info(channel)
        tries = info.tries if info.state else 0
        return (f'{ch.queue.count(STATUS)} {ch.queue.count(INFO)} {info.to_send} {info.unacked} '
                f'{tries} {info.state}')

    def list_line(self, number) -> bytes:
        """ Terminal mode 'L' line (spec §4.2). """
        mark = '+' if number == self.selected else ' '
        text = f'{mark}({number}) '
        if not number:
            text += path_text(self.st.ch0_dest, self.st.ch0_digis)
            waiting = len(self.table.monitor)
            if waiting:
                text += f'\r\n      receive {waiting}'
            return (text + '\r\n').encode('latin-1', 'replace')
        ch = self.table.get(number)
        waiting = ch.queue.count()
        if ch.active:
            text += path_text(ch.dest, ch.digis)
        if waiting or ch.active:
            text += f'\r\n      receive {waiting}'
        if ch.active:
            info = self.adapter.link_info(number)
            text += f'   send {info.to_send}   unacked {info.unacked}'
            if info.unacked or info.state != 4:
                text += f'   retries {info.tries}'
        return (text + '\r\n').encode('latin-1', 'replace')

    def cmd_M(self, cur, channel, ch, host):
        st = self.st
        if not cur.skip_spaces():
            flags = ''.join(c for c in 'IUSC' if c in st.mon_flags)
            text = flags if any(c in flags for c in 'IUS') else 'N'
            if st.mon_filter:
                text += ' ' + ('+' if st.mon_filter == 1 else '-') + ''.join(' ' + c for c in st.mon_calls)
            return msg(text)
        flags = ''
        mode_n = False
        bad = False
        while cur.left() and not bad:
            char = ascii_upper(cur.take())
            if char in ' ,':
                continue
            if char == 'N':
                if flags:
                    bad = True
                mode_n = True
            elif char in '+-':
                state, calls = cur.get_via_list(False)
                if state == ERROR:
                    bad = True
                    break
                calls = [call_base(c) for c in calls][:MON_FILTER_MAX]
                st.mon_calls = calls
                st.mon_filter = (1 if char == '+' else 2) if calls else 0
            elif char in 'IUSC' and not mode_n:
                flags += char
            else:
                bad = True
        if bad:
            return err(INVALID_PARAMETER)
        if mode_n:
            st.mon_flags = ''
        elif flags:
            st.mon_flags = ''.join(c for c in 'IUSC' if c in flags)
        return ok()

    def cmd_N(self, cur, channel, ch, host):
        if not cur.skip_spaces():
            return msg(self.st.v['N'] if not channel else ch.params.get('n2', self.st.v['N']))
        value = cur.get_number()
        if value > 127:
            return err(INVALID_VALUE + str(value))
        return self._set_link_param(channel, ch, 'N', 'n2', value)

    def cmd_O(self, cur, channel, ch, host):
        if not cur.skip_spaces():
            return msg(self.st.v['O'] if not channel else ch.params.get('maxframe', self.st.v['O']))
        value = cur.get_number()
        if not 1 <= value <= 7:
            return err(INVALID_VALUE + str(value))
        return self._set_link_param(channel, ch, 'O', 'maxframe', value)

    def cmd_P(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'P', 0, 255, radio=True)

    def cmd_Q(self, cur, channel, ch, host):
        if cur.rest()[:3].upper() == b'RES':
            return Result(R_OK, action=A_QRES)
        return err(INVALID_COMMAND + 'Q')

    def cmd_R(self, cur, channel, ch, host):
        # [PoPT] stored only, never switches the PoPT digipeater
        return self._number_cmd(cur, 'R', 0, 1)

    def cmd_S(self, cur, channel, ch, host):
        if host:
            return err(INVALID_COMMAND + 'S')
        if not cur.skip_spaces():
            return msg(self.selected)
        value = cur.get_number()
        if value > self.table.count:
            return err(INVALID_VALUE + str(value))
        self.selected = value
        return Result(R_OK, action='select', arg=value)

    def cmd_T(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'T', 0, 64, radio=True)

    def cmd_U(self, cur, channel, ch, host):
        st = self.st
        if not cur.skip_spaces():
            text = str(st.v['U'])
            if st.utext:
                text += ' ' + ''.join(ctrl_text(b) for b in st.utext)
            return msg(text)
        first = cur.peek()
        if not 0x30 <= first <= 0x39:
            return err(INVALID_PARAMETER)
        value = cur.get_number()
        if value > 2:
            return err(INVALID_VALUE + str(value))
        cur.skip_spaces()
        text = cur.rest()
        if len(text) > UTEXT_MAX:
            return err(MESSAGE_TOO_LONG)
        if text:
            st.utext = bytes(text)
        st.v['U'] = value
        if value and not st.utext:
            st.v['U'] = 0
            return err(NO_MESSAGE)
        return ok()

    def cmd_V(self, cur, channel, ch, host):
        return msg(self.version)

    def cmd_W(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'W', 0, 127, radio=True)

    def cmd_X(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'X', 0, 1)

    def cmd_Y(self, cur, channel, ch, host):
        if not cur.skip_spaces():
            return msg(f"{self.st.v['Y']} ({self.table.active_count()})")
        return self._set_number(cur, 'Y', 0, self.table.count)

    def cmd_Z(self, cur, channel, ch, host):
        return self._number_cmd(cur, 'Z', 0, 3)

    # ---------------------------------------------------------------- @ commands
    def cmd_ext(self, cur, channel, ch, host):
        if not cur.left():
            return ok()
        byte = cur.take()
        letter = ascii_upper(byte)
        cur.skip_spaces()
        if letter == 'B':
            used = sum(c.queue.byte_count() for c in self.table.channels)
            return msg(max(0, (CH_BUF_LIMIT * self.table.count - used) // 32))
        if letter == 'D':
            return self._number_cmd(cur, '@D', 0, 1, radio=True)
        if letter == 'F':
            return self._number_cmd(cur, '@F', 0, 1, radio=True)
        if letter == 'I':
            return self._number_cmd(cur, '@I', 0, 256)
        if letter == 'K':
            if host:
                return err(INVALID_EXT_COMMAND + 'K')
            return Result(R_OK, action=A_KISS)
        if letter == 'S':
            if not channel:
                return err(INVALID_EXT_COMMAND + 'S')
            return msg(self.adapter.link_info(channel).state)
        if letter == 'T':
            which = cur.peek()
            if which not in (ord('2'), ord('3')):
                return err(INVALID_EXT_COMMAND + 'T')
            cur.pos += 1
            key = '@T2' if which == ord('2') else '@T3'
            if not cur.skip_spaces():
                return msg(self.st.v[key])
            # D5 (r42): unit 10 ms like TF; a value that is no number or above a 16-bit word is refused, the old one
            # stays (before: 'x' set 0, any size was taken)
            char = cur.peek()
            if not 0x30 <= char <= 0x39:
                return err(INVALID_VALUE + _token(cur))
            return self._set_number(cur, key, 0, TIMER_MAX)
        if letter == 'U':
            return self._number_cmd(cur, '@U', 0, 1)
        if letter == 'V':
            return self._number_cmd(cur, '@V', 0, 1)
        return err(INVALID_EXT_COMMAND + ctrl_text(byte))
