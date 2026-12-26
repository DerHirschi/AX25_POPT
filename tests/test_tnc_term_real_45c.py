"""
PRIO 45c: the TNC terminal window on a real TNC (serial KISS port, exclusive). No real hardware: the port is
a KISSSerial shell, the serial line a fake over the TF behaviour of PoPT's TNC2 emulator (tests/test_tnc_probe_45a).
* PortManager.lend_port/return_port: order (services, Multi-CH slaves first, close), no open/reinit while lent,
  return reopens master and slaves, PoPT shutdown hands the line back to the borrower (nothing reopened);
* SerialTncTarget: confirm text, pending while lending, terminal I/O, detach returns the port, failures
  (lend refused, open failed, line lost, window gave up while lending) always end with the port given back.
* PRIO 45d: a configured serial port that does not run (TNC hangs): offered, only marked lent; a failed return
  is shown in the window and retried with the device backoff.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import gc
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from core import port_manager as pm_mod
from cfg.popt_config import POPT_CFG
from core.port_manager import PortManager
from core.tnc_term_targets import LocalTargets, SerialTncTarget, TARGET_KINDS, find_targets
from gui.tnc_term.term_model import TermModel
from tests.test_tnc_probe_45a import FakeTf


# ---------------------------------------------------------------- PortManager
class Manager(PortManager):
    """ PortManager without core: the steps that need the core are recorded """
    def __init__(self, ports):
        self.ax25_ports = dict(ports)
        self._reinit_lock = threading.RLock()
        self._lent = {}
        self._closing = False
        self.steps = []

    def _run_shutdown_steps(self, port_id):
        self.steps.append(('services', port_id))

    def close_port(self, port_id, timeout=0):
        self.steps.append(('close', port_id))
        self.ax25_ports.pop(port_id, None)

    def _start_reinit_port(self, port_id):
        self.steps.append(('start', port_id))
        self.ax25_ports[port_id] = object()


class TestLendPort(unittest.TestCase):
    def setUp(self):
        # garbage of earlier tests (Tk variables) is freed here in the main thread, not by the gc in a worker
        # thread of these tests (each Variable.__del__ there waits ~1 s for a Tk main loop)
        gc.collect()
        for target, name, kw in ((pm_mod.time, 'sleep', {}),
                                 (pm_mod, 'multi_ch_slave_ids', {'side_effect': lambda cfgs, mid: [5] if mid == 4 else []}),
                                 (pm_mod.POPT_CFG, 'get_port_CFGs', {'return_value': {}}),
                                 (pm_mod.POPT_CFG, 'get_port_CFG_fm_id', {'side_effect': lambda port_id: self.cfg})):
            p = mock.patch.object(target, name, **kw)
            p.start()
            self.addCleanup(p.stop)
        self.cfg = {}
        self.retries = []
        p = mock.patch.object(Manager, '_start_return_retry', autospec=True,
                              side_effect=lambda me, port_id, slaves: self.retries.append((port_id, slaves)))
        p.start()
        self.addCleanup(p.stop)
        self.pm = Manager({4: object(), 5: object(), 6: object()})

    def test_lend_order_and_locks(self):
        self.assertTrue(self.pm.lend_port(4))
        self.assertEqual(self.pm.steps, [('services', 5), ('close', 5), ('services', 4), ('close', 4)])
        self.assertTrue(self.pm.is_lent(4) and self.pm.is_lent(5))
        self.assertFalse(self.pm.is_lent(6))
        self.assertFalse(self.pm.lend_port(4))                   # once
        with mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFG_fm_id', side_effect=AssertionError('opened')), \
                self.assertLogs(level='WARNING') as logs:
            self.assertFalse(self.pm.init_port(4))               # no open while lent
            self.assertFalse(self.pm.init_port(5))
        self.assertEqual(sum('lent to the TNC terminal' in line for line in logs.output), 2)
        self.pm.steps.clear()
        self.pm._reinit_port(4)                                  # no reinit while lent
        self.assertEqual(self.pm.steps, [])

    def test_close_fails_port_not_left_lent(self):
        """ review DEV-Core M1 """
        def close_fails(port_id, timeout=0):
            self.pm.steps.append(('close', port_id))
            self.pm.ax25_ports.pop(port_id, None)
            if port_id == 4:
                raise RuntimeError('device hangs')
        self.pm.close_port = close_fails
        with self.assertLogs(level='ERROR'):
            self.assertFalse(self.pm.lend_port(4))
        self.assertFalse(self.pm.is_lent(4) or self.pm.is_lent(5))
        self.assertEqual(self.pm.steps[-2:], [('start', 4), ('start', 5)])     # restarted like a reinit

    def test_return_init_raises(self):
        """ review DEV-Core S3 """
        self.pm.lend_port(4)
        with mock.patch.object(Manager, 'init_port', side_effect=RuntimeError('boom')), \
                self.assertLogs(level='ERROR'):
            self.assertFalse(self.pm.return_port(4))
        self.assertFalse(self.pm.is_lent(4))

    def test_slave_not_running_is_lent_too(self):
        del self.pm.ax25_ports[5]
        self.assertTrue(self.pm.lend_port(4))
        self.assertEqual(self.pm.steps, [('services', 4), ('close', 4)])
        self.assertTrue(self.pm.is_lent(5))

    def test_closing_race(self):
        """ review DEV-Core A: after close_all_ports no lend, no return (no init), no reinit """
        self.pm._popt_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda text: None))
        self.pm.lend_port(6)
        self.pm.close_all_ports()
        self.assertTrue(self.pm._closing)
        self.pm.steps.clear()
        self.assertFalse(self.pm.lend_port(4))
        with mock.patch.object(Manager, 'init_port', side_effect=AssertionError('opened')):
            self.assertFalse(self.pm.return_port(6))
            self.pm._reinit_port(4)
        self.assertEqual(self.pm.steps, [])

    def test_shutdown_while_lending(self):
        """ review DEV-Core M2: close_all_ports during a lend waits for it and hands the line back (on_shutdown) """
        self.pm._popt_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda text: None))
        closing, release, calls = threading.Event(), threading.Event(), []
        plain_close = self.pm.close_port

        def slow_close(port_id, timeout=0):
            if port_id == 4:
                closing.set()
                release.wait(2)
            plain_close(port_id)
        self.pm.close_port = slow_close
        lender = threading.Thread(target=self.pm.lend_port, args=(4, lambda: calls.append('closed')))
        lender.start()
        self.assertTrue(closing.wait(2))
        stopper = threading.Thread(target=self.pm.close_all_ports)
        stopper.start()
        release.set()
        lender.join(2)
        stopper.join(2)
        self.assertEqual(calls, ['closed'])
        self.assertFalse(self.pm.is_lent(4))
        with mock.patch.object(Manager, 'init_port', side_effect=AssertionError('opened')):
            self.assertFalse(self.pm.return_port(4))

    def test_shutdown_while_returning(self):
        """ a return running when PoPT ends finishes first; close_all_ports then closes the reopened port """
        self.pm._popt_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda text: None))
        self.pm.lend_port(6)
        opening, release = threading.Event(), threading.Event()

        def slow_init(me, port_id):
            opening.set()
            release.wait(2)
            me.ax25_ports[port_id] = object()
            return True
        with mock.patch.object(Manager, 'init_port', autospec=True, side_effect=slow_init):
            returner = threading.Thread(target=self.pm.return_port, args=(6,))
            returner.start()
            self.assertTrue(opening.wait(2))
            stopper = threading.Thread(target=self.pm.close_all_ports)
            stopper.start()
            release.set()
            returner.join(2)
            stopper.join(2)
        self.assertNotIn(6, self.pm.ax25_ports)
        self.assertIn(('close', 6), self.pm.steps)

    # -- PRIO 45d
    def test_lend_stopped_port_only_marks(self):
        del self.pm.ax25_ports[6]
        self.assertFalse(self.pm.lend_port(6))                   # not configured
        self.cfg = {'parm_PortTyp': 'KISSSER'}
        self.assertTrue(self.pm.lend_port(6))
        self.assertEqual(self.pm.steps, [])                      # nothing to close
        self.assertTrue(self.pm.is_lent(6))
        with mock.patch.object(Manager, 'init_port', autospec=True,
                               side_effect=lambda me, port_id: me.steps.append(('init', port_id)) or True):
            self.assertTrue(self.pm.return_port(6))
        self.assertEqual(self.pm.steps, [('init', 6), ('start', 6)])

    def test_return_fails_retries_with_backoff(self):
        self.pm.lend_port(4)
        with mock.patch.object(Manager, 'init_port', return_value=False):
            self.assertFalse(self.pm.return_port(4))
        self.assertEqual(self.retries, [(4, [5])])
        self.assertFalse(self.pm.is_lent(4))

    def test_return_retry_loop(self):
        self.pm.lend_port(4)
        self.pm.steps.clear()
        answers, sleeps = [False, False, True], []
        with mock.patch.object(Manager, 'init_port', autospec=True,
                               side_effect=lambda me, port_id: me.steps.append(('init', port_id)) or answers.pop(0)):
            self.pm._lent.clear()
            self.pm._return_retry(4, [5], [1, 2], sleep=sleeps.append)
        self.assertEqual(self.pm.steps, [('init', 4)] * 3 + [('start', 4), ('start', 5)])
        self.assertEqual(sum(sleeps), 1 + 2 + 2)                 # backoff 1, 2, then capped at 2

    def test_return_retry_ends(self):
        with mock.patch.object(Manager, 'init_port', side_effect=AssertionError('opened')):
            self.pm._closing = True                              # PoPT ends
            self.pm._return_retry(7, [], [1], sleep=lambda s: None)
            self.pm._closing = False
            self.pm._lent[7] = ([], None)                        # lent again meanwhile
            self.pm._return_retry(7, [], [1], sleep=lambda s: None)

    def test_return_backoff_cfg(self):
        self.cfg = {'parm_dev_backoff_max': 10}
        self.assertEqual(Manager._return_backoff(4), ([1, 2, 5, 10, 10], True))
        self.cfg = {'parm_dev_reconnect': False}
        self.assertFalse(Manager._return_backoff(4)[1])

    def test_unknown_port(self):
        self.assertFalse(self.pm.lend_port(9))
        self.assertFalse(self.pm.return_port(9))

    def test_return_reopens_master_and_slaves(self):
        self.pm.lend_port(4)
        self.pm.steps.clear()
        with mock.patch.object(Manager, 'init_port', autospec=True,
                               side_effect=lambda me, port_id: me.steps.append(('init', port_id)) or True):
            self.assertTrue(self.pm.return_port(4))
        self.assertEqual(self.pm.steps, [('init', 4), ('start', 4), ('start', 5)])
        self.assertFalse(self.pm.is_lent(4) or self.pm.is_lent(5))

    def test_shutdown_gives_the_line_back(self):
        calls = []
        self.pm.lend_port(4, on_shutdown=lambda: calls.append('closed'))
        self.pm._port_groups_ready = True
        self.pm._popt_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda text: None))
        self.pm.close_all_ports()
        self.assertEqual(calls, ['closed'])
        self.assertFalse(self.pm.is_lent(4))


# ---------------------------------------------------------------- SerialTncTarget
class FakeManager:
    def __init__(self, lend_ok=True):
        self.lend_ok = lend_ok
        self.calls = []
        self.on_shutdown = None
        self.returned = threading.Event()

    def lend_port(self, port_id, on_shutdown=None):
        self.calls.append(('lend', port_id))
        self.on_shutdown = on_shutdown
        return self.lend_ok

    def return_port(self, port_id):
        self.calls.append(('return', port_id))
        self.returned.set()
        return self.return_ok

    return_ok = True
    lent = ()

    def is_lent(self, port_id):
        return port_id in self.lent


class FakeLine:
    """ pyserial stand-in in front of a TF (emulator behaviour) """
    def __init__(self, tnc=None, broken=False):
        self.tnc = tnc or FakeTf()
        self.broken = broken
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.tnc.out)

    def read(self, size):
        got = bytes(self.tnc.out[:size])
        del self.tnc.out[:size]
        return got

    def write(self, data):
        if self.broken:
            raise OSError('device gone')
        self.tnc.feed(data)

    def close(self):
        self.closed = True


def kiss_port(manager, links=0, running=True, slave=False):
    port = object.__new__(KISSSerial)
    port.device_is_running = running
    port.is_multi_ch_slave = lambda: slave
    port.portname = 'TNC'
    port.connections = {n: None for n in range(links)}
    port._port_param = ('/dev/fake', 9600)
    port._port_cfg = {}
    port._popt_handler = SimpleNamespace(port_manager=manager)
    return port


class Handler:
    def __init__(self, ports):
        self.ports = ports

    def get_all_ports(self):
        return self.ports


class TestSerialTarget(unittest.TestCase):
    def setUp(self):
        self.manager = FakeManager()
        self.line = FakeLine()
        self.handler = Handler({4: kiss_port(self.manager, links=2)})
        self.opener = lambda: self.line
        patcher = mock.patch.object(SerialTncTarget, '_open_serial', autospec=True,
                                    side_effect=lambda me: self.opener())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.model = TermModel(LocalTargets(self.handler))

    def wait(self):
        self.model.target._worker.join(2)

    def test_found_and_confirm(self):
        handler = Handler({1: kiss_port(self.manager), 2: kiss_port(self.manager, slave=True),
                           3: kiss_port(self.manager, running=False)})
        found = find_targets(handler)
        self.assertEqual(list(found), [1])
        self.assertIn(SerialTncTarget, TARGET_KINDS)
        self.assertEqual(self.model.confirm_text(4), ('t2e_term_lend_ask', (4, 2)))

    def test_terminal_and_return(self):
        self.assertTrue(self.model.connect(4))
        self.assertIn(self.model.locked(), (('t2e_term_lending', (4,)), ()))
        self.wait()
        self.assertEqual(self.model.locked(), ())
        self.assertEqual(self.manager.calls, [('lend', 4)])
        self.handler.ports = {}                                     # lent: no longer a running port
        self.assertEqual(self.model.ports(), [(4, '4: TNC')])
        self.assertTrue(self.model.send_line('V', command=True))
        text = self.model.poll()
        self.assertIn('TF2.7', text)
        self.assertFalse(self.model.send_line('JHOST1', command=True))   # still refused
        self.model.disconnect()
        self.assertTrue(self.manager.returned.wait(2))
        self.assertTrue(self.line.closed)
        self.assertEqual(self.manager.calls, [('lend', 4), ('return', 4)])
        self.assertEqual(self.line.tnc.tx, [])

    def test_lend_refused(self):
        self.manager.lend_ok = False
        self.model.connect(4)
        self.wait()
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertEqual(self.model.message, ('t2e_term_lend_failed', (4, 'lend')))
        self.assertEqual(self.manager.calls, [('lend', 4)])           # nothing lent: nothing to return

    def test_open_failed_returns(self):
        def broken():
            raise OSError('no such device')
        self.opener = broken
        self.model.connect(4)
        self.wait()
        self.model.poll()
        self.assertEqual(self.model.message[0], 't2e_term_lend_failed')
        self.assertEqual(self.manager.calls, [('lend', 4), ('return', 4)])

    def test_line_lost_returns(self):
        self.line.broken = True
        self.model.connect(4)
        self.wait()
        self.assertFalse(self.model.send_line('V', command=True))
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertEqual(self.model.message, ('t2e_term_serial_lost', (4,)))
        self.assertTrue(self.manager.returned.wait(2))
        self.assertTrue(self.line.closed)

    def test_window_gives_up_while_lending(self):
        gate = threading.Event()
        real_lend = self.manager.lend_port

        def slow_lend(port_id, on_shutdown=None):
            gate.wait(2)
            return real_lend(port_id, on_shutdown)
        self.manager.lend_port = slow_lend
        self.model.connect(4)
        target = self.model.target
        self.model.disconnect()
        gate.set()
        target._worker.join(2)
        self.assertTrue(self.line.closed)
        self.assertEqual(self.manager.calls, [('lend', 4), ('return', 4)])

    def test_lend_raises_target_not_stuck(self):
        def boom(port_id, on_shutdown=None):
            raise RuntimeError('boom')
        self.manager.lend_port = boom
        self.model.connect(4)
        self.wait()
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertEqual(self.model.message[0], 't2e_term_lend_failed')

    def test_popt_shutdown_closes_the_line(self):
        self.model.connect(4)
        self.wait()
        self.manager.on_shutdown()
        self.assertTrue(self.line.closed)
        self.model.poll()
        self.assertFalse(self.model.connected)
        self.assertNotIn(('return', 4), self.manager.calls)


class TestStoppedSerial(unittest.TestCase):
    """ PRIO 45d: configured serial KISS ports that do not run """
    CFGS = {1: {'parm_PortTyp': 'KISSSER', 'parm_PortName': 'TNC', 'parm_PortParm': ('/dev/ttyS9', 9600)},
            2: {'parm_PortTyp': 'KISSSER', 'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 1},
            3: {'parm_PortTyp': 'KISSTCP'},
            5: {'parm_PortTyp': 'KISSSER'},
            6: {'parm_PortTyp': 'KISSSER'}}

    def setUp(self):
        self.manager = FakeManager()
        self.manager.lent = (6,)
        self.line = FakeLine()
        self.handler = Handler({5: kiss_port(self.manager)})
        self.handler.port_manager = self.manager
        for target, name, kw in ((SerialTncTarget, '_open_serial', {'autospec': True,
                                                                     'side_effect': lambda me: self.line}),
                                 (POPT_CFG, 'get_port_CFGs', {'return_value': self.CFGS})):
            p = mock.patch.object(target, name, **kw)
            p.start()
            self.addCleanup(p.stop)
        self.model = TermModel(LocalTargets(self.handler))

    def test_offered(self):
        found = find_targets(self.handler)
        self.assertEqual(sorted(found), [1, 5])                  # no slave, no TCP, running once, not lent
        self.assertTrue(found[1].stopped)
        self.assertFalse(found[5].stopped)
        self.assertEqual(found[1].label, ('t2e_term_port_stopped', (1, 'TNC')))
        self.assertEqual(found[1].confirm_text(), ('t2e_term_stopped_ask', (1,)))
        self.assertEqual(found[1]._param, ('/dev/ttyS9', 9600))

    def _connect_and_leave(self):
        self.model.connect(1)
        self.model.target._worker.join(2)
        self.model.poll()
        self.assertEqual(self.manager.calls, [('lend', 1)])
        self.model.disconnect()
        self.assertTrue(self.manager.returned.wait(2))
        for _ in range(100):
            if self.model._returning is None or self.model._returning.return_message() is not None:
                break
            threading.Event().wait(0.01)
        self.model.poll()

    def test_return_failed_shown(self):
        self.manager.return_ok = False
        self._connect_and_leave()
        self.assertEqual(self.model.message, ('t2e_term_return_failed', (1,)))

    def test_return_ok_quiet(self):
        self._connect_and_leave()
        self.assertEqual(self.model.message, ('t2e_term_disconnected', ()))


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('t2e_term_lend_ask', 't2e_term_lending', 't2e_term_lend_failed', 't2e_term_serial_lost',
                    't2e_term_port_stopped', 't2e_term_stopped_ask', 't2e_term_return_failed'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            self.assertGreater(len(set(texts)), 8, key)
            for text in texts:
                self.assertEqual(text.count('{}'), texts[1].count('{}'), key)


if __name__ == '__main__':
    unittest.main()
