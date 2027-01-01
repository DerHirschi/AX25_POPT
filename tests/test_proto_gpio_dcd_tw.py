"""
Testwache P99 B GPIO (KOORDINATION): blind spec tests for TX_BESTAETIGUNG 5c "second source: GPIO" and
doc/anleitungen/direwolf_dcd_gpio.md (feature/direwolf-p99-gpio, steps 1, 2, 4). Synthetic, no real pin: a false GPIO kernel
(opener / ioctl / reader / selector) that writes every ioctl down - so it also proves that nothing is ever set
as output, with a bias or written. Points: edges and debounce, active high / low, hold, parm_dcd_source
dw_lines|gpio|off, the pin check (bus, PoPT GPIO tool, Dire Wolf's PTT / DCD GPIO, another port, EBUSY), the
reader thread ends, a missing chip / pin gives a log line instead of a crash, the 120 s cap.
"""
import cli  # noqa: F401
import errno
import os
import struct
import tempfile
import threading
import time
import unittest

from poptGPIO import gpio_edges as ge
from poptGPIO import gpio_ioctl as gi
from poptGPIO import edge_service as es

PIN = 26


def event(ts, level, seq):
    return struct.pack('=QIIII', int(ts * 1e9), ge.EVENT_RISING if level else ge.EVENT_FALLING, PIN, seq, seq) \
        + b'\x00' * (ge.SIZE_EVENT - 20)


class FakeKernel:
    """ GPIO character device as far as gpio_edges uses it """
    def __init__(self, level=1, refuse=None, no_edges=(), no_chip=False):
        self.level = dict()             # fd -> raw level
        self.start_level = level
        self.refuse = dict(refuse or {})    # pin -> errno
        self.no_edges = set(no_edges)
        self.no_chip = no_chip
        self.calls = []                 # (request code, flags or None)
        self.events = {}                # fd -> bytes
        self.closed = []
        self.next_fd = 100
        self.lock = threading.Lock()

    def opener(self, path):
        if self.no_chip:
            raise FileNotFoundError(errno.ENOENT, path)
        self.next_fd += 1
        return self.next_fd

    def ioctl(self, fd, req, buf, mutate=True):
        if req == gi.GPIO_V2_GET_LINE_IOCTL:
            pin = struct.unpack_from('=I', buf, 0)[0]
            flags = struct.unpack_from('=Q', buf, gi.OFS_REQ_CONFIG)[0]
            self.calls.append((req, flags))
            if pin in self.refuse:
                raise OSError(self.refuse[pin], 'refused')
            if flags & (ge.FLAG_EDGE_RISING | ge.FLAG_EDGE_FALLING) and pin in self.no_edges:
                raise OSError(errno.EINVAL, 'no edges')
            self.next_fd += 1
            struct.pack_into('=i', buf, gi.OFS_REQ_FD, self.next_fd)
            self.level[self.next_fd] = self.start_level
            return 0
        self.calls.append((req, None))
        if req == gi.GPIO_V2_LINE_GET_VALUES_IOCTL:
            struct.pack_into('=Q', buf, 0, self.level.get(fd, 0))
            return 0
        raise OSError(errno.ENOTTY, 'unexpected ioctl')

    def reader(self, fd, n):
        with self.lock:
            data, self.events[fd] = self.events.get(fd, b''), b''
        return data

    def selector(self, r, w, x, timeout):
        ready = [fd for fd in r if self.events.get(fd)]
        if not ready:
            time.sleep(min(timeout, 0.01))
        return ready, [], []

    def closer(self, fd):
        self.closed.append(fd)

    def push(self, fd, *evs):
        with self.lock:
            self.events[fd] = self.events.get(fd, b'') + b''.join(evs)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def inputs(kernel, clock=None):
    return ge.EdgeInputs(chip=('/dev/gpiochip0', 'pinctrl'), opener=kernel.opener, ioctl=kernel.ioctl,
                         closer=kernel.closer, reader=kernel.reader, selector=kernel.selector,
                         clock=clock or Clock())


# --------------------------------------------------------------------------------- tracker: edges, polarity
class Tracker(unittest.TestCase):
    def test_active_high_and_low(self):
        for low, raw_active in ((False, 1), (True, 0)):
            with self.subTest(active_low=low):
                t = ge.EdgeTracker(active_low=low, debounce_s=0.02, hold_s=0.1)
                t.seed(1 - raw_active, 0.0)
                self.assertEqual(t.state(0.0)[0], False)
                t.feed(raw_active, 1.0)
                self.assertEqual(t.state(1.019)[0], False, 'not before the debounce')
                self.assertEqual(t.state(1.02), (True, 1.0), 'edge time = the raw edge')

    def test_bounce_shorter_than_debounce_ignored(self):
        t = ge.EdgeTracker(debounce_s=0.02, hold_s=0.1)
        t.seed(0, 0.0)
        for i in range(10):                 # squelch flutter: 5 ms pulses
            t.feed(1, 1.0 + i * 0.01)
            t.feed(0, 1.005 + i * 0.01)
        self.assertEqual(t.state(2.0)[0], False)
        self.assertEqual(t.edges, 0)

    def test_hold_after_the_end(self):
        t = ge.EdgeTracker(debounce_s=0.02, hold_s=0.1)
        t.seed(0, 0.0)
        t.feed(1, 1.0)
        t.feed(0, 2.0)
        self.assertTrue(t.state(2.11)[0], 'busy until debounce + hold after the end')
        self.assertFalse(t.state(2.12)[0])

    def test_short_gap_within_hold_keeps_the_start(self):
        t = ge.EdgeTracker(debounce_s=0.02, hold_s=0.1)
        t.seed(0, 0.0)
        t.feed(1, 1.0)
        t.feed(0, 2.0)
        t.feed(1, 2.05)
        self.assertEqual(t.state(3.0), (True, 1.0))

    def test_zero_debounce_zero_hold(self):
        t = ge.EdgeTracker(debounce_s=0, hold_s=0)
        t.seed(0, 0.0)
        t.feed(1, 1.0)
        self.assertEqual(t.state(1.0), (True, 1.0))
        t.feed(0, 2.0)
        self.assertFalse(t.state(2.0)[0])

    def test_no_level_yet(self):
        self.assertIsNone(ge.EdgeTracker().state(5.0))


# ------------------------------------------------------------------------------- inputs: never an output
class Inputs(unittest.TestCase):
    def test_request_is_input_only(self):
        for edges in (True, False):
            buf = ge.pack_edge_request(PIN, edges)
            flags = struct.unpack_from('=Q', buf, gi.OFS_REQ_CONFIG)[0]
            self.assertTrue(flags & gi.FLAG_INPUT)
            self.assertFalse(flags & gi.FLAG_OUTPUT)
            self.assertFalse(flags & gi.FLAG_ACTIVE_LOW, 'polarity in software')
            self.assertEqual(flags & ~(gi.FLAG_INPUT | ge.FLAG_EDGE_RISING | ge.FLAG_EDGE_FALLING), 0,
                             'no bias, drive or other flag')
            self.assertEqual(struct.unpack_from('=I', buf, gi.OFS_CFG_NUM_ATTRS + gi.OFS_REQ_CONFIG)[0], 0,
                             'no attribute (no output value)')

    def test_never_writes(self):
        k = FakeKernel(level=1)
        clock = Clock()
        inp = inputs(k, clock)
        self.assertEqual(inp.add(PIN, active_low=True), 'gpio')
        self.assertEqual(inp.add(19), 'gpio')
        inp.step()
        inp.busy_s(PIN)
        inp.stop(0.5)
        reqs = {r for r, _f in k.calls}
        self.assertNotIn(gi.GPIO_V2_LINE_SET_VALUES_IOCTL, reqs)
        self.assertNotIn(gi.GPIO_V2_LINE_SET_CONFIG_IOCTL, reqs)
        self.assertTrue(all(not (f & gi.FLAG_OUTPUT) for r, f in k.calls if f is not None))

    def test_edges_through_the_kernel_events(self):
        k = FakeKernel(level=1)                     # active low: 1 = idle
        clock = Clock()
        inp = inputs(k, clock)
        inp.add(PIN, active_low=True, debounce_ms=20, hold_ms=100)
        fd = max(k.level)
        self.assertIsNone(inp.busy_s(PIN))
        k.push(fd, event(1001.0, 0, 1))
        inp.step()
        clock.now = 1003.0
        self.assertAlmostEqual(inp.busy_s(PIN), 2.0, places=3)
        k.push(fd, event(1004.0, 1, 2))
        inp.step()
        clock.now = 1004.2
        self.assertIsNone(inp.busy_s(PIN))

    def test_lost_events_read_the_level(self):
        """ a gap in line_seqno: the level is read again (the end may be lost) """
        k = FakeKernel(level=1)
        clock = Clock()
        inp = inputs(k, clock)
        inp.add(PIN, active_low=True, debounce_ms=0, hold_ms=0)
        fd = max(k.level)
        k.push(fd, event(1001.0, 0, 1))
        inp.step()
        k.level[fd] = 1                             # the falling ... rising edges 2-4 lost, now idle
        clock.now = 1005.0
        k.push(fd, event(1004.9, 0, 5))             # only an old 'active' event got through
        inp.step()
        self.assertIsNone(inp.busy_s(PIN, now=1005.0), 'after a gap the read level decides')

    def test_poll_fallback(self):
        k = FakeKernel(level=1, no_edges={PIN})
        clock = Clock()
        inp = inputs(k, clock)
        self.assertEqual(inp.add(PIN, active_low=True, debounce_ms=0, hold_ms=0), 'gpio_poll')
        fd = max(k.level)
        k.level[fd] = 0
        clock.now = 1001.0
        inp.step()
        clock.now = 1002.0
        self.assertAlmostEqual(inp.busy_s(PIN), 1.0, places=3)

    def test_missing_chip_or_pin_no_crash(self):
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(inputs(FakeKernel(no_chip=True)).add(PIN))
        for code in (errno.EBUSY, errno.EACCES, errno.ENOENT, errno.EINVAL, errno.ENODEV):
            with self.subTest(errno=errno.errorcode[code]):
                k = FakeKernel(refuse={PIN: code})
                with self.assertLogs('PoPT', 'ERROR'):
                    self.assertIsNone(inputs(k).add(PIN))
        inp = ge.EdgeInputs(chip=None, opener=FakeKernel(no_chip=True).opener)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(inp.add(PIN))

    def test_bad_pins_and_ranges(self):
        inp = inputs(FakeKernel())
        for pin in (-1, 512, True, '26', 26.0, None):
            with self.subTest(pin=pin), self.assertLogs('PoPT', 'ERROR'):
                self.assertIsNone(inp.add(pin))
        for kw in (dict(debounce_ms=-1), dict(debounce_ms=1001), dict(hold_ms=-1), dict(hold_ms=5001)):
            with self.subTest(**kw), self.assertLogs('PoPT', 'ERROR'):
                self.assertIsNone(inp.add(PIN, **kw))

    def test_reader_thread_ends_and_releases(self):
        k = FakeKernel()
        inp = inputs(k)
        inp.add(PIN)
        inp.add(19)
        inp.start()
        thread = inp._thread
        self.assertTrue(thread.is_alive())
        t0 = time.monotonic()
        self.assertTrue(inp.stop(2.0))
        self.assertFalse(thread.is_alive(), 'reader still runs')
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(len(k.closed), 3, 'two lines and the chip closed')
        self.assertEqual(inp.pins(), {})
        self.assertIsNone(inp.busy_s(PIN))

    def test_reader_survives_errors(self):
        k = FakeKernel()
        inp = inputs(k)
        inp.add(PIN)

        def broken(*a):
            raise OSError(errno.EBADF, 'bad fd')
        inp._select = broken
        with self.assertLogs('PoPT', 'ERROR'):
            inp.start()
            time.sleep(0.2)
        self.assertTrue(inp.stop(3.0))


# --------------------------------------------------------------------------------- service: source, pins
class Service(unittest.TestCase):
    def tearDown(self):
        es.stop_edge_inputs(0.5)

    def test_source(self):
        self.assertEqual(es.dcd_source({}), 'dw_lines')
        for s in ('dw_lines', 'gpio', 'off'):
            self.assertEqual(es.dcd_source({'parm_dcd_source': s}), s)
        for s in ('GPIO', 'x', None, 1, ''):
            self.assertEqual(es.dcd_source({'parm_dcd_source': s}), 'dw_lines', repr(s))
        self.assertIsNone(es.dcd_gpio_cfg({'parm_dcd_source': 'off', 'parm_dcd_gpio_pin': PIN}))
        self.assertIsNone(es.dcd_gpio_cfg({'parm_dcd_source': 'dw_lines', 'parm_dcd_gpio_pin': PIN}))
        self.assertIsNone(es.dcd_gpio_cfg({'parm_dcd_source': 'gpio'}), 'factory pin -1 = none')
        g = es.dcd_gpio_cfg({'parm_dcd_source': 'gpio', 'parm_dcd_gpio_pin': PIN})
        self.assertEqual(g, dict(pin=PIN, active_low=True, debounce_ms=20, hold_ms=100), 'factory values')

    def test_pin_check(self):
        for pin in (0, 1, 2, 3, 14, 15, 7, 8, 9, 10, 11):
            self.assertIn('bus', es.pin_conflicts(pin, 1, {1: pin}), pin)
        self.assertIn('dire_wolf', es.pin_conflicts(PIN, 1, {1: PIN}, dw_pins={PIN}))
        self.assertIn('popt_gpio', es.pin_conflicts(PIN, 1, {1: PIN}, popt_pins=[PIN]))
        self.assertEqual(es.pin_conflicts(PIN, 1, {1: PIN, 2: PIN}), ['port 2'])
        self.assertEqual(es.pin_conflicts(PIN, 1, {1: PIN, 2: 19}), [])

    def start(self, cfgs, kernel, **kw):
        return es.start_edge_inputs(cfgs, make_inputs=lambda: inputs(kernel), **kw)

    def gpio(self, pin, **over):
        return dict(dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=pin), **over)

    def test_conflicting_ports_refused_not_requested(self):
        k = FakeKernel()
        with self.assertLogs('PoPT', 'WARNING') as cm:     # KOORDINATION>DIREWOLF-21: refused -> dw_lines, WARNING
            svc = self.start({1: self.gpio(PIN), 2: self.gpio(PIN), 3: self.gpio(2), 4: self.gpio(19),
                              5: self.gpio(13)}, k, dw_pins={19}, popt_pins=[13])
        text = '\n'.join(cm.output)
        for port_id in (1, 2, 3, 4, 5):
            self.assertIn(f'port {port_id}: GPIO', text)
        self.assertIn('Dire Wolf lines', text)
        self.assertIsNone(svc, 'no port left')
        self.assertEqual([f for r, f in k.calls if r == gi.GPIO_V2_GET_LINE_IOCTL], [], 'no pin requested')

    def test_dw_ptt_gpio_from_the_conf(self):
        from core.ext_process.core_setup import dw_gpio_pins
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, 'direwolf.conf')
            with open(conf, 'w') as f:
                f.write('ADEVICE plughw:1,0\nCHANNEL 0\nMYCALL MD2DWF\nPTT GPIO 26\nDCD GPIO -19\n'
                        'CHANNEL 1\nPTT GPIOD gpiochip0 13\n')
            pins = dw_gpio_pins([{'name': 'dw1', 'profile': 'direwolf', 'conf': conf}])
        chips = [dict(path='/dev/gpiochip0', real='/dev/gpiochip0', name='gpiochip0', label='pinctrl-x', soc=True)]
        lines = {es.line_key(p, chips) for p in pins}      # 'GPIOD gpiochip0 13' comes as 'gpiochip0/13' (chip, offset)
        self.assertTrue({(es.SOC, 26), (es.SOC, 19), (es.SOC, 13)} <= lines, pins)
        self.assertEqual(dw_gpio_pins([{'name': 'x', 'profile': 'direwolf', 'conf': '/nonexistent/x.conf'}]), set())
        gen = dw_gpio_pins([{'name': 'g', 'profile': 'direwolf', 'gen': {'ptt_type': 'gpio', 'ptt_gpio': 21}}])
        self.assertIn((es.SOC, 21), {es.line_key(p) for p in gen})

    def test_off_and_dw_lines_open_nothing(self):
        k = FakeKernel()
        self.assertIsNone(self.start({1: {'parm_dcd_source': 'off', 'parm_dcd_gpio_pin': PIN},
                                      2: {'parm_dcd_gpio_pin': PIN}}, k))
        self.assertEqual(k.calls, [])
        self.assertIsNone(es.edge_busy_s(1))

    def test_busy_and_cap(self):
        k = FakeKernel(level=1)
        clock = Clock()
        svc = es.start_edge_inputs({1: self.gpio(PIN, parm_dcd_gpio_debounce_ms=0, parm_dcd_gpio_hold_ms=0)},
                                   make_inputs=lambda: inputs(k, clock))
        self.assertIsNotNone(svc)
        fd = max(k.level)
        k.level[fd] = 0
        k.push(fd, event(1000.5, 0, 1))
        deadline = time.monotonic() + 2
        while es.edge_busy_s(1) is None and time.monotonic() < deadline:
            clock.now += 0.0
            time.sleep(0.02)
        clock.now = 1000.5 + 119.9
        self.assertAlmostEqual(es.edge_busy_s(1), 119.9, places=3)
        clock.now = 1000.5 + 120.1
        self.assertIsNone(es.edge_busy_s(1), 'stuck line: not trusted after 120 s')
        self.assertIsNone(es.edge_busy_s(2), 'another port')
        es.stop_edge_inputs(1.0)
        self.assertIsNone(es.edge_busy_s(1))
        self.assertGreaterEqual(len(k.closed), 2)

    def test_start_failure_no_crash(self):
        def boom():
            raise RuntimeError('no fcntl')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs({1: self.gpio(PIN)}, make_inputs=boom))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(self.start({1: self.gpio(PIN)}, FakeKernel(no_chip=True)))
        self.assertIsNone(es.edge_busy_s(1))

    def test_service_error_is_none(self):
        class Bad:
            def busy_s(self, pin):
                raise OSError('x')

            def stop(self, t):
                return True
        self.assertIsNone(es.EdgeService(Bad(), {1: PIN}).busy_s(1))


if __name__ == '__main__':
    unittest.main()
