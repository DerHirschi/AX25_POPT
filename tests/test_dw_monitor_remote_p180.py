"""
The Direwolf monitor in the remote GUI (KOORDINATION>DIREWOLF-49): RemoteDwSource stands for the ExtProcessManager and
asks the station over ext.instance without waiting; build() gives the remote GUI (no popt_handler) a monitor with it.
Tk-free but the last class (display). Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.guiMain import dw_monitor_remote as rm
from gui.guiMain import ui_access
from gui.guiMain.frames import guiMain_DwMonitor as host_mod

PORTS = {1: {'parm_ext_instance': 'dw1'}, 2: {'parm_ext_instance': ''}, 3: {'parm_ext_instance': 'dw1'},
         4: {'parm_ext_instance': 'dw0'}}


class _Ask:
    """ core_query_async: records the asks, the test answers them """
    def __init__(self, ticket=1):
        self.asks = []
        self.ticket = ticket

    def __call__(self, query, done, /, **args):
        self.asks.append((query, args, done))
        return self.ticket

    def answer(self, i, ok=True, value=None, error=''):
        name, args, done = self.asks[i]
        done(ok, error, value)


def _state(name, state='running'):
    return {'name': name, 'state': state, 'pid': None}


def _answer(name, entries, next_seq=None):
    return {'found': True, 'state': _state(name), 'log': [e[3] for e in entries],
            'slice': {'next_seq': next_seq if next_seq is not None else (entries[-1][0] if entries else 0),
                      'skipped': 0, 'reset': False, 'entries': [list(e) for e in entries]}}


class TestSource(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.ask = _Ask()
        self.src = rm.RemoteDwSource(self.ask, lambda: dict(PORTS), clock=lambda: self.now[0])

    def test_instance_names(self):
        self.assertEqual(rm.instance_names(PORTS), ['dw0', 'dw1'])
        self.assertEqual(rm.instance_names(None), [])
        self.assertEqual(rm.instance_names({1: 'x', 2: {'parm_ext_instance': 5}}), [])

    def test_snapshot_asks_states_throttled(self):
        self.assertEqual(self.src.snapshot(), [])
        self.assertEqual([(n, a) for n, a, _d in self.ask.asks],
                         [('ext.instance', {'name': 'dw0', 'lines': 0}), ('ext.instance', {'name': 'dw1', 'lines': 0})])
        self.ask.answer(0, value={'found': True, 'state': _state('dw0', 'stopped'), 'log': []})
        self.ask.answer(1, value={'found': True, 'state': _state('dw1'), 'log': []})
        self.assertEqual([s['name'] for s in self.src.snapshot()], ['dw0', 'dw1'])
        self.assertEqual(len(self.ask.asks), 2)                 # within STATE_S: no new asks
        self.now[0] += rm.STATE_S
        self.src.snapshot()
        self.assertEqual(len(self.ask.asks), 4)
        self.ask.answer(2, value={'found': False, 'state': None, 'log': []})    # dw0 gone at the station
        self.assertEqual([s['name'] for s in self.src.snapshot()], ['dw1'])

    def test_one_state_ask_in_flight(self):
        self.src.snapshot()
        self.now[0] += rm.STATE_S
        self.src.snapshot()
        self.assertEqual(len(self.ask.asks), 2)                 # the first two still open

    def test_log_flow(self):
        first = self.src.get_log_since('dw1', 0, 200)
        self.assertEqual((first.next_seq, first.entries), (0, ()))
        self.assertEqual(self.ask.asks[-1][1], {'name': 'dw1', 'lines': 200, 'since': 0})
        self.assertEqual(self.src.get_log_since('dw1', 0, 200).entries, ())    # still open: no second ask
        self.assertEqual(len(self.ask.asks), 1)
        self.ask.answer(0, value=_answer('dw1', [(1, 1, 'info', 'a'), (2, 1, 'warn', 'b')]))
        got = self.src.get_log_since('dw1', 0, 200)
        self.assertEqual([(e.seq, e.level, e.text) for e in got.entries], [(1, 'info', 'a'), (2, 'warn', 'b')])
        self.assertEqual(got.next_seq, 2)
        self.assertEqual(self.ask.asks[-1][1]['since'], 2)      # asked ahead with the next number
        self.ask.answer(1, value=_answer('dw1', [(3, 1, 'info', 'c')]))
        self.assertEqual([e.text for e in self.src.get_log_since('dw1', 2, 200).entries], ['c'])
        self.assertEqual([s['name'] for s in self.src.snapshot() if s['name'] == 'dw1'], ['dw1'])

    def test_old_answer_dropped(self):
        self.src.get_log_since('dw1', 0, 200)
        self.ask.answer(0, value=_answer('dw1', [(1, 1, 'info', 'a')]))
        got = self.src.get_log_since('dw1', 5, 200)             # the model moved on (paused, new choice)
        self.assertEqual((got.next_seq, got.entries), (5, ()))
        self.assertEqual(self.ask.asks[-1][1]['since'], 5)

    def test_unknown_and_refused(self):
        self.src.get_log_since('dw9', 0)
        self.ask.answer(0, value={'found': False, 'state': None, 'log': []})
        self.assertIsNone(self.src.get_log_since('dw9', 0))     # the model shows 'unknown'
        self.assertEqual(len(self.ask.asks), 1)                 # no ask ahead for an unknown instance
        self.assertEqual(self.src.get_log_since('dw9', 0).entries, ())
        self.ask.answer(1, ok=False, error='too many queries')
        self.assertEqual(self.src.get_log_since('dw9', 0).entries, ())
        self.assertEqual(len(self.ask.asks), 2)                 # refused: quiet for STATE_S
        self.now[0] += rm.STATE_S
        self.src.get_log_since('dw9', 0)
        self.assertEqual(len(self.ask.asks), 3)                 # then asked again

    def test_timeout_asked_again_old_data_kept(self):
        """ R80 ask_again inventory: a timeout of query_async is done(False) - the old state stays, the log asks
        again from the same number after STATE_S, and the answer then shows """
        self.src.snapshot()
        self.ask.answer(1, value={'found': True, 'state': _state('dw1'), 'log': []})
        self.now[0] += rm.STATE_S
        self.src.snapshot()
        self.ask.answer(len(self.ask.asks) - 1, ok=False, error='timeout')     # dw1's second ask
        self.assertEqual([s['name'] for s in self.src.snapshot()], ['dw1'], 'the old state is kept')
        self.now[0] += rm.STATE_S
        self.src.get_log_since('dw1', 5, 200)
        n = len(self.ask.asks)
        self.ask.answer(n - 1, ok=False, error='timeout')
        self.assertEqual(self.src.get_log_since('dw1', 5, 200).entries, ())
        self.assertEqual(len(self.ask.asks), n, 'quiet for STATE_S after the timeout')
        self.now[0] += rm.STATE_S
        self.src.get_log_since('dw1', 5, 200)
        self.assertEqual(self.ask.asks[-1][1], {'name': 'dw1', 'lines': 200, 'since': 5}, 'asked again')
        self.ask.answer(len(self.ask.asks) - 1, value=_answer('dw1', [(6, 1, 'info', 'x')]))
        self.assertEqual([e.text for e in self.src.get_log_since('dw1', 5, 200).entries], ['x'])

    def test_refused_state_quiet(self):
        self.src.snapshot()
        self.ask.answer(0, ok=False, error="ext.instance: needs role 'admin'")
        self.now[0] += rm.STATE_S - 0.1
        self.src.get_log_since('dw0', 0)
        self.assertEqual([a['name'] for _n, a, _d in self.ask.asks], ['dw0', 'dw1'])

    def test_below_admin_nothing_asked(self):
        role = {'admin': False}
        src = rm.RemoteDwSource(self.ask, lambda: dict(PORTS), clock=lambda: self.now[0],
                                allowed=lambda: role['admin'])
        for _ in range(3):
            self.assertEqual(src.snapshot(), [])
            self.assertEqual(src.get_log_since('dw1', 4).next_seq, 4)
            self.now[0] += rm.STATE_S
        self.assertEqual(self.ask.asks, [])
        src = rm.RemoteDwSource(self.ask, lambda: dict(PORTS), allowed=mock.Mock(side_effect=RuntimeError('x')))
        self.assertEqual((src.snapshot(), self.ask.asks), ([], []))
        role['admin'] = True
        rm.RemoteDwSource(self.ask, lambda: dict(PORTS), allowed=lambda: role['admin']).snapshot()
        self.assertEqual(len(self.ask.asks), 2)

    def test_no_connection(self):
        src = rm.RemoteDwSource(_Ask(ticket=0), lambda: dict(PORTS))
        self.assertEqual(src.get_log_since('dw1', 0).entries, ())
        self.assertEqual(src.snapshot(), [])
        boom = mock.Mock(side_effect=RuntimeError('lost'))
        src = rm.RemoteDwSource(boom, lambda: dict(PORTS))
        self.assertEqual(src.get_log_since('dw1', 0).entries, ())
        src.get_log_since('dw1', 0)
        self.assertEqual(boom.call_count, 2)                    # nothing left open after a failed ask

    def test_broken_answers(self):
        self.src.get_log_since('dw1', 0)
        self.ask.answer(0, value={'found': True, 'state': 'x', 'slice': {'entries': [[1, 2], 'x', [1, 1, 'i', 't']]}})
        got = self.src.get_log_since('dw1', 0)
        self.assertEqual([e.text for e in got.entries], ['t'])
        self.src.get_log_since('dw1', 0)
        self.ask.answer(1, value={'found': True, 'slice': {'next_seq': 'x'}})
        self.assertIsNone(self.src.get_log_since('dw1', 0))

    def test_ports_unreadable(self):
        src = rm.RemoteDwSource(self.ask, mock.Mock(side_effect=RuntimeError('saving')))
        self.assertEqual(src.snapshot(), [])

    def test_with_the_model(self):
        from gui.guiMain.dw_monitor_model import DwMonitorModel
        model = DwMonitorModel()
        model.select('dw1')
        self.assertEqual(model.poll(self.src), [])
        self.ask.answer(0, value=_answer('dw1', [(1, 1, 'info', 'line one')]))
        self.assertEqual([line.text for line in model.poll(self.src)][-1:], ['line one'])


class TestBuild(unittest.TestCase):
    def test_remote_gui_gets_the_remote_source(self):
        gui = mock.MagicMock(spec=['channel_index'])
        mirror = mock.Mock()
        mirror.get_port_CFGs.return_value = dict(PORTS)
        with mock.patch.object(host_mod, 'has_view', return_value=True), \
                mock.patch.object(ui_access, 'mirror_of', return_value=mirror), \
                mock.patch.object(ui_access, 'core_query_async', return_value=7) as qa, \
                mock.patch.object(ui_access, 'client_of') as client_of, \
                mock.patch.object(host_mod, 'DwMonitorHost') as host:
            self.assertIs(host_mod.build(gui, 'pw', 'text', {}, str), host.return_value)
            get_manager = host.call_args[0][4]
            src = get_manager()
            self.assertIsInstance(src, rm.RemoteDwSource)
            self.assertIs(get_manager(), src)
            get_ports = host.call_args[0][3]
            for role in ('viewer', 'operator'):
                client_of.return_value = mock.Mock(role=role)
                src.get_log_since('dw1', 0)
                src.snapshot()
                self.assertEqual(get_ports(), {})               # no cfg.get of the port area (admin) either
            qa.assert_not_called()                              # below admin: nothing asked
            mirror.get_port_CFGs.assert_not_called()
            client_of.return_value = mock.Mock(role='admin')
            self.assertEqual(get_ports(), PORTS)
            src.get_log_since('dw1', 0)
            self.assertEqual(qa.call_args[0][0], gui)
            self.assertEqual(qa.call_args[0][1], 'ext.instance')

    def test_local_gui_gets_the_manager(self):
        gui = mock.MagicMock(spec=['channel_index', '_popt_handler'])
        with mock.patch.object(host_mod, 'has_view', return_value=True), \
                mock.patch.object(ui_access, 'mirror_of'), \
                mock.patch.object(host_mod, 'DwMonitorHost') as host:
            host_mod.build(gui, 'pw', 'text', {}, str)
            self.assertIs(host.call_args[0][4], gui._popt_handler.get_ext_process)


if __name__ == '__main__':
    unittest.main()
