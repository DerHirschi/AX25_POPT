"""
Own automation rules as a stored setting (automation/rules_store.py, AutomationManager loading):
versioned, schema checked, a rule whole or not at all, import switches foreign rules off.
"""
import copy
import shutil
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

from automation import rules_store as rs
from automation.manager import AutomationManager


def rule(rid='night', **extra):
    r = {'id': rid, 'name': 'Nacht', 'enabled': True,
         'trigger': {'type': 'window', 'from': '22:00', 'to': '06:00', 'days': [0, 1]},
         'condition': None,
         'actions': [{'type': 'var', 'name': 'night', 'on': '1', 'off': '0'}],
         'brake': {'min_interval_s': 600, 'max_per_hour': 6}, 'source': 'local'}
    r.update(extra)
    return r


def cfg(*rules, version=1):
    return {'version': version, 'rules': list(rules)}


class TestSchema(unittest.TestCase):
    def test_good_rules(self):
        beacon = rule('b', trigger={'type': 'time', 'at': '09:30'},
                      actions=[{'type': 'beacon', 'beacon_id': '1:MD1ABC>ID'}])
        gpio = rule('g', trigger={'type': 'gpio_edge', 'pin': 23, 'edge': 'rising', 'debounce_ms': 50},
                    condition={'type': 'sensor', 'name': 'temp', 'above': 30.5, 'hysteresis': 1},
                    actions=[{'type': 'gpio_pulse', 'pin': 24, 'seconds': 2},
                             {'type': 'sysop_msg', 'on': 'Tuer offen'}])
        for r in (rule(), beacon, gpio):
            self.assertEqual(rs.check_rule(r), [], r['id'])

    def test_unknown_fields_reject_the_rule(self):
        cases = [rule(extra_field=1),
                 rule(trigger={'type': 'time', 'at': '09:30', 'shell': 'rm'}),
                 rule(actions=[{'type': 'var', 'name': 'x', 'path': '/tmp/x'}]),
                 rule(brake={'min_interval_s': 600, 'max_per_hour': 6, 'off': True})]
        for r in cases:
            self.assertTrue(any('unknown field' in e for e in rs.check_rule(r)), r)

    def test_not_storable_actions(self):
        for kind in ('connect_cmd', 'exec', None):     # mqtt_publish: storable since R72 PRIO 107 (executor)
            errs = rs.check_rule(rule(actions=[{'type': kind, 'cmd': 'C MD2ABC'}]))
            self.assertTrue(any('cannot be stored' in e for e in errs), kind)

    def test_mqtt_publish_storable_fields_checked(self):
        self.assertEqual(rs.check_rule(rule(actions=[{'type': 'mqtt_publish', 'name': 'door', 'on': 'open'}])), [])
        for act in ({'type': 'mqtt_publish', 'name': 'door', 'topic': 'x/#'},
                    {'type': 'mqtt_publish', 'name': 'door', 'on': 'a\x07b'},
                    {'type': 'mqtt_publish', 'name': 5}):
            self.assertTrue(rs.check_rule(rule(actions=[act])), act)

    def test_types_and_texts(self):
        bad = [rule(id=''), rule(id='a b'), rule(id='x' * 33), rule(id=5),
               rule(id='gpio_alarm_ALARM_DX_7'),
               rule(name='x' * 41), rule(name='a\rb'), rule(enabled='yes'), rule(source='prp'),
               rule(trigger={'type': 'time', 'at': 930}),
               rule(trigger={'type': 'window', 'from': '22:00', 'to': '06:00', 'days': [7]}),
               rule(trigger={'type': 'window', 'from': '22:00', 'to': '06:00', 'days': [True]}),
               rule(trigger={'type': 'gpio_level', 'pin': True}),
               rule(trigger={'type': 'sensor', 'name': 't', 'above': float('nan')}),
               rule(actions=[{'type': 'sysop_msg', 'on': 'x' * 81}]),
               rule(actions=[{'type': 'sysop_msg', 'on': 'a\x07b'}]),
               rule(actions=[]), rule(actions=[{'type': 'var', 'name': 'v'}] * 9),
               rule(actions='var'), rule(trigger='time'), rule(condition={'type': 'time', 'at': '09:00'}),
               'no dict', None]
        for r in bad:
            self.assertNotEqual(rs.check_rule(r), [], r)

    def test_meaning_checked_too(self):
        self.assertTrue(rs.check_rule(rule(trigger={'type': 'time', 'at': '25:00'})))
        radio = rule(actions=[{'type': 'beacon', 'beacon_id': 'B'}], brake={'min_interval_s': 1, 'max_per_hour': 6})
        self.assertTrue(any('cannot be switched off' in e for e in rs.check_rule(radio)))


class TestLoad(unittest.TestCase):
    def test_empty_and_default(self):
        self.assertEqual(rs.load_rules_cfg(None), ([], []))
        self.assertEqual(rs.load_rules_cfg({}), ([], []))
        self.assertEqual(rs.load_rules_cfg(rs.getNew_automation_rules_cfg()), ([], []))

    def test_whole_setting_rejected(self):
        for raw in (cfg(rule(), version=2), cfg(rule(), version='1'), {'rules': [rule()]},
                    dict(cfg(rule()), extra=1), {'version': 1, 'rules': 'x'}, [rule()],
                    cfg(*[rule(f'r{i}') for i in range(rs.RULES_MAX + 1)])):
            rules, rejected = rs.load_rules_cfg(raw)
            self.assertEqual(rules, [], raw if not isinstance(raw, dict) else list(raw))
            self.assertEqual(rejected[0][0], '*')

    def test_bad_rule_out_good_rules_in(self):
        rules, rejected = rs.load_rules_cfg(cfg(rule('a'), rule('b', extra=1), rule('c'), rule('a')))
        self.assertEqual([r['id'] for r in rules], ['a', 'c'])
        self.assertEqual([r for r, _ in rejected], ['b', 'a'])
        self.assertIn('unknown field', rejected[0][1])
        self.assertIn('id twice', rejected[1][1])

    def test_copies(self):
        raw = cfg(rule())
        rules, _ = rs.load_rules_cfg(raw)
        rules[0]['actions'][0]['name'] = 'changed'
        self.assertEqual(raw['rules'][0]['actions'][0]['name'], 'night')

    def test_normalize(self):
        out = rs.normalize_automation_rules_cfg(cfg(rule('a'), rule('b', bad=1)))
        self.assertEqual(out['version'], rs.VERSION)
        self.assertEqual([r['id'] for r in out['rules']], ['a'])
        self.assertEqual(rs.normalize_automation_rules_cfg('junk'), rs.getNew_automation_rules_cfg())


class TestImport(unittest.TestCase):
    def test_foreign_rules_come_in_off(self):
        out, rejected = rs.for_import(cfg(rule('a'), rule('b', enabled=False)), None)
        self.assertEqual(rejected, [])
        self.assertEqual([(r['id'], r['enabled'], r['imported']) for r in out['rules']],
                         [('a', False, True), ('b', False, True)])

    def test_same_rule_on_here_stays_on(self):
        here = cfg(rule('a'), rule('c'))
        changed = rule('c', trigger={'type': 'time', 'at': '07:00'})
        out, _ = rs.for_import(cfg(rule('a'), changed), here)
        self.assertEqual([(r['id'], r['enabled'], r.get('imported')) for r in out['rules']],
                         [('a', True, None), ('c', False, True)])

    def test_off_here_not_switched_on(self):
        out, _ = rs.for_import(cfg(rule('a')), cfg(rule('a', enabled=False)))
        self.assertFalse(out['rules'][0]['enabled'])

    def test_import_checks_like_load(self):
        out, rejected = rs.for_import(cfg(rule('a', actions=[{'type': 'connect_cmd'}])), None)
        self.assertEqual(out['rules'], [])
        self.assertEqual(rejected[0][0], 'a')
        out, rejected = rs.for_import(cfg(rule('a'), version=9), cfg(rule('x')))
        self.assertEqual(out, rs.getNew_automation_rules_cfg())

    def test_gpio_actions_never_imported(self):
        pulse = rule('p', actions=[{'type': 'var', 'name': 'v'}, {'type': 'gpio_pulse', 'pin': 24}])
        out, rejected = rs.for_import(cfg(pulse, rule('a')), cfg(pulse))      # even if the same is on here
        self.assertEqual([r['id'] for r in out['rules']], ['a'])
        self.assertEqual(rejected[0][0], 'p')
        self.assertIn('GPIO', rejected[0][1])

    def test_imported_mark_keeps_rule_off(self):
        marked = rule('a', imported=True)                       # file says enabled=True, still marked
        rules, _ = rs.load_rules_cfg(cfg(marked))
        self.assertFalse(rules[0]['enabled'])
        on = rs.switch_on(rules[0])
        self.assertTrue(on['enabled'])
        self.assertNotIn('imported', on)
        self.assertFalse(rules[0]['enabled'])                   # switch_on gives a new dict
        rules, _ = rs.load_rules_cfg(cfg(on))
        self.assertTrue(rules[0]['enabled'])

    def test_beacon_port_must_exist(self):
        beacon = rule('b', actions=[{'type': 'beacon', 'beacon_id': '9:MD1ABC>ID'}])
        self.assertEqual(rs.check_rule(beacon), [])                             # no port check
        self.assertEqual(rs.check_rule(beacon, port_ok=lambda p: p == 9), [])
        self.assertIn('port 9 does not exist', rs.check_rule(beacon, port_ok=lambda p: p == 0)[0])
        odd = rule('b', actions=[{'type': 'beacon', 'beacon_id': 'MD1ABC>ID'}])
        self.assertIn('port ? does not exist', rs.check_rule(odd, port_ok=lambda p: True)[0])
        out, rejected = rs.for_import(cfg(beacon), None, port_ok=lambda p: p == 0)
        self.assertEqual((out['rules'], rejected[0][0]), ([], 'b'))

    def test_merge_keeps_local_rules(self):
        here = cfg(rule('a'), rule('b'), rule('g', actions=[{'type': 'gpio_set', 'pin': 5}]))
        out, rejected = rs.for_import(cfg(rule('b', name='neu'), rule('n')), here, merge=True)
        self.assertEqual(rejected, [])
        got = [(r['id'], r['name'], r['enabled']) for r in out['rules']]
        self.assertEqual(got, [('a', 'Nacht', True), ('b', 'neu', False), ('g', 'Nacht', True), ('n', 'Nacht', False)])
        out, rejected = rs.for_import(cfg(rule('n')), here)              # replace: only the file
        self.assertEqual([r['id'] for r in out['rules']], ['n'])
        self.assertEqual(rejected, [('*', '1 local rule(s) with GPIO actions removed (replace)')])

    def test_limit_after_merge(self):
        here = cfg(*[rule(f'l{i}') for i in range(40)])
        out, rejected = rs.for_import(cfg(*[rule(f'f{i}') for i in range(30)]), here, merge=True)
        self.assertEqual(out, rs.normalize_automation_rules_cfg(here))
        self.assertEqual(rejected[-1][0], '*')
        self.assertIn('nothing imported', rejected[-1][1])

    def test_input_not_changed(self):
        raw = cfg(rule('a'))
        before = copy.deepcopy(raw)
        rs.for_import(raw, None)
        self.assertEqual(raw, before)


class TestAudit(unittest.TestCase):
    def test_audit_ids_and_types_only(self):
        calls = []
        sec = SimpleNamespace(audit=lambda *a, **k: calls.append((a, k)))
        r = rule('a', actions=[{'type': 'sysop_msg', 'on': 'geheimer Text'}, {'type': 'var', 'name': 'v'}])
        self.assertTrue(rs.audit(sec, 'rule_import', 'MD1ABC', r))
        self.assertEqual(calls, [(('automation', 'rule_import'),
                                  {'call': 'MD1ABC', 'rule': 'a', 'actions': 'sysop_msg,var'})])
        self.assertNotIn('geheim', repr(calls))

    def test_failing_audit_never_stops(self):
        def boom(*a, **k):
            raise OSError('disk')
        with self.assertLogs(level='ERROR'):
            self.assertFalse(rs.audit(SimpleNamespace(audit=boom), 'rule_on', '', rule('a')))

    def test_unknown_action(self):
        with self.assertRaises(ValueError):
            rs.audit(SimpleNamespace(audit=print), 'rule_run')


class FakeCfg:
    def __init__(self, raw, ports=None):
        self.raw = raw
        if ports is not None:
            self.get_port_CFGs = lambda: {p: {} for p in ports}

    def get_automation_rules_cfg(self):
        return self.raw


class TestManagerLoad(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 22, 23, 0)

    def manager(self, conf):
        tmp = tempfile.mkdtemp(prefix='auto_store_')
        self.addCleanup(shutil.rmtree, tmp, True)
        return AutomationManager(get_port_handler=lambda: None, now=lambda: self.now, cfg=conf, data_dir=tmp)

    def test_loads_stored_rules(self):
        man = self.manager(FakeCfg(cfg(rule('a'), rule('b', bad=1))))
        with self.assertLogs(level='WARNING') as log:
            man.tick()
        self.assertEqual([r['id'] for r in man.engine.rules()], ['a'])
        self.assertEqual([r for r, _ in man.rejected_rules], ['b'])
        self.assertTrue(any("'b' not loaded" in line for line in log.output))
        self.assertTrue(man.engine.is_active('a'))          # 23:00 is in the window

    def test_loaded_once_until_reload(self):
        conf = FakeCfg(cfg(rule('a')))
        man = self.manager(conf)
        man.tick()
        conf.raw = cfg(rule('z'))
        man.tick()
        self.assertEqual([r['id'] for r in man.engine.rules()], ['a'])
        man.reload_rules()
        man.tick()
        self.assertEqual([r['id'] for r in man.engine.rules()], ['z'])

    def test_port_of_this_station(self):
        beacon = rule('b', actions=[{'type': 'beacon', 'beacon_id': '3:MD1ABC>ID'}])
        man = self.manager(FakeCfg(cfg(beacon, rule('a')), ports=[0, 1]))
        with self.assertLogs(level='WARNING'):
            man.tick()
        self.assertEqual([r['id'] for r in man.engine.rules()], ['a'])
        self.assertIn('port 3', man.rejected_rules[0][1])

    def test_direct_rules_win_until_reload(self):
        man = self.manager(FakeCfg(cfg(rule('a'))))
        man.set_user_rules([rule('direkt')])
        man.tick()
        self.assertEqual([r['id'] for r in man.engine.rules()], ['direkt'])
        man.reload_rules()
        man.tick()
        self.assertEqual([r['id'] for r in man.engine.rules()], ['a'])

    def test_without_setting_nothing_changes(self):
        for conf in ({}, SimpleNamespace(), FakeCfg(None), FakeCfg(rs.getNew_automation_rules_cfg())):
            man = self.manager(conf)
            man.tick()
            self.assertEqual(man.engine.rules(), [])
            self.assertEqual(man.rejected_rules, [])

    def test_broken_getter_does_not_stop(self):
        class Broken:
            def get_automation_rules_cfg(self):
                raise RuntimeError('disk')
        man = self.manager(Broken())
        with self.assertLogs(level='ERROR'):
            man.tick()
        man.tick()                                          # only once, no endless retry
        self.assertEqual(man.engine.rules(), [])


if __name__ == '__main__':
    unittest.main()


class TestRunningReload(unittest.TestCase):
    def test_import_reloads_rules_without_save(self):
        # R55: the core's cfg.import does it (core/ui_port/cfg_transfer_port, was the settings tab's model)
        from core.ui_port import cfg_transfer_port as P
        calls = []
        man = SimpleNamespace(reload_rules=lambda: calls.append('reload'))
        core = SimpleNamespace(get_automation=lambda: man)
        P._fetch_running(core, ['automation'])                              # nothing to save
        self.assertEqual(calls, [])
        reloaded = []
        P._reload_running(core, 'automation', reloaded)
        self.assertEqual((calls, reloaded), (['reload'], ['automation']))
        reloaded = []
        P._reload_running(SimpleNamespace(get_automation=lambda: None), 'automation', reloaded)
        self.assertEqual(reloaded, [])
