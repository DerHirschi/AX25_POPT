"""
YAPP (WA7MBL rev. 1.1) with the TPK/FBB extensions (extended header with DOS date/time, YappC = 8-bit
checksum per DT, resume RE), spec: AGENTS/spezifikationen/volltext/yapp_specs.txt, PLAN_DATEI Anhang A2.

Tk-free, no IO: YappEngine drives the state tables of the spec and talks to a host object
(ax25FileTransfer.YappMODE) for sending, the file and the link state:

    host.send(data: bytes)                  hand bytes to the link
    host.link_idle() -> bool                the link can take the next window of DT packets
    host.link_busy() -> bool                our bytes still wait in the link buffer or are not acknowledged
                                            yet (Tc does not run)
    host.link_heard() -> bool               (optional) the peer's L2 sent a frame since the last call: polls
                                            and repeats of a slow (digi) link hold Tc
    host.link_moved() -> bool               (optional) the peer acknowledged our frames since the last call
                                            (unacknowledged L2/L4 frames went down): counts as progress
                                            Both holds (link_busy, link_heard) count for at most HEARD_MAX Tc
                                            without YAPP bytes; then Tc runs (Security review FT-F2 S1)
    host.max_frame() / host.pac_len()       window and packet size
    host.log_prefix() -> str
    host.peer_text(text: str)               TX packet of the peer (display)
  TX:
    host.tx_header() -> (name: str, size: int, date: int|None)     date = DOS ftime (32 bit)
    host.tx_read(n) -> bytes                next file bytes (consumed)
    host.tx_left() -> int
    host.tx_seek(offset) -> bool            resume: skip offset bytes from the start
    host.tx_next() -> bool                  after AF: the next file of the batch takes over (F3.4), False = ET
  RX:
    host.rx_accept() -> str                 '' = may send, else reason for NR (policy)
    host.rx_open(name, size, date, resume) -> (reason, offset)     reason '' = open; offset > 0 = resumed;
                                            reason None = the operator is asked (ft_ask): state RA, tick asks again
    host.rx_write(data) -> bool
    host.rx_finish() -> bool                EF: complete file (size check, rename); False: incomplete -> CN
    host.rx_close()                         stop, partial file stays
    host.rx_reason() -> str                 why the last rx_open/rx_write failed (for NR/CN)
"""
import time

from cfg.logger_config import logger
from cfg.log_helpers import fmt_hex, safe_text

# packet types (first byte; ACK/ENQ have a fixed second byte)
ACK, ENQ, SOH, STX, ETX, EOT, NAK, CAN, DLE = 0x06, 0x05, 0x01, 0x02, 0x03, 0x04, 0x15, 0x18, 0x10
_ACKS = {0x01: 'RR', 0x02: 'RF', 0x03: 'AF', 0x04: 'AT', 0x05: 'CA', 0x06: 'RT'}
_ACK_BYTES = {v: bytes([ACK, k]) for k, v in _ACKS.items()}
SI = bytes([ENQ, 0x01])
EF = bytes([ETX, 0x01])
ET = bytes([EOT, 0x01])

OLD_POPT_DATE = 0x4E4E4E4E      # placeholder of PoPT before S3 ('4e4e' '4e4e'): no real date, no YappC
SI_RETRIES = 2                  # 'first few timeouts' in state S: SI again
CW_TIMEOUT = 30                 # after our CN: wait at most this long for CA (also when Tc is off)
RESUME_BACK = 256               # resume: the last 256 bytes of a fragment are received again (fbb)
_IDLE_STEP_MAX = 1.0            # a gap between two ticks (pause, busy host) counts at most this long
HEARD_MAX = 3                   # holds (own frames unacknowledged, L2 frames of the peer) for at most this many Tc
                                # without YAPP bytes; a repeated SI does not reset that time (Security FT-F2 S1, S2)


def _now() -> float:
    return time.monotonic()


def checksum(data: bytes) -> int:
    """ YappC: sum of the data bytes on 8 bits (like Xmodem) """
    return sum(data) & 0xFF


# -- encoder
def frame(typ: int, data: bytes = b'') -> bytes:
    return bytes([typ, len(data) & 0xFF]) + data


def enc_ack(name: str) -> bytes:
    return _ACK_BYTES[name]


def enc_hd(name: str, size: int, date=None) -> bytes:
    """ [SOH][len] name NUL size NUL [date(4 hex) time(4 hex) NUL] """
    raw = name.encode('latin-1', 'replace')[:200] + b'\x00' + str(int(size)).encode('ASCII') + b'\x00'
    if date:
        raw += b'%04X%04X\x00' % ((date >> 16) & 0xFFFF, date & 0xFFFF)
    return frame(SOH, raw)


def enc_dt(data: bytes, yappc: bool = False) -> bytes:
    """ len 0 = 256 bytes; YappC: checksum byte after the data (not counted in len) """
    out = bytes([STX, len(data) & 0xFF]) + data
    return out + bytes([checksum(data)]) if yappc else out


def enc_text_pkt(typ: int, text: str) -> bytes:
    return frame(typ, text.encode('ASCII', 'replace')[:255])


def enc_nr(reason: str) -> bytes:
    """ NR; the reason must not start with 'R' (it would read as RE) """
    if reason[:1] in ('R', 'r'):
        reason = ' ' + reason
    return enc_text_pkt(NAK, reason)


def enc_re(offset: int, yappc: bool = True) -> bytes:
    """ [NAK][len] R NUL <received length ASCII> NUL [C NUL] """
    raw = b'R\x00' + str(int(offset)).encode('ASCII') + b'\x00'
    return frame(NAK, raw + (b'C\x00' if yappc else b''))


def enc_cn(reason: str = '') -> bytes:
    return enc_text_pkt(CAN, reason)


def parse_hd(payload: bytes):
    """ -> (name bytes, size int or None, date int or None, extended: bool) """
    parts = payload.split(b'\x00')
    name = parts[0]
    raw_size = parts[1].strip() if len(parts) > 1 else b''
    size = int(raw_size) if raw_size.isdigit() and len(raw_size) <= 15 else None
    date = None
    ext = len(parts) > 2 and bool(parts[2])
    if ext:
        stamp = parts[2].strip()
        if len(stamp) == 8:
            try:
                date = (int(stamp[:4], 16) << 16) | int(stamp[4:], 16)
            except ValueError:
                date = None
    return name, size, date, ext


def parse_re(payload: bytes):
    """ RE payload (after NAK len) -> (offset or None, yappc) """
    parts = payload.split(b'\x00')
    if len(parts) < 2 or parts[0] != b'R':
        return None, False
    raw = parts[1].strip()
    offset = int(raw) if raw.isdigit() and len(raw) <= 15 else None
    return offset, len(parts) > 2 and parts[2] == b'C'


class YappParser:
    """ byte stream -> packets (code, payload); frame boundaries do not matter """

    def __init__(self):
        self.buf = bytearray()
        self.yappc = False      # DT carries a checksum byte

    def feed(self, data: bytes):
        self.buf += data

    def packets(self):
        """ complete packets: ('RR', b''), ('HD', payload), ('DT', (data, ok)), ('BAD', bytes) ... """
        out = []
        while len(self.buf) >= 2:
            typ, b1 = self.buf[0], self.buf[1]
            if typ == ACK:
                code = _ACKS.get(b1)
                pkt = (code, b'') if code else ('BAD', bytes(self.buf[:2]))
                del self.buf[:2]
            elif typ == ENQ:
                if b1 == 0x02:                      # RI: ENQ 02 len filespec
                    if len(self.buf) < 3 or len(self.buf) < 3 + self.buf[2]:
                        break
                    n = self.buf[2]
                    pkt = ('RI', bytes(self.buf[3:3 + n]))
                    del self.buf[:3 + n]
                else:
                    pkt = ('SI', b'') if b1 == 0x01 else ('UU', bytes([b1]))
                    del self.buf[:2]
            elif typ in (ETX, EOT):
                pkt = ('EF' if typ == ETX else 'ET', b'') if b1 == 0x01 else ('BAD', bytes(self.buf[:2]))
                del self.buf[:2]
            elif typ == STX:
                n = b1 or 256
                need = 2 + n + (1 if self.yappc else 0)
                if len(self.buf) < need:
                    break
                data = bytes(self.buf[2:2 + n])
                ok = not self.yappc or self.buf[2 + n] == checksum(data)
                pkt = ('DT', (data, ok))
                del self.buf[:need]
            elif typ in (SOH, NAK, CAN, DLE):
                if len(self.buf) < 2 + b1:
                    break
                payload = bytes(self.buf[2:2 + b1])
                del self.buf[:2 + b1]
                if typ == NAK:
                    pkt = ('RE', payload) if payload[:2] == b'R\x00' else ('NR', payload)
                else:
                    pkt = ({SOH: 'HD', CAN: 'CN', DLE: 'TX'}[typ], payload)
            else:
                pkt = ('BAD', bytes(self.buf[:1]))
                del self.buf[:1]
            out.append(pkt)
        return out


class YappEngine:
    """ one YAPP transfer (TX: one file of it; RX: one or more files after one SI).
        TX with several files (F3.4): after AF the host may hand the transfer to the next file
        (host.tx_next() True): this engine ends without ET, the next one starts with HD (start_tx_next). """

    def __init__(self, host, timeout_s: int = 120, offer_yappc: bool = True):
        self.host = host
        self.parser = YappParser()
        self.timeout_s = timeout_s      # Tc (crash timer), 0 = off
        self.offer_yappc = offer_yappc  # RX: answer RT to an extended header
        self.tx = None
        self.state = ''
        self.done = False
        self.ok = False                 # TX: the receiver acknowledged the file (AF)
        self.handed_on = False          # TX: after AF the next file of the batch goes on (no ET from us)
        self.refused = ''               # NR reason of the peer / our NR reason
        self.cancelled = ''             # 'peer' / 'local' + reason
        self.files_done = 0             # RX: files completed in this transfer
        self._pending_hd = None         # RX: header payload while the operator is asked (state RA)
        self._idle = 0.0
        self._quiet = 0.0               # time without YAPP bytes; holds and our repeats do not reset it
        self._cw_age = 0.0              # time in CW: CW_TIMEOUT counts from our CN, nothing holds it (Security S3)
        self._last = None
        self._si_tries = 0

    # -- helpers
    @property
    def yappc(self) -> bool:
        return self.parser.yappc

    @property
    def error(self) -> str:
        """ why the transfer failed ('' = it did not): cancel (ours, the peer's, Tc) or NR without a file """
        if self.cancelled:
            return self.cancelled
        if self.refused and not self.files_done and not self.ok:
            return f"refused: {self.refused}"
        return ''

    def _tag(self) -> str:
        return self.host.log_prefix()

    def _send(self, data: bytes):
        self.host.send(data)

    def _finish(self):
        self.done = True
        self.state = 'Done'

    def _touch(self):
        """ progress: YAPP bytes of the peer, a state change, our own decision """
        self._idle = 0.0
        self._quiet = 0.0

    def _hold(self):
        """ Tc starts again, the time without progress goes on (holds, our own repeats) """
        self._idle = 0.0

    def _heard(self) -> bool:
        heard = getattr(self.host, 'link_heard', None)
        return bool(callable(heard) and heard())

    def _moved(self) -> bool:
        moved = getattr(self.host, 'link_moved', None)
        return bool(callable(moved) and moved())

    # -- start
    def start_tx(self):
        self.tx = True
        self._send(SI)
        self.state = 'S'
        self._touch()

    def start_tx_next(self):
        """ TX, next file of a batch: the receiver waits in RH after AF of the previous file, so HD at once """
        self.tx = True
        name, size, date = self.host.tx_header()
        self._send(enc_hd(name, size, date))
        self.state = 'SH'
        self._touch()

    def start_rx(self):
        self.tx = False
        self.state = 'R'
        self._touch()

    # -- input / timer
    def feed(self, data: bytes):
        if data:
            self.parser.feed(data)
            self._touch()
        for code, payload in self.parser.packets():
            if self.done:
                break
            self._on_packet(code, payload)

    def tick(self):
        if self.done:
            return
        now = _now()
        if self._last is not None:
            step = min(max(now - self._last, 0.0), _IDLE_STEP_MAX)
            self._idle += step
            self._quiet += step
            if self.state == 'CW':
                self._cw_age += step
        self._last = now
        busy, heard = self.host.link_busy(), self._heard()
        if self._moved():
            self._touch()               # the peer's L2 acknowledged our frames: the link carries
        elif (busy or heard) and self.state != 'CW' and self._quiet <= self.timeout_s * HEARD_MAX:
            self._hold()                # our packet not out yet / the peer's L2 works (T1 poll, repeats over a digi)
        if self.tx and self.state == 'SD':
            self._send_window()
            return
        if self.state == 'RA' and self._pending_hd is not None:
            self._touch()               # we decide, not the peer: no timeout
            self._rx_header(self._pending_hd)
            return
        if self.state == 'CW':
            if self._cw_age > min(self.timeout_s or CW_TIMEOUT, CW_TIMEOUT):
                self._on_timeout()      # absolute: bytes or frames of the peer do not stretch it (Security S3)
            return
        if self.timeout_s and self._idle > self.timeout_s:
            self._on_timeout()

    def abort(self, reason: str = ''):
        """ our side stops: CN, then wait for CA (CW) """
        if self.done or self.state == 'CW':
            return
        if self.tx is False:
            self.host.rx_close()
        if not self.cancelled:
            self.cancelled = f"local: {reason}" if reason else 'local'
        self._send(enc_cn(reason))
        self.state = 'CW'
        self._cw_age = 0.0
        self._touch()

    def _on_timeout(self):
        st = self.state
        if st == 'S' and self._si_tries < SI_RETRIES:
            self._si_tries += 1
            self._send(SI)
            self._hold()                # our repeat is no progress (Security S2)
            return
        if st == 'CW':
            logger.warning(f"{self._tag()} YAPP: no CA after our cancel (Tc), transfer ended")
            self._finish()
            return
        if st == 'ST':
            self._finish()              # AF came already: the file is through
            return
        logger.warning(f"{self._tag()} YAPP: no answer in state {st} for {self.timeout_s} s (Tc), aborted"
                       f" ({self._quiet:.0f} s without YAPP bytes)")
        self.abort('Timeout')

    # -- packets
    def _on_packet(self, code: str, payload):
        st = self.state
        if code == 'TX':
            self.host.peer_text(payload.decode('latin-1'))
            return
        if code == 'CN' and st != 'CW':
            reason = safe_text(payload.decode('latin-1')) if payload else ''
            logger.info(f"{self._tag()} YAPP: peer cancelled the transfer" + (f": {reason!r}" if reason else ''))
            if self.tx is False:
                self.host.rx_close()
            self.cancelled = f"peer: {reason}" if reason else 'peer'
            self._send(enc_ack('CA'))
            self._finish()
            return
        handler = (self._tx_packet if self.tx else self._rx_packet)
        if st == 'CW':
            self._cw_packet(code)
            return
        if not handler(code, payload):
            logger.warning(f"{self._tag()} YAPP packet {code} not expected in state {st}, transfer aborted")
            if code in ('BAD', 'UU'):
                logger.debug(f"{self._tag()} YAPP bytes: {fmt_hex(payload)}")
            self.abort('Protocol error')

    def _cw_packet(self, code):
        if code == 'CA':
            self._finish()
        elif code == 'CN':
            self._send(enc_ack('CA'))
        elif code == 'ET':
            self._finish()              # the sender ended without CA (it went on before our CN arrived)

    # -- TX state tables
    def _tx_packet(self, code, payload) -> bool:
        st = self.state
        if st == 'S':
            if code == 'RR':
                name, size, date = self.host.tx_header()
                self._send(enc_hd(name, size, date))
                self.state = 'SH'
            elif code in ('RF', 'RT'):
                self.parser.yappc = code == 'RT'
                self.state = 'SD'       # header skipped by the receiver (spec: allowed)
            elif code == 'NR':
                self._refused(payload)
            elif code != 'RI':
                return False
            return True
        if st == 'SH':
            if code in ('RF', 'RT'):
                self.parser.yappc = code == 'RT'
                self.state = 'SD'
            elif code == 'RE':
                offset, yappc = parse_re(payload)
                if offset is None or not self.host.tx_seek(offset):
                    logger.warning(f"{self._tag()} YAPP: resume at {offset} does not fit the file, aborted")
                    self.abort('Bad resume')
                    return True
                logger.info(f"{self._tag()} YAPP: continued at byte {offset} (resume"
                            f"{', YappC' if yappc else ''})")
                self.parser.yappc = yappc
                self.state = 'SD'
            elif code == 'NR':
                self._refused(payload)
            else:
                return False
            return True
        if st == 'SE':
            if code != 'AF':
                return False
            self.ok = True
            if self.host.tx_next():
                self.handed_on = True   # the next file sends HD; the receiver stays in RH (F3.4)
                self._finish()
                return True
            self._send(ET)              # last file: end of the transfer
            self.state = 'ST'
            return True
        if st == 'ST':
            self._finish()              # AT, or anything: Start/Done (spec)
            return True
        return False                    # SD: only CN/TX are allowed (handled above)

    def _refused(self, payload):
        self.refused = safe_text(payload.decode('latin-1')).strip() or 'not ready'
        logger.warning(f"{self._tag()} YAPP: receiver not ready (NR): {self.refused!r}")
        self._finish()

    def _send_window(self):
        """ SD: up to MaxFrame DT packets whenever the link is free, then EF """
        if not self.host.link_idle():
            return
        size = max(1, min(256, self.host.pac_len() - 2 - (1 if self.yappc else 0)))
        for _ in range(max(1, self.host.max_frame())):
            data = self.host.tx_read(size)
            if not data:
                break
            self._send(enc_dt(data, self.yappc))
        if not self.host.tx_left():
            self._send(EF)
            self.state = 'SE'
            self._touch()

    # -- RX state tables
    def _rx_packet(self, code, payload) -> bool:
        st = self.state
        if st == 'R':
            if code == 'SI':
                reason = self.host.rx_accept()
                if reason:
                    self.refused = reason
                    self._send(enc_nr(reason))
                    self._finish()
                else:
                    self._send(enc_ack('RR'))
                    self.state = 'RH'
            elif code == 'NR':
                self._finish()
            else:
                return False
            return True
        if st == 'RH':
            if code == 'HD':
                self._rx_header(payload)
            elif code == 'SI':
                pass
            elif code == 'ET':
                self._send(enc_ack('AT'))
                self.ok = self.files_done > 0
                self._finish()
            else:
                return False
            return True
        if st == 'RA':
            return code in ('HD', 'SI')     # the sender repeats while the operator decides
        if st == 'RD':
            if code == 'DT':
                data, ok = payload
                if not ok:
                    logger.warning(f"{self._tag()} YAPP-C: checksum error in a data packet, transfer cancelled")
                    self.abort('Checksum error')
                elif not self.host.rx_write(data):
                    self.abort(self.host.rx_reason() or 'Write error')
            elif code == 'EF':
                if self.host.rx_finish() is False:
                    # EF before all announced bytes: no AF (the file stays a partial file, resume later)
                    logger.warning(f"{self._tag()} YAPP: end of file before all announced bytes, cancelled")
                    self.abort('Incomplete file')
                    return True
                self.files_done += 1
                self.parser.yappc = False
                self._send(enc_ack('AF'))
                self.state = 'RH'
            else:
                return False
            return True
        return False

    def _rx_header(self, payload: bytes):
        raw_name, size, date, ext = parse_hd(payload)
        if size is None:
            self.refused = 'Bad header'
            logger.warning(f"{self._tag()} YAPP RX: bad header {payload!r}")
            self._send(enc_nr(self.refused))
            self._finish()
            return
        if date == OLD_POPT_DATE:
            date, ext = None, False     # PoPT before S3: placeholder date, broken YappC
        try:
            name = raw_name.decode('utf-8')
        except UnicodeDecodeError:
            name = raw_name.decode('latin-1')
        reason, offset = self.host.rx_open(name, size, date, bool(date))
        if reason is None:
            # accept question open (ft_ask): no answer to HD yet, tick opens again (state RA)
            self._pending_hd = payload
            self.state = 'RA'
            return
        self._pending_hd = None
        if reason:
            self.refused = reason
            self._send(enc_nr(reason))
            self._finish()
            return
        if offset:
            self._send(enc_re(offset, yappc=True))
            self.parser.yappc = True
        elif ext and self.offer_yappc:
            self._send(enc_ack('RT'))
            self.parser.yappc = True
        else:
            self._send(enc_ack('RF'))
            self.parser.yappc = False
        self.state = 'RD'
