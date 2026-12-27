"""
P99 B (DEV-Direwolf, owner exception for the input side of poptGPIO): edge inputs, poptGPIO/gpio_edges.py.
No hardware: a fake kernel answers the line request, the value read and the events; a virtual clock.
Checks: INPUT ONLY (no output flag, no bias, no value written), debounce, hold, polarity, fallback to polling,
EBUSY refused, lost events, the end closes everything. Plan: DEV-Direwolf/planung/P99_GPIO_PLAN.md.
"""
import errno
import os
import struct
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from poptGPIO import gpio_edges as ge
from poptGPIO import gpio_ioctl as gi

FLAG_ACTIVE_LOW = 1 << 1
FLAG_OUTPUT = 1 << 3
BIAS_FLAGS = (1 << 8) | (1 << 9) | (1 << 10)     # PULL_UP, PULL_DOWN, DISABLED


def event(ts_s, rising, seq):
    return struct.pack('=QIIII', int(ts_s * 1e9), ge.EVENT_RISING if rising else ge.EVENT_FALLING, 17, seq, seq) \
        + bytes(24)


class FakeKernel:
    def __init__(self, edges_ok=True, busy=(), level=1):
        self.edges_ok, self.busy, self.level = edges_ok, set(busy), level
        self.requests = []          # (offset, flags, num_attrs)
        self.closed = []
        self.queue = {}             # fd -> bytes of events
        self.forbidden = []         # any write / set-config ioctl
        self.next_fd = 100

    def opener(self, path):
        return 3

    def ioctl(self, fd, req, buf, mutate):
        if req == gi.GPIO_V2_GET_LINE_IOCTL:
            offset = struct.unpack_from('=I', buf, 0)[0]
            flags = struct.unpack_from('=Q', buf, gi.OFS_REQ_CONFIG)[0]
            attrs = struct.unpack_from('=I', buf, gi.OFS_REQ_CONFIG + 8)[0]
            self.requests.append((offset, flags, attrs))
            if offset in self.busy:
                raise OSError(errno.EBUSY, 'busy')
            if flags & (ge.FLAG_EDGE_RISING | ge.FLAG_EDGE_FALLING) and not self.edges_ok:
                raise OSError(errno.EINVAL, 'no edges')
            self.next_fd += 1
            struct.pack_into('=i', buf, gi.OFS_REQ_FD, self.next_fd)
            return 0
        if req == gi.GPIO_V2_LINE_GET_VALUES_IOCTL:
            struct.pack_into('=Q', buf, 0, self.level)
            return 0
        self.forbidden.append(req)
        raise OSError(errno.EPERM, 'not allowed in this test')

    def closer(self, fd):
        self.closed.append(fd)

    def reader(self, fd, n):
        data, self.queue[fd] = self.queue.get(fd, b''), b''
        return data[:n]

    def selector(self, r, w, x, timeout):
        return [fd for fd in r if self.queue.get(fd)], [], []


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def inputs(kern, clock):
    return ge.EdgeInputs(chip=('/dev/gpiochip0', 'pinctrl-bcm2711'), opener=kern.opener, ioctl=kern.ioctl,
                         closer=kern.closer, reader=kern.reader, selector=kern.selector, clock=clock)


class Tracker(unittest.TestCase):
    def test_debounce_and_hold(self):
        tr = ge.EdgeTracker(active_low=False, debounce_s=0.02, hold_s=0.1)
        tr.seed(0, 0.0)
        tr.feed(1, 1.000)
        self.assertEqual(tr.state(1.010), (False, 0.0))          # not yet 20 ms
        self.assertEqual(tr.state(1.020), (True, 1.000))         # counts from the edge
        tr.feed(0, 2.000)
        self.assertEqual(tr.state(2.100), (True, 1.000))         # 20 ms + 100 ms hold not over
        self.assertEqual(tr.state(2.120), (False, 2.000))
        self.assertEqual(tr.edges, 2)

    def test_bounce_is_ignored(self):
        tr = ge.EdgeTracker(debounce_s=0.02, hold_s=0.0)
        tr.seed(0, 0.0)
        for i in range(10):                                       # 5 ms pulses
            tr.feed(1, 1.0 + i * 0.01)
            tr.feed(0, 1.005 + i * 0.01)
        self.assertEqual(tr.state(2.0), (False, 0.0))
        self.assertEqual(tr.edges, 0)

    def test_active_low(self):
        tr = ge.EdgeTracker(active_low=True, debounce_s=0.0, hold_s=0.0)
        tr.seed(1, 0.0)                                            # pull-up idle
        self.assertEqual(tr.state(0.0), (False, 0.0))
        tr.feed(0, 0.5)
        self.assertEqual(tr.state(0.5), (True, 0.5))

    def test_unknown_before_the_first_level(self):
        self.assertIsNone(ge.EdgeTracker().state(5.0))


class Inputs(unittest.TestCase):
    def setUp(self):
        self.kern, self.clock = FakeKernel(level=0), Clock()
        self.inp = inputs(self.kern, self.clock)
        self.addCleanup(self.inp.stop, 0.1)

    def test_request_is_input_only(self):
        self.assertEqual(self.inp.add(17, debounce_ms=0, hold_ms=0), 'gpio')
        offset, flags, attrs = self.kern.requests[0]
        self.assertEqual(offset, 17)
        self.assertEqual(flags, gi.FLAG_INPUT | ge.FLAG_EDGE_RISING | ge.FLAG_EDGE_FALLING)
        self.assertFalse(flags & (FLAG_OUTPUT | BIAS_FLAGS | FLAG_ACTIVE_LOW))
        self.assertEqual(attrs, 0)                                  # no output value, no debounce attribute
        self.assertEqual(self.kern.forbidden, [])

    def test_edges_with_kernel_time(self):
        self.inp.add(17, debounce_ms=20, hold_ms=100)
        fd = self.kern.next_fd
        self.kern.queue[fd] = event(1001.0, True, 1)
        self.inp.step()
        self.clock.t = 1001.5
        self.assertEqual(self.inp.state(17), (True, 0.5, 'gpio'))
        self.assertAlmostEqual(self.inp.busy_s(17), 0.5)
        self.kern.queue[fd] = event(1002.0, False, 2)
        self.inp.step()
        self.clock.t = 1002.2
        self.assertIsNone(self.inp.busy_s(17))
        self.assertEqual(self.kern.forbidden, [])

    def test_lost_events_read_the_level(self):
        self.inp.add(17, debounce_ms=0, hold_ms=0)
        fd = self.kern.next_fd
        self.kern.queue[fd] = event(1001.0, True, 1) + event(1001.1, False, 5)   # seqno 2..4 lost
        self.kern.level = 1
        self.clock.t = 1001.2
        self.inp.step()
        self.assertEqual(self.inp.state(17, 1001.3)[0], True)

    def test_fallback_to_polling(self):
        kern, clock = FakeKernel(edges_ok=False, level=0), Clock()
        inp = inputs(kern, clock)
        self.addCleanup(inp.stop, 0.1)
        self.assertEqual(inp.add(22, debounce_ms=0, hold_ms=0), 'gpio_poll')
        self.assertEqual(kern.requests[-1][1], gi.FLAG_INPUT)
        kern.level, clock.t = 1, 1003.0
        inp.step()
        self.assertEqual(inp.state(22, 1003.0), (True, 0.0, 'gpio_poll'))

    def test_busy_line_refused(self):
        kern = FakeKernel(busy={4})
        inp = inputs(kern, Clock())
        with self.assertLogs('PoPT', 'ERROR') as cm:
            self.assertIsNone(inp.add(4))
        self.assertIn('EBUSY', '\n'.join(cm.output))
        self.assertEqual(inp.pins(), {})
        self.assertEqual(inp.last_error, 'EBUSY')       # edge_service: the port falls back ('busy')

    def test_remove_without_and_with_reader(self):
        """ P99 B: the automation takes a pin at run time; the reader closes the line, never mid-select """
        self.inp.add(17)
        self.inp.add(27)
        self.assertTrue(self.inp.remove(17))                     # no reader: closed at once
        self.assertEqual(self.kern.closed, [101])
        self.assertTrue(self.inp.remove(99))                     # not there
        self.inp.start()
        self.assertTrue(self.inp.remove(27, timeout=2.0))         # the reader closes it in its next round
        self.assertEqual(self.kern.closed, [101, 102])
        self.assertEqual(self.inp.pins(), {})
        self.inp.stop(1.0)
        self.assertEqual(self.kern.closed.count(102), 1)          # not closed twice

    def test_bad_arguments(self):
        with self.assertLogs('PoPT', 'ERROR'):
            for kw in ({'pin': -1}, {'pin': True}, {'pin': '17'}, {'pin': 17, 'debounce_ms': 5000},
                       {'pin': 17, 'hold_ms': -1}):
                self.assertIsNone(self.inp.add(**kw), kw)
        self.assertEqual(self.kern.requests, [])

    def test_stop_closes_lines_and_chip(self):
        self.inp.add(17)
        self.inp.add(27)
        self.assertTrue(self.inp.stop(0.1))
        self.assertEqual(sorted(self.kern.closed), [3, 101, 102])
        self.assertIsNone(self.inp.state(17))

    def test_thread_runs_and_ends(self):
        self.inp.add(17, debounce_ms=0, hold_ms=0)
        self.inp.start()
        self.assertTrue(self.inp._thread.is_alive())
        t = self.inp._thread
        self.inp.stop(1.0)
        self.assertFalse(t.is_alive())


class NotLinux(unittest.TestCase):
    def test_imports_without_fcntl_and_refuses(self):
        """ Windows / the exe (KOORDINATION, test_windows_import_guard): the module imports, EdgeInputs() refuses,
            the edge service falls back (no ImportError at the core start) """
        import subprocess
        import sys
        code = ("import sys\nsys.modules['fcntl'] = None\nsys.path.insert(0, '.')\nimport cli\n"
                "from poptGPIO import gpio_edges as ge, edge_service as es\n"
                "try:\n    ge.EdgeInputs()\nexcept OSError as e:\n    print('REFUSED', e.errno)\n"
                "print('START', es.start_edge_inputs({1: {'parm_PortNr': 1, 'parm_dcd_source': 'gpio', "
                "'parm_dcd_gpio_pin': 26}}), es.dcd_fallbacks())\n")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        res = subprocess.run([sys.executable, '-c', code], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             universal_newlines=True, timeout=120)
        self.assertIn(f'REFUSED {errno.ENOSYS}', res.stdout, res.stderr[-2000:])
        self.assertIn("START None {1: {'pin': 26, 'why': ['no_gpio']}}", res.stdout, res.stderr[-2000:])


class NoWritePath(unittest.TestCase):
    def test_module_never_writes(self):
        """ the module has no output request, no set-values and no set-config ioctl """
        import inspect
        src = inspect.getsource(ge)
        for name in ('GPIO_V2_LINE_SET_VALUES_IOCTL', 'GPIO_V2_LINE_SET_CONFIG_IOCTL', 'FLAG_OUTPUT',
                     'pack_line_config', 'BIAS'):
            self.assertNotIn(name, src.split('"""', 2)[2], name)


if __name__ == '__main__':
    unittest.main()
