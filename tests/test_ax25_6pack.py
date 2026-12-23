"""
6PACK codec, link state and serial port (PLAN_PROTOKOLL P10, DEV-AX25 X9), checked against the spec
AGENTS/spezifikationen/volltext/tnc_firmware/6PACK.txt and the Linux driver 6pack.c (v6.6). No hardware:
virtual clock, fake random source, fake serial line.
"""
import logging
import unittest

from ax25.ax25_l2.ax25_6pack import (sixpack_pack, sixpack_unpack, sixpack_checksum, encode_sixpack_frame,
                                     SixPackDecoder, SixPackLink, EV_FRAME, EV_PRIO, EV_CMD, EV_ADDR, EV_CAL,
                                     EV_BAD, EV_UNKNOWN, RESYNC_IN_SYNC_S, RESYNC_UNSYNC_S, WATCHDOG_S,
                                     TX_STUCK_S, SIXP_MAX_RAW, TX_QUEUE_MAX)
from ax25.ax25_ports.ax25Port_6PACK import SixPackSerial

AX25 = bytes(ord(c) << 1 for c in 'MD1ABC') + b'\xe0' + bytes(ord(c) << 1 for c in 'MD2XYZ') + b'\x61\x3f'
AX25_I = AX25[:-1] + b'\x00\xf0' + b'hallo \xc0\xdb welt'


def setUpModule():
    logging.disable(logging.WARNING)


def tearDownModule():
    logging.disable(logging.NOTSET)


def linux_encode(frame: bytes, txd: int) -> bytes:
    """ independent copy of encode_sixpack() of Linux 6pack.c (channel 0): 0xA0, SEOF, packed, SEOF """
    buf = bytearray([txd]) + bytearray(frame)
    buf.append((0xFF - sum(buf)) & 0xFF)
    length = len(buf) - 1
    raw = bytearray([0xA0, 0x40])
    cur = 0
    for count in range(length + 1):
        if count % 3 == 0:
            raw.append(buf[count] & 0x3F)
            cur = (buf[count] >> 2) & 0x30
        elif count % 3 == 1:
            raw.append(cur | (buf[count] & 0x0F))
            cur = (buf[count] >> 2) & 0x3C
        else:
            raw.append(cur | (buf[count] & 0x03))
            raw.append(buf[count] >> 2)
            cur = None
    if length % 3 != 2:
        raw.append(cur)
    raw.append(0x40)
    return bytes(raw)


class Clock:
    def __init__(self, now=100.0):
        self.now = now

    def __call__(self):
        return self.now


class Rng:
    """ randrange() hands out the prepared values, then 0 (always send) """
    def __init__(self, values=()):
        self.values = list(values)

    def randrange(self, _n):
        return self.values.pop(0) if self.values else 0


class TestCodec(unittest.TestCase):
    def test_pack_table_of_the_spec(self):
        # x = 1010 1010, y = 1100 0011, z = 0101 1110
        x, y, z = 0xAA, 0xC3, 0x5E
        self.assertEqual(sixpack_pack(bytes([x, y, z])),
                         bytes([x & 0x3F, ((x >> 6) << 4) | (y & 0x0F), ((y >> 4) << 2) | (z & 0x03), z >> 2]))
        self.assertTrue(all(b < 0x40 for b in sixpack_pack(bytes(range(256)))))   # only channel data codes

    def test_roundtrip_all_lengths(self):
        data = bytes(range(256)) * 2
        for n in range(64):
            self.assertEqual(sixpack_unpack(sixpack_pack(data[:n])), data[:n], n)
            self.assertEqual(len(sixpack_pack(data[:n])), (n * 4 + 2) // 3)

    def test_rest_of_one_is_invalid(self):
        self.assertIsNone(sixpack_unpack(b'\x01\x02\x03\x04\x05'))

    def test_checksum_with_channel(self):
        for ch in range(8):
            cs = sixpack_checksum(30, AX25, ch)
            self.assertEqual((30 + sum(AX25) + cs + ch) & 0xFF, 0xFF)

    def test_same_bytes_as_linux_on_channel_0(self):
        link = SixPackLink(txd=25, clock=Clock(), rng=Rng())
        link.synced, link._last_prio = True, 100.0
        for frame in (AX25, AX25_I, AX25_I + b'x', AX25_I + b'xy'):
            link.queue_tx(frame)
            self.assertEqual(link.poll(), linux_encode(frame, 25))
            link.ch[0].tx_pending = 0

    def test_frame_layout(self):
        f = encode_sixpack_frame(AX25, 3, 30)
        self.assertEqual((f[0], f[-1]), (0x43, 0x43))
        self.assertTrue(all(b < 0x40 for b in f[1:-1]))


class TestDecoder(unittest.TestCase):
    def setUp(self):
        self.dec = SixPackDecoder()

    def test_frame_split_at_every_position(self):
        stream = encode_sixpack_frame(AX25, 0, 30) + encode_sixpack_frame(AX25_I, 2, 0)
        for cut in range(1, len(stream)):
            dec = SixPackDecoder()
            ev = dec.feed(stream[:cut]) + dec.feed(stream[cut:])
            self.assertEqual(ev, [(EV_FRAME, 0, 30, AX25, 'spec'), (EV_FRAME, 2, 0, AX25_I, 'spec')], cut)

    def test_prio_and_commands_inside_a_packet(self):
        f = encode_sixpack_frame(AX25_I, 1, 30)
        mid = len(f) // 2
        ev = self.dec.feed(f[:mid] + b'\x89\x48\xa9' + f[mid:])
        self.assertEqual(ev, [(EV_PRIO, 1, False, False, True), (EV_CMD, 0, 'tx_underrun'),
                              (EV_PRIO, 1, True, False, True), (EV_FRAME, 1, 30, AX25_I, 'spec')])

    def test_linux_checksum_on_channel_3(self):
        cooked = bytes([30]) + AX25 + bytes([(0xFF - 30 - sum(AX25)) & 0xFF])   # channel left out
        ev = self.dec.feed(b'\x43' + sixpack_pack(cooked) + b'\x43')
        self.assertEqual(ev, [(EV_FRAME, 3, 30, AX25, 'linux')])

    def test_bad_checksum_and_short(self):
        f = bytearray(encode_sixpack_frame(AX25, 0, 30))
        f[5] ^= 0x01
        self.assertEqual(self.dec.feed(bytes(f)), [(EV_BAD, 0, 'checksum')])
        self.assertEqual(self.dec.feed(b'\x40\x01\x02\x40'), [(EV_BAD, 0, 'too_short')])
        self.assertEqual(self.dec.feed(b'\x40\x01\x40'), [(EV_BAD, 0, 'bad_length')])
        self.assertEqual(self.dec.feed(encode_sixpack_frame(AX25, 0, 30))[0][0], EV_FRAME)   # in step again

    def test_lost_start_and_too_long(self):
        f = encode_sixpack_frame(AX25, 0, 30)
        self.assertEqual(self.dec.feed(f[1:]), [])                  # end taken as start
        self.assertEqual(self.dec.feed(f), [(EV_FRAME, 0, 30, AX25, 'spec')])    # empty packet = start again
        dec = SixPackDecoder()
        self.assertEqual(dec.feed(b'\x40' + b'\x01' * (SIXP_MAX_RAW + 1)), [(EV_BAD, 0, 'too_long')])

    def test_other_codes(self):
        self.assertEqual(self.dec.feed(b'\xe9\xe0\x50\x5a\xc0\x70'),
                         [(EV_ADDR, 1), (EV_CAL, 0), (EV_CMD, 0, 'rx_overrun'), (EV_CMD, 2, 'rx_buf_overflow'),
                          (EV_UNKNOWN, 0xC0), (EV_UNKNOWN, 0x70)])


class TestLink(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.done = []
        self.link = SixPackLink(txd=30, persist=63, slot=10, clock=self.clock, rng=Rng(),
                                on_tx_done=lambda ch, t: self.done.append((ch, t)))

    def sync(self):
        self.assertEqual(self.link.start(), b'\x60\xe8')
        self.link.rx_bytes(b'\xe9')
        self.assertTrue(self.link.synced)
        self.assertEqual(self.link.tnc_count, 1)

    def test_ring_setup(self):
        self.sync()
        self.link.rx_bytes(b'\xeb')
        self.assertEqual(self.link.tnc_count, 3)
        link = SixPackLink(clock=self.clock)
        link.start()
        link.rx_bytes(b'\xe8')                                       # own byte back: loop or 8 TNCs
        self.assertFalse(link.synced)
        self.assertEqual(link.stats['addr_zero'], 1)

    def test_dcd_holds_tx(self):
        self.sync()
        self.link.rx_bytes(b'\x88')                                  # DCD on
        self.link.queue_tx(AX25)
        self.assertEqual(self.link.poll(), b'')
        self.assertTrue(self.link.busy())
        self.link.rx_bytes(b'\x80')                                  # DCD off
        out = self.link.poll()
        self.assertEqual(out[:1], b'\xa0')
        self.assertTrue(self.link.ptt())
        self.assertEqual(SixPackDecoder().feed(out[1:]), [(EV_FRAME, 0, 30, AX25, 'spec')])

    def test_p_persistence_and_slot(self):
        self.link._rng = Rng([200, 64, 63])
        self.sync()
        self.link.queue_tx(AX25)
        self.assertEqual(self.link.poll(), b'')                      # 200 > 63: wait one slot (100 ms)
        self.clock.now += 0.05
        self.assertEqual(self.link.poll(), b'')                      # still in the slot, no new draw
        self.clock.now += 0.06
        self.assertEqual(self.link.poll(), b'')                      # 64 > 63
        self.clock.now += 0.11
        self.assertTrue(self.link.poll().startswith(b'\xa0'))        # 63 <= 63

    def test_full_duplex_ignores_dcd(self):
        self.link.set_params(full_duplex=True)
        self.sync()
        self.link.rx_bytes(b'\x88')
        self.link.queue_tx(AX25)
        self.assertTrue(self.link.poll().startswith(b'\xa0'))

    def test_tx_counter_and_feedback(self):
        self.sync()
        self.link.queue_tx(AX25)
        self.link.poll()
        self.link.rx_bytes(b'\x88')                                  # our own carrier
        self.link.queue_tx(AX25_I)
        self.assertTrue(self.link.poll().startswith(b'\xa0'))        # PTT on: appended, no channel access
        self.assertEqual(self.link.ch[0].tx_pending, 2)
        self.clock.now += 1
        self.link.rx_bytes(b'\xa8')                                  # first packet on air
        self.assertTrue(self.link.ptt())
        self.link.rx_bytes(b'\xa0')
        self.assertFalse(self.link.ptt())
        self.assertEqual(self.done, [(0, 101.0), (0, 101.0)])
        self.link.rx_bytes(b'\xa0')                                  # one too many: no negative counter
        self.assertEqual((self.link.ch[0].tx_pending, len(self.done)), (0, 2))

    def test_tx_stuck(self):
        self.sync()
        self.link.queue_tx(AX25)
        self.link.poll()
        for _ in range(int(TX_STUCK_S) + 2):
            self.clock.now += 1
            self.link.rx_bytes(b'\x80')                              # TNC alive, never reports the TX end
            self.link.poll()
        self.assertFalse(self.link.ptt())
        self.assertEqual(self.link.stats['tx_stuck'], 1)

    def test_resync(self):
        self.sync()
        self.clock.now += RESYNC_IN_SYNC_S + 0.1                     # TNC silent (it sends DCD every second)
        out = self.link.poll()
        self.assertEqual(out, b'\x60\xe8')
        self.assertFalse(self.link.synced)
        self.assertEqual(self.link.stats['resync'], 1)
        self.clock.now += 1
        self.assertNotIn(b'\xe8', self.link.poll())
        self.clock.now += RESYNC_UNSYNC_S
        self.assertEqual(self.link.poll(), b'\x60\xe8')              # no answer: again

    def test_watchdog(self):
        self.sync()
        self.clock.now += WATCHDOG_S / 2
        self.link.rx_bytes(b'\x80')
        self.assertEqual(self.link.poll(), b'')
        self.clock.now += WATCHDOG_S
        self.link.rx_bytes(b'\x80')
        self.assertEqual(self.link.poll(), b'\x68')                  # LED state, CON = in sync

    def test_tx_queue_bounded(self):
        """ review R19f P6-S1: endless DCD must not let the queue grow without end """
        self.sync()
        self.link.rx_bytes(b'\x88')
        dropped = sum(self.link.queue_tx(b'%d' % i + AX25) for i in range(TX_QUEUE_MAX + 10))
        self.assertEqual((dropped, self.link.stats['tx_dropped']), (10, 10))
        self.assertEqual(self.link.snapshot()['queued'], TX_QUEUE_MAX)
        self.assertEqual(self.link.ch[0].queue[0], b'10' + AX25)      # the oldest went
        self.link.queue_tx(AX25, 1)
        self.assertEqual(self.link.snapshot(1)['queued'], 1)          # per channel
        self.link.rx_bytes(b'\x80')
        out = self.link.poll()
        self.assertEqual(out.count(b'\xa0'), TX_QUEUE_MAX)
        self.assertEqual(self.link.snapshot()['queued'], 0)

    def test_channels_are_separate(self):
        self.sync()
        self.link.rx_bytes(b'\x89')                                  # DCD on channel 1 only
        self.link.queue_tx(AX25, 0)
        self.link.queue_tx(AX25, 1)
        out = self.link.poll()
        self.assertTrue(out.startswith(b'\xa0\x40'))
        self.assertNotIn(b'\xa1', out)
        self.assertEqual(self.link.snapshot(1)['queued'], 1)


class FakeSerial:
    def __init__(self, chunks=(), fail_write=False):
        self.chunks = list(chunks)
        self.written = bytearray()
        self.fail_write = fail_write
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, n=1):
        if not self.chunks:
            return b''
        chunk = self.chunks.pop(0)
        if len(chunk) > n:
            self.chunks.insert(0, chunk[n:])
        return chunk[:n]

    def write(self, data):
        if self.fail_write:
            raise OSError('gone')
        self.written += data

    def close(self):
        self.closed = True


class Frame:
    def __init__(self, data):
        self.data_bytes = data


def _port(device, cfg=None, clock=None):
    port = object.__new__(SixPackSerial)
    port.port_id = 0
    port._logTag = ''
    port._port_param = ('/dev/ttyS0', 19200)
    port._port_cfg = dict(cfg or {})
    port.tnc_channel = 0
    port.tnc_protocol = None             # as AX25Port.__init__ (no KISS object)
    port.device = None
    port.device_is_running = False
    port._loop_is_running = True
    port._init_sixpack()
    port.sixpack._clock = clock or Clock()
    port.sixpack._rng = Rng()
    port._open_serial = lambda: device
    port.init()
    return port


class TestPort(unittest.TestCase):
    def test_init_writes_ring_setup(self):
        dev = FakeSerial()
        port = _port(dev, cfg=dict(parm_kiss_TXD=25, parm_kiss_Pers=255))
        self.assertEqual(bytes(dev.written), b'\x60\xe8')
        self.assertTrue(port.device_is_running)
        self.assertEqual((port.sixpack.txd, port.sixpack.persist), (25, 255))

    def test_rx_frames_and_channel(self):
        stream = b'\xe9\x90' + encode_sixpack_frame(AX25, 0, 30) + b'\x91' + encode_sixpack_frame(AX25_I, 1, 0)
        port = _port(FakeSerial([stream[:7], stream[7:]]))
        got = []
        for _ in range(6):
            buf = port._rx()
            if buf is not None:
                got.append((buf.raw_data, buf.tnc_channel))
        self.assertEqual(got, [(AX25, 0), (AX25_I, 1)])
        self.assertEqual(port.sixpack_snapshot()['tnc_count'], 1)

    def test_tx_waits_for_dcd(self):
        dev = FakeSerial([b'\xe9\x88'])
        port = _port(dev)
        port._rx()
        dev.written.clear()
        port._tx_device(Frame(AX25), 0)
        self.assertEqual(bytes(dev.written), b'')                    # DCD on: held in the link
        self.assertTrue(port.channel_busy())
        dev.chunks.append(b'\x80')
        port._rx()
        self.assertTrue(bytes(dev.written).startswith(b'\xa0\x40'))
        self.assertTrue(port.channel_busy())                         # now our PTT

    def test_tx_queue_full_is_logged(self):
        dev = FakeSerial([b'\xe9\x88'])
        port = _port(dev)
        port._rx()
        with self.assertLogs(level='WARNING') as cm:
            logging.disable(logging.NOTSET)
            try:
                for i in range(TX_QUEUE_MAX + 3):
                    port._tx_device(Frame(b'%d' % i + AX25), 0)
            finally:
                logging.disable(logging.WARNING)
        self.assertTrue(any('TX queue full' in m for m in cm.output))
        self.assertEqual(port.sixpack_snapshot()['stats']['tx_dropped'], 3)

    def test_open_fails(self):
        port = object.__new__(SixPackSerial)
        port.port_id, port._logTag, port._port_param, port._port_cfg = 0, '', ('/dev/null0', 9600), {}
        port.device, port.device_is_running, port._loop_is_running = None, False, True
        port._init_sixpack()

        def boom():
            raise OSError('no device')
        port._open_serial = boom
        from ax25.ax25Error import AX25DeviceFAIL
        with self.assertRaises(AX25DeviceFAIL):
            port.init()
        self.assertFalse(port.device_is_running)

    def test_write_error_is_device_loss_then_reopen(self):
        """ U7-1/X3b: no inline reinit any more; the port thread restarts the device (DeviceReopenMixin) """
        from ax25.ax25Error import AX25DeviceERROR
        dev = FakeSerial()
        port = _port(dev)
        self.assertTrue(port.supports_reconnect)
        new = FakeSerial()
        port._open_serial = lambda: new
        dev.fail_write = True
        with self.assertRaises(AX25DeviceERROR):
            port._tx_device(Frame(AX25), 0)
        self.assertIs(port.device, dev)                              # nothing reopened inline
        port._device_reopen()
        self.assertTrue(dev.closed)
        self.assertEqual(bytes(dev.written), b'\x60\xe8')           # no LED-off write to the dead line
        self.assertIs(port.device, new)
        self.assertTrue(port.device_is_running)
        self.assertEqual(bytes(new.written)[:2], b'\x60\xe8')       # ring set up again

    def test_read_error_is_device_loss(self):
        """ before: a SerialException on read counted as "no data", the port read a pulled adapter forever """
        from ax25.ax25Error import AX25DeviceERROR
        from ax25.ax25_ports.serial_opt import SerialException

        class Gone(FakeSerial):
            def read(self, n=1):
                raise SerialException('device reports readiness to read but returned no data')
        port = _port(Gone())
        with self.assertRaises(AX25DeviceERROR):
            port._rx()

    def test_reopen_fails_device_closed(self):
        from ax25.ax25Error import AX25DeviceERROR
        port = _port(FakeSerial())

        def boom():
            raise OSError('no device')
        port._open_serial = boom
        with self.assertRaises(AX25DeviceERROR):
            port._device_reopen()
        self.assertIsNone(port.device)
        self.assertFalse(port.device_is_running)
        self.assertTrue(port._loop_is_running)                       # the backoff goes on

    def test_close_switches_leds_off(self):
        dev = FakeSerial()
        port = _port(dev)
        port.close_device()
        self.assertTrue(dev.closed)
        self.assertEqual(bytes(dev.written)[-1:], b'\x60')
        self.assertIsNone(port._rx())


class TestRegistry(unittest.TestCase):
    def test_port_type_registered_not_in_groups(self):
        from ax25.ax25_ports import AX25DeviceTAB
        from ax25.ax25_ports.port_group import PORTGROUP_RADIO_TYPES
        self.assertIs(AX25DeviceTAB['6PACK'], SixPackSerial)
        self.assertNotIn('6PACK', PORTGROUP_RADIO_TYPES)          # B-0218: TX lock until the real end first


if __name__ == '__main__':
    unittest.main()
