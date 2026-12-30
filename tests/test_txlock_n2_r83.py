import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R83 N2 (user decision): the TX lock between Dire Wolf ports (P182 A, core/ext_process/tx_lock) wired up - before,
tx_lock.install() ran only in tests and ACTIVE was always None. The config key 'txlock_cfg' (cfg/txlock_cfg.py,
factory: no rule = off), read at the start (core_setup.apply_txlock in create_ext_process), set by the command
ext.txlock_set (admin, also over the net, checked: only ports with a Dire Wolf of PoPT) and read by ext.txlock. The
dialog's model (gui/settings/port_settings/txlock_model.py). Counter-checks: the factory value leaves ACTIVE None,
a refused set changes nothing, switched-off rules switch the lock off. No radio, no process; calls MD<n>xxx.
"""
import copy
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from cfg import txlock_cfg as tc
from core.ext_process import core_setup, ext_ui_port, tx_lock
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from gui.settings.port_settings import txlock_model as tm

DW = {'parm_ext_instance': 'dw-a', 'parm_PortName': 'DW1'}


def _ports():
    return {1: dict(DW), 2: dict(DW, parm_ext_instance='dw-b', parm_PortName='DW2'),
            3: dict(DW, parm_ext_instance='dw-b', parm_PortName='DW3'), 4: {'parm_PortName': 'KISS'}}


class _Cfg(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(POPT_CFG._config, {'port_cfgs': _ports(), 'txlock_cfg': tc.getNew_txlock_cfg()})
        patcher.start()
        self.addCleanup(patcher.stop)
        saver = mock.patch.object(POPT_CFG, 'request_save', return_value=True)
        self.saves = saver.start()
        self.addCleanup(saver.stop)
        old = tx_lock.ACTIVE
        tx_lock.ACTIVE = None
        self.addCleanup(setattr, tx_lock, 'ACTIVE', old)


class TestCfg(unittest.TestCase):
    def test_factory_is_off(self):
        self.assertEqual(tc.getNew_txlock_cfg(), {'rules': []})
        self.assertEqual(POPT_CFG.get_default_CFG_by_key('txlock_cfg'), {'rules': []})

    def test_normalize(self):
        self.assertEqual(tc.normalize_txlock_cfg(None), {'rules': []})
        self.assertEqual(tc.normalize_txlock_cfg({'rules': 'x'}), {'rules': []})
        rule = tc.normalize_txlock_cfg({'rules': [{'ports': ['1', 2, 'x'], 'hold_ms': '5', 'on': 'yes'}, 7]})
        self.assertEqual(rule['rules'], [tx_lock.new_rule(ports=[1, 2], hold_ms=5)])     # 'on' not a bool: True
        many = tc.normalize_txlock_cfg({'rules': [tx_lock.new_rule(ports=[1, 2])] * 40})['rules']
        self.assertEqual(len(many), tx_lock.RULES_MAX)

    def test_rule_keys_are_tx_locks(self):
        self.assertEqual(set(tc.RULE_KEYS), set(tx_lock.new_rule()))

    def test_rules_stay_local(self):
        """ KOORDINATION (R83 N2 follow-up): txlock_cfg is a runtime section - never exported, an import keeps the
            local rules, the schema read paths (console --set-cfg, the PRP field lock) refuse it; counter-check: a
            real setting of the same main config is not runtime """
        from cfg import cfg_schema, cfg_transfer
        from cfg.schema import RUNTIME_SECTIONS
        from core import console_cfg
        from prp.prp_admin import prpAdmin_fields
        self.assertIn('txlock_cfg', RUNTIME_SECTIONS)
        self.assertIn('txlock_cfg', cfg_transfer.RUNTIME_KEYS)
        for path in ('txlock_cfg', 'txlock_cfg.rules', 'txlock_cfg.rules.0.on'):
            self.assertTrue(cfg_schema.is_runtime_path(path), path)
            self.assertTrue(console_cfg.set_refused(path), path)
            self.assertEqual(prpAdmin_fields.lock_reason(path), prpAdmin_fields.LOCK_RUNTIME, path)
            self.assertEqual(cfg_schema.check_remote_set(path, {}, {})[:2], (None, [path]))
        self.assertFalse(cfg_schema.is_runtime_path('mh_cfg.parm_distance_alarm'))


class TestStart(_Cfg):
    def test_factory_leaves_the_lock_off(self):
        self.assertEqual(core_setup.apply_txlock(), [])
        self.assertIsNone(tx_lock.ACTIVE)                   # Gegenprobe: the ports ask nothing

    def test_rule_on_at_start(self):
        POPT_CFG._config['txlock_cfg'] = {'rules': [tx_lock.new_rule(ports=[1, 2])]}
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertEqual(core_setup.apply_txlock(), [])
        self.assertIsNotNone(tx_lock.ACTIVE)
        self.assertTrue(any('TX lock between Dire Wolf ports on: 1 rule(s), ports [1, 2]' in m for m in logs.output))

    def test_create_ext_process_installs_first(self):
        POPT_CFG._config['txlock_cfg'] = {'rules': [tx_lock.new_rule(ports=[1, 2])]}
        with mock.patch.object(core_setup, 'ExtProcessManager', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(core_setup.create_ext_process([]))
        self.assertIsNotNone(tx_lock.ACTIVE)            # without a manager the lock is there all the same

    def test_bad_rules_at_start_not_taken(self):
        POPT_CFG._config['txlock_cfg'] = {'rules': [tx_lock.new_rule(ports=[1])]}
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertTrue(core_setup.apply_txlock())
        self.assertIsNone(tx_lock.ACTIVE)
        self.assertIn('rules not taken', logs.output[0])

    def test_switched_off_rules_switch_it_off(self):
        self.assertEqual(core_setup.apply_txlock({'rules': [tx_lock.new_rule(ports=[1, 2])]}), [])
        self.assertIsNotNone(tx_lock.ACTIVE)
        self.assertEqual(core_setup.apply_txlock({'rules': [tx_lock.new_rule(ports=[1, 2], on=False)]}), [])
        self.assertIsNone(tx_lock.ACTIVE)


class TestFacade(_Cfg):
    def test_audit_line_old_and_new(self):
        from core import security
        sec = mock.MagicMock()
        with mock.patch.object(security, 'get_security', return_value=sec):
            ext_ui_port._txlock_set(None, client='net-7', rules=[tx_lock.new_rule(ports=[1, 2])])
            ext_ui_port._txlock_set(None, client='net-7', rules=[tx_lock.new_rule(ports=[2, 3], on=False)])
        self.assertEqual(sec.audit.call_args_list[0], mock.call('ext', 'txlock_set', by='net-7', old='none',
                                                                new='1,2 tx mutual 300/60000 on'))
        self.assertEqual(sec.audit.call_args_list[1][1]['new'], '2,3 tx mutual 300/60000 off')
        self.assertEqual(sec.audit.call_args_list[1][1]['old'], '1,2 tx mutual 300/60000 on')
        with mock.patch.object(security, 'get_security', return_value=sec), self.assertRaises(JobFailed):
            ext_ui_port._txlock_set(None, client='net-7', rules=[tx_lock.new_rule(ports=[1])])
        self.assertEqual(sec.audit.call_count, 2)               # Gegenprobe: refused, no audit line of a change

    def test_registration(self):
        q, c = QUERIES['ext.txlock'], COMMANDS['ext.txlock_set']
        self.assertEqual((q.role, q.local_only, q.slow), ('admin', False, False))
        self.assertEqual((c.role, c.local_only), ('admin', False))

    def test_answer(self):
        answer = ext_ui_port._txlock(None)
        self.assertEqual(answer['rules'], [])
        self.assertFalse(answer['active'])
        self.assertEqual(answer['state'], {})
        self.assertEqual([p['id'] for p in answer['ports']], [1, 2, 3])        # port 4 has no Dire Wolf
        self.assertEqual(answer['ports'][1], {'id': 2, 'name': 'DW2', 'instance': 'dw-b'})

    def test_set_stores_saves_and_takes(self):
        ext_ui_port._txlock_set(None, client=None, rules=[tx_lock.new_rule(ports=[1, 2], events='both')])
        self.assertEqual(POPT_CFG.get_txlock_cfg()['rules'][0]['events'], 'both')
        self.saves.assert_called_once()
        self.assertIsNotNone(tx_lock.ACTIVE)
        answer = ext_ui_port._txlock(None)
        self.assertTrue(answer['active'])
        self.assertEqual(answer['state'][1]['rules'], 1)
        self.assertEqual(answer['state'][3]['rules'], 0)
        ext_ui_port._txlock_set(None, client=None, rules=[])
        self.assertIsNone(tx_lock.ACTIVE)                   # Gegenprobe: no rule, off again
        self.assertEqual(POPT_CFG.get_txlock_cfg(), {'rules': []})

    def test_refused_changes_nothing(self):
        ext_ui_port._txlock_set(None, client=None, rules=[tx_lock.new_rule(ports=[1, 2])])
        before, lock = copy.deepcopy(POPT_CFG.get_txlock_cfg()), tx_lock.ACTIVE
        cases = {'not a Dire Wolf port': [tx_lock.new_rule(ports=[1, 4])],
                 'no such port': [tx_lock.new_rule(ports=[1, 9])],
                 'one port': [tx_lock.new_rule(ports=[1])],
                 'unknown key': [dict(tx_lock.new_rule(ports=[1, 2]), source='gpio')],
                 'bad event': [tx_lock.new_rule(ports=[1, 2], events='never')],
                 'hold too long': [tx_lock.new_rule(ports=[1, 2], hold_ms=10 ** 6)],
                 'not a mapping': ['x']}
        for what, rules in cases.items():
            with self.subTest(what):
                with self.assertRaises(JobFailed):
                    ext_ui_port._txlock_set(None, client=None, rules=rules)
                self.assertEqual(POPT_CFG.get_txlock_cfg(), before)
                self.assertIs(tx_lock.ACTIVE, lock)
        self.assertEqual(self.saves.call_count, 1)


class TestModel(unittest.TestCase):
    ANSWER = {'rules': [tx_lock.new_rule(ports=[2, 1], direction='one_way', events='rx', hold_ms=50)],
              'ports': [{'id': 1, 'name': 'DW1'}, {'id': 2, 'name': 'DW2'}], 'active': True,
              'state': {1: {'rules': 1, 'locked': True, 'by': [(2, 'rx', 1.0, False)], 'waiting': True},
                        2: {'rules': 1, 'locked': False, 'by': [], 'waiting': False}}}

    def get(self, key):
        return key + '{}' * (key in ('dw_tl_locked', 'dw_tl_state_on'))

    def test_round_trip(self):
        form = tm.form_of(self.ANSWER)
        self.assertEqual(form['ports'], [(1, '1 DW1'), (2, '2 DW2')])
        self.assertEqual(form['rules'][0]['first'], 2)
        self.assertEqual(tm.errors(form), [])
        self.assertEqual(tm.rules_of_form(form), [dict(self.ANSWER['rules'][0])])
        self.assertEqual(tx_lock.check_rules(tm.rules_of_form(form), port_ids=[1, 2]), [])

    def test_right_of_way_goes_first(self):
        form = tm.form_of(self.ANSWER)
        form['rules'][0]['first'] = 1
        self.assertEqual(tm.rules_of_form(form)[0]['ports'], [1, 2])
        form['rules'][0]['direction'] = 'mutual'
        form['rules'][0]['ports'] = [2, 1]
        self.assertEqual(tm.rules_of_form(form)[0]['ports'], [2, 1])     # mutual: the order as chosen

    def test_errors(self):
        form = tm.form_of(self.ANSWER)
        form['rules'][0].update(ports=[1], hold_ms='x', max_ms='5')
        self.assertEqual([k for k, _a in tm.errors(form)], ['dw_tl_err_ports', 'dw_tl_err_num', 'dw_tl_err_num'])
        form['rules'] = [tm.new_rule_form([1, 2])] * (tm.RULES_MAX + 1)
        self.assertIn('dw_tl_max_rules', [k for k, _a in tm.errors(form)])

    def test_texts(self):
        form = tm.form_of(self.ANSWER)
        self.assertEqual(tm.summary(self.get, form['rules'][0], 1), '1 ● 2 → 1 · dw_tl_ev_rx')
        form['rules'][0]['on'] = False
        self.assertEqual(tm.summary(self.get, form['rules'][0], 1), '1 ○ 2 → 1 · dw_tl_off')    # as text too
        self.assertEqual(tm.state_text(self.get, form), ('off', 'dw_tl_state_off'))
        form['rules'][0]['on'] = True
        self.assertEqual(tm.state_text(self.get, form), ('up', 'dw_tl_state_on1'))
        self.assertEqual(tm.port_state_text(self.get, form, 1), 'dw_tl_locked2')
        self.assertEqual(tm.port_state_text(self.get, form, 2), 'dw_tl_free')
        self.get_now = lambda k: k + '{}' * (k in ('dw_tl_locked', 'dw_tl_locked_now'))
        self.assertEqual(tm.locked_text(self.get_now, form), 'dw_tl_locked_now1')       # port 2 is free
        form['active'] = False
        self.assertEqual(tm.port_state_text(self.get, form, 1), '')
        self.assertEqual(tm.locked_text(self.get_now, form), '')

    def test_texts_in_every_language(self):
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
        keys = [k for k in STR_TABLE_DIREWOLF if k.startswith('dw_tl_')]
        self.assertGreaterEqual(len(keys), 30)
        for key in keys:
            with self.subTest(key):
                texts = STR_TABLE_DIREWOLF[key]
                self.assertEqual(len(texts), 11)
                self.assertTrue(all(t.strip() for t in texts))
                self.assertEqual(len({t.count('{}') for t in texts}), 1)


if __name__ == '__main__':
    unittest.main()
