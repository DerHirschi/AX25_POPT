"""
Testwache PRIO 147, part APRS and monitor: aprs.rx_buffer (the whole RX buffer, at most APRS_MAX_BUFFER packets),
aprs.mon_tables (station and object table), aprs.msg_pool, aprs.traces / aprs.tracer_rows; the monitor stream
(query monitor: READ_MAX frames per answer). Blind as part MH: a network answer fits into wire.MAX_TEXT_BYTES or is a
clean refusal; over the real listener the APRS monitor gets its buffer and the remote monitor a full read at x1.
x1 (start values of this part, the coordination calibrates): 500 stations, 100 objects, 300 messages, the RX buffer
full (it fills within hours on a live station), 2000 monitored frames. Calls MD<n>xxx, 10.0.x.x.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace

import ax25aprs.aprs_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from cfg.constant import APRS_MAX_BUFFER
from core.ui_port import streams as st
from core.ui_port.jobs import JobFailed
from test_tw_load_mh_p147 import LIMIT, _Net, ask, note

APRS = ('aprs.rx_buffer', 'aprs.mon_tables', 'aprs.msg_pool', 'aprs.traces', 'aprs.tracer_rows')


def aprs_core(factor):
    ais = bl.AisStub(nodes=bl.BASE['aprs_nodes'] * factor, objects=bl.BASE['aprs_objects'] * factor,
                     msgs=bl.BASE['aprs_msgs'] * factor, buffer=APRS_MAX_BUFFER)
    return SimpleNamespace(get_aprs_ais=lambda: ais)


def mon_core(n):
    core = SimpleNamespace()
    s = st.streams(core)
    s.mon_on = True
    for i in range(n):
        s.feed_monitor(bl.mon_conf(i))
    return core


class Sizes(unittest.TestCase):
    def check(self, name, core, factor, **kw):
        try:
            value, dt = bl.timed(lambda: ask(core, name, **kw))
        except (JobFailed, AttributeError, TypeError) as ex:
            if isinstance(ex, JobFailed):
                self.assertTrue(str(ex))
            note(name, f'x{factor}', 'not answered', type(ex).__name__, ex)
            return None
        size = bl.wire_size(value)
        note(name, kw, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
        self.assertLessEqual(size, LIMIT, f'{name} x{factor}: {size} bytes > wire.MAX_TEXT_BYTES')
        return value

    def test_aprs_answers_fit_or_are_refused(self):
        for factor in bl.FACTORS:
            core = aprs_core(factor)
            for name in APRS:
                with self.subTest(factor=factor, name=name):
                    self.check(name, core, factor)

    def test_monitor_read_fits(self):
        for factor in bl.FACTORS:
            core = mon_core(bl.BASE['mon_frames'] * factor)
            with self.subTest(factor=factor):
                got = self.check('monitor', core, factor, since=0)
                if got is not None:
                    self.assertTrue(got['entries'])


class OverTheLine(_Net):
    def test_aprs_rx_buffer_arrives(self):
        a = aprs_core(1)
        self.env.core.get_aprs_ais = a.get_aprs_ais
        c = self.client()
        try:
            got = c.query('aprs.rx_buffer')
        except Exception as ex:     # noqa: BLE001
            self.fail(f'aprs.rx_buffer (full buffer) over the line: {type(ex).__name__}: {ex} (client {c.state})')
        self.assertTrue(got)
        self.assertEqual(c.state, 'connected')

    def test_monitor_read_arrives(self):
        s = st.streams(self.env.core)
        s.mon_on = True
        for i in range(bl.BASE['mon_frames']):
            s.feed_monitor(bl.mon_conf(i))
        c = self.client()
        try:
            got = c.query('monitor', since=0)
        except Exception as ex:     # noqa: BLE001
            self.fail(f'monitor read over the line: {type(ex).__name__}: {ex} (client {c.state})')
        self.assertTrue(got['entries'])
        self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
