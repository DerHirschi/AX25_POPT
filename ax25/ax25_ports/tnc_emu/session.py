"""
One emulated TNC2 (spec §3, §4, §8, §14): mode automaton TERMINAL / HOST / KISS / TAPR, hostmode poll logic,
minimal terminal mode and the event entry points for the PoPT side. The TAPR interface lives in tapr.py.

The session is transport-free: the port feeds client bytes with feed() and sends what take_output()
returns. All calls come from one thread (the port thread). Own implementation of the documented
TF 2.7 / WA8DED behaviour.
"""
import time

from cfg.logger_config import logger
from .adapter import CoreAdapter
from .channels import ChannelTable, MonitorFrame, INFO, STATUS
from .commands import TFState, TFCommands, A_POLL, A_HOST_ON, A_HOST_OFF, A_KISS, A_QRES, CH_BUF_LIMIT
from .hostmode import (
    HostParser, resp_short, resp_text, resp_data, resp_xhost, XHOST_CHANNEL,
    C_OK, C_STATUS, C_MON_HEAD, C_MON_HEAD_INFO, C_MON_INFO, C_CONN_INFO,
)
from .tf_text import (
    R_OK, R_ERR, INVALID_CHANNEL, INVALID_EXT_COMMAND, FRAME_TOO_LONG, EV_CONNECTED, EVENTS_LINK_DOWN,
    CRLF, status_text, connect_request_text, stamp_text, terminal_response, terminal_status, encode_text,
)
from .tfparse import call_base
from .tapr import TaprMode, status_texts as tapr_status_text

MODE_TERMINAL = 'terminal'
MODE_HOST = 'host'
MODE_KISS = 'kiss'
MODE_TAPR = 'tapr'
MODES = (MODE_TERMINAL, MODE_HOST, MODE_KISS, MODE_TAPR)

DEFAULT_CHANNELS = 10
MAX_CHANNELS = 27
LINE_MAX = 256                  # terminal line incl. CR (spec §4.1)
CH_RX_MAX = 8 * CH_BUF_LIMIT    # [PoPT] unread RX bytes per channel; above: link cut (HAERTE R40 MUSS-4)

ESC, CR, LF, BS, DEL, BEL, TAB = 0x1B, 0x0D, 0x0A, 0x08, 0x7F, 0x07, 0x09
CTRL_Q, CTRL_R, CTRL_S, CTRL_U, CTRL_X = 0x11, 0x12, 0x13, 0x15, 0x18


class TncSession:
    """
    cfg keys (all optional): channels, start_mode, resync_timeout, tf_defaults, mycalls, version,
    signon, radio_params. kiss_handler: object with feed(data) used in KISS mode (step T7); without
    it '@K' is refused.
    """

    def __init__(self, adapter: CoreAdapter = None, cfg=None, clock=time.time, mono=time.monotonic,
                 kiss_handler=None):
        cfg = dict(cfg or {})
        self.cfg = cfg
        self.adapter = adapter or CoreAdapter()
        self.clock = clock
        self.mono = mono
        self.kiss_handler = kiss_handler
        self.on_log = None                  # callback(text): logbook entries (spec §11)
        count = int(cfg.get('channels', DEFAULT_CHANNELS))
        self.channel_count = max(1, min(MAX_CHANNELS, count))
        start = cfg.get('start_mode', MODE_TERMINAL)
        self.start_mode = start if start in MODES else MODE_TERMINAL
        self.version = cfg.get('version', 'PoPT TNC2-EMU (TF2.7 compatible)')
        self.signon = cfg.get('signon', f'PoPT TNC2-Emulator (TF 2.7 kompatibel) - '
                                        f'{self.channel_count} Channel')
        self.client = False
        self._out = bytearray()
        self.parser = HostParser(cfg.get('resync_timeout', 0), mono)
        self.mode = self.start_mode
        self.tapr = TaprMode(self)
        self._new_state()

    # ---------------------------------------------------------------- setup / reset
    def _new_state(self):
        self.table = ChannelTable(self.channel_count, self.clock)
        self.state = TFState(self.channel_count, self.cfg.get('tf_defaults'))
        self.cmds = TFCommands(self.state, self.table, self.adapter,
                               {'version': self.version, 'mycalls': self.cfg.get('mycalls'),
                                'radio_params': self.cfg.get('radio_params', 'virtual')},
                               self.clock)
        self.cmds.init_links()
        self._incoming = set()
        self._reset_input()

    def _reset_input(self):
        self.parser.reset()
        self._line = bytearray()
        self._is_cmd = False
        self._parked = None             # line put aside by ^R
        self._held = False              # output stopped by XOFF (Z bit 1)

    def _log(self, text: str):
        if self.on_log:
            self.on_log(text)

    def _set_mode(self, mode: str):
        if mode != self.mode:
            self._log(f'mode {self.mode} -> {mode}')
        self.mode = mode
        self._reset_input()
        if mode == MODE_TAPR:
            self.tapr.enter()
        if mode == MODE_TERMINAL:
            self._terminal_flush()

    def cold_start(self):
        """ QRES: drop all links, default values, start mode. """
        self._log('QRES')
        self.adapter.reset()
        self._new_state()
        self.mode = self.start_mode
        self.tapr.reset()
        if self.mode in (MODE_TERMINAL, MODE_TAPR):
            self._put_signon()
        if self.mode == MODE_TAPR:
            self.tapr.enter()

    def leave_kiss(self):
        """ KISS command 0xFF (spec §6): back to the start mode, TF parameters stay. """
        mode = self.start_mode if self.start_mode != MODE_KISS else MODE_TERMINAL
        if mode == MODE_TAPR:
            self._put_signon()          # before the prompt that _set_mode puts out
        self._set_mode(mode)
        if self.mode == MODE_TERMINAL:
            self._put_signon()

    def _put_signon(self):
        self._out += encode_text(self.signon) + CRLF

    def client_connected(self, connected: bool):
        self.client = bool(connected)
        self._reset_input()
        # Fehlerjagd R42 B2: a half KISS frame of the old client must not be ended by the new client's FEND
        reset_kiss = getattr(self.kiss_handler, 'reset', None)
        if reset_kiss is not None:
            reset_kiss()
        if connected and self.mode == MODE_TERMINAL:
            self._put_signon()
        elif connected and self.mode == MODE_TAPR:
            self._put_signon()
            self.tapr.enter()

    # ---------------------------------------------------------------- I/O
    def _is_held(self) -> bool:
        return self._held and self.mode == MODE_TERMINAL and bool(self.state.v['Z'] & 2)

    def take_output(self) -> bytes:
        if self._is_held():
            return b''
        out = bytes(self._out)
        self._out = bytearray()
        return out

    def feed(self, data: bytes):
        data = bytes(data)
        while data:
            if self.mode == MODE_HOST:
                data = self._feed_host(data)
            elif self.mode == MODE_KISS:
                if self.kiss_handler is not None:
                    self.kiss_handler.feed(data)
                data = b''
            elif self.mode == MODE_TAPR:
                data = self.tapr.feed(data)
            else:
                data = self._feed_terminal(data)

    # ---------------------------------------------------------------- hostmode
    def _feed_host(self, data: bytes) -> bytes:
        """ Handles blocks until a mode change; returns the bytes left for the new mode. """
        for pos in range(len(data)):
            for block in self.parser.feed(data[pos:pos + 1]):
                self._host_block(block)
                if self.mode != MODE_HOST:
                    return data[pos + 1:]
        return b''

    def _host_block(self, block):
        channel = block.channel
        if channel == XHOST_CHANNEL and block.is_cmd and block.data[:1].upper() == b'G':
            self._out += resp_xhost(self.table.pending_list())
            return
        if channel > self.channel_count:
            self._out += resp_text(channel, R_ERR, INVALID_CHANNEL)
            return
        if block.is_cmd:
            res = self.cmds.execute(channel, block.data, True)
        else:
            res = self.cmds.data(channel, block.data)
        if res.action == A_POLL:
            self._out += self.poll(channel, res.arg)
        elif res.action == A_QRES:
            self.cold_start()           # no answer (spec §8.6)
        elif res.action == A_HOST_OFF:
            self._out += resp_short(channel, C_OK)
            self._set_mode(MODE_TERMINAL)
        elif res.code == R_OK:
            self._out += resp_short(channel, C_OK)
        else:
            self._out += resp_text(channel, res.code, res.text)

    def _stamp(self, ts: float) -> str:
        return ' - ' + stamp_text(ts, self.state.european)

    def poll(self, channel: int, which=None) -> bytes:
        """ G / G0 / G1 (spec §8.3). which: None = all, 0 = info only, 1 = status only. """
        info_ok = which in (None, 0)
        status_ok = which in (None, 1)
        table = self.table
        if not channel:
            if info_ok and table.monitor_rest is not None:
                rest, table.monitor_rest = table.monitor_rest, None
                if len(rest) > 256:
                    rest = FRAME_TOO_LONG.encode()
                return resp_data(0, C_MON_INFO, rest)
            if status_ok and table.ch0_status:
                entry = table.ch0_status.take()
                return resp_text(0, C_STATUS, self._status_line(entry))
            if info_ok and table.monitor:
                frame = table.monitor.popleft()
                header = frame.header
                if self.state.v['K'] == 2:
                    header += self._stamp(frame.stamp)
                if frame.info:
                    table.monitor_rest = bytes(frame.info)
                    return resp_text(0, C_MON_HEAD_INFO, header)
                return resp_text(0, C_MON_HEAD, header)
            return resp_short(0, C_OK)
        kind = None if which is None else (INFO if which == 0 else STATUS)
        entry = table.get(channel).queue.take(kind)
        if entry is None:
            return resp_short(channel, C_OK)
        if entry.kind == INFO:
            return resp_data(channel, C_CONN_INFO, entry.data)
        return resp_text(channel, C_STATUS, self._status_line(entry))

    def _status_line(self, entry) -> str:
        text = entry.data
        if self.state.v['K'] >= 1:
            text += self._stamp(entry.stamp)
        return text

    # ---------------------------------------------------------------- terminal mode
    def _echo(self, raw: bytes):
        if self.state.v['E']:
            self._out += raw

    def _feed_terminal(self, data: bytes) -> bytes:
        for pos, byte in enumerate(data):
            if byte in (CTRL_Q, CTRL_S):
                if self.state.v['Z'] & 2:   # XON/XOFF output control (spec §4.2)
                    self._held = byte == CTRL_S
                continue
            if byte == CTRL_R:
                self._redisplay()
                continue
            if self._parked is not None:
                continue                    # input ignored until the next ^R (spec §4.1)
            if byte == CR:
                self._echo(CRLF)
                line, is_cmd = bytes(self._line), self._is_cmd
                self._line = bytearray()
                self._is_cmd = False
                self._terminal_line(line, is_cmd)
                if self.mode != MODE_TERMINAL:
                    return data[pos + 1:]
                continue
            if byte in (BS, DEL):
                if self._line:
                    self._line.pop()
                    self._echo(b'\x08 \x08')
                elif self._is_cmd:
                    self._is_cmd = False
                    self._echo(b'\x08 \x08')
                continue
            if byte in (CTRL_U, CTRL_X):
                if self._line or self._is_cmd:
                    self._echo(CRLF)
                self._line = bytearray()
                self._is_cmd = False
                continue
            if byte == ESC and not self._line and not self._is_cmd:
                self._is_cmd = True
                self._echo(b'*')
                continue
            if len(self._line) >= LINE_MAX - 1:
                self._out += bytes((BEL,))
                continue
            self._line.append(byte)
            self._echo(bytes((byte,)) if byte >= 0x20 or byte in (BEL, TAB) else b'.')
        self._terminal_flush()
        return b''

    def _redisplay(self):
        """ ^R: first one puts the line aside and shows waiting output, the second brings it back. """
        if self._parked is None:
            self._parked = (bytes(self._line), self._is_cmd)
            self._line = bytearray()
            self._is_cmd = False
            self._echo(CRLF)
            return
        line, is_cmd = self._parked
        self._parked = None
        self._line = bytearray(line)
        self._is_cmd = is_cmd
        shown = bytes(b if b >= 0x20 or b in (BEL, TAB) else 0x2E for b in line)
        self._echo((b'*' if is_cmd else b'') + shown)

    def _terminal_line(self, line: bytes, is_cmd: bool):
        channel = self.cmds.selected
        if not is_cmd:
            res = self.cmds.data(channel, line + b'\r')
            if res.code != R_OK:
                self._out += terminal_response(res.code, res.text)
            self._terminal_flush()
            return
        res = self.cmds.execute(channel, line, False)
        if res.action == A_KISS:
            if self.kiss_handler is None:
                self._out += terminal_response(R_ERR, INVALID_EXT_COMMAND + 'K')
                return
            self._set_mode(MODE_KISS)
            return
        if res.action == A_QRES:
            self.cold_start()
            return
        if res.action == A_HOST_ON:
            self._set_mode(MODE_HOST)
            return
        if res.raw is not None:
            self._out += res.raw
        else:
            self._out += terminal_response(res.code, res.text)
        self._terminal_flush()

    def _terminal_flush(self):
        """ Terminal mode: put out what is waiting for the selected channel, ch0 status, monitor. """
        if self.mode == MODE_TAPR:
            self.tapr.flush()
            return
        if self.mode != MODE_TERMINAL or self._is_held():
            return
        if self.state.v['Z'] & 1 and (self._line or self._is_cmd):
            return                          # Z flow: no output while a line is typed (spec §4.2)
        table = self.table
        while table.ch0_status:
            self._out += terminal_status(self._status_line(table.ch0_status.take()))
        selected = self.cmds.selected
        ch = table.get(selected) if selected else None
        if ch is not None:
            while ch.queue:
                entry = ch.queue.take()
                if entry.kind == STATUS:
                    self._out += terminal_status(self._status_line(entry))
                else:
                    data = entry.data
                    if self.state.v['A']:
                        data = data.replace(b'\r', b'\r\n')
                    self._out += data
        show_monitor = ch is None or not ch.active or 'C' in self.state.mon_flags
        while table.monitor:
            frame = table.monitor.popleft()
            if not show_monitor:
                continue
            header = frame.header
            if self.state.v['K'] == 2:
                header += self._stamp(frame.stamp)
            self._out += encode_text(header) + CRLF
            if frame.info:
                self._out += bytes(frame.info) + CRLF

    # ---------------------------------------------------------------- events from PoPT
    def _active(self) -> bool:
        return self.client and self.mode != MODE_KISS

    def on_link_event(self, channel: int, event: str, call: str, digis=(), frmr: bytes = b''):
        """ Link status of channel n (spec §7.6). """
        ch = self.table.get(channel)
        if event == EV_CONNECTED and ch.up:
            # the same link reported twice (review R20a MUSS-1): no second message, no second Ctext on air
            self._log(f'({channel}) connected {call} reported again, ignored')
            return
        if self.mode == MODE_TAPR:
            ch.queue.put_status(tapr_status_text(event, call, digis), self.clock())
        else:
            ch.queue.put_status(status_text(channel, event, call, digis, frmr), self.clock())
        if event == EV_CONNECTED:
            ch.active = ch.up = True
            ch.dest, ch.digis = call, list(digis)
            if channel in self._incoming and self.state.v['U'] and self.state.utext:
                self.adapter.send(channel, self.state.utext + b'\r')
            self._log(f'({channel}) connected {call}')
        elif event in EVENTS_LINK_DOWN:
            self._incoming.discard(channel)
            self.cmds.reset_channel(ch)
            self._log(f'({channel}) {event} {call}')
        if self.mode == MODE_TAPR:
            self.tapr.link_event(channel, event)
        self._terminal_flush()

    def on_rx_data(self, channel: int, data: bytes):
        """ Info received on a connected channel. """
        data = bytes(data)
        if not data:
            return
        if (self.mode == MODE_TERMINAL and self.state.v['U'] == 2 and data.startswith(b'//Q')
                and self.table.get(channel).active):
            self.adapter.disconnect(channel)
            return
        ch = self.table.get(channel)
        if ch.overflow:
            return                      # cut already, the rest of this link is dropped
        if ch.queue.byte_count() + len(data) > CH_RX_MAX:
            # the client does not take the data (or there is none): never grow without a limit - cut the
            # link like the RX queue of the core adapter does (core_adapter.ChannelBinder.on_rx)
            ch.overflow = True
            self._log(f'({channel}) RX buffer full ({CH_RX_MAX} bytes unread), link {ch.dest} cut')
            logger.warning(f'TNC2-EMU: channel {channel}: {CH_RX_MAX} bytes not read by the client, '
                           f'link {ch.dest} cut')
            self.adapter.disconnect(channel)
            return
        ch.queue.put_info(data, self.clock())
        self._terminal_flush()

    def incoming_connect(self, own_call: str, call: str, digis=()) -> int:
        """
        A SABM for one of the emulator's calls (spec §7.5). Returns the channel taking the link,
        0 = refuse (DM).
        """
        if not self._active():
            return 0
        ch = None
        if self.table.active_count() < self.state.v['Y']:
            ch = self.table.first_free()
        if ch is None:
            self.note_connect_request(call, digis)
            return 0
        ch.mycall = own_call
        ch.dest, ch.digis, ch.active = call, list(digis), True
        self._incoming.add(ch.number)
        return ch.number

    def note_connect_request(self, call: str, digis=()):
        """ A connect that was refused (DM): 'CONNECT REQUEST fm' on channel 0 (spec §7.5). """
        if not self._active():
            return
        self.table.ch0_status.put_status(connect_request_text(call, digis), self.clock())
        self._terminal_flush()

    def free_links(self) -> int:
        """ How many incoming links the session would take now (0 without client or in KISS). """
        if not self._active():
            return 0
        limit = min(int(self.state.v['Y']), self.channel_count)
        return max(0, limit - self.table.active_count())

    def monitor_wanted(self) -> bool:
        """ Does the session show monitor frames at all now (client, not KISS, M not N)? """
        return self._active() and any(c in self.state.mon_flags for c in 'IUS')

    def on_monitor(self, kind: str, calls, header: str, info=None):
        """
        One monitored frame (spec §9). kind: 'I', 'U' (UI) or 'S' (all other); calls: source,
        destination and digis; info: data of I/UI frames or None.
        """
        if not self._active():
            return
        st = self.state
        if kind not in ('I', 'U'):
            kind = 'S'
        if kind not in st.mon_flags:
            return
        if st.mon_filter:
            hit = any(call_base(c) in st.mon_calls for c in calls)
            if hit != (st.mon_filter == 1):
                return
        self.table.monitor.append(MonitorFrame(header, bytes(info) if info else None, self.clock()))
        self._terminal_flush()
