"""
Rule API (gap audit R42 B2/A19): editors list, check, add, change, delete and switch own rules; the CLI fires
'cli' rules with the sysop right only. Plain data only (web later). Fakes only, no PoPT start.
"""
import json
import unittest

from automation import rules_store as rs
from automation import rule_api
from automation.rule_api import RuleApi
from automation.rules import RuleEngine


class FakeCfg:
    def __init__(self, rules=()):
        self.raw = rs.normalize_automation_rules_cfg({'version': 1, 'rules': list(rules)})
        self.saves = 0
        self.ports = {0: {}, 1: {}}

    def get_automation_rules_cfg(self):
        return json.loads(json.dumps(self.raw))

    def set_automation_rules_cfg(self, raw):
        self.raw = rs.normalize_automation_rules_cfg(raw)

    def save_MAIN_CFG_to_file(self):
        self.saves += 1

    def get_port_CFGs(self):
        return self.ports


class FakeSecurity:
    def __init__(self):
        self.entries = []

    def audit(self, service, action, call='', **detail):
        self.entries.append((service, action, call, detail.get('rule')))


class FakeManager:
    def __init__(self, rules=()):
        self.engine = RuleEngine(list(rules))
        self.reloads = 0
        self.rejected_rules = [('bad', 'unknown field')]

    def reload_rules(self):
        self.reloads += 1


def rule(rid='r', **kw):
    out = {'id': rid, 'name': 'Regel', 'enabled': True, 'trigger': {'type': 'cli', 'command': 'GO'},
           'actions': [{'type': 'sysop_msg', 'on': 'hallo'}], 'source': 'local'}
    out.update(kw)
    return out


def beacon_rule(rid='b', port=0, **kw):
    return rule(rid, actions=[{'type': 'beacon', 'beacon_id': f'{port}:MD1ABC>BEACON'}], **kw)


class Base(unittest.TestCase):
    def make(self, stored=(), running=()):
        self.cfg = FakeCfg(stored)
        self.sec = FakeSecurity()
        self.man = FakeManager(running)
        return RuleApi(get_manager=lambda: self.man, cfg=self.cfg, security=self.sec)

    def ids(self):
        return [r['id'] for r in self.cfg.raw['rules']]


class ReadTest(Base):
    def test_list_with_builtin_and_plain_data(self):
        builtin = rule('gpio_alarm_sysop_alarm_17', builtin=True,
                       actions=[{'type': 'gpio_follow', 'pin': 17}], trigger={'type': 'alarm', 'alarm': 'sysop'})
        api = self.make([rule('a'), beacon_rule('b', imported=True, enabled=False)], running=[builtin])
        rows = api.list_rules()
        self.assertEqual([(r['id'], r['enabled'], r['imported'], r['builtin'], r['radio']) for r in rows],
                         [('a', True, False, False, False), ('b', False, True, False, True),
                          ('gpio_alarm_sysop_alarm_17', True, False, True, False)])
        json.dumps(rows)                                    # plain data: the web can send it as it is
        self.assertEqual(api.rejected(), [{'id': 'bad', 'reason': 'unknown field'}])
        self.assertEqual(api.get_rule('a')['name'], 'Regel')
        self.assertIsNone(api.get_rule('x'))

    def test_without_core(self):
        api = RuleApi(get_manager=lambda: None, cfg=FakeCfg([rule('a')]), security=FakeSecurity())
        self.assertEqual([r['id'] for r in api.list_rules()], ['a'])
        self.assertEqual(api.rejected(), [])

    def test_check(self):
        api = self.make()
        self.assertEqual(api.check(rule()), {'ok': True, 'errors': [], 'warnings': []})
        bad = api.check(rule(trigger={'type': 'time', 'at': '25:00'}))
        self.assertFalse(bad['ok'])
        self.assertTrue(api.check(beacon_rule(port=7))['errors'])                 # port not here
        warn = api.check(beacon_rule(brake={'min_interval_s': 30, 'max_per_hour': 6}))
        self.assertTrue(warn['ok'] and warn['warnings'])
        self.assertFalse(api.check('x')['ok'])

    def test_templates_are_valid(self):
        api = self.make()
        for kind in ('gpio_level', 'gpio_edge', 'alarm', 'window', 'time', 'sensor', 'cli', 'mqtt', 'dx_mode'):
            tpl = dict(api.new_template(kind), id='t1')
            with self.subTest(kind=kind):
                self.assertEqual(api.check(tpl)['errors'], [])
                self.assertFalse(tpl['enabled'])


class WriteTest(Base):
    def test_add_update_delete(self):
        api = self.make([rule('a')])
        self.assertEqual(api.add(rule('b'), 'GUI'), {'ok': True, 'reason': '', 'rule_id': 'b'})
        self.assertEqual(self.ids(), ['a', 'b'])
        self.assertEqual(api.update('b', rule('b', name='Neu'), 'GUI')['ok'], True)
        self.assertEqual(api.get_rule('b')['name'], 'Neu')
        self.assertTrue(api.delete('a', 'GUI')['ok'])
        self.assertEqual(self.ids(), ['b'])
        self.assertEqual(self.cfg.saves, 3)
        self.assertEqual(self.man.reloads, 3)
        self.assertEqual([e[1:] for e in self.sec.entries],
                         [('rule_set', 'GUI', 'b'), ('rule_set', 'GUI', 'b'), ('rule_del', 'GUI', 'a')])

    def test_every_write_is_checked(self):
        api = self.make([rule('a')])
        bad = rule('b', trigger={'type': 'time', 'at': 'x'})
        res = api.add(bad, 'GUI')
        self.assertFalse(res['ok'])
        self.assertIn('trigger', res['reason'])
        self.assertFalse(api.update('a', dict(rule('a'), actions=[]), 'GUI')['ok'])
        self.assertEqual(self.ids(), ['a'])
        self.assertEqual((self.cfg.saves, self.sec.entries), (0, []))           # counter check: nothing written

    def test_refusals(self):
        api = self.make([rule('a')])
        self.assertEqual(api.add(rule('a'))['reason'], 'id exists')
        self.assertEqual(api.update('x', rule('x'))['reason'], 'not found')
        self.assertEqual(api.update('a', rule('b'))['reason'], 'the id cannot change (delete and add)')
        self.assertEqual(api.delete('x')['reason'], 'not found')
        for call in (lambda: api.add(rule('gpio_alarm_dx_alarm_4')), lambda: api.delete('gpio_alarm_dx_alarm_4'),
                     lambda: api.switch_on('gpio_alarm_dx_alarm_4'), lambda: api.switch_off('gpio_alarm_dx_alarm_4')):
            self.assertEqual(call()['reason'], 'builtin')

    def test_too_many(self):
        api = self.make([rule(f'r{i}') for i in range(rs.RULES_MAX)])
        self.assertIn('too many', api.add(rule('x'))['reason'])

    def test_switch_off_and_on(self):
        api = self.make([rule('a')])
        self.assertTrue(api.switch_off('a', 'GUI')['ok'])
        self.assertFalse(api.get_rule('a')['enabled'])
        self.assertTrue(api.switch_on('a', 'GUI')['ok'])
        self.assertTrue(api.get_rule('a')['enabled'])
        self.assertEqual([e[1] for e in self.sec.entries], ['rule_set', 'rule_on'])

    def test_store_failure(self):
        api = self.make([rule('a')])

        def boom():
            raise OSError('disk full')
        self.cfg.save_MAIN_CFG_to_file = boom
        with self.assertLogs(level='ERROR'):
            res = api.add(rule('b'), 'GUI')
        self.assertEqual(res['reason'], 'not stored, see the log')
        self.assertEqual(self.sec.entries, [])
        self.assertEqual(self.ids(), ['a'])                 # memory as on disk again


class ImportedTest(Base):
    """ Security SOLL-1: an imported rule is switched on only after the editor showed what it does """

    def test_confirm_needed(self):
        api = self.make([beacon_rule('b', imported=True, enabled=False, mqtt_radio_ok=False)])
        self.assertEqual(api.switch_on('b', 'GUI')['reason'], 'confirm needed')
        self.assertEqual(self.sec.entries, [])
        info = api.confirm_info('b')
        self.assertTrue(info['needed'])
        self.assertEqual((info['trigger']['type'], info['source'], info['ports'], info['radio']),
                         ('cli', 'local', [0], ['beacon']))
        self.assertEqual(info['targets'], ['beacon: 0:MD1ABC>BEACON'])
        self.assertEqual(info['brake'], {'min_interval_s': 600, 'max_per_hour': 6})
        json.dumps(info)
        self.assertTrue(api.switch_on('b', 'GUI', confirmed=True)['ok'])
        stored = api.get_rule('b')
        self.assertTrue(stored['enabled'])
        self.assertNotIn('imported', stored)

    def test_update_keeps_it_imported(self):
        api = self.make([rule('a', imported=True, enabled=False)])
        self.assertTrue(api.update('a', rule('a', enabled=True, name='x'), 'GUI')['ok'])
        stored = api.get_rule('a')
        self.assertEqual((stored['imported'], stored['enabled']), (True, False))

    def test_own_rule_needs_no_confirm(self):
        api = self.make([rule('a', enabled=False)])
        self.assertFalse(api.confirm_info('a')['needed'])
        self.assertFalse(api.confirm_info('x')['found'])


class FieldsTest(unittest.TestCase):
    """ forms of the editor (SCHEDULER>PLAN-AUTOMATION-14): stable keys = the stored schema """
    TYPES = {'int', 'float', 'str', 'bool', 'hhmm', 'days', 'choice', 'ports', 'pin', 'call', 'text'}

    def test_keys_equal_the_schema(self):
        tables = {'trigger': rs._PART_FIELDS, 'condition': rs._COND_FIELDS, 'action': rs._ACTION_FIELDS}
        kinds = rule_api.kinds()
        self.assertEqual(set(kinds['condition']), set(rule_api.CONDITIONS))
        self.assertEqual(set(kinds['action']), set(rs._ACTION_FIELDS) - {'gpio_follow'})
        self.assertEqual(set(kinds['trigger']), set(rs._PART_FIELDS))
        for part, names in kinds.items():
            for kind in names:
                with self.subTest(part=part, kind=kind):
                    got = rule_api.fields(kind, part)
                    self.assertEqual({f['key'] for f in got}, set(tables[part][kind]))
                    self.assertTrue(all(f['typ'] in self.TYPES for f in got))
                    self.assertTrue(all(f['choices'] for f in got if f['typ'] == 'choice'))

    def test_required_defaults_give_a_valid_rule(self):
        api = RuleApi(get_manager=lambda: None, cfg=FakeCfg(), security=FakeSecurity())
        fill = {'str': 'x', 'call': 'MD1ABC', 'pin': 17}
        for kind in rule_api.kinds()['action']:
            act = {'type': kind}
            for f in rule_api.fields(kind, 'action'):
                if f['required']:
                    act[f['key']] = f['default'] if f['default'] is not None else fill[f['typ']]
            if kind == 'beacon':
                act['beacon_id'] = '0:MD1ABC>BEACON'
            with self.subTest(kind=kind):
                self.assertEqual(api.check(rule('t', actions=[act]))['errors'], [])

    def test_unknown_and_copy(self):
        self.assertEqual(rule_api.fields('nope'), [])
        got = rule_api.fields('time')
        got[0]['key'] = 'changed'
        self.assertEqual(rule_api.fields('time')[0]['key'], 'at')

    def test_describe(self):
        r = beacon_rule('b', trigger={'type': 'time', 'at': '08:00'})
        r['actions'].append({'type': 'sysop_msg', 'on': 'x'})
        self.assertEqual(rule_api.describe(r, 'de'), 'Uhrzeit 08:00 -> Bake, Sysop-Meldung')
        self.assertEqual(rule_api.describe(r, 'en'), 'time 08:00 -> beacon, sysop message')
        w = rule('w', trigger={'type': 'window', 'from': '22:00', 'to': '06:00'})
        self.assertEqual(rule_api.describe(w, 'en'), 'time window 22:00-06:00 -> sysop message')
        self.assertEqual(rule_api.describe(None), '')


class FireCliTest(Base):
    def test_sysop_only(self):
        api = self.make(running=[rule('a')])
        self.assertEqual(api.fire_cli('GO', lambda: False)['reason'], 'no sysop right')
        self.assertEqual(api.fire_cli('GO', None)['reason'], 'no sysop right')

        def broken():
            raise RuntimeError('db gone')
        with self.assertLogs(level='ERROR'):
            self.assertEqual(api.fire_cli('GO', broken)['reason'], 'no sysop right')        # fail closed
        self.assertEqual(self.man.engine._events, [])

    def test_fires_and_runs(self):
        seen = []
        api = self.make(running=[rule('a'), rule('b', trigger={'type': 'cli', 'command': 'OTHER'}),
                                 rule('c', enabled=False)])
        self.man.engine.executors['sysop_msg'] = lambda act, ev, r: seen.append((r['id'], ev))
        res = api.fire_cli('go', lambda: True)
        self.assertEqual(res, {'ok': True, 'reason': '', 'rules': ['a']})
        self.man.engine.tick()
        self.assertEqual(seen, [('a', 'on')])

    def test_unknown_and_bad_command(self):
        api = self.make(running=[rule('a')])
        self.assertEqual(api.fire_cli('NOPE', lambda: True)['reason'], 'no switched-on rule with this command')
        self.assertIn('letters', api.fire_cli('a b', lambda: True)['reason'])
        no_core = RuleApi(get_manager=lambda: None, cfg=FakeCfg(), security=FakeSecurity())
        self.assertEqual(no_core.fire_cli('GO', lambda: True)['reason'], 'no rule core')

    def test_radio_keeps_the_brake(self):
        sent = []
        api = self.make(running=[beacon_rule('b')])
        self.man.engine.executors['beacon'] = lambda act, ev, r: sent.append(ev)
        for _ in range(3):
            api.fire_cli('GO', lambda: True)
            self.man.engine.tick()
            self.man.engine.tick()
        self.assertEqual(sent, ['on'])                       # 600 s minimum interval of the send brake


class WebW2Test(Base):
    """ System-Web (sketch SKIZZE_RULE_API_WEB, W2): fingerprint in the list, switch only the rule the page
    showed; the list and the short text never carry action texts, targets or beacon keys """

    def test_fingerprint_in_list(self):
        api = self.make([rule('a')])
        fp = api.list_rules()[0]['fp']
        self.assertEqual(len(fp), 16)
        self.assertEqual(fp, rule_api.fingerprint(rule('a')))
        self.assertEqual(rule_api.fingerprint(rule('a', enabled=False)), fp)     # on/off is not content
        self.assertNotEqual(rule_api.fingerprint(rule('a', name='x')), fp)
        self.assertEqual(rule_api.fingerprint(None), '')

    def test_switch_with_expect(self):
        api = self.make([rule('a')])
        fp = api.list_rules()[0]['fp']
        self.assertTrue(api.switch_off('a', 'WEB MD1ABC', expect=fp)['ok'])
        self.assertTrue(api.switch_on('a', 'WEB MD1ABC', expect=fp)['ok'])       # same content, other state
        self.assertEqual([e[1:3] for e in self.sec.entries], [('rule_set', 'WEB MD1ABC'), ('rule_on', 'WEB MD1ABC')])

    def test_changed_meanwhile_is_refused(self):
        api = self.make([rule('a')])
        fp = api.list_rules()[0]['fp']
        self.assertTrue(api.update('a', rule('a', actions=[{'type': 'sysop_msg', 'on': 'neu'}]), 'GUI')['ok'])
        saves, audits = self.cfg.saves, len(self.sec.entries)
        for call in (lambda: api.switch_off('a', 'WEB MD1ABC', expect=fp),
                     lambda: api.switch_on('a', 'WEB MD1ABC', expect=fp)):
            self.assertEqual(call()['reason'], 'changed meanwhile')
        self.assertEqual((self.cfg.saves, len(self.sec.entries)), (saves, audits))   # nothing written
        self.assertTrue(api.get_rule('a')['enabled'])
        self.assertTrue(api.switch_off('a', 'GUI')['ok'])                          # counter check: GUI, no expect

    def test_imported_still_needs_confirm(self):
        api = self.make([rule('i', imported=True, enabled=False)])
        fp = api.list_rules()[0]['fp']
        self.assertEqual(api.switch_on('i', 'WEB MD1ABC', expect=fp)['reason'], 'confirm needed')

    def test_list_and_describe_carry_no_action_texts(self):
        secret = [rule('s', name='Tür', actions=[
            {'type': 'sysop_msg', 'on': 'GEHEIM1', 'off': 'GEHEIM2'},
            {'type': 'var', 'name': 'tv', 'on': 'GEHEIM3'},
            {'type': 'beacon', 'beacon_id': '0:MD1QQQ>GEHEIM4'},
            {'type': 'aprs_beacon', 'from_call': 'MD2QQQ'},
            {'type': 'automail', 'subject': 'GEHEIM5'},
            {'type': 'text_variant', 'call': 'MD3QQQ', 'variant': 'geheim6'}])]
        api = self.make(secret)
        shown = json.dumps(api.list_rules(), ensure_ascii=False) + rule_api.describe(secret[0], 'de') + rule_api.describe(secret[0], 'en')
        for word in ('GEHEIM', 'geheim', 'MD1QQQ', 'MD2QQQ', 'MD3QQQ'):
            self.assertNotIn(word, shown)
        self.assertIn('Tür', shown)                                    # counter check: the name is shown

    def test_read_while_the_core_reloads(self):
        import threading
        api = self.make([rule('a'), rule('b')], running=[rule('a'), rule('b')])
        stop, errors = threading.Event(), []

        def reloader():
            sets = ([rule('a'), rule('b')], [rule('b')], [rule('a', name='x')])
            i = 0
            while not stop.is_set():
                self.man.engine.set_rules(sets[i % 3])
                self.man.engine.tick()
                i += 1
        t = threading.Thread(target=reloader)
        t.start()
        try:
            for _ in range(300):
                try:
                    rows = api.list_rules()
                    [rule_api.describe(api.get_rule(r['id'])) for r in rows]
                    api.rejected()
                except Exception as ex:             # collected: the test shows every kind of failure
                    errors.append(repr(ex))
        finally:
            stop.set()
            t.join(5)
        self.assertEqual(errors, [])


class RejectedInListTest(Base):
    """ review of the rule editor (R42): a stored rule the core refused is listed once, with the reason """

    def test_port_gone(self):
        api = self.make([rule('a'), beacon_rule('p', port=7)])
        self.man.rejected_rules = [('p', 'action 1: port 7 does not exist here')]
        rows = {r['id']: r for r in api.list_rules()}
        self.assertEqual(len(api.list_rules()), 2)
        self.assertEqual(rows['p']['rejected'], 'action 1: port 7 does not exist here')
        self.assertEqual(rows['a']['rejected'], '')                     # counter check

    def test_without_core_the_same_checks(self):
        cfg = FakeCfg([beacon_rule('p', port=7)])
        api = RuleApi(get_manager=lambda: None, cfg=cfg, security=FakeSecurity())
        self.assertIn('port 7 does not exist here', api.list_rules()[0]['rejected'])
        cfg.ports[7] = {}
        self.assertEqual(api.list_rules()[0]['rejected'], '')

    def test_a_fixed_rule_is_listed_fine(self):
        api = self.make([beacon_rule('p', port=7)])
        self.man.rejected_rules = []
        self.assertIn('port 7', api.list_rules()[0]['rejected'])        # core not reloaded yet: own check
        self.assertTrue(api.update('p', beacon_rule('p', port=0), 'GUI')['ok'])
        self.assertEqual(api.list_rules()[0]['rejected'], '')


class DescribeHideCommandTest(unittest.TestCase):
    """ decision Koordination 22.12.: the System-Web role viewer does not see the RULE FIRE words """

    def test_cli_command_hidden(self):
        r = rule('a')
        r['trigger'] = {'type': 'cli', 'command': 'DOOR'}
        self.assertIn('DOOR', rule_api.describe(r, 'de'))                         # counter check: shown by default
        for lang in ('de', 'en'):
            text = rule_api.describe(r, lang, hide_command=True)
            self.assertNotIn('DOOR', text)
            self.assertTrue(text.startswith('CLI ->'), text)

    def test_other_triggers_unchanged(self):
        r = rule('a')
        r['trigger'] = {'type': 'time', 'at': '08:00'}
        self.assertEqual(rule_api.describe(r, 'de', hide_command=True), rule_api.describe(r, 'de'))


if __name__ == '__main__':
    unittest.main()
