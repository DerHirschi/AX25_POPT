"""
    PRIO 65 D3a: station debug core (core/diag/station_debug.py).
"""
import logging
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from core.diag import station_debug as D


def _conn(to='MD1XYZ-2', my='MD1ABC', port=1):
    return SimpleNamespace(to_call_str=to, my_call_str=my, port_id=port, diag=None)


def _handler(conns):
    port = SimpleNamespace(connections={i: c for i, c in enumerate(conns)})
    return SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={1: port}))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.now = [1_000_000.0]
        self.dbg = D.StationDebug(clock=lambda: self.now[0], path=os.path.join(self.dir, D.DEBUG_FILE))

    def tearDown(self):
        self.dbg.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _lines(self):
        path = os.path.join(self.dir, D.DEBUG_FILE)
        if not os.path.exists(path):
            return []
        with open(path, encoding='utf-8') as f:
            return f.read().splitlines()


class TestControl(_Base):
    def test_off_by_default(self):
        conn = _conn()
        self.assertEqual(self.dbg.active(), {})
        self.assertFalse(self.dbg.tick(_handler([conn])))           # nothing on: no thread
        self.assertIsNone(conn.diag)
        self.assertEqual(D.STATION_DEBUG.active(), {})              # the module instance too

    def test_on_attaches_matching_links_any_ssid(self):
        a, b, c = _conn('MD1XYZ-2'), _conn('MD1XYZ'), _conn('MD1QQQ')
        ok, _text = self.dbg.on('md1xyz', _handler([a, b, c]))
        self.assertTrue(ok)
        self.assertIsInstance(a.diag, D.ConnDiag)
        self.assertIsInstance(b.diag, D.ConnDiag)
        self.assertIsNone(c.diag)

    def test_with_ssid_only_that_one(self):
        a, b = _conn('MD1XYZ-2'), _conn('MD1XYZ-3')
        self.dbg.on('MD1XYZ-2', _handler([a, b]))
        self.assertIsNotNone(a.diag)
        self.assertIsNone(b.diag)

    def test_at_most_four(self):
        for i in range(4):
            self.assertTrue(self.dbg.on(f'MD1AA{i}')[0])
        ok, text = self.dbg.on('MD1BBB')
        self.assertFalse(ok)
        self.assertIn('at most 4', text)
        self.assertTrue(self.dbg.on('MD1AA0')[0])                   # renew one already on
        self.assertEqual(len(self.dbg.active()), 4)

    def test_active_needs_no_lock(self):
        self.dbg.on('MD1XYZ')
        with self.dbg._lock:                                        # lock held elsewhere: active() answers
            self.assertIn('MD1XYZ', self.dbg.active())

    def test_minutes_capped(self):
        self.dbg.on('MD1XYZ', minutes=999)
        self.assertEqual(self.dbg.active()['MD1XYZ'], D.MAX_MINUTES * 60)

    def test_expires_and_detaches(self):
        conn = _conn()
        handler = _handler([conn])
        self.dbg.on('MD1XYZ', handler, minutes=60)
        conn.diag.event('state', old=5, new=7)
        self.now[0] += 59 * 60
        self.dbg.maintain(handler)
        self.assertIsNotNone(conn.diag)
        self.now[0] += 61
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.dbg.maintain(handler)
        self.assertIsNone(conn.diag)
        self.assertEqual(self.dbg.active(), {})
        self.assertIn('time up', '\n'.join(cm.output))
        self.assertEqual(len(self._lines()), 1)                     # written before it went off

    def test_off_and_new_links(self):
        handler = _handler([])
        self.dbg.on('MD1XYZ', handler)
        late = _conn()
        handler.port_manager.ax25_ports[1].connections[9] = late
        self.dbg.maintain(handler)                                  # link made after 'on'
        self.assertIsNotNone(late.diag)
        self.dbg.attach(_conn('MD1QQQ'))                            # other call: nothing
        self.assertTrue(self.dbg.off('MD1XYZ', handler))
        self.assertIsNone(late.diag)
        self.assertFalse(self.dbg.off('MD1XYZ', handler))

    def test_tick_starts_one_helper_and_does_no_work_itself(self):
        gate = threading.Event()
        conns = []

        class _SlowPorts:
            def values(self):
                gate.wait(5)
                return [SimpleNamespace(connections={i: c for i, c in enumerate(conns)})]

        handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=_SlowPorts()))
        self.dbg._stations['MD1XYZ'] = D._Station('MD1XYZ', self.now[0] + 60)     # on, without attaching
        t0 = time.monotonic()
        self.assertTrue(self.dbg.tick(handler))
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertFalse(self.dbg.tick(handler))                    # helper still running
        gate.set()
        self.dbg._writer.join(5)
        self.assertTrue(self.dbg.tick(handler))


class TestEvents(_Base):
    def _diag(self):
        conn = _conn()
        self.dbg.on('MD1XYZ', _handler([conn]))
        return conn.diag

    def test_line_format_and_file(self):
        diag = self._diag()
        diag.event('t1_exp', n2=3, unack=2, state='WAIT_F', srtt=1234.5678)
        self.dbg.maintain(_handler([]))
        lines = self._lines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} P1 MD1ABC>MD1XYZ-2 t1_exp '
                                   r'n2=3 unack=2 state=WAIT_F srtt=1234.568$')
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, D.DEBUG_FILE)).st_mode), 0o600)

    def test_no_payload_password_or_host(self):
        diag = self._diag()
        diag.event('i_tx', ns=1, nr=2, length=7, data=b'geheim1', text='pass=geheim2 x', host='192.0.2.9:10093',
                   frame=object(), pw='geheim3', secret_n=5, path='data/x.log')
        diag.event('geheim4 name', n=1)
        self.dbg.maintain(_handler([]))
        text = '\n'.join(self._lines())
        self.assertIn('i_tx ns=1 nr=2 length=7', text)
        for raw in ('geheim', '192.0.2.9', '10093', 'object', 'secret_n', 'data/x'):
            self.assertNotIn(raw, text)
        self.assertIn(' ? n=1', text)                               # a bad event name becomes '?'

    def test_rate_capped(self):
        diag = self._diag()
        for i in range(D.RATE_MAX + 30):
            diag.event('i_rx', ns=i % 8)
        st = self.dbg._stations['MD1XYZ']
        self.assertEqual((len(st.buf), st.dropped), (D.RATE_MAX, 30))
        self.now[0] += 1                                            # next second: again
        diag.event('i_rx', ns=0)
        self.assertEqual(len(st.buf), D.RATE_MAX + 1)

    def test_win_full_only_on_the_edge(self):
        """ D3b calls win_full on every send try the window stops: one line per full period """
        diag = self._diag()
        for _ in range(30):
            diag.event('win_full', unack=7, k=7)
        diag.event('i_tx', ns=0, len=10)
        for _ in range(5):
            diag.event('win_full', unack=7, k=7)
        st = self.dbg._stations['MD1XYZ']
        self.assertEqual([e[2] for e in st.buf], ['win_full', 'i_tx', 'win_full'])
        self.assertEqual(st.dropped, 0)

    def test_event_never_raises(self):
        diag = self._diag()
        diag._st = None                                             # broken state
        diag.event('state', old=1, new=2)                           # no exception into the L2 code

    def test_not_in_main_log_or_root(self):
        seen = []

        class _Catch(logging.Handler):
            def emit(self, record):
                seen.append(record.getMessage())

        root = logging.getLogger()
        catch = _Catch(level=logging.DEBUG)
        root.addHandler(catch)
        try:
            diag = self._diag()
            diag.event('rej_tx', nr=3)
            self.dbg.maintain(_handler([]))
        finally:
            root.removeHandler(catch)
        self.assertFalse(any('rej_tx' in m for m in seen))
        self.assertTrue(any('rej_tx' in line for line in self._lines()))


class TestCoreTasker(unittest.TestCase):
    def test_hook_with_nothing_on(self):
        from core.core_tasker import PoPTCoreTasker
        tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
        tasker._popt_handler = _handler([])
        tasker._station_debug_task()                                # off: returns at once, no error
        self.assertEqual(D.STATION_DEBUG.active(), {})


if __name__ == '__main__':
    unittest.main()
