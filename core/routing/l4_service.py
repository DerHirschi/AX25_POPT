"""NET/ROM L4 service circuits (Converse host links, TNN conversd port 255 over L4).

engine.l4_service_connect(own_call, dest, on_data, on_state) -> (ServiceLink | None, text)

A service circuit has no channel, no station CLI and no GUI window: the owner (e.g. the
Converse host link of DEV-Converse) gets the received bytes and the state changes as
callbacks and sends with handle.send().

Threads: the routing worker never runs owner code (it holds db.lock; a hanging callback
would stop L3 - the MD1TES hang). It only queues events on the handle; the core thread
(engine.core_task, no lock) hands them to on_data / on_state in arrival order. The owner may
call send() / close() / tx_pending from any thread.

States reported to on_state: 'connected', then one end: 'disc' (the other side or close()),
'busy' (choked / refused), 'failure' (no route, timeout, routing stopped).
"""
import itertools
import threading
from collections import deque

from cfg.logger_config import logger

MAX_SERVICES = 16           # open service circuits at the same time
TX_LIMIT = 16384            # bytes not yet acknowledged; send() refuses above
END_STATES = ('disc', 'busy', 'failure')
_uid = itertools.count(1)


class ServiceLink:
    """Handle of one service circuit. Attributes uid, circuit, LINK_Connection, ch_index and
    port_ok are what the L4 core and the circuit snapshot read from a session."""

    LINK_Connection = None
    ch_index = 0
    port_ok = None

    def __init__(self, engine, own_call: str, dest: str, on_data, on_state):
        self._engine = engine
        self.uid = f'SV{next(_uid):04d}'
        self.own_call = own_call
        self.dest = dest
        self._circuit = None
        self.state = 'setup'          # setup -> connected -> disc | busy | failure
        self._on_data = on_data
        self._on_state = on_state
        self._events = deque()        # (kind, value) from the worker, handed out by the core thread
        self._lock = threading.Lock()
        self._closed = False
        self.ended = False            # end event handed to the owner; the engine forgets the handle

    @property
    def circuit(self):
        return self._circuit

    @circuit.setter
    def circuit(self, cir):
        """Set by the worker when the circuit exists (or None when it failed / ended)."""
        self._circuit = cir
        if cir is not None and self._closed:
            cir.disc_wanted = True      # closed before the circuit existed: end it at once

    # ---- owner side (any thread) ---------------------------------------------------------
    @property
    def tx_pending(self) -> int:
        """Bytes handed to send() and not yet acknowledged by the other node."""
        cir = self.circuit
        if cir is None:
            return 0
        queued = sum(len(d) for d in list(cir.tx_in))
        return queued + sum(len(item[0]) for item in list(cir.txq))

    def send(self, data: bytes) -> bool:
        """Queue data for the circuit. False: not connected, closed, or more than TX_LIMIT
        bytes wait (the owner retries later)."""
        if self._closed or self.state not in ('setup', 'connected') or self.circuit is None or not data:
            return False
        if self.tx_pending + len(data) > TX_LIMIT:
            return False
        return bool(self._engine.l4_send(self.circuit, bytes(data)))

    def close(self):
        """End the circuit. The owner gets no further data; on_state('disc') follows unless the
        circuit was already gone."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self.circuit is not None:
            self._engine.l4_disconnect(self.circuit)
        elif self.state == 'setup':
            self._queue('state', 'failure')     # never got a circuit: end here

    # ---- routing worker side (db.lock held): only queue ------------------------------------
    def on_netrom_connected(self):
        self._queue('state', 'connected')

    def on_netrom_disconnect(self, reason: str = ''):
        self._queue('state', reason if reason in END_STATES else 'failure')    # e.g. 'aborted'

    def receive_netrom_data(self, data: bytes):
        if not self._closed:
            self._queue('data', bytes(data))

    def _queue(self, kind: str, value):
        with self._lock:
            self._events.append((kind, value))

    # ---- core thread (no lock): hand the events to the owner ---------------------------------
    def dispatch(self):
        while True:
            with self._lock:
                if not self._events:
                    return
                kind, value = self._events.popleft()
            if self.ended:
                continue
            if kind == 'data':
                if not self._closed:
                    self._call(self._on_data, value)
                continue
            if value == 'connected':
                if self.state != 'setup' or self._closed:
                    continue                # closed meanwhile: only the end is reported
                self.state = 'connected'
            else:
                self.state = value
                self.ended = True
                self.circuit = None
            self._call(self._on_state, value)

    def _call(self, fnc, value):
        try:
            fnc(value)
        except Exception as ex:
            logger.error(f'Routing: L4 service {self.uid} {self.own_call}>{self.dest}: callback failed: {ex}',
                         exc_info=True)
