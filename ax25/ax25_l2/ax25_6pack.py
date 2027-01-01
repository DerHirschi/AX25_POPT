"""
6PACK, the "real time" PC to TNC protocol (DG2FEF/DK7WJ, AGENTS/spezifikationen/volltext/tnc_firmware/6PACK.txt;
PLAN_PROTOKOLL P10, DEV-AX25 X9). Pure codec and link state, no device: testable without hardware.

Byte classes on the serial line (bits 7/6):
    00xx xxxx   channel data, 3 data bytes are carried in 4 "6PACKs"
    01xx xccc   standard command: 0x40 start/end of frame, 0x48 TX under-run, 0x50 RX overrun,
                0x58 RX buffer overflow, 0x60..0x7F LED (PC -> TNC)
    10xy zccc   priority message: x TX counter + 1, y RX counter + 1, z DCD state
    1110 0ccc   calibration (15 s pattern / terminated), 1110 1ccc TNC address (ring setup)
    1100 0000   not used (KISS FEND)

Packet: SOF(ch) TXD DATA CS SOF. Checksum: the spec says the sum over TXD, data and CS PLUS the channel number
is 0xFF. Linux 6pack.c (v6.6) leaves the channel out; both agree on channel 0. TX follows the spec, RX accepts
both and counts which one matched (stats 'cs_linux').
"""
import random
import time
from collections import deque

SIXP_SEOF       = 0x40
SIXP_TX_URUN    = 0x48
SIXP_RX_ORUN    = 0x50
SIXP_RX_BUF_OVL = 0x58
SIXP_LED        = 0x60          # 011x yccc: x STA (0x10), y CON (0x08)
SIXP_LED_STA    = 0x10
SIXP_LED_CON    = 0x08
SIXP_PRIO       = 0x80
SIXP_PRIO_TX    = 0x20
SIXP_PRIO_RX    = 0x10
SIXP_PRIO_DCD   = 0x08
SIXP_CAL        = 0xE0
SIXP_ADDR       = 0xE8
SIXP_CHN_MASK   = 0x07
SIXP_CHKSUM     = 0xFF
SIXP_MAX_CH     = 8

SIXP_MAX_RAW    = 4 * 1100      # longest frame we take: ~3300 bytes (AX.25 max is far below)
SIXP_MIN_COOKED = 3             # TXD + at least one data byte + CS

# link timing (Linux: 1.5 s in sync, 5 s while unsynced; the TNC sends its DCD state about every second)
RESYNC_IN_SYNC_S  = 3.0
RESYNC_UNSYNC_S   = 5.0
WATCHDOG_S        = 0.5         # the TNC stops a transmission when the PC is silent: send the LED state
TX_STUCK_S        = 60.0        # no "TX counter + 1" back for so long: PTT counter is reset
TX_QUEUE_MAX      = 64          # frames waiting per channel (review R19f P6-S1: endless DCD); oldest dropped

EV_FRAME    = 'frame'
EV_PRIO     = 'prio'
EV_CMD      = 'cmd'
EV_ADDR     = 'addr'
EV_CAL      = 'cal'
EV_BAD      = 'bad'
EV_UNKNOWN  = 'unknown'

CMD_NAMES = {SIXP_TX_URUN: 'tx_underrun', SIXP_RX_ORUN: 'rx_overrun', SIXP_RX_BUF_OVL: 'rx_buf_overflow'}


def sixpack_pack(data: bytes) -> bytes:
    """ 3 bytes x, y, z into 4 6PACKs: 00xx.xxxx 00xx.yyyy 00yy.yyzz 00zz.zzzz (spec table, Linux encode) """
    out = bytearray()
    for i in range(0, len(data), 3):
        x = data[i]
        out.append(x & 0x3F)
        if i + 1 >= len(data):
            out.append((x >> 2) & 0x30)
            break
        y = data[i + 1]
        out.append(((x >> 2) & 0x30) | (y & 0x0F))
        if i + 2 >= len(data):
            out.append((y >> 2) & 0x3C)
            break
        z = data[i + 2]
        out.append(((y >> 2) & 0x3C) | (z & 0x03))
        out.append(z >> 2)
    return bytes(out)


def sixpack_unpack(sixes: bytes):
    """ 6PACKs back to bytes. A rest of 2 gives 1 byte, 3 give 2; a rest of 1 is no valid encoding: None """
    rest = len(sixes) % 4
    if rest == 1:
        return None
    out = bytearray()
    for i in range(0, len(sixes), 4):
        g = sixes[i:i + 4]
        if len(g) >= 2:
            out.append((g[0] & 0x3F) | ((g[1] & 0x30) << 2))
        if len(g) >= 3:
            out.append((g[1] & 0x0F) | ((g[2] & 0x3C) << 2))
        if len(g) == 4:
            out.append((g[2] & 0x03) | ((g[3] & 0x3F) << 2))
    return bytes(out)


def sixpack_checksum(txd: int, data: bytes, channel: int) -> int:
    """ CS so that TXD + data + CS + channel = 0xFF (8 bit) """
    return (SIXP_CHKSUM - txd - sum(data) - channel) & 0xFF


def encode_sixpack_frame(data: bytes, channel=0, txd=30) -> bytes:
    """ SOF TXD DATA CS SOF, packed. Without the priority "TX counter + 1" (the link adds it) """
    channel &= SIXP_CHN_MASK
    txd = max(0, min(255, int(txd)))
    cooked = bytes([txd]) + bytes(data) + bytes([sixpack_checksum(txd, data, channel)])
    sof = bytes([SIXP_SEOF | channel])
    return sof + sixpack_pack(cooked) + sof


def prio_tx_cmd(channel=0) -> bytes:
    """ priority "TX counter + 1": keys the transmitter of the TNC on this channel """
    return bytes([SIXP_PRIO | SIXP_PRIO_TX | (channel & SIXP_CHN_MASK)])


def led_cmd(channel=0, sta=False, con=False) -> bytes:
    return bytes([SIXP_LED | (SIXP_LED_STA if sta else 0) | (SIXP_LED_CON if con else 0) | (channel & SIXP_CHN_MASK)])


def addr_cmd(address=0) -> bytes:
    """ ring setup: every TNC takes the address and passes address + 1 on; the PC gets the TNC count back """
    return bytes([SIXP_ADDR | (address & SIXP_CHN_MASK)])


class SixPackDecoder:
    """ Stream decoder: feed() takes any piece of the serial stream and returns events (tuples):
        (EV_FRAME, ch, txd, data, cs_mode)  cs_mode 'spec' | 'linux'
        (EV_PRIO, ch, tx_inc, rx_inc, dcd)
        (EV_CMD, ch, name)                  tx_underrun | rx_overrun | rx_buf_overflow
        (EV_ADDR, n)  (EV_CAL, ch)  (EV_BAD, ch, reason)  (EV_UNKNOWN, byte)
        Priority and standard commands may come in the middle of a packet; they do not disturb it. """
    def __init__(self):
        self._sixes = bytearray()
        self._ch = None             # channel of the open packet, None: no packet open

    def reset(self):
        self._sixes = bytearray()
        self._ch = None

    def feed(self, data: bytes) -> list:
        events = []
        for b in data:
            cls = b & 0xC0
            if cls == 0x00:
                if self._ch is None:
                    continue                    # data outside a packet: lost start, ignore
                if len(self._sixes) >= SIXP_MAX_RAW:
                    events.append((EV_BAD, self._ch, 'too_long'))
                    self.reset()
                    continue
                self._sixes.append(b)
            elif cls == 0x40:
                self._std(b, events)
            elif cls == 0x80:
                ch = b & SIXP_CHN_MASK
                events.append((EV_PRIO, ch, bool(b & SIXP_PRIO_TX), bool(b & SIXP_PRIO_RX), bool(b & SIXP_PRIO_DCD)))
            elif b & 0xF8 == SIXP_ADDR:
                events.append((EV_ADDR, b & SIXP_CHN_MASK))
            elif b & 0xF8 == SIXP_CAL:
                events.append((EV_CAL, b & SIXP_CHN_MASK))
            else:
                events.append((EV_UNKNOWN, b))
        return events

    def _std(self, b, events):
        ch = b & SIXP_CHN_MASK
        code = b & 0xF8
        if code == SIXP_SEOF:
            if self._ch is None or not self._sixes:
                self._ch = ch               # start (an empty packet is a start again, like Linux)
                self._sixes = bytearray()
                return
            events.append(self._finish())
            self.reset()
            return
        if code in CMD_NAMES:
            events.append((EV_CMD, ch, CMD_NAMES[code]))
            return
        # 0x60..0x7F: LED, only PC -> TNC; from a TNC it is no error worth more than a note
        events.append((EV_UNKNOWN, b))

    def _finish(self):
        ch = self._ch
        cooked = sixpack_unpack(bytes(self._sixes))
        if cooked is None:
            return EV_BAD, ch, 'bad_length'
        if len(cooked) < SIXP_MIN_COOKED:
            return EV_BAD, ch, 'too_short'
        total = sum(cooked) & 0xFF
        if (total + ch) & 0xFF == SIXP_CHKSUM:
            mode = 'spec'
        elif total == SIXP_CHKSUM:
            mode = 'linux'
        else:
            return EV_BAD, ch, 'checksum'
        return EV_FRAME, ch, cooked[0], bytes(cooked[1:-1]), mode


class _ChannelState:
    __slots__ = ('dcd', 'tx_pending', 'tx_since', 'tx_done_n', 'rx_announced', 'queue', 'next_try', 'last_tx_done')

    def __init__(self):
        self.dcd = False
        self.tx_pending = 0         # PC side "TX counter": > 0 = PTT on (spec: transmission sequence 1./6.)
        self.tx_since = None
        self.tx_done_n = 0
        self.rx_announced = 0
        self.queue = deque()
        self.next_try = 0.0
        self.last_tx_done = None


class SixPackLink:
    """ Link state of one 6PACK serial line (a ring of up to 8 TNCs, one channel each).
        The PC does the channel access (6PACK has none in the TNC): p-persistence with the DCD of the TNC.
        rx_bytes() -> received frames [(ch, data)]; poll() -> bytes to write now. No device, no thread. """
    def __init__(self, txd=30, persist=63, slot=10, full_duplex=False, clock=None, rng=None, on_tx_done=None,
                 tx_stuck_s=TX_STUCK_S):
        self.txd = int(txd)                 # 10 ms units, also the first byte of every packet
        self.persist = int(persist)         # 0..255
        self.slot = int(slot)               # 10 ms units
        self.full_duplex = bool(full_duplex)
        self.tx_stuck_s = float(tx_stuck_s)     # R83 N3: the port's parm_carrier_max_s (0 there: TX_STUCK_S)
        self._clock = clock or time.monotonic
        self._rng = rng or random.Random()
        self.on_tx_done = on_tx_done        # fn(channel, t): the TNC finished a packet on air (DAMA, X8b)
        self._dec = SixPackDecoder()
        self.ch = [_ChannelState() for _ in range(SIXP_MAX_CH)]
        self.synced = False
        self.tnc_count = None
        self._sync_sent = None
        self._last_prio = None
        self._last_write = None
        self.stats = dict(rx_frames=0, tx_frames=0, cs_linux=0, bad=0, resync=0, tx_underrun=0, rx_overrun=0,
                          rx_buf_overflow=0, tx_stuck=0, unknown=0, cal=0, addr_zero=0,
                          tx_dropped=0)

    # ---------------------------------------------------------------- setup
    def start(self) -> bytes:
        """ first bytes after opening the line: LEDs off, address 0 (ring setup) """
        now = self._clock()
        self._sync_sent = now
        self._last_write = now
        self.synced = False
        self._dec.reset()
        for c in self.ch:               # the TNC starts afresh: no carrier known, no packet of ours on air
            c.dcd, c.tx_pending, c.tx_since = False, 0, None
        return led_cmd(0) + addr_cmd(0)

    def set_params(self, txd=None, persist=None, slot=None, full_duplex=None):
        if txd is not None:
            self.txd = int(txd)
        if persist is not None:
            self.persist = int(persist)
        if slot is not None:
            self.slot = int(slot)
        if full_duplex is not None:
            self.full_duplex = bool(full_duplex)

    # ---------------------------------------------------------------- state
    def dcd(self, channel=0) -> bool:
        return self.ch[channel & SIXP_CHN_MASK].dcd

    def ptt(self, channel=0) -> bool:
        return self.ch[channel & SIXP_CHN_MASK].tx_pending > 0

    def busy(self, channel=0) -> bool:
        """ channel taken: DCD of the TNC or our own transmission still on air """
        c = self.ch[channel & SIXP_CHN_MASK]
        return c.dcd or c.tx_pending > 0

    def snapshot(self, channel=0) -> dict:
        c = self.ch[channel & SIXP_CHN_MASK]
        return dict(synced=self.synced, tnc_count=self.tnc_count, dcd=c.dcd, ptt=c.tx_pending > 0,
                    tx_pending=c.tx_pending, queued=len(c.queue), tx_done=c.tx_done_n, stats=dict(self.stats))

    # ---------------------------------------------------------------- RX
    def rx_bytes(self, data: bytes) -> list:
        frames = []
        now = self._clock()
        for ev in self._dec.feed(data):
            kind = ev[0]
            if kind == EV_FRAME:
                _, ch, _txd, payload, mode = ev
                self.stats['rx_frames'] += 1
                if mode == 'linux':
                    self.stats['cs_linux'] += 1
                frames.append((ch, payload))
            elif kind == EV_PRIO:
                self._prio(ev, now)
            elif kind == EV_ADDR:
                self._addr(ev[1], now)
            elif kind == EV_CMD:
                self.stats[ev[2]] += 1
            elif kind == EV_CAL:
                self.stats['cal'] += 1
            elif kind == EV_BAD:
                self.stats['bad'] += 1
            else:
                self.stats['unknown'] += 1
        return frames

    def _addr(self, n, now):
        """ our address command came back round the ring: n TNCs. 0 is our own byte (no TNC, line looped
            back) or 8 TNCs; that can not be told apart, it is no sync (Linux too syncs only on 0xE9) """
        if n:
            self.synced, self.tnc_count, self._last_prio = True, n, now
        else:
            self.stats['addr_zero'] += 1

    def _prio(self, ev, now):
        _, ch, tx_inc, rx_inc, dcd = ev
        c = self.ch[ch]
        self._last_prio = now
        c.dcd = dcd
        if rx_inc:
            c.rx_announced += 1
        if tx_inc and c.tx_pending > 0:
            c.tx_pending -= 1
            c.tx_done_n += 1
            c.last_tx_done = now
            c.tx_since = now if c.tx_pending else None
            if self.on_tx_done is not None:
                self.on_tx_done(ch, now)

    # ---------------------------------------------------------------- TX
    def queue_tx(self, data: bytes, channel=0) -> int:
        """ returns how many old frames were dropped to make room (channel blocked, e.g. endless DCD);
            L2 repeats what is lost, an old frame waiting that long is outdated anyway """
        q = self.ch[channel & SIXP_CHN_MASK].queue
        dropped = 0
        while len(q) >= TX_QUEUE_MAX:
            q.popleft()
            dropped += 1
        q.append(bytes(data))
        self.stats['tx_dropped'] += dropped
        return dropped

    def poll(self) -> bytes:
        """ resync, watchdog and channel access; returns what has to go to the TNC now """
        now = self._clock()
        out = bytearray()
        if self._resync_due(now):
            self.stats['resync'] += 1
            out += self.start()
        for n, c in enumerate(self.ch):
            if c.tx_pending and c.tx_since is not None and now - c.tx_since > self.tx_stuck_s:
                self.stats['tx_stuck'] += 1
                c.tx_pending, c.tx_since = 0, None
            if c.queue and self._may_send(c, now):
                while c.queue:
                    data = c.queue.popleft()
                    out += prio_tx_cmd(n) + encode_sixpack_frame(data, n, self.txd)
                    if not c.tx_pending:
                        c.tx_since = now
                    c.tx_pending += 1
                    self.stats['tx_frames'] += 1
        if not out and (self._last_write is None or now - self._last_write >= WATCHDOG_S):
            out += led_cmd(0, sta=self.ptt(0), con=self.synced)
        if out:
            self._last_write = now
        return bytes(out)

    def _may_send(self, c, now) -> bool:
        if self.full_duplex or c.tx_pending:
            return True             # duplex, or the PTT is still on: append to the running transmission
        if c.dcd or now < c.next_try:
            return False
        if self._rng.randrange(256) <= self.persist:
            return True
        c.next_try = now + self.slot / 100
        return False

    def _resync_due(self, now) -> bool:
        if self.synced:
            return self._last_prio is not None and now - self._last_prio > RESYNC_IN_SYNC_S
        return self._sync_sent is None or now - self._sync_sent > RESYNC_UNSYNC_S
