"""
Virtual AX.25 remote station of the PoPT Telnet port (decision 1).

For every logged in telnet user the Telnet port pretends that a station <user call> sits behind
the "TNC" and connects to the NODE station of the port. The VirtualStation speaks real AX.25
(modulo 8) with PoPT's normal AX25Conn – PoPT, the CLI, the GUI channels and link connections
work exactly as for a radio user, nothing in AX25Conn/CLI is changed.

    vs = VirtualStation('MD2SAW-2', 'MD1NOD', to_client=sock_send, on_closed=closed_cb)
    vs.connect()                      # SABM -> vs.take_rx_frames()
    vs.on_tx_frame(raw_bytes)         # every frame PoPT sends to the user (from TelnetPort._tx_device)
    vs.send_line(b'MH')               # user input (CR is added) -> I frames
    vs.tick(now)                      # retries (SABM/DISC), retransmission, pending acks
    frames = vs.take_rx_frames()      # encoded AX.25 frames for TelnetPort._rx()
    vs.disconnect()                   # client left -> DISC

Rules of the virtual side: acknowledge at once (no radio timers), answer every poll, never send
more than WINDOW unacknowledged I frames, go-back-N on REJ or ack timeout. All calls must come
from the port thread (one owner); to_client() is called from there and must not block.
"""
import time
from collections import deque

from ax25.ax25Error import AX25DecodingERROR, AX25EncodingERROR
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from cfg.logger_config import logger
from cli.cli_const import CLI_MAX_FRAME_LINES

MOD = 8
WINDOW = 7
PACLEN = 256
RETRY_SEC = 3.0          # SABM/DISC repetition
ACK_TIMEOUT = 5.0        # unacknowledged I frames are sent again (go-back-N)
MAX_RETRIES = 3
MAX_PENDING = 64 * 1024  # user input waiting for the window (bytes)
# the node CLI runs at most this many lines of one I frame (flood guard for radio users, PRIO 25) and drops the
# rest: lines a telnet user pasted or typed ahead go into frames of at most this many lines (R42 soak)
LINES_PER_FRAME = CLI_MAX_FRAME_LINES

IDLE = 'idle'
CONNECTING = 'connecting'
CONNECTED = 'connected'
DISCONNECTING = 'disconnecting'
CLOSED = 'closed'


class VirtualStation:
    def __init__(self, user_call: str, node_call: str, to_client=None, on_closed=None,
                 paclen: int = PACLEN, clock=time.monotonic):
        self.user_call = str(user_call)
        self.node_call = str(node_call)
        # PoPT keys the connection with the UID of the received frames (user -> node)
        self.uid = f'{self.user_call}:{self.node_call}'
        self._to_client = to_client or (lambda data: None)
        self._on_closed = on_closed or (lambda by: None)
        self._paclen = max(16, min(256, int(paclen)))
        self._clock = clock
        self.state = IDLE
        self.closed_by = ''
        # sequence variables of the virtual side
        self._vs = 0            # next N(S) to send
        self._va = 0            # oldest unacknowledged N(S)
        self._vr = 0            # next N(S) expected from PoPT
        self._unacked = {}      # ns -> payload
        self._ack_time = 0.0    # last progress of our I frames
        self._pending = bytearray()
        self._peer_busy = False
        self._rej_sent = False
        self._ack_due = False
        self._rx = deque()      # encoded frames for PoPT
        self._retries = 0
        self._retry_at = 0.0
        # our SABM reached PoPT (taken by the port): an UA/DM before that answers an older frame of this call
        # (the DISC of its last session, R42 soak), not our connect
        self._sabm_out = False
        self._sabm_taken = False    # any SABM of ours reached PoPT (a UA after it answers our connect)
        self._dm_again = False      # a DM after our SABM got one more SABM (KOORDINATION>AX25-89)
        # our DISC reached PoPT: before that a UA while disconnecting answers our SABM (the client left between
        # SABM and UA), not the DISC (KOORDINATION>AX25-90)
        self._disc_taken = False
        self.rx_bytes = 0       # user -> PoPT payload
        self.tx_bytes = 0       # PoPT -> user payload

    # ------------------------------------------------------------------ frame building
    def _frame(self, flag: str, cmd: bool, pf: bool = False, nr: int = 0, ns: int = 0,
               payload: bytes = b'') -> bytes:
        frame = AX25Frame(dict(from_call_str=self.user_call, to_call_str=self.node_call, via_calls=[]))
        ctl = frame.ctl_byte
        getattr(ctl, f'{flag}cByte')()
        ctl.cmd = bool(cmd)
        ctl.pf = bool(pf)
        ctl.nr = int(nr) % MOD
        ctl.ns = int(ns) % MOD
        if flag == 'I':
            frame.pid_byte.text()
            frame.payload = bytes(payload)
        frame.encode_ax25frame()
        return bytes(frame.data_bytes)

    def _put(self, flag: str, cmd: bool, pf: bool = False, nr: int = 0, ns: int = 0, payload: bytes = b''):
        try:
            self._rx.append(self._frame(flag, cmd, pf, nr, ns, payload))
        except (AX25EncodingERROR, AttributeError) as ex:
            logger.error(f'Telnet VS {self.user_call}: encoding {flag}: {ex}')

    def take_rx_frames(self) -> list:
        """ Frames for PoPT (TelnetPort._rx). Sends a pending acknowledge first. """
        if self._ack_due and self.state == CONNECTED:
            self._ack_due = False
            self._put('RR', cmd=False, nr=self._vr)
        frames = list(self._rx)
        self._rx.clear()
        if frames and self.state == CONNECTING:
            self._sabm_out = self._sabm_taken = True
        elif frames and self.state == DISCONNECTING:
            self._disc_taken = True         # the DISC is queued when the state begins: it is among them
        return frames

    def _drop_queued(self, flag: str):
        """ frames of this kind not yet taken by the port are dropped """
        keep = deque()
        for raw in self._rx:
            frame = AX25Frame()
            try:
                frame.decode_ax25frame(bytes(raw))
                if frame.ctl_byte.flag == flag:
                    continue
            except (AX25DecodingERROR, IndexError, ValueError):
                pass
            keep.append(raw)
        self._rx = keep

    def has_rx(self) -> bool:
        return bool(self._rx) or (self._ack_due and self.state == CONNECTED)

    # ------------------------------------------------------------------ user side
    def connect(self):
        if self.state != IDLE:
            return
        self.state = CONNECTING
        self._retries = 0
        self._send_sabm()

    def _send_sabm(self):
        self._retry_at = self._clock() + RETRY_SEC
        self._put('SABM', cmd=True, pf=True)

    def disconnect(self):
        """ The telnet client left (or the server ends the session). """
        if self.state in (CONNECTING, CONNECTED):
            self.state = DISCONNECTING
            self._retries = 0
            self._send_disc()
        elif self.state == IDLE:
            self._close('client')

    def _send_disc(self):
        self._retry_at = self._clock() + RETRY_SEC
        self._put('DISC', cmd=True, pf=True)

    def send_data(self, data: bytes) -> bool:
        """ User input -> PoPT. False if the input buffer is full (client too fast). """
        if self.state in (DISCONNECTING, CLOSED):
            return False
        if len(self._pending) + len(data) > MAX_PENDING:
            return False
        self._pending += bytes(data)
        self._pump()
        return True

    def input_room(self) -> int:
        """ Bytes send_data takes now; -1 when the link takes no input any more (ending or closed). """
        if self.state in (DISCONNECTING, CLOSED):
            return -1
        return max(0, MAX_PENDING - len(self._pending))

    def input_in_flight(self) -> bool:
        """ User input not yet sent or not yet acknowledged by PoPT (any thread: a read of two containers) """
        return bool(self._pending or self._unacked)

    def send_line(self, line: bytes) -> bool:
        return self.send_data(bytes(line) + b'\r')

    @property
    def in_flight(self) -> int:
        return (self._vs - self._va) % MOD

    def _pump(self):
        if self.state != CONNECTED or self._peer_busy:
            return
        while self._pending and self.in_flight < WINDOW:
            size = self._chunk_size()
            chunk = bytes(self._pending[:size])
            del self._pending[:size]
            ns = self._vs
            self._unacked[ns] = chunk
            self._vs = (self._vs + 1) % MOD
            self._ack_due = False           # N(R) rides on the I frame
            self._put('I', cmd=True, nr=self._vr, ns=ns, payload=chunk)
            self.rx_bytes += len(chunk)
            if len(self._unacked) == 1:
                self._ack_time = self._clock()

    def _chunk_size(self) -> int:
        """ Bytes of the next I frame: up to PACLEN, ending after the LINES_PER_FRAME-th line end. The node CLI
        runs the end of a frame without CR as a line of its own: a frame ends after the last whole line that
        fits, only a line longer than PACLEN is cut (R42 soak). """
        size = min(self._paclen, len(self._pending))
        ends = 0
        last_end = 0
        for i in range(size):
            if self._pending[i] in (0x0D, 0x0A):
                ends += 1
                last_end = i + 1
                if ends >= LINES_PER_FRAME:
                    return last_end
        if size < len(self._pending) and last_end:
            return last_end
        return size

    def _resend_from(self, nr: int):
        """ Go-back-N from N(R). """
        ns = nr % MOD
        while ns != self._vs:
            payload = self._unacked.get(ns)
            if payload is not None:
                self._put('I', cmd=True, nr=self._vr, ns=ns, payload=payload)
            ns = (ns + 1) % MOD
        self._ack_time = self._clock()

    def _ack_until(self, nr: int):
        """ PoPT acknowledged everything before N(R). """
        nr %= MOD
        if (nr - self._va) % MOD > self.in_flight:
            return          # N(R) outside the window: ignore
        progressed = nr != self._va
        while self._va != nr:
            self._unacked.pop(self._va, None)
            self._va = (self._va + 1) % MOD
        if progressed:
            self._ack_time = self._clock()

    # ------------------------------------------------------------------ PoPT side
    def on_tx_frame(self, raw: bytes):
        """ A frame PoPT sent to this user (TelnetPort._tx_device). Never raises. """
        frame = AX25Frame()
        try:
            frame.decode_ax25frame(bytes(raw))
        except (AX25DecodingERROR, IndexError, ValueError) as ex:
            logger.warning(f'Telnet VS {self.user_call}: cannot decode PoPT frame: {ex}')
            return
        ctl = frame.ctl_byte
        flag = ctl.flag
        if self.state == CONNECTING and ((flag == 'UA' and not self._sabm_taken)
                                         or (flag == 'DM' and not self._sabm_out)):
            # PoPT has not seen our SABM yet: the answer to a frame of the call's last session (its DISC
            # met no link -> DM). Taken as refusal it ended a new login ("Node refused the connection").
            logger.debug(f'Telnet VS {self.user_call}: {flag} before our SABM ignored')
            return
        if self.state == CONNECTING and flag == 'DM' and not self._dm_again:
            # KOORDINATION>AX25-89 (Telnet soak R53): the last session of the call repeated its DISC under load
            # (RETRY_SEC) and the repeat met no link: PoPT's DM to it can come after our SABM was taken. One
            # more SABM: a real refusal answers it with DM again, a stray DM does not repeat
            logger.debug(f'Telnet VS {self.user_call}: DM after our SABM, one more SABM')
            self._dm_again = True
            self._sabm_out = False
            self._send_sabm()
            return
        if flag == 'UA':
            if self.state == CONNECTING:
                self._drop_queued('SABM')       # the extra SABM after a stray DM would reset the new link
                self.state = CONNECTED
                self._retries = 0
                self._pump()
            elif self.state == DISCONNECTING:
                if not self._disc_taken:
                    # KOORDINATION>AX25-90 (Telnet soak R54): the client left between our SABM and this UA. Taken
                    # as the answer to the DISC still queued, the station ended and the DISC never reached PoPT:
                    # the link stayed until T1 x N2 ran out. Wait for the answer to the DISC
                    logger.debug(f'Telnet VS {self.user_call}: UA to our SABM, the DISC is still to go')
                    return
                self._drop_queued('DISC')       # a repeat not yet taken would meet no link: DM (AX25-89)
                self._close('client')
            return
        if flag == 'DM':
            self._close('popt' if self.state != CONNECTING else 'refused')
            return
        if flag == 'DISC':
            self._put('UA', cmd=False, pf=ctl.pf)
            self._close('popt')
            return
        if flag == 'SABM':
            if self.state in (DISCONNECTING, CLOSED):
                # the user is leaving: no revival of the link (T8)
                self._put('DM', cmd=False, pf=ctl.pf)
                return
            # link reset by PoPT: accept, start over
            self._put('UA', cmd=False, pf=ctl.pf)
            self._reset_seq()
            self.state = CONNECTED
            return
        if flag == 'FRMR':
            self._put('DISC', cmd=True, pf=True)
            self._close('frmr')
            return
        if self.state != CONNECTED:
            if self.state == IDLE or self.state == CLOSED:
                return
            if self.state == DISCONNECTING and ctl.cmd and ctl.pf:
                self._put('DM', cmd=False, pf=True)
            return
        if flag == 'I':
            self._on_i(frame)
        elif flag in ('RR', 'RNR', 'REJ', 'SREJ'):
            self._ack_until(ctl.nr)
            if flag == 'RNR':
                self._peer_busy = True
            elif flag in ('RR', 'REJ', 'SREJ'):
                self._peer_busy = False
            if flag in ('REJ', 'SREJ'):
                self._resend_from(ctl.nr)
            if ctl.cmd and ctl.pf:
                # poll (T1/T3 of PoPT): answer at once with F
                self._ack_due = False
                self._put('RR', cmd=False, pf=True, nr=self._vr)
            elif not ctl.cmd and ctl.pf and self._unacked:
                # answer to our own poll: what PoPT did not get is sent again
                self._resend_from(ctl.nr)
            self._pump()

    def _on_i(self, frame):
        ctl = frame.ctl_byte
        self._ack_until(ctl.nr)
        if ctl.ns == self._vr:
            self._vr = (self._vr + 1) % MOD
            self._rej_sent = False
            payload = bytes(frame.payload)
            if payload:
                self.tx_bytes += len(payload)
                try:
                    self._to_client(payload)
                except Exception as ex:      # the client socket is not our problem here
                    logger.warning(f'Telnet VS {self.user_call}: to_client: {ex}')
            if ctl.pf:
                self._put('RR', cmd=False, pf=True, nr=self._vr)
            else:
                self._ack_due = True
        else:
            if not self._rej_sent:
                self._rej_sent = True
                self._put('REJ', cmd=False, pf=bool(ctl.pf), nr=self._vr)
            elif ctl.pf:
                self._put('RR', cmd=False, pf=True, nr=self._vr)
        self._pump()

    # ------------------------------------------------------------------ timers
    def tick(self, now: float = None):
        now = self._clock() if now is None else now
        if self.state == CONNECTING and now >= self._retry_at:
            self._retries += 1
            if self._retries > MAX_RETRIES:
                self._close('timeout')
                return
            self._send_sabm()
        elif self.state == DISCONNECTING and now >= self._retry_at:
            self._retries += 1
            if self._retries > MAX_RETRIES:
                self._close('client')
                return
            self._send_disc()
        elif self.state == CONNECTED and self._unacked and now - self._ack_time >= ACK_TIMEOUT:
            # no progress: ask PoPT with a poll, the F answer carries N(R) (see on_tx_frame)
            self._ack_time = now
            self._put('RR', cmd=True, pf=True, nr=self._vr)

    def _reset_seq(self):
        self._vs = self._va = self._vr = 0
        self._unacked = {}
        self._peer_busy = False
        self._rej_sent = False
        self._ack_due = False

    def _close(self, by: str):
        if self.state == CLOSED:
            return
        self.state = CLOSED
        self.closed_by = by
        self._drop_queued('SABM')       # no new link for a station that ended (AX25-90); UA/DISC still go out
        self._pending = bytearray()
        self._unacked = {}
        try:
            self._on_closed(by)
        except Exception as ex:
            logger.warning(f'Telnet VS {self.user_call}: on_closed: {ex}')
