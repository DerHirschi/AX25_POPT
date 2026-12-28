"""
R75 P99 (2) step 2: timing proposals applied automatically (core/ext_process/timing_auto.py) - factory off, limits
are a must, at most one change per value and hour, every change logged and undoable, never over a value changed by
hand. Fake config and fake rows only; nothing on the air, no file written.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_port_cfg
from core.ext_process import timing_advice as ta
from core.ext_process import timing_auto as tauto
from gui.settings.port_settings import timing_auto_model as tmodel


def row(key, current, proposed, state=ta.STATE_PROPOSE, auto=False):
    return {'key': key, 'field': ta.ROW_FIELD[key], 'cfg_key': ta.ROW_CFG[key], 'current': current,
            'proposed': proposed, 'state': state, 'why': 'adv_why_txd', 'basis': {'n': 40}, 'auto': auto}


class FakeCfg:
    def __init__(self, **port):
        base = getNew_port_cfg()
        base.update(parm_PortTyp='KISSTCP', parm_TXD=400, parm_T1_min=3000, parm_MaxFrame=3)
        base.update(port)
        self.ports = {1: base}
        self.saved = 0

    def get_port_CFGs(self):
        return {k: dict(v) for k, v in self.ports.items()}

    def get_port_CFG_fm_id(self, port_id):
        return dict(self.ports.get(port_id, {}))

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)
        return True

    def save_PORT_CFG_to_file(self):
        self.saved += 1


ON = dict(parm_timing_auto=True, parm_timing_auto_txd_min=200, parm_timing_auto_txd_max=800,
          parm_timing_auto_t1_min_min=2000, parm_timing_auto_t1_min_max=8000)


class Defaults(unittest.TestCase):
    def test_factory_off_and_no_limits(self):
        cfg = getNew_port_cfg()
        self.assertIs(cfg['parm_timing_auto'], False)
        self.assertEqual(tauto.limits_of(cfg), {})
        self.assertEqual(tauto.plan(cfg, [row('txd', 400, 600)], {}, 0.0), [])

    def test_schema_and_limits_know_the_keys(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        from cfg.schema import ax25 as schema
        paths = {e['path'] for e in schema.ENTRIES}
        for key in ('txd', 't1_min', 'maxframe'):
            for end in ('min', 'max'):
                name = f'parm_timing_auto_{key}_{end}'
                self.assertIn(name, PORT_LIMITS)
                self.assertTrue(any(p.endswith(name) for p in paths), name)
                self.assertEqual(PORT_LIMITS[name][1], tauto.HARD[key][1])


class Import(unittest.TestCase):
    """ SECURITY>DIREWOLF-24: a config import never switches the automatic on (the file may switch it off) """
    def test_never_switched_on(self):
        from cfg import cfg_transfer as T
        self.assertIn(('*', 'parm_timing_auto'), T.IMPORT_NEVER_SWITCHED_ON['port_cfgs'])
        old = {0: {'parm_timing_auto': True}, 1: {'parm_timing_auto': False}}
        new = {0: {'parm_timing_auto': True, 'parm_timing_auto_txd_min': 200},
               1: {'parm_timing_auto': True, 'parm_timing_auto_txd_min': 200},
               2: {'parm_timing_auto': True}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['port_cfgs']:
            T._never_switched_on(old, new, path)
        self.assertEqual({k: v['parm_timing_auto'] for k, v in new.items()}, {0: True, 1: False, 2: False})
        self.assertEqual(new[1]['parm_timing_auto_txd_min'], 200)       # the limits come with the file


class Limits(unittest.TestCase):
    def test_only_both_limits_count(self):
        cfg = dict(ON, parm_timing_auto_maxframe_min=1, parm_timing_auto_maxframe_max=-1)
        self.assertEqual(tauto.limits_of(cfg), {'txd': (200, 800), 't1_min': (2000, 8000)})
        self.assertEqual(tauto.limits_of(dict(ON, parm_timing_auto_txd_min=900)), {'t1_min': (2000, 8000)})
        self.assertEqual(tauto.limits_of(dict(ON, parm_timing_auto_txd_min=True)), {'t1_min': (2000, 8000)})
        self.assertEqual(tauto.limits_of(dict(parm_timing_auto_t1_min_min=0, parm_timing_auto_t1_min_max=99999)),
                         {'t1_min': (500, 60000)})                    # cut to the hard range

    def test_plan_clamps_and_skips(self):
        rows = [row('txd', 400, 1200), row('t1_min', 3000, 3000), row('maxframe', 3, 2),
                row('persist', 80, 51), row('kiss_txd', 30, 105, ta.STATE_HINT)]
        out = tauto.plan(dict(ON), rows, {}, 0.0)
        self.assertEqual([(c['key'], c['old'], c['new']) for c in out], [('txd', 400, 800)])   # clamped
        self.assertEqual(tauto.plan(dict(ON), [row('t1_min', 3000, 1000)], {}, 0.0)[0]['new'], 2000)
        self.assertEqual(tauto.plan(dict(ON, parm_timing_auto=False), rows, {}, 0.0), [])
        self.assertEqual(tauto.plan(dict(ON, parm_timing_auto_maxframe_min=1, parm_timing_auto_maxframe_max=7),
                                    [row('maxframe', 3, 2, auto=True)], {}, 0.0), [])         # its own automatic

    def test_once_per_hour(self):
        rows = [row('txd', 400, 600)]
        self.assertEqual(tauto.plan(dict(ON), rows, {'txd': 100.0}, 100.0 + tauto.MIN_GAP_S - 1), [])
        self.assertEqual(len(tauto.plan(dict(ON), rows, {'txd': 100.0}, 100.0 + tauto.MIN_GAP_S)), 1)


class Service(unittest.TestCase):
    def setUp(self):
        self.now = 10000.0
        self.cfg = FakeCfg(**ON)
        self.rows = [row('txd', 400, 600), row('t1_min', 3000, 4500)]
        self.auto = tauto.TimingAuto(self.cfg, lambda port_id: self.rows, clock=lambda: self.now)

    def test_round_writes_logs_and_saves(self):
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertEqual(self.auto.step(), 2)
        self.assertEqual((self.cfg.ports[1]['parm_TXD'], self.cfg.ports[1]['parm_T1_min']), (600, 4500))
        self.assertEqual(self.cfg.saved, 2)
        self.assertTrue(any('parm_TXD 400 -> 600' in line for line in logs.output))
        self.assertEqual([(c['key'], c['old'], c['new']) for c in self.auto.changes(1)],
                         [('txd', 400, 600), ('t1_min', 3000, 4500)])

    def test_next_round_within_the_hour_changes_nothing(self):
        self.auto.step()
        self.rows = [row('txd', 600, 700)]
        self.now += 600
        self.assertEqual(self.auto.step(), 0)
        self.now += tauto.MIN_GAP_S
        self.assertEqual(self.auto.step(), 1)

    def test_value_changed_by_hand_is_never_overwritten(self):
        self.cfg.ports[1]['parm_TXD'] = 450          # the sysop saved another value since the rows were made
        self.rows = [row('txd', 400, 600)]
        self.assertEqual(self.auto.step(), 0)
        self.assertEqual(self.cfg.ports[1]['parm_TXD'], 450)

    def test_undo(self):
        self.auto.step()
        self.assertTrue(self.auto.undo(1, 0))
        self.assertEqual(self.cfg.ports[1]['parm_TXD'], 400)
        self.assertFalse(self.auto.undo(1, 0))         # once
        changes = self.auto.changes(1)
        self.assertTrue(changes[0]['undone'])
        self.assertTrue(changes[-1]['undo'])
        self.assertFalse(self.auto.undo(1, len(changes) - 1))      # an undo entry is not undone again
        self.assertFalse(self.auto.undo(1, 99))
        self.cfg.ports[1]['parm_T1_min'] = 5000        # changed by hand after the automatic
        self.assertFalse(self.auto.undo(1, 1))
        self.assertEqual(self.cfg.ports[1]['parm_T1_min'], 5000)
        self.rows = [row('txd', 400, 600)]
        self.now += 60
        self.assertEqual(self.auto.step(), 0)          # an undo counts as a change: not again within the hour

    def test_failing_port_costs_only_its_round(self):
        def boom(port_id):
            raise RuntimeError('port gone')
        auto = tauto.TimingAuto(self.cfg, boom, clock=lambda: self.now)
        self.assertEqual(auto.step(), 0)

    def test_changes_log_bounded(self):
        for i in range(tauto.CHANGES_MAX + 20):
            self.auto._note(1, {'key': 'txd', 'cfg_key': 'parm_TXD', 'old': i, 'new': i + 1}, float(i), False)
        self.assertEqual(len(self.auto.changes(1)), tauto.CHANGES_MAX)

    def test_thread_starts_and_stops(self):
        with mock.patch.object(tauto, 'ROUND_S', 0.01):
            self.auto.start()
            self.auto.stop(1.0)
        self.assertIsNone(self.auto._thread)


class RemoteUndo(unittest.TestCase):
    """ SECURITY>DIREWOLF-29: undo writes port keys with remote=False - from the net only with the system switch
        and the password again (like ext.start) """
    def test_undo_needs_remote_system_and_step_up(self):
        import core.ext_process.ext_ui_port  # noqa: F401  registers the commands
        from core.ui_port import net_admin
        from core.ui_port.commands import COMMANDS
        entry = COMMANDS['ext.timing_auto_undo']
        with mock.patch.object(net_admin, 'remote_system_on', lambda: False):
            self.assertEqual(net_admin.refusal(entry, 'net', 'admin', {'port': 1, 'index': 0}),
                             net_admin.REMOTE_SYSTEM_TEXT)
        with mock.patch.object(net_admin, 'remote_system_on', lambda: True):
            self.assertEqual(net_admin.refusal(entry, 'net', 'admin', {'port': 1, 'index': 0}), '')
        self.assertEqual(net_admin.step_up_need(entry, {'port': 1, 'index': 0}), 'switch')
        self.assertEqual(net_admin.refusal(entry, 'local', 'admin', {'port': 1, 'index': 0}), '')
        for name in ('ext.timing_advice', 'ext.timing_auto_log'):
            self.assertNotIn(name, net_admin.REMOTE_SYSTEM)


class LockedCfg(FakeCfg):
    """ like Main_CFG: every writer under one RLock (_cfg_lock). The first read of the automatic lets a 'settings
        window' save the whole port config from another thread at that moment (its own copy, name changed) """
    def __init__(self, **port):
        super().__init__(**port)
        self._cfg_lock = threading.RLock()
        self.hand = None

    def _hand_save(self):
        cfg = dict(self.ports[1], parm_PortName='hand')
        self.set_port_CFG_fm_id(1, cfg)

    def get_port_CFG_fm_id(self, port_id):
        got = super().get_port_CFG_fm_id(port_id)
        if self.hand is None:
            self.hand = threading.Thread(target=self._hand_save, daemon=True)
            self.hand.start()
            self.hand.join(0.3)             # unlocked: the save lands now, between read and write
        return got

    def set_port_CFG_fm_id(self, port_id, cfg):
        with self._cfg_lock:
            return super().set_port_CFG_fm_id(port_id, cfg)


class OneStationNoVote(unittest.TestCase):
    """ SECURITY>DIREWOLF-27: one station must not steer T1 / Maxframe of the whole port - at least 3 calls, each
        call one vote, the median decides """
    CFG = dict(getNew_port_cfg(), parm_PortTyp='KISSTCP', parm_T1_min=3000, parm_T1_max=30000, parm_MaxFrame=3,
               parm_MaxFrameAuto=False, parm_baud=9600, parm_PacLen=128, **ON,
               parm_timing_auto_maxframe_min=1, parm_timing_auto_maxframe_max=7)

    def changes(self, links):
        rows = ta.advise(dict(self.CFG), None, links)
        return {c['key']: c['new'] for c in tauto.plan(dict(self.CFG), rows, {}, 10000.0)}

    @staticmethod
    def link(call, answer, i_sent=40, repeats=0):
        return {'call': call, 'answers_s': [answer] * 20, 'i_sent': i_sent, 'repeats': repeats}

    def test_slow_station_beside_two_normal_changes_nothing(self):
        links = [self.link('MD1AAA', 20.0), self.link('MD2BBB', 1.8), self.link('MD3CCC', 2.0)]
        rows = {r['key']: r for r in ta.advise(dict(self.CFG), None, links)}
        self.assertEqual(rows['t1_min']['state'], ta.STATE_PROPOSE)        # the display still tells
        self.assertNotIn('t1_min', self.changes(links))                     # the vote: about 3000 already

    def test_three_slow_stations_vote(self):
        links = [self.link(c, 4.0) for c in ('MD1AAA', 'MD2BBB', 'MD3CCC')]
        self.assertEqual(self.changes(links).get('t1_min'), 6000)

    def test_two_calls_never(self):
        links = [self.link('MD1AAA', 4.0), self.link('MD2BBB', 4.0)] * 3       # several links of one call: 1 vote
        self.assertNotIn('t1_min', self.changes(links))

    def test_ssids_of_one_station_are_one_vote(self):
        links = [self.link(c, 20.0) for c in ('MD1AAA-1', 'MD1AAA-2', 'md1aaa-3')]
        links += [self.link('MD2BBB', 2.0), self.link('MD3CCC', 2.0)]
        self.assertNotIn('t1_min', self.changes(links))

    def test_repeats_of_one_station_keep_maxframe(self):
        links = [self.link('MD1AAA', 2.0, 40, 30), self.link('MD2BBB', 2.0), self.link('MD3CCC', 2.0)]
        rows = {r['key']: r for r in ta.advise(dict(self.CFG), None, links)}
        self.assertEqual(rows['maxframe']['state'], ta.STATE_PROPOSE)
        self.assertNotIn('maxframe', self.changes(links))
        links = [self.link(c, 2.0, 40, 30) for c in ('MD1AAA', 'MD2BBB', 'MD3CCC')]
        self.assertEqual(self.changes(links).get('maxframe'), 2)


class Race(unittest.TestCase):
    """ R75 check (coordination): the automatic and a save of the settings window at the same time - no lost
        update: the sysop's save is never overwritten by the automatic's older copy of the port config """
    def test_save_between_read_and_write_is_kept(self):
        cfg = LockedCfg(parm_PortName='old', **ON)
        auto = tauto.TimingAuto(cfg, lambda port_id: [row('txd', 400, 600)], clock=lambda: 10000.0)
        auto.step()
        cfg.hand.join(2)
        self.assertFalse(cfg.hand.is_alive())
        self.assertEqual(cfg.ports[1]['parm_PortName'], 'hand')

    def test_main_cfg_has_the_lock(self):
        from cfg.popt_config import POPT_CFG
        lock = getattr(POPT_CFG, '_cfg_lock', None)
        self.assertTrue(hasattr(lock, 'acquire') and hasattr(lock, '_is_owned'))      # an RLock


class DialogForm(unittest.TestCase):
    """ the Tk-free part of the dialog "Automatic..." """
    def test_round_trip(self):
        form = tmodel.form_from_cfg(dict(ON))
        self.assertEqual(form, {'on': True, 'txd_min': '200', 'txd_max': '800', 't1_min_min': '2000',
                                't1_min_max': '8000', 'maxframe_min': '', 'maxframe_max': ''})
        values, errors = tmodel.collect_form(form)
        self.assertEqual(errors, [])
        self.assertEqual(values['parm_timing_auto_maxframe_min'], -1)
        self.assertEqual(values['parm_timing_auto_txd_max'], 800)
        self.assertIs(values['parm_timing_auto'], True)

    def test_errors(self):
        for txd_min, txd_max in (('100', ''), ('x', '5'), ('900', '800'), ('-5', '10'), ('0', '99999'),
                                 ('1\n2', '5')):
            with self.subTest(pair=(txd_min, txd_max)):
                values, errors = tmodel.collect_form({'on': True, 'txd_min': txd_min, 'txd_max': txd_max})
                self.assertEqual(errors, [('txd', tauto.HARD['txd'])])
                self.assertNotIn('parm_timing_auto_txd_min', values)

    def test_dialog_texts(self):
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF as T
        from gui.settings.port_settings.timing_auto_dialog import log_line
        for key in ('dw_auto_btn', 'dw_auto_title', 'dw_auto_on', 'dw_auto_hint', 'dw_auto_low', 'dw_auto_high',
                    'dw_auto_log', 'dw_auto_undo', 'dw_auto_none', 'dw_auto_err'):
            self.assertEqual(len(T[key]), 11, key)
        get = lambda k: T[k][1]                 # noqa: E731
        line = log_line(get, {'t': 0, 'key': 't1_min', 'old': 3000, 'new': 4500, 'undo': False, 'undone': True})
        self.assertTrue(line.endswith('T1 at least 3000 → 4500 ✗'))


class Facade(unittest.TestCase):
    def test_log_and_undo(self):
        from core.ext_process import core_setup, ext_ui_port
        from core.ui_port.jobs import JobFailed
        cfg = FakeCfg(**ON)
        auto = tauto.TimingAuto(cfg, lambda p: [row('txd', 400, 600)], clock=lambda: 1.0)
        auto.step()
        core = SimpleNamespace()
        with mock.patch.object(core_setup, '_timing_auto', auto):
            self.assertEqual(ext_ui_port._timing_auto_log(core, 1)[0]['new'], 600)
            self.assertTrue(ext_ui_port._timing_auto_undo(core, 1, 0))
            with self.assertRaises(JobFailed):
                ext_ui_port._timing_auto_undo(core, 1, 0)
        with mock.patch.object(core_setup, '_timing_auto', None):
            self.assertEqual(ext_ui_port._timing_auto_log(core, 1), [])
            with self.assertRaises(JobFailed):
                ext_ui_port._timing_auto_undo(core, 1, 0)


if __name__ == '__main__':
    unittest.main()
