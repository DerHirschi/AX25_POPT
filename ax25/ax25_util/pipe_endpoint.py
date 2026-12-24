"""
AX.25 end of the pipe tool (planung/PIPE/STUFEN_R39.md S3 = P3a; interface agreed with DEV-Core, AX25>CORE-13,
CORE>AX25-16). The other end, the backends and the queues, is DEV-Core's core/pipe (PipeLoop, ByteQueue).

Threads: the connection and the port are touched only in their own thread (the port thread). Between the
threads there are only the queues of the channel (thread safe, never blocking) and the two callables:
  put(data) -> int     bytes taken towards the backend (functools.partial(loop.put, ch): wakes the loop)
  on_end(reason)       exactly once per endpoint; must not block and must not call back into the endpoint
channel.to_ax25 is read here (get(n)), channel.to_backend only asked high()/low().

ConnPipeEndpoint: the pipe of a connection, an app binder (AX25Conn.set_app_bind, like the TNC2 emulator).
UiPipeEndpoint:   the pipe of UI frames on a port (AX25Port.add_ui_endpoint).
No Tk.
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.ax25_fnc import build_ax25uid

RX_PENDING_MAX = 64 * 1024      # bytes of a connection the backend did not take yet (acknowledged on L2: kept)
UI_RX_MAX = 64                  # UI frames the backend did not take yet; the oldest go first


class _Once:
    """ on_end exactly once, from whichever thread comes first """
    def __init__(self, on_end):
        self._on_end = on_end
        self._lock = threading.Lock()
        self.reason = None

    def __call__(self, reason: str):
        with self._lock:
            if self.reason is not None:
                return False
            self.reason = str(reason)
        try:
            self._on_end(self.reason)
        except Exception as ex:     # never break the port thread
            logger.error(f"Pipe endpoint: on_end failed: {ex!r}")
        return True


class ConnPipeEndpoint:
    """ Pipe of an AX.25 connection as app binder.
    Port thread: on_rx (I-frame data), on_event (link events), tick (from AX25Conn.exec_cron).
    Any thread: attach, close, status. """

    def __init__(self, channel, put, on_end, paclen=0, maxframe=0, rx_pending_max=RX_PENDING_MAX):
        self._channel = channel
        self._put = put
        self._end = _Once(on_end)
        self._paclen = int(paclen or 0)
        self._maxframe = int(maxframe or 0)
        self._rx_pending_max = int(rx_pending_max)
        self._rx_pending = bytearray()
        self._conn = None
        self._closed = False
        self._detached = False          # the pipe went, the link stays: close() must not end it
        self._rnr = False
        self.counters = dict(rx=0, tx=0, rx_dropped=0)

    # --- any thread
    def attach(self, conn) -> bool:
        """ Bind to conn (in its port thread). False: refused at once (on_end comes too). A refusal of the port
            job later comes only as on_end('refused: ...'). """
        why = self._refusal(conn)
        if why:
            self._end(f'refused: {why}')
            return False
        self._conn = conn
        queued = conn._port_job(self._attach_now, (conn,), key='pipe_attach')
        # in the port thread the job ran at once (also from the constructor): its refusal counts here too
        return bool(queued) and self._end.reason is None

    @staticmethod
    def _refusal(conn) -> str:
        if conn is None:
            return 'no connection'
        # no state yet: the constructor (set_pipe) - being set up, not gone (CORE>AX25-18)
        if getattr(conn, '_l3_state_exec', None) is not None and not getattr(conn, 'l3_state_id', 0):
            return 'link gone'
        if getattr(conn, 'app_bind', None) is not None:
            return 'already bound'
        if getattr(conn, 'pipe', None) is not None or getattr(conn, 'ft_obj', None) is not None \
                or getattr(conn, 'l3_link', None) is not None:
            return 'pipe/FT/routing link active'
        return ''

    def close(self, reason=''):
        """ Backend error or stop: DISC after the data already queued on the link; nothing more is read from
            to_ax25. on_end now. """
        self._closed = True
        conn = self._conn
        if conn is not None and not self._detached:
            conn.request_conn_disco(f'pipe: {reason}' if reason else 'pipe')
        self._end(f'closed: {reason}' if reason else 'closed')

    def detach(self, conn, reason=''):
        """ port thread: the pipe is removed, the link stays (del_pipe_fm_conn). RNR off, on_end once; a later
            close() (backend error, port closed) ends nothing more (TESTWACHE>AX25-3) """
        self._detached = True
        self._closed = True
        if getattr(conn, 'app_bind', None) is self:
            if self._rnr:
                self._set_rnr(conn, False)
            conn.set_app_bind(None)
        self._rx_pending.clear()
        self._end(f'detached: {reason}' if reason else 'detached')

    def status(self) -> dict:
        return dict(self.counters, rnr=self._rnr, rx_pending=len(self._rx_pending),
                    state='ended' if self._end.reason is not None else ('up' if self._conn is not None else 'idle'),
                    reason=self._end.reason or '')

    # --- port thread
    def _attach_now(self, conn):
        why = self._refusal(conn)
        if not why and not conn.set_app_bind(self):
            why = 'pipe/FT/routing link active'
        if why:
            self._conn = None
            self._end(f'refused: {why}')
            return
        if self._paclen > 0:
            conn.parm_PacLen = min(256, self._paclen)
        if self._maxframe > 0:
            conn.app_params(maxframe=self._maxframe)
        if self._closed:                # close() came before the job ran
            conn.request_conn_disco('pipe: closed')

    def on_rx(self, conn, data: bytes):
        if not data:
            return
        if self._closed:
            self.counters['rx_dropped'] += len(data)    # DISC is on its way; shown in status()
            return
        self.counters['rx'] += len(data)
        if not self._rx_pending:
            data = data[self._put_some(data):]
        if data:
            room = self._rx_pending_max - len(self._rx_pending)
            if len(data) > room:
                self.counters['rx_dropped'] += len(data) - max(room, 0)
                log_throttled(logger, logging.WARNING, ('pipe_rx_full', getattr(conn, 'uid', '?')),
                              f"Conn {getattr(conn, 'uid', '?')}: pipe RX buffer full, "
                              f"{len(data) - max(room, 0)} bytes dropped")
                data = data[:max(room, 0)]
            self._rx_pending += data
            self._set_rnr(conn, True)

    def on_event(self, conn, kind: str, info: dict):
        if kind == 'disconnected':
            reason = info.get('reason', '') if isinstance(info, dict) else ''
            self._end(f'disconnected: {reason}' if reason else 'disconnected')

    def tick(self, conn):
        """ AX25Conn.exec_cron (port thread): RX rest to the backend, RNR with hysteresis, TX from to_ax25 """
        if self._closed:
            return                      # nothing more from to_ax25; what is left there DEV-Core drops
        if self._rx_pending:
            del self._rx_pending[:self._put_some(bytes(self._rx_pending))]
        to_backend = getattr(self._channel, 'to_backend', None)
        if self._rx_pending or (to_backend is not None and to_backend.high()):
            self._set_rnr(conn, True)
        elif self._rnr and (to_backend is None or to_backend.low()):
            self._set_rnr(conn, False)
        if getattr(conn, 'l3_state_id', 0) < 5 or getattr(conn, '_await_disco', False):
            return
        # only the flow control of the link: at most two windows of data wait in its send buffer
        limit = max(1, int(conn.parm_PacLen)) * max(1, int(conn.parm_MaxFrame)) * 2
        want = limit - int(conn.tx_buf_rawData.length)
        if want <= 0:
            return
        data = self._channel.to_ax25.get(want)
        if data:
            self.counters['tx'] += len(data)
            conn.send_data(bytes(data))

    def _put_some(self, data: bytes) -> int:
        """ only what fits (to_backend.room()): the rest is kept here, so the queue must not count it dropped """
        try:
            room = getattr(getattr(self._channel, 'to_backend', None), 'room', None)
            if room is not None:
                data = data[:max(0, int(room()))]
            if not data:
                return 0
            return max(0, min(len(data), int(self._put(data) or 0)))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('pipe_put', id(self)), f"Pipe endpoint: put failed: {ex!r}")
            return 0

    def _set_rnr(self, conn, on: bool):
        if self._rnr == on:
            return
        self._rnr = on
        conn.request_rnr(on)                    # busy reason 'app', the default (R43)


class UiPipeEndpoint:
    """ Pipe of UI frames on a port. RX: frames on the reverse path of own_call > dest via ..., fully
        digipeated, go to put(payload); what put does not take waits in a bounded queue (oldest dropped). TX: at
        most maxframe frames of paclen bytes from to_ax25 every max_pac_delay_s, through AX25Port.send_UI_frame
        (queue of the port, its MaxFrame per round, AXIP addresses). """

    def __init__(self, channel, put, own_call: str, dest: str, via=(), pid=0xF0, cmd_pf=(False, False),
                 paclen=128, maxframe=3, max_pac_delay_s=30.0, rx_max=UI_RX_MAX):
        self._channel = channel
        self._put = put
        self.own_call = str(own_call).upper()
        self.dest = str(dest).upper()
        self.via = [str(c).upper() for c in via if c]
        self.pid = int(pid)
        self.cmd_pf = (bool(cmd_pf[0]), bool(cmd_pf[1]))
        self.paclen = max(1, min(256, int(paclen or 128)))
        self.maxframe = max(1, int(maxframe or 1))
        self.max_pac_delay_s = max(0.0, float(max_pac_delay_s or 0.0))
        self._rx_max = max(1, int(rx_max))
        self._rx = []
        self.closed = False             # removed from its port: a port round still on the old tuple does nothing
        self._next_tx = 0.0
        self.uid = build_ax25uid(from_call_str=self.own_call, to_call_str=self.dest, via_calls=self.via, dec=False)
        self.counters = dict(rx=0, tx=0, dropped=0)

    def status(self) -> dict:
        return dict(self.counters, waiting=len(self._rx))

    def close(self):
        """ any thread (AX25Port.remove_ui_endpoint): no RX, no TX from now on """
        self.closed = True

    # --- port thread
    def matches(self, ax25_frame) -> bool:
        """ reverse path of own_call > dest via ..., every digi repeated (the port asks only then, too) """
        return not self.closed and bool(ax25_frame.is_digipeated) and ax25_frame.get_frame_conf().get('uid', '') == self.uid

    def rx(self, payload: bytes):
        self.counters['rx'] += 1
        payload = bytes(payload)
        self._flush_rx()
        if not self._rx and self._put_all(payload):
            return
        self._rx.append(payload)
        while len(self._rx) > self._rx_max:
            self._rx.pop(0)
            self.counters['dropped'] += 1

    def tick(self, port, now=None):
        """ port loop: queued RX to the backend; TX of at most maxframe frames per max_pac_delay_s """
        if self.closed:
            return False
        self._flush_rx()
        now = time.time() if now is None else now
        if now < self._next_tx:
            return False
        sent = 0
        add_str = ' '.join([self.dest] + self.via)
        while sent < self.maxframe:
            data = self._channel.to_ax25.get(self.paclen)
            if not data:
                break
            if not port.send_UI_frame(own_call=self.own_call, add_str=add_str, text=bytes(data),
                                      cmd_poll=self.cmd_pf, pid=self.pid):
                unget = getattr(self._channel.to_ax25, 'unget', None)
                if unget is not None:
                    unget(data)                         # not lost: next try in the next round
                log_throttled(logger, logging.WARNING, ('ui_pipe_tx', getattr(port, 'port_id', '?'), self.uid),
                              f"Port {getattr(port, 'port_id', '?')}: UI pipe {self.own_call}>{add_str}: "
                              f"frame not sent ({len(data)} bytes)")
                break
            sent += 1
            self.counters['tx'] += 1
        if sent:
            self._next_tx = now + self.max_pac_delay_s
        return bool(sent)

    def _flush_rx(self):
        while self._rx and self._put_all(self._rx[0]):
            self._rx.pop(0)

    def _put_all(self, payload: bytes) -> bool:
        """ a UI frame goes whole or waits """
        try:
            room = getattr(getattr(self._channel, 'to_backend', None), 'room', None)
            if room is not None and room() < len(payload):
                return False
            return int(self._put(payload) or 0) >= len(payload)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('ui_pipe_put', self.uid), f"UI pipe {self.own_call}: put failed: {ex!r}")
            return False
