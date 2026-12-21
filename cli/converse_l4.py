""" Converse host link over a NET/ROM L4 service circuit (mode 'l4', TNN port 255).

The circuit comes from the routing engine of DEV-NetRom (agreed NETROM>CONVERSE-2/3):

    handle = engine.l4_service_connect(own_call, dest, on_data, on_state)
    handle.send(bytes); handle.close()
    on_data(bytes)              data of the partner
    on_state(state)             'up' / 'connected': circuit open; anything else ('disc', 'busy',
                                'failure'): ended, exactly once
    handle.send() is False when the circuit is not up or more than 16 KiB are unacknowledged
    (NETROM>CONVERSE-4); the callbacks come from the routing core task, never from inside
    l4_service_connect, send or close.

L4HostLink looks like the part of an AX25Conn that LocalConverse uses for a host link
(send_data, conn_disco, l3_state_id, get_tx_buff_len, cli.reset_input/cli_exec), so the
handshake ('convers', then /..HOST) and the engine are the same as over AX.25. The callbacks may
come from any thread; LocalConverse and the engine have their own locks.
"""
import threading

from cfg.logger_config import logger
from cli.cli_frontends.cliConvLink import LineAssembler

UP_STATES = ('up', 'connected')


class L4HostLink:
    port_id = None              # no radio port: a port reinit never closes it

    def __init__(self, converse, dest: str):
        self._converse   = converse
        self._lines      = LineAssembler()
        self._lock       = threading.Lock()
        self._handle     = None
        self._ended      = False
        self._early      = []   # data that came before attach()
        self._refused    = False    # the circuit refused data: closed, waiting for its end
        self.to_call_str = str(dest)
        self.l3_state_id = 0    # 5 = circuit up, like AX.25 state 5
        self.cli         = self

    # ------------------------------------------------------------------ setup
    def attach(self, handle):
        with self._lock:
            self._handle = handle
            early, self._early = self._early, []
            ended = self._ended
        if ended and handle is not None:
            self._close_handle(handle)
        for data in early:
            self.cli_exec(data)

    @property
    def ended(self) -> bool:
        return self._ended

    # ------------------------------------------------------------------ callbacks of the circuit
    def on_data(self, data):
        with self._lock:
            if self._ended:
                return
            if self._handle is None:
                self._early.append(bytes(data))
                return
        self.cli_exec(data)

    def on_state(self, state):
        if str(state).lower() in UP_STATES:
            if not self._ended:
                self.l3_state_id = 5
            return
        self._end()

    # ------------------------------------------------------------------ AX25Conn part used by LocalConverse
    def send_data(self, data, use_prp=False):
        handle = self._handle
        if handle is None or self._ended or self._refused:
            return False
        try:
            ok = handle.send(bytes(data))
        except Exception as ex:
            logger.warning(f"Converse: sending on the NET/ROM host link to {self.to_call_str} failed: {ex}")
            ok = False
        if ok is False:
            # a lost line breaks the state of both hosts: close the circuit; its end ('disc')
            # comes later from the routing core task, never from inside close(), so the engine
            # that called us is not re-entered here
            self._refused = True
            self._converse.note_close_reason(self, 'send queue full')
            self._close_handle(handle)
            return False
        return True

    def conn_disco(self):
        with self._lock:
            handle = None if self._ended else self._handle
        if handle is not None:
            self._close_handle(handle)
        self._end()             # the circuit may not report its end once closed

    @property
    def get_tx_buff_len(self) -> int:
        try:
            return int(getattr(self._handle, 'tx_pending', 0) or 0)
        except (TypeError, ValueError):
            return 0

    get_unACK_buff_len = 0

    # ------------------------------------------------------------------ line input (like ConverseLinkCLI)
    def reset_input(self):
        self._lines.reset()

    def cli_exec(self, inp=b''):
        for line in self._lines.feed(inp):
            if not self._converse.link_line(self, line):
                break
        return ''

    # ------------------------------------------------------------------ helpers
    def _close_handle(self, handle):
        try:
            handle.close()
        except Exception as ex:
            logger.warning(f"Converse: closing the NET/ROM host link to {self.to_call_str} failed: {ex}")

    def _end(self):
        with self._lock:
            if self._ended:
                return
            self._ended = True
            self._early = []
        self.l3_state_id = 0
        self._converse.link_lost(self)
