"""
DX mode core (PRIO 53, X-A): readers read one field, on/off brings back exactly the state from before, tail after the
DX alarm, maximum time, radio ports only, restart = off. Fakes only, no PoPT start.
"""
import shutil
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import dx_mode as dxm
from core.dx_mode import DxMode

RADIO = {'parm_PortTyp': 'KISSSER', 'parm_StationCalls': ['MD1ABC', 'MD1ABC-2']}
AXIP = {'parm_PortTyp': 'AXIP', 'parm_StationCalls': ['MD1ABC']}


class _Clock:
    def __init__(self):
        self.t = 1000000.0

    def __call__(self):
        return self.t


class _BBS:
    def __init__(self, old=False):
        self.calls, self.old = [], old

    def stop_fwd(self, port_id=None, call='', deadline_s=0, **kw):
        if self.old and kw:
            raise TypeError('unexpected keyword')
        self.calls.append(('stop', port_id, kw.get('until_resume')))

    def resume_fwd(self, port_id):
        self.calls.append(('resume', port_id))


class _FT:
    def __init__(self, can=True):
        self.calls, self.can = [], can

    def request_set_pause(self, on, by):
        self.calls.append((on, by))
        return self.can


def _core(ports=None, bbs=None, alarm_port=None):
    conns = {}
    ax_ports = {}
    for pid in (ports or {}):
        ax_ports[pid] = SimpleNamespace(connections={})
    mh = SimpleNamespace(dx_alarm_perma_hist={} if alarm_port is None else
                         {'1000.0_MD5DX': {'port_id': alarm_port}})
    core = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=ax_ports), get_MH=mh,
                           get_bbs=lambda: bbs)
    return core, conns


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='dxmode_')
        self.cfg = dict(dxm.DX_DEFAULTS)
        self.port_cfgs = {1: dict(RADIO), 2: dict(RADIO), 3: dict(AXIP)}
        self.bbs = _BBS()
        self.clock = _Clock()
        self.core, _c = _core(self.port_cfgs, self.bbs, alarm_port=1)
        self.variants = []
        self.active_var = {}

        def set_var(call, v):
            self.variants.append((call, v))
            self.active_var[call] = v
            return True
        for name, fnc in (('set_active_variant', set_var),
                          ('get_active_variant', lambda call: self.active_var.get(call, ''))):
            patcher = mock.patch('cli.station_texts.' + name, side_effect=fnc)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.notified = []
        np = mock.patch.object(DxMode, '_notify', staticmethod(lambda text: self.notified.append(text)))
        np.start()
        self.addCleanup(np.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def dx(self):
        return DxMode(self.core, clock=self.clock, cfg_get=lambda: self.cfg,
                      port_cfg_get=lambda pid: self.port_cfgs.get(pid, {}), data_dir=self.tmp)


class TestOnOffTable(_Base):
    """ state before -> on -> off -> state as before, for every intervention """

    def snapshot(self, dx):
        return {p: (dx.is_active(p), dx.overlay(p), dx.nodes_factor(p)) for p in (1, 2, 3)}

    def test_table(self):
        self.cfg.update(port_params={1: {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 2, 'bad': 5}},
                        nodes_factor=3)
        ft = _FT()
        self.core.port_manager.ax25_ports[1].connections = {'u1': SimpleNamespace(ft_obj=ft),
                                                            'u2': SimpleNamespace(ft_obj=None)}
        dx = self.dx()
        before = self.snapshot(dx)
        self.assertEqual(before[1], (False, None, 1))
        self.assertTrue(dx.start([1, 3], by='hand'))           # 3 = AXIP: left normal (X2)
        on = self.snapshot(dx)
        self.assertEqual(on[1][0], True)
        self.assertEqual(dict(on[1][1]), {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 2})
        self.assertEqual(on[1][2], 3)
        self.assertEqual(on[3], (False, None, 1))
        self.assertEqual(on[2], (False, None, 1))
        self.assertEqual(self.bbs.calls, [('stop', 1, True)])
        self.assertEqual(ft.calls, [(True, 'dx')])
        self.assertEqual(self.variants, [('MD1ABC', 'dx'), ('MD1ABC-2', 'dx')])
        self.assertTrue(dx.stop('hand'))
        self.assertEqual(self.snapshot(dx), before)
        self.assertEqual(self.bbs.calls[-1], ('resume', 1))
        self.assertEqual(ft.calls[-1], (False, 'dx'))
        self.assertEqual(self.variants[-2:], [('MD1ABC', ''), ('MD1ABC-2', '')])
        self.assertEqual(len(self.notified), 2)
        self.assertFalse(dx.stop('hand'))                      # not active: nothing

    def test_switches_off_leave_area_alone(self):
        self.cfg.update(bbs_fwd_off=False, ft_pause=False, text_variant='')
        ft = _FT()
        self.core.port_manager.ax25_ports[1].connections = {'u1': SimpleNamespace(ft_obj=ft)}
        dx = self.dx()
        dx.start([1])
        dx.stop()
        self.assertEqual(self.bbs.calls, [])
        self.assertEqual(self.variants, [])
        self.assertEqual(ft.calls, [(False, 'dx')])            # lifting only 'dx' pauses is always safe

    def test_stop_keeps_a_variant_set_meanwhile(self):
        """ CLI>CORE-1: TEXT VAR (or a rule) during the DX mode wins; the stop resets only its own 'dx' """
        dx = self.dx()
        dx.start([1])
        self.active_var['MD1ABC'] = 'nacht'                    # sysop: TEXT VAR nacht
        dx.stop()
        self.assertEqual(self.active_var, {'MD1ABC': 'nacht', 'MD1ABC-2': ''})

    def test_beacons_quiet_follows_beacons_off(self):
        """ PLAN-AUTOMATION>CORE-8: beacons_off False -> mode on, beacons go on """
        dx = self.dx()
        dx.start([1])
        self.assertTrue(dx.beacons_quiet(1))
        self.assertFalse(dx.beacons_quiet(2))
        dx.stop()
        self.assertFalse(dx.beacons_quiet(1))
        self.cfg['beacons_off'] = False
        dx.start([1])
        self.assertTrue(dx.is_active(1))
        self.assertFalse(dx.beacons_quiet(1))
        dx.close()
        self.assertFalse(dx.beacons_quiet(1))

    def test_nodes_factor_never_below_one(self):
        self.cfg['nodes_factor'] = 0                           # 0 means normal, as DEV-NetRom reads it
        dx = self.dx()
        dx.start([1])
        self.assertEqual(dx.nodes_factor(1), 1)

    def test_no_radio_port_no_start(self):
        dx = self.dx()
        self.assertFalse(dx.start([3]))
        self.assertEqual(dx.active_ports(), frozenset())
        self.assertEqual(self.notified, [])

    def test_ports_from_cfg_or_alarm(self):
        dx = self.dx()
        self.assertTrue(dx.start())                            # cfg empty: port of the newest DX alarm
        self.assertEqual(dx.active_ports(), frozenset({1}))
        dx.stop()
        self.cfg['ports'] = [2, '1', 'x']
        dx.start()
        self.assertEqual(dx.active_ports(), frozenset({1, 2}))

    def test_old_bbs_without_until_resume(self):
        self.core.get_bbs = lambda: _BBS(old=True)
        dx = self.dx()
        self.assertTrue(dx.start([1]))
        self.assertTrue(dx.is_active(1))
        self.assertTrue(dx.stop())


class TestTimes(_Base):

    def test_max_time(self):
        self.cfg['max_min'] = 120
        dx = self.dx()
        dx.start([1])
        self.clock.t += 119 * 60
        dx.tick()
        self.assertTrue(dx.is_active(1))
        self.assertGreater(dx.status()['left_s'], 0)
        self.clock.t += 61
        dx.tick()
        self.assertFalse(dx.is_active(1))
        self.assertIn('maximum', self.notified[-1])

    def test_dx_alarm_auto_and_tail(self):
        self.cfg.update(auto_on_dx_alarm=True, tail_min=10, max_min=0)
        dx = self.dx()
        dx.on_dx_alarm(True)
        self.assertTrue(dx.is_active(1))
        dx.on_dx_alarm(False)                                  # alarm reset: tail starts
        self.clock.t += 9 * 60
        dx.tick()
        self.assertTrue(dx.is_active(1))
        dx.on_dx_alarm(True)                                   # DX again: tail off
        self.clock.t += 5 * 60
        dx.tick()
        self.assertTrue(dx.is_active(1))
        dx.on_dx_alarm(False)
        self.clock.t += 10 * 60 + 1
        dx.tick()
        self.assertFalse(dx.is_active(1))

    def test_dx_alarm_without_auto_does_nothing(self):
        dx = self.dx()                                         # X1: off by default
        dx.on_dx_alarm(True)
        self.assertFalse(dx.is_active(1))

    def test_started_by_hand_alarm_off_keeps_it(self):
        self.cfg.update(tail_min=1)
        dx = self.dx()
        dx.start([1], by='hand')
        dx.on_dx_alarm(False)
        self.clock.t += 3600
        dx.tick()
        self.assertTrue(dx.is_active(1))


class TestRestartAndReaders(_Base):

    def test_restart_is_off_with_hint(self):
        dx = self.dx()
        dx.start([1])
        dx.close()                                             # PoPT ends while active
        self.assertFalse(dx.is_active(1))
        dx2 = self.dx()
        self.assertFalse(dx2.is_active(1))
        self.assertEqual(dx2.was_active, 1000000.0)
        dx2.start([1])
        dx2.stop()
        self.assertEqual(self.dx().was_active, 0.0)
        dx3 = self.dx()
        dx3.start([1])
        dx3.close()
        dx4 = self.dx()
        self.assertTrue(dx4.was_active)
        dx4.ack_was_active()                                   # hint shown and acknowledged
        self.assertEqual(dx4.was_active, 0.0)
        self.assertEqual(self.dx().was_active, 0.0)

    def test_no_start_after_close(self):
        # H5 (PLAN-AUTOMATION>CORE-15): close_popt closes the mode before the core tasker and the rules stop; a
        # rule start in that window turned it on again and the next start said 'was on when PoPT ended'
        dx = self.dx()
        dx.close()                                             # PoPT ends, mode was off
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.assertFalse(dx.start([1], by='rule:r1'))
        self.assertIn('PoPT is ending', '\n'.join(cm.output))
        self.assertFalse(dx.is_active(1))
        self.assertEqual((self.variants, self.bbs.calls), ([], []))     # no pushes into closing areas
        self.assertEqual(self.dx().was_active, 0.0)            # no false hint after the restart

    def test_close_while_active_keeps_the_hint_against_a_late_start(self):
        dx = self.dx()
        dx.start([1])
        dx.close()
        with self.assertLogs('PoPT', 'INFO'):
            self.assertFalse(dx.start([2], by='rule:r1'))
        self.assertFalse(dx.stop())                            # nothing to stop: the state file stays
        self.assertEqual(self.dx().was_active, 1000000.0)

    def test_readers_never_wait_for_the_writer_lock(self):
        dx = self.dx()
        dx.start([1])
        held, done = threading.Event(), threading.Event()

        def hold():
            with dx._lock:
                held.set()
                done.wait(5)
        th = threading.Thread(target=hold)
        th.start()
        held.wait(5)
        res = []
        reader = threading.Thread(target=lambda: res.append((dx.is_active(1), dx.overlay(1), dx.nodes_factor(1))))
        reader.start()
        reader.join(2)
        self.assertFalse(reader.is_alive())
        done.set()
        th.join(5)
        self.assertEqual(res, [(True, None, 2)])

    def test_overlay_is_read_only(self):
        self.cfg['port_params'] = {'1': {'paclen': 64}}
        dx = self.dx()
        dx.start([1])
        with self.assertRaises(TypeError):
            dx.overlay(1)['paclen'] = 256

    def test_broken_cfg_uses_defaults(self):
        def broken():
            raise RuntimeError('cfg')
        dx = DxMode(self.core, clock=self.clock, cfg_get=broken, port_cfg_get=lambda pid: self.port_cfgs.get(pid),
                    data_dir=self.tmp)
        self.assertEqual(dx.cfg()['max_min'], 120)


class TestCoreWiring(unittest.TestCase):

    def test_start_sets_queries_and_survives_errors(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        got = {}
        core._bbs = SimpleNamespace(set_port_quiet_query=lambda f: got.setdefault('bbs', f))
        core._routing_engine = SimpleNamespace(set_dx_factor_query=lambda f: got.setdefault('eng', f))
        with mock.patch.object(DxMode, '_read_state', return_value=0.0):
            dx = core._start_dx_mode()
        self.assertIsInstance(dx, DxMode)
        self.assertEqual(got['bbs'], dx.beacons_quiet)
        self.assertEqual(got['eng'], dx.nodes_factor)
        core._bbs, core._routing_engine = None, object()       # owners without hooks: nothing happens
        with mock.patch.object(DxMode, '_read_state', return_value=0.0):
            self.assertIsInstance(core._start_dx_mode(), DxMode)
        with mock.patch.object(DxMode, '__init__', side_effect=RuntimeError('x')), \
                mock.patch('core.popt_core.logger'):
            self.assertIsNone(core._start_dx_mode())

    def test_api_alarm_hook_and_tasker(self):
        from core.core_api import CoreAPI
        from core import core_tasker as ct
        dx = mock.Mock()
        handler = SimpleNamespace(get_dx_mode=lambda: dx, get_gui=lambda: None, get_MH=None,
                                  get_aprs_ais=lambda: None)
        api = CoreAPI.__new__(CoreAPI)
        api._popt_handler, api._gui, api._mh, api._aprs = handler, (lambda: None), (lambda: None), (lambda: None)
        api.set_dxAlarm(True)
        api.set_dxAlarm(False)
        self.assertEqual([c.args for c in dx.on_dx_alarm.call_args_list], [(True,), (False,)])
        self.assertIs(api.get_dx_mode(), dx)
        tasker = ct.PoPTCoreTasker.__new__(ct.PoPTCoreTasker)
        tasker._popt_handler = handler
        tasker._dx_mode_task()
        dx.tick.assert_called_once()


if __name__ == '__main__':
    unittest.main()
