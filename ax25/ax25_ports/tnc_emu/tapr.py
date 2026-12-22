"""
TAPR command interface of the TNC2 emulator (plan T10, spec §14): command mode with the prompt 'cmd:',
converse and transparent mode, the core commands of a TAPR TNC-2.

The TAPR commands are translated into the TF commands of TFCommands (channel 0 = unproto, channel 1 =
the one stream), so both interfaces share one state. Only stream A (channel 1) is used. Own code after the
documented TAPR behaviour; the user texts ('cmd:', '*** CONNECTED to', '?EH', 'was') are interface texts.
"""
import re

from .channels import STATUS
from .tf_text import (
    R_ERR, R_MSG, CRLF, EV_CONNECTED, EV_DISCONNECTED, EV_BUSY, EV_FAILURE, EVENTS_LINK_DOWN, EVENT_TEXT,
    path_text, call_text, encode_text,
)

SUB_CMD, SUB_CONV, SUB_TRANS = 'cmd', 'conv', 'trans'

PROMPT = b'cmd:'
STREAM = 1                      # the one connection channel of the TAPR interface
LINE_MAX = 256
GUARD_S = 1.0                   # CMDTIME: silence before the three ^C that leave transparent mode
CTRL_C, CR, LF, BS, DEL, BEL, TAB, CTRL_U, CTRL_X = 0x03, 0x0D, 0x0A, 0x08, 0x7F, 0x07, 0x09, 0x15, 0x18

EH = '?EH'
BAD = '?bad parameter'
NO_KISS = '?KISS not available'

ON_WORDS = ('ON', 'YES', 'Y', '1')
OFF_WORDS = ('OFF', 'NO', 'N', '0')


def _onoff(value) -> str:
    return 'ON' if value else 'OFF'


# TF monitor header of monitor.tf_header(): 'fm SRC to DST [via D1 D2*] ctl CTL [pid NN]'
_TF_HEAD = re.compile(r'^fm (\S+) to (\S+)(?: via (.+?))? ctl (\S+)')


def tnc2_monitor(tf_header: str, info, stamp: str = '', headerln: bool = False) -> bytes:
    """ Fehlerjagd R42 F2: a monitored frame the way a TAPR TNC-2 shows it and APRS programs (Xastir, YAAC,
    UI-View) parse it: 'SRC>DST,D1,D2*:info' on one line (HEADERLN ON: info on the next line). Frames without
    info: 'SRC>DST <CTL>'. A header of another form is shown as it is, followed by the info line. """
    match = _TF_HEAD.match(str(tf_header))
    if match is None:
        out = encode_text(str(tf_header) + stamp) + CRLF
        return out + (bytes(info) + CRLF if info else b'')
    src, dst, via, ctl = match.groups()
    head = f'{src}>{dst}' + ''.join(',' + digi for digi in (via.split() if via else ())) + stamp
    if not info:
        return encode_text(f'{head} <{ctl}>') + CRLF
    data = bytes(info)
    while data[-1:] in (b'\r', b'\n'):
        data = data[:-1]                # the line end is the TNC's, as on a TNC-2: no empty line after it
    return encode_text(head + ':') + (CRLF if headerln else b'') + data + CRLF


def status_texts(event: str, call: str, digis=()) -> str:
    """ TAPR link messages ('*** ' is added when shown). """
    path = path_text(call, digis)
    if event == EV_CONNECTED:
        return f'CONNECTED to {path}'
    if event == EV_DISCONNECTED:
        return 'DISCONNECTED'
    if event == EV_BUSY:
        return f'{call_text(call)} busy\r\n*** DISCONNECTED'
    if event == EV_FAILURE:
        return 'retry count exceeded\r\n*** DISCONNECTED'
    return f'{EVENT_TEXT[event]} {path}'


class TaprMode:
    """ Lives in the TncSession; all calls come from the port thread. """

    def __init__(self, session):
        self.s = session
        self.reset()

    # ---------------------------------------------------------------- state
    def reset(self):
        """ RESTART / QRES: TAPR-only settings back to the defaults. """
        self.sub = SUB_CMD
        self.line = bytearray()
        self.kiss_on = False
        self.paclen = 128
        self.mon_on = True
        self.mcom = False
        self.mcon = False
        self.headerln = False           # HEADERLN: monitor info on its own line (TNC-2 default OFF)
        self._held_c = 0                # ^C held back in transparent mode
        self._last_byte = None          # monotonic time of the last client byte (guard time)
        self._prompt_due = False
        self._skip_prompt = False

    def enter(self):
        """ Mode TAPR starts (sign-on, RESTART, back from KISS): command mode, one link at most. """
        self.sub = SUB_CMD
        self.line = bytearray()
        self._held_c = 0
        st = self.s.state
        st.v['Y'] = min(int(st.v['Y']), 1)
        self._apply_monitor()
        self.s._out += PROMPT

    def _apply_monitor(self):
        flags = ''
        if self.mon_on:
            flags = 'IU' + ('S' if self.mcom else '') + ('C' if self.mcon else '')
        self.s.state.mon_flags = flags

    # ---------------------------------------------------------------- output helpers
    def _put(self, text: str):
        self.s._out += encode_text(text) + CRLF

    def _prompt(self):
        self.s._out += PROMPT

    def _echo(self, raw: bytes):
        if self.s.state.v['E']:
            self.s._out += raw

    # ---------------------------------------------------------------- input
    def feed(self, data: bytes) -> bytes:
        """ Client bytes; returns the bytes left when the session leaves TAPR (KISS). """
        payload = bytearray()
        now = self.s.mono()
        for pos, byte in enumerate(data):
            if self.sub == SUB_TRANS:
                guard_ok = self._last_byte is None or now - self._last_byte >= GUARD_S
                self._last_byte = now
                if byte == CTRL_C and (self._held_c or guard_ok):
                    self._held_c += 1
                    if self._held_c == 3:
                        self._send(payload)
                        payload = bytearray()
                        self._held_c = 0
                        self.sub = SUB_CMD
                        self.s._out += CRLF + PROMPT
                    continue
                if self._held_c:
                    payload += bytes((CTRL_C,)) * self._held_c
                    self._held_c = 0
                payload.append(byte)
                continue
            self._last_byte = now
            if byte == CTRL_C:
                self.line = bytearray()
                if self.sub == SUB_CONV:
                    self.sub = SUB_CMD
                self.s._out += CRLF + PROMPT
                continue
            if byte == CR:
                self._echo(CRLF)
                line = bytes(self.line)
                self.line = bytearray()
                if self.sub == SUB_CONV:
                    self._send(line + b'\r')
                else:
                    self._command(line)
                    if self.s.mode != 'tapr':
                        return data[pos + 1:]
                    if self.sub == SUB_CMD and not self._skip_prompt:
                        self._prompt()
                    self._skip_prompt = False
                continue
            if byte == LF:
                continue
            if byte in (BS, DEL):
                if self.line:
                    self.line.pop()
                    self._echo(b'\x08 \x08')
                continue
            if byte in (CTRL_U, CTRL_X):
                self.line = bytearray()
                self._echo(b'\\' + CRLF)
                continue
            if len(self.line) >= LINE_MAX - 1:
                self.s._out += bytes((BEL,))
                continue
            self.line.append(byte)
            self._echo(bytes((byte,)) if byte >= 0x20 or byte in (BEL, TAB) else b'.')
        if payload:
            self._send(payload)
        self.flush()
        return b''

    def _send(self, data: bytes):
        """ Converse / transparent data: to the link of stream A, else unproto; PACLEN pieces. """
        if not data:
            return
        cmds = self.s.cmds
        channel = STREAM if cmds.table.get(STREAM).active else 0
        size = self.paclen or 256
        for i in range(0, len(data), size):
            res = cmds.data(channel, bytes(data[i:i + size]))
            if res.code == R_ERR:
                self._put('?' + res.text)
                return

    # ---------------------------------------------------------------- output of PoPT events
    def flush(self):
        """ Link messages, received data and monitor frames for the client. """
        s = self.s
        table = s.table
        out_before = len(s._out)
        while table.ch0_status:
            s._out += CRLF + b'*** ' + encode_text(table.ch0_status.take().data) + CRLF
        ch = table.get(STREAM)
        while ch.queue:
            entry = ch.queue.take()
            if entry.kind == STATUS:
                s._out += CRLF + b'*** ' + encode_text(entry.data) + CRLF
            else:
                data = entry.data
                if s.state.v['A'] and self.sub != SUB_TRANS:
                    data = data.replace(b'\r', b'\r\n')
                s._out += data
        show_monitor = self.sub != SUB_TRANS and (not ch.active or 'C' in s.state.mon_flags)
        while table.monitor:
            frame = table.monitor.popleft()
            if not show_monitor:
                continue
            stamp = s._stamp(frame.stamp) if s.state.v['K'] == 2 else ''
            s._out += tnc2_monitor(frame.header, frame.info, stamp, self.headerln)
        if self._prompt_due or (len(s._out) != out_before and self.sub == SUB_CMD and not self.line):
            self._prompt_due = False
            if self.sub == SUB_CMD:
                self._prompt()

    def link_event(self, channel: int, event: str):
        """ Called by the session after the status entry was queued. """
        if channel != STREAM:
            return
        if event == EV_CONNECTED and self.sub == SUB_CMD:
            self.line = bytearray()
            self.sub = SUB_CONV             # CONMODE CONVERS
        elif event in EVENTS_LINK_DOWN and self.sub != SUB_CMD:
            self.sub = SUB_CMD              # NEWMODE ON: back to command mode
            self._held_c = 0
            self._prompt_due = True

    # ---------------------------------------------------------------- commands
    def _tf(self, letter: str, args: str = '', channel: int = 0):
        return self.s.cmds.execute(channel, encode_text(f'{letter} {args}'.strip()), False)

    def _show_result(self, res) -> bool:
        if res.code == R_ERR:
            self._put('?' + res.text)
            return False
        if res.code == R_MSG and res.text:
            self._put(res.text)
        return True

    def _command(self, line: bytes):
        text = line.decode('latin-1').strip()
        if not text:
            return
        word, _sep, args = text.partition(' ')
        word = word.upper()
        args = args.strip()
        if word == 'K':
            word = 'CONVERS'
        for name, min_len, handler in self.COMMANDS:
            if min_len <= len(word) <= len(name) and name.startswith(word):
                handler(self, name, args)
                return
        self._put(EH)

    def _was(self, name: str, old: str, res):
        if res.code == R_ERR:
            self._put('?' + res.text)
        else:
            self._put(f'was {old}')

    def _bool_arg(self, args: str):
        word = args.split()[0].upper() if args else ''
        if word in ON_WORDS:
            return True
        if word in OFF_WORDS:
            return False
        return None

    def _num_arg(self, args: str):
        try:
            return int(args.split()[0])
        except (IndexError, ValueError):
            return None

    # each handler: (self, name, args)
    def c_mycall(self, name, args):
        old = self.s.state.mycall or 'NOCALL'
        if not args:
            self._put(f'{name} {old}')
            return
        self._was(name, old, self._tf('I', args.split()[0]))

    def c_connect(self, name, args):
        if not args:
            ch = self.s.table.get(STREAM)
            self._put('Link state is: ' + (f'CONNECTED to {path_text(ch.dest, ch.digis)}'
                                           if ch.active else 'DISCONNECTED'))
            return
        self._show_result(self._tf('C', args.replace(',', ' '), STREAM))

    def c_disconnect(self, name, args):
        res = self._tf('D', '', STREAM)
        if res.code == R_MSG:
            self._put('*** not connected')
        else:
            self._show_result(res)

    def c_converse(self, name, args):
        self.sub = SUB_CONV
        self.line = bytearray()

    def c_trans(self, name, args):
        self.sub = SUB_TRANS
        self.line = bytearray()
        self._held_c = 0
        self._last_byte = self.s.mono()

    def c_unproto(self, name, args):
        st = self.s.state
        old = path_text(st.ch0_dest, st.ch0_digis)
        if not args:
            self._put(f'{name} {old}')
            return
        self._was(name, old, self._tf('C', args.replace(',', ' '), 0))

    def _flag(self, name, args, get, set_):
        old = get()
        if not args:
            self._put(f'{name} {_onoff(old)}')
            return
        value = self._bool_arg(args)
        if value is None:
            self._put(BAD)
            return
        set_(value)
        self._put(f'was {_onoff(old)}')

    def c_monitor(self, name, args):
        def set_(v):
            self.mon_on = v
            self._apply_monitor()
        self._flag(name, args, lambda: self.mon_on, set_)

    def c_mcom(self, name, args):
        def set_(v):
            self.mcom = v
            self._apply_monitor()
        self._flag(name, args, lambda: self.mcom, set_)

    def c_mcon(self, name, args):
        def set_(v):
            self.mcon = v
            self._apply_monitor()
        self._flag(name, args, lambda: self.mcon, set_)

    def c_mstamp(self, name, args):
        v = self.s.state.v
        self._flag(name, args, lambda: v['K'] == 2, lambda on: v.__setitem__('K', 2 if on else 0))

    def c_headerln(self, name, args):
        def set_(v):
            self.headerln = v
        self._flag(name, args, lambda: self.headerln, set_)

    def c_echo(self, name, args):
        v = self.s.state.v
        self._flag(name, args, lambda: bool(v['E']), lambda on: v.__setitem__('E', int(on)))

    def c_autolf(self, name, args):
        v = self.s.state.v
        self._flag(name, args, lambda: bool(v['A']), lambda on: v.__setitem__('A', int(on)))

    def c_kiss(self, name, args):
        def set_(v):
            self.kiss_on = v
        self._flag(name, args, lambda: self.kiss_on, set_)

    def c_cmsg(self, name, args):
        v = self.s.state.v
        old = bool(v['U'])
        if not args:
            self._put(f'{name} {_onoff(old)}')
            return
        value = self._bool_arg(args)
        if value is None:
            self._put(BAD)
            return
        self._was(name, _onoff(old), self._tf('U', '1' if value else '0'))

    def c_ctext(self, name, args):
        st = self.s.state
        old = st.utext.decode('latin-1')
        if not args:
            self._put(f'{name} {old}')
            return
        self._was(name, old, self._tf('U', f"{st.v['U']} {args}"))

    def _number(self, name, args, old, letter, low, high, show=None):
        if not args:
            self._put(f'{name} {old}')
            return
        value = self._num_arg(args)
        if value is None or not low <= value <= high:
            self._put(BAD)
            return
        self._was(name, str(old), self._tf(letter, str(show(value) if show else value)))

    def c_maxframe(self, name, args):
        self._number(name, args, self.s.state.v['O'], 'O', 1, 7)

    def c_retry(self, name, args):
        self._number(name, args, self.s.state.v['N'], 'N', 0, 127)

    def c_frack(self, name, args):
        self._number(name, args, max(1, self.s.state.v['F'] // 50), 'F', 1, 15)

    def c_txdelay(self, name, args):
        self._number(name, args, self.s.state.v['T'], 'T', 0, 64)

    def c_users(self, name, args):
        self._number(name, args, self.s.state.v['Y'], 'Y', 0, 1)

    def c_paclen(self, name, args):
        if not args:
            self._put(f'{name} {self.paclen}')
            return
        value = self._num_arg(args)
        if value is None or not 0 <= value <= 255:
            self._put(BAD)
            return
        old, self.paclen = self.paclen, value
        self._put(f'was {old}')

    def c_restart(self, name, args):
        if self.kiss_on:
            self._kiss_now()
            return
        self.s.cold_start()             # QRES: links dropped, defaults, sign-on and prompt again
        self._skip_prompt = True

    def c_kissm(self, name, args):
        self._kiss_now()

    def _kiss_now(self):
        session = self.s
        if session.kiss_handler is None:
            self._put(NO_KISS)
            return
        self.kiss_on = False
        session._set_mode('kiss')

    def c_display(self, name, args):
        st = self.s.state
        lines = [
            f'AUTOLF {_onoff(st.v["A"])}', f'CMSG {_onoff(st.v["U"])}', f'CTEXT {st.utext.decode("latin-1")}',
            f'ECHO {_onoff(st.v["E"])}', f'FRACK {max(1, st.v["F"] // 50)}', f'HEADERLN {_onoff(self.headerln)}',
            f'KISS {_onoff(self.kiss_on)}',
            f'MAXFRAME {st.v["O"]}', f'MCOM {_onoff(self.mcom)}', f'MCON {_onoff(self.mcon)}',
            f'MONITOR {_onoff(self.mon_on)}', f'MSTAMP {_onoff(st.v["K"] == 2)}',
            f'MYCALL {st.mycall or "NOCALL"}', f'PACLEN {self.paclen}', f'RETRY {st.v["N"]}',
            f'TXDELAY {st.v["T"]}', f'UNPROTO {path_text(st.ch0_dest, st.ch0_digis)}', f'USERS {st.v["Y"]}',
        ]
        for line in lines:
            self._put(line)

    # (full name, shortest abbreviation, handler); the first match wins
    COMMANDS = (
        ('AUTOLF', 2, c_autolf),
        ('CONNECT', 1, c_connect),
        ('CONVERS', 4, c_converse),
        ('CMSG', 4, c_cmsg),
        ('CTEXT', 2, c_ctext),
        ('DISCONNECT', 1, c_disconnect),
        ('DISPLAY', 4, c_display),
        ('ECHO', 1, c_echo),
        ('FRACK', 2, c_frack),
        ('HEADERLN', 3, c_headerln),
        ('KISSM', 5, c_kissm),
        ('KISS', 2, c_kiss),
        ('MONITOR', 1, c_monitor),
        ('MAXFRAME', 2, c_maxframe),
        ('MCOM', 4, c_mcom),
        ('MCON', 4, c_mcon),
        ('MSTAMP', 2, c_mstamp),
        ('MYCALL', 2, c_mycall),
        ('PACLEN', 1, c_paclen),
        ('RESTART', 7, c_restart),
        ('RETRY', 2, c_retry),
        ('TRANS', 1, c_trans),
        ('TXDELAY', 2, c_txdelay),
        ('UNPROTO', 1, c_unproto),
        ('USERS', 2, c_users),
    )

