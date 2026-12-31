"""R62b (DEV-TNC, KOORDINATION>TNC-32): facade tncterm.* of the TNC terminal window (core/tnc_term_ui_port.py), with
fake ports. Conditions: (1) read/tap_read/send are signs of life, after LEASE_S the core gives the port back itself
(also while it is still being lent); (2) send, read and tap_read are bounded, 'dropped' counted; (3) one audit line
for attach and detach (window, lease, shutdown), only port id, kind and reason; (4) the session belongs to its
client, a foreign or expired token gets a reason, at most one session per port; (5) local only, admin;
(6) gui/tnc_term/targets.py kept the old names until R65; the GUI module is gone, LocalTargets is in the core.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core import tnc_term_targets, tnc_term_ui_port as tp
from core.tnc_term_targets import EmuTarget, SerialTncTarget
from core.ui_port.client import LocalClient
from core.ui_port.clients import registry
from core.ui_port.commands import LOCAL_ONLY_PREFIXES
from core.ui_port.queries import QueryRefused, run_query
from tests.test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

TOKEN = 'a1' * 16


class FakeLocal:
    """ the local client of a TNC2-EMU port (LocalTransport) """
    def __init__(self):
        self.closed, self.busy_with, self.sent, self.out = False, '', [], []

    def send(self, data):
        self.sent.append(bytes(data))
        return True

    def take(self):
        out, self.out = b''.join(self.out), []
        return out


class FakeTap:
    def __init__(self):
        self.chunks, self.dropped, self.stopped = [], 0, False

    def take(self):
        out, self.chunks = self.chunks, []
        return out


class FakeEmuPort:
    portname = 'TF'

    def __init__(self):
        self.local = None
        self.detached = 0
        self.session = SimpleNamespace(mode='terminal', cmds=SimpleNamespace(selected=1), channel_count=4)
        self.tap = None

    def occupant(self):
        return 'PoPT' if self.local is not None else ''

    def attach_local(self):
        if self.local is not None:
            return None, 'PoPT'
        self.local = FakeLocal()
        return self.local, ''

    def detach_local(self, local):
        self.local = None
        self.detached += 1

    def start_host_tap(self):
        self.tap = FakeTap()
        return self.tap

    def stop_host_tap(self, tap):
        tap.stopped = True
        self.tap = None


class FakeManager:
    """ PortManager: lend_port blocks until 'go' is set (the lending phase) """
    def __init__(self, block=False):
        self.go = threading.Event()
        if not block:
            self.go.set()
        self.lent, self.returned, self.on_shutdown = [], [], None

    def lend_port(self, port_id, on_shutdown=None):
        self.go.wait(5)
        self.lent.append(port_id)
        self.on_shutdown = on_shutdown
        return True

    def return_port(self, port_id):
        self.returned.append(port_id)
        return True


class FakeDevice:
    def __init__(self):
        self.written, self.closed, self.in_waiting, self.data = [], False, 0, b''

    def write(self, data):
        self.written.append(bytes(data))

    def read(self, n):
        out, self.data = self.data[:n], self.data[n:]
        self.in_waiting = len(self.data)
        return out

    def close(self):
        self.closed = True


def wait_for(cond, timeout=5.0):
    done = threading.Event()
    for _ in range(int(timeout / 0.01)):
        if cond():
            return True
        done.wait(0.01)
    return cond()


class FacadeCase(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        for patcher in (mock.patch.object(tp, '_clock', lambda: self.now[0]),
                        mock.patch.object(tp, '_ensure_watchdog', lambda: None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sec = mock.Mock()
        patcher = mock.patch('core.security.get_security', return_value=self.sec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.emu = FakeEmuPort()
        self.manager = FakeManager()
        self.device = FakeDevice()
        self.serial = SerialTncTarget(2, SimpleNamespace(portname='KISS', connections={}, _port_param=('/dev/x', 9600),
                                                         _port_cfg={}),
                                      opener=lambda: self.device, manager=self.manager)
        self.found = {1: EmuTarget(1, self.emu), 2: self.serial}
        patcher = mock.patch.object(tp, '_targets', lambda core: dict(self.found))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ui = LocalClient(self.core)

    def run_jobs(self):
        self.core.ui_jobs.run_fast()

    def read(self, ui=None, token=TOKEN, since=0):
        return (ui or self.ui).query('tncterm.read', token=token, since=since)

    def audits(self):
        return [(c.args[1], c.kwargs) for c in self.sec.audit.call_args_list]


class TestEmuSession(FacadeCase):
    def test_attach_send_read_detach(self):
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        self.run_jobs()
        self.emu.local.out.append(b'cmd:\r')
        answer = self.read()
        self.assertEqual((answer['state'], answer['data'], answer['mode'], answer['channel'], answer['channels']),
                         ('open', 'cmd:\r', 'terminal', 1, 4))
        self.ui.call('tncterm.send', token=TOKEN, data='\x1bI\r')
        self.run_jobs()
        self.assertEqual(self.emu.local.sent, [b'\x1bI\r'])
        self.assertEqual(self.read(since=answer['seq'])['data'], '')            # read is forgotten after 'since'
        self.ui.call('tncterm.detach', token=TOKEN)
        self.run_jobs()
        self.assertEqual(self.emu.detached, 1)
        self.assertEqual(self.audits(), [('attach', {'port_id': 1, 'kind': 'emu', 'reason': 'window'}),
                                         ('detach', {'port_id': 1, 'kind': 'emu', 'reason': 'window'})])
        self.assertEqual(self.read()['state'], 'ended')
        self.assertEqual(self.read()['state'], 'gone')                          # told once, then forgotten

    def test_one_session_per_port(self):
        other = LocalClient(self.core)
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        other.call('tncterm.attach', port_id=1, token='b2' * 16)
        self.run_jobs()
        answer = self.read(other, 'b2' * 16)
        self.assertEqual((answer['state'], answer['closed']), ('refused', ['t2e_term_busy', [1, 'PoPT']]))
        self.assertEqual(self.read()['state'], 'open')

    def test_refused_attach_takes_no_session_place(self):
        # R62b KANN 3 (SECURITY>KOORDINATION-306): refused answers wait apart, bounded, told once
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        others = [LocalClient(self.core) for _ in range(tp.SESSIONS_MAX + tp.REFUSED_MAX)]
        for n, other in enumerate(others):
            other.call('tncterm.attach', port_id=1, token=f'r{n:03d}')         # busy: refused
        self.run_jobs()
        table = tp._table(self.core)
        self.assertEqual(list(table.sessions), [(self.ui.client_id, TOKEN)])
        self.assertEqual(len(table.refused), tp.REFUSED_MAX)
        last = f'r{tp.SESSIONS_MAX + tp.REFUSED_MAX - 1:03d}'
        self.assertEqual(self.read(others[-1], last)['state'], 'refused')
        self.assertEqual(self.read(others[-1], last)['state'], 'gone')         # read once, then forgotten
        self.ui.call('tncterm.attach', port_id=2, token='s' * 8)               # sessions are not used up
        self.run_jobs()
        self.assertIn((self.ui.client_id, 's' * 8), table.sessions)
        self.now[0] += tp.LEASE_S + 1
        self.read()
        tp.expire(self.core)
        self.assertEqual(len(table.refused), 0)                                # unread ones expire

    def test_foreign_or_expired_token_gets_a_reason(self):
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        self.run_jobs()
        other = LocalClient(self.core)
        answer = self.read(other)                                               # same token, other client
        self.assertEqual((answer['state'], answer['closed']), ('gone', tp.GONE))
        other.call('tncterm.send', token=TOKEN, data='x')
        other.call('tncterm.detach', token=TOKEN)
        self.run_jobs()
        self.assertEqual(self.emu.local.sent, [])                               # nothing reached the port
        self.assertEqual(self.read()['state'], 'open')                          # the owner's session lives on
        self.assertEqual(self.read(token='c3' * 16)['state'], 'gone')

    def test_tap(self):
        self.ui.call('tncterm.tap_start', port_id=1, token=TOKEN)
        self.run_jobs()
        self.emu.tap.chunks.append(('in', b'\x01\x01\x00G'))
        answer = self.ui.query('tncterm.tap_read', token=TOKEN, since=0)
        self.assertEqual((answer['state'], answer['chunks']), ('open', [['in', '\x01\x01\x00G']]))
        self.ui.call('tncterm.tap_stop', token=TOKEN)
        self.run_jobs()
        self.assertIsNone(self.emu.tap)
        self.assertEqual([a for a, _ in self.audits()], ['attach', 'detach'])
        self.assertEqual(self.audits()[0][1]['kind'], 'tap')


class TestLimits(FacadeCase):
    def test_send_max(self):
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        self.run_jobs()
        self.ui.call('tncterm.send', token=TOKEN, data='x' * (tp.SEND_MAX + 1))
        self.run_jobs()
        self.assertEqual(self.emu.local.sent, [])
        self.ui.call('tncterm.send', token=TOKEN, data='x' * tp.SEND_MAX)
        self.run_jobs()
        self.assertEqual(len(self.emu.local.sent[0]), tp.SEND_MAX)

    def test_read_bounded_and_dropped_counted(self):
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        self.run_jobs()
        for _ in range(5):
            self.emu.local.out.append(b'y' * 10000)
            self.read(since=-1)                                                 # fills the ring, keeps it
        answer = self.read()
        self.assertEqual((len(answer['data']), answer['more'], answer['dropped']), (10000, True, 0))
        for _ in range(3):
            self.emu.local.out.append(b'z' * 10000)
            self.read(since=-1)
        answer = self.read(since=-1)
        self.assertGreater(answer['dropped'], 0)                                # ring at most RING_MAX
        self.assertLessEqual(len(answer['data']), tp.READ_MAX)


class TestLease(FacadeCase):
    def test_reads_keep_it_alive_silence_ends_it(self):
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        self.run_jobs()
        for _ in range(3):
            self.now[0] += tp.LEASE_S - 1
            self.read()
            self.assertEqual(tp.expire(self.core), 0)
        self.now[0] += tp.LEASE_S + 0.1
        self.assertEqual(tp.expire(self.core), 1)
        self.assertEqual(self.emu.detached, 1)
        self.assertEqual(self.audits()[-1], ('detach', {'port_id': 1, 'kind': 'emu', 'reason': 'lease'}))
        self.assertEqual(self.read()['state'], 'gone')
        self.ui.call('tncterm.attach', port_id=1, token='d4' * 16)              # the port is free again
        self.run_jobs()
        self.assertEqual(self.read(token='d4' * 16)['state'], 'open')

    def test_send_is_a_sign_of_life(self):
        self.ui.call('tncterm.attach', port_id=1, token=TOKEN)
        self.run_jobs()
        self.now[0] += tp.LEASE_S - 1
        self.ui.call('tncterm.send', token=TOKEN, data='x')
        self.run_jobs()
        self.now[0] += tp.LEASE_S - 1
        self.assertEqual(tp.expire(self.core), 0)

    def test_serial_open_lease_gives_the_port_back(self):
        self.ui.call('tncterm.attach', port_id=2, token=TOKEN)
        self.run_jobs()
        self.assertTrue(wait_for(lambda: self.read()['state'] == 'open' and self.device is self.serial._device))
        self.now[0] += tp.LEASE_S + 1
        self.assertEqual(tp.expire(self.core), 1)
        self.assertTrue(wait_for(lambda: self.manager.returned == [2]))
        self.assertTrue(self.device.closed)
        self.assertEqual(self.audits()[-1], ('detach', {'port_id': 2, 'kind': 'serial', 'reason': 'lease'}))

    def test_lease_while_lending(self):
        self.manager.go.clear()                                                 # lend_port waits
        self.ui.call('tncterm.attach', port_id=2, token=TOKEN)
        self.run_jobs()
        self.assertEqual(self.read()['pending'], ['t2e_term_lending', [2]])
        self.now[0] += tp.LEASE_S + 1
        self.assertEqual(tp.expire(self.core), 1)
        self.manager.go.set()                                                   # lending ends after the lease
        self.assertTrue(wait_for(lambda: self.manager.returned == [2]))         # the worker gave it back itself
        self.assertEqual(self.manager.lent, [2])
        self.assertTrue(self.device.closed)


class TestShutdown(FacadeCase):
    def test_shutdown_while_lent(self):
        self.ui.call('tncterm.attach', port_id=2, token=TOKEN)
        self.run_jobs()
        self.assertTrue(wait_for(lambda: self.manager.on_shutdown is not None and self.serial._device is not None))
        self.manager.on_shutdown()
        self.assertTrue(self.device.closed)
        self.assertEqual(self.manager.returned, [])                             # nothing is reopened
        self.assertEqual(self.audits()[-1], ('detach', {'port_id': 2, 'kind': 'serial', 'reason': 'shutdown'}))
        self.assertEqual(self.read()['state'], 'closed')


class TestAccess(FacadeCase):
    def test_local_only_and_admin(self):
        self.assertIn('tncterm.', LOCAL_ONLY_PREFIXES)
        net = registry(self.core).register('net', 'operator').id
        with self.assertRaises(QueryRefused):
            run_query(self.core, 'net', 'operator', 'tncterm.targets', {}, client=net)
        with self.assertRaises(QueryRefused):
            LocalClient(self.core, role='operator').query('tncterm.targets')

    def test_targets_and_confirm(self):
        rows = self.ui.query('tncterm.targets')
        # DIREWOLF-74: mycalls - the own calls I takes (this fake port has no session: none known)
        self.assertEqual(rows[1], {'kind': 'emu', 'label': '1: TF', 'exclusive': False, 'occupant': '', 'tap': True,
                                   'mycalls': []})
        self.assertEqual((rows[2]['kind'], rows[2]['mycalls']), ('serial', []))    # a real TNC: not known
        self.assertEqual(self.ui.query('tncterm.confirm', port_id=2), ['t2e_term_lend_ask', [2, 0]])
        self.assertEqual(self.ui.query('tncterm.confirm', port_id=1), [])


class TestWindowModelThroughFacade(FacadeCase):
    """ the window's model (gui/tnc_term) with RemoteTargets: the same flow as before, the core only via tncterm.* """
    def test_emu_terminal(self):
        from gui.tnc_term.remote import RemoteTargets
        from gui.tnc_term.term_model import TermModel
        model = TermModel(RemoteTargets(self.ui))
        self.assertEqual(model.ports(), [(1, '1: TF'), (2, '2: KISS')])
        self.assertTrue(model.connect(1))
        self.run_jobs()
        self.emu.local.out.append(b'cmd:\r')
        self.assertEqual(model.poll(), 'cmd:\n')
        self.assertEqual((model.mode(), model.channel(), model.channel_count()), ('terminal', 1, 4))
        self.assertTrue(model.send_line('I MD1ABC', command=True))
        self.run_jobs()
        self.assertEqual(self.emu.local.sent, [b'\x1bI MD1ABC\r'])
        model.disconnect()
        self.run_jobs()
        self.assertEqual(self.emu.detached, 1)

    def test_serial_lend_and_return(self):
        from gui.tnc_term.remote import RemoteTargets
        from gui.tnc_term.term_model import TermModel
        model = TermModel(RemoteTargets(self.ui))
        self.assertEqual(model.confirm_text(2), ('t2e_term_lend_ask', (2, 0)))
        self.assertTrue(model.connect(2))
        self.run_jobs()
        self.assertTrue(wait_for(lambda: (model.poll(), model.locked())[1] == ()))
        self.device.data, self.device.in_waiting = b'TNC\r', 4
        self.assertEqual(model.poll(), 'TNC\n')
        model.disconnect()
        self.run_jobs()
        self.assertTrue(wait_for(lambda: self.manager.returned == [2]))
        self.assertTrue(wait_for(lambda: (model.poll(), model._returning is None)[1]))


class TestOldNames(unittest.TestCase):
    """ R65 S2 rest B3: gui/tnc_term/targets.py (old names, a port handler handed to find_targets) is gone; the
        tests and callers in the core's process take LocalTargets from the core """

    def test_gui_module_gone(self):
        import importlib.util
        self.assertIsNone(importlib.util.find_spec('gui.tnc_term.targets'))
        self.assertTrue(callable(tnc_term_targets.LocalTargets(None).targets))
        self.assertEqual(tnc_term_targets.LocalTargets(None).targets(), {})


class TestTncTermContract(AreaContract, unittest.TestCase):
    MODULE = 'core.tnc_term_ui_port'
    AREA = 'tncterm'
    SAMPLE_ARGS = {'port_id': 1, 'token': TOKEN, 'since': 0, 'data': 'x'}

    def make_core(self):
        core = fake_core()
        core.get_all_ports = lambda: {}
        return core


if __name__ == '__main__':
    unittest.main()
