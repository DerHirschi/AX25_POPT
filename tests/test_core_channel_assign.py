"""AP-4: channel assignment in ConnectionManager without double channels.

insert_new_connection_PH is called from the port threads (L3 state table). Before 2.127.44 it read the
used channels and set ch_index without a lock, so two connects at the same time could get the same
channel, and get_all_connections (GUI, core) then moved one of them at random by changing ch_index
(FIXME), without telling the GUI and possibly into the service channels.
Now both run under ConnectionManager._ch_lock; the getter only repairs a collision that code outside
created, in the right range, logged, and tells the GUI after the lock.
"""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import SERVICE_CH_START
from core import connection_manager as cm_mod
from core.connection_manager import ConnectionManager
from core.ui_port import UiEvents
from log_assert import assert_no_logs
from ui_tk_fakes import tk_subscribe


class _Conn:
    def __init__(self, ch=0):
        self.ch_index = ch


class _Gui:
    def __init__(self):
        self.updates = 0

    def conn_btn_update(self):
        self.updates += 1


def _bus(gui):
    """ S1 U2: the window hears 'channel_changed' through the UI event bus (subscribed in the test thread) """
    if gui is None:
        return None
    events = UiEvents()
    tk_subscribe(events, gui, name='tk')
    return events


def _manager(ports=None, l4=None, gui=None):
    cm = ConnectionManager.__new__(ConnectionManager)
    port_objs = {pid: SimpleNamespace(connections=dict(conns)) for pid, conns in (ports or {}).items()}
    cm._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=port_objs), ui_events=_bus(gui))
    cm.l4_sessions = dict(l4 or {})
    cm._gui = lambda: gui
    return cm, port_objs


class TestInsert(unittest.TestCase):
    def test_first_free_channel(self):
        a, b = _Conn(1), _Conn(2)
        cm, ports = _manager({0: {'a': a, 'b': b}})
        new = _Conn()
        ports[0].connections['n'] = new
        cm.insert_new_connection_PH(new)
        self.assertEqual(new.ch_index, 3)

    def test_service_from_service_start(self):
        cm, ports = _manager({0: {}})
        new = _Conn()
        ports[0].connections['n'] = new
        cm.insert_new_connection_PH(new, is_service=True)
        self.assertEqual(new.ch_index, SERVICE_CH_START)

    def test_gui_told(self):
        gui = _Gui()
        cm, ports = _manager({0: {}}, gui=gui)
        cm.insert_new_connection_PH(_Conn())
        self.assertEqual(gui.updates, 1)

    def test_known_connection_keeps_its_channel(self):
        gui = _Gui()
        a = _Conn(4)
        cm, _ports = _manager({0: {'a': a}}, gui=gui)
        cm.insert_new_connection_PH(a)
        self.assertEqual(a.ch_index, 4)
        self.assertEqual(gui.updates, 0)

    def test_parallel_connects_get_different_channels(self):
        """ the race of AP-4: many port threads assign at the same moment """
        n = 8
        cm, ports = _manager({p: {} for p in range(n)})
        real_get = ConnectionManager.get_all_connections

        def slow_get(self, with_null=False):
            ret = real_get(self, with_null)
            time.sleep(0.005)       # widen the window between reading and setting
            return ret

        conns = [_Conn() for _ in range(n)]
        for p, conn in enumerate(conns):
            ports[p].connections['c'] = conn
        barrier = threading.Barrier(n)

        def connect(conn):
            barrier.wait()
            cm.insert_new_connection_PH(conn)

        with mock.patch.object(ConnectionManager, 'get_all_connections', slow_get):
            threads = [threading.Thread(target=connect, args=(c,)) for c in conns]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        self.assertEqual(sorted(c.ch_index for c in conns), list(range(1, n + 1)))


class TestGetter(unittest.TestCase):
    def test_no_collision_changes_nothing(self):
        gui = _Gui()
        a, b, s = _Conn(1), _Conn(3), _Conn(SERVICE_CH_START)
        l4 = _Conn(SERVICE_CH_START + 1)
        cm, _ports = _manager({0: {'a': a}, 1: {'b': b, 's': s}}, l4={'x': l4}, gui=gui)
        ret = cm.get_all_connections()
        self.assertEqual(ret, {1: a, 3: b, SERVICE_CH_START: s, SERVICE_CH_START + 1: l4})
        self.assertEqual([c.ch_index for c in (a, b, s, l4)], [1, 3, SERVICE_CH_START, SERVICE_CH_START + 1])
        self.assertEqual(gui.updates, 0)

    def test_returns_a_new_dict(self):
        cm, _ports = _manager({0: {'a': _Conn(1)}})
        self.assertIsNot(cm.get_all_connections(), cm.get_all_connections())

    def test_channel_0_only_with_null(self):
        a, z = _Conn(1), _Conn(0)
        cm, _ports = _manager({0: {'a': a, 'z': z}})
        self.assertEqual(cm.get_all_connections(), {1: a})
        self.assertEqual(cm.get_all_connections(with_null=True), {0: z, 1: a})

    def test_collision_from_outside_is_repaired_in_range(self):
        gui = _Gui()
        a, b = _Conn(2), _Conn(2)
        s1, s2 = _Conn(SERVICE_CH_START), _Conn(SERVICE_CH_START)
        c3 = _Conn(3)
        cm, _ports = _manager({0: {'a': a, 's1': s1}, 1: {'b': b, 's2': s2, 'c3': c3}}, gui=gui)
        with assert_no_logs(self, cm_mod.logger, 'ERROR'):
            before = cm.get_all_connections()                    # S2 1d: a pure read - the twins wait
        self.assertEqual(before, {2: a, 3: c3, SERVICE_CH_START: s1})
        self.assertEqual((b.ch_index, s2.ch_index, gui.updates), (2, SERVICE_CH_START, 0))
        with self.assertLogs(cm_mod.logger, 'WARNING') as logs:     # WARNING since R68 B1
            self.assertEqual(cm.repair_channel_twins(), 2)       # the core tasker's check step
        self.assertEqual({r.levelname for r in logs.records}, {'WARNING'})
        ret = cm.get_all_connections()
        self.assertEqual(a.ch_index, 2)                          # the first keeps it
        self.assertEqual(b.ch_index, 1)                          # next free user channel
        self.assertEqual(s2.ch_index, SERVICE_CH_START + 1)      # stays a service channel
        self.assertEqual(ret, {1: b, 2: a, 3: c3, SERVICE_CH_START: s1, SERVICE_CH_START + 1: s2})
        self.assertEqual(len(logs.output), 2)
        self.assertEqual(gui.updates, 1)
        self.assertEqual(cm.repair_channel_twins(), 0)           # repaired: nothing more to do
        self.assertEqual(gui.updates, 1)

    def test_l4_collision_logged_too(self):
        a, l4 = _Conn(1), _Conn(1)
        cm, _ports = _manager({0: {'a': a}}, l4={'x': l4})
        with self.assertLogs(cm_mod.logger, 'WARNING'):
            cm.repair_channel_twins()
        self.assertEqual((a.ch_index, l4.ch_index), (1, 2))

    def test_tasker_runs_the_repair_every_second(self):
        from core.core_tasker import PoPTCoreTasker
        import inspect
        self.assertIn('self._add_task_to_q(self._channel_twins_task)', inspect.getsource(PoPTCoreTasker._1sec_task))
        t = PoPTCoreTasker.__new__(PoPTCoreTasker)
        cm = mock.Mock()
        t._popt_handler = mock.Mock(connection_manager=cm)
        t._channel_twins_task()
        cm.repair_channel_twins.assert_called_once_with()
        t._popt_handler = object()
        t._channel_twins_task()                                  # no manager: nothing to do


if __name__ == '__main__':
    unittest.main()
