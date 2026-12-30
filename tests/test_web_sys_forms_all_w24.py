"""
PRIO 100 W2-4 (berichte/PLAN_P100_W2W3_R83.md, KOORDINATION 30.12. question 2): the settings forms of System-Web for
every config area of the schema, "only narrower" ended - through the REAL facade (cfg.get redacted for the net,
cfg.patch, net_admin's own rules), with a stand-in of DEV-Config's config only.

- an area other than web: a wider change (a limit up, a switch on) is written, only those paths, never a mark;
- a file or program field (ft_cfg.rx_dir, a path of the core's computer): the facade refuses it without the switch
  gui.remote_system (REMOTE_SYSTEM), nothing is written - System-Web is never wider than the remote GUI;
- a secret (mqtt_cfg.mqtt_pass) and a local switch (web.sys.sys_actions) are refused by the bridge before the
  facade; the GUI's own areas have no form;
- TestParity (KOORDINATION 30.12. on W2-4): what the forms may write against what net_admin lets the remote GUI
  write (origin 'net', admin, cfg.patch), field by field with several values each, gui.remote_system off and on:
  red as soon as a form field is free where net_admin refuses it (System-Web wider than the remote GUI);
- Gegenprobe: with the form rules of W2 (only 'web', only narrower) the wider save is refused
  (test_wider_change_of_another_area_is_written red); with every rule 'free' TestParity is red.
Calls MD<n>xxx, addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import copy
import json
import time
import unittest
from unittest import mock

from cfg.web_cfg import getNew_web_cfg
from core.ui_port import cfg_port, net_admin, secret_gate  # noqa: F401  cfg_port: the real cfg.get / cfg.patch
from test_cfg_patch_web_core158 import _Cfg
from test_web_sys_bridge_w2 import W2Env
from web import sys_forms


def _area_of(area):
    """ every path of the schema in area with a plain value of its type (a stand-in of the stored area) """
    from cfg import cfg_schema
    plain = {'bool': False, 'int': 1, 'float': 1.0, 'list': [], 'choice': None}
    out = {}
    for entry in cfg_schema.SCHEMA:
        parts = entry['path'].split('.')
        if parts[0] != area or '*' in parts:
            continue
        value = plain.get(entry['type'], 'x')
        if entry['type'] == 'choice' and entry['choices']:
            value = entry['choices'][0][0]
        if entry['type'] == 'int' and entry['range']:
            value = entry['range'][0]
        node = out
        for part in parts[1:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return out


class AllForms(W2Env):
    def setUp(self):
        super().setUp()
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)
        self.cfg = _Cfg({'web': getNew_web_cfg(), 'mh_cfg': _area_of('mh_cfg'), 'ft_cfg': _area_of('ft_cfg'),
                         'mqtt_cfg': _area_of('mqtt_cfg')})
        for p in (mock.patch.object(cfg_port, '_cfg', lambda: self.cfg),
                  mock.patch.object(net_admin, '_stored',
                                    lambda area: copy.deepcopy(self.cfg.areas.get(area, [0, {}])[1])),
                  mock.patch.object(net_admin, 'remote_system_on', lambda: False),
                  mock.patch.object(secret_gate, 'step_up_on', lambda: False)):
            p.start()
            self.addCleanup(p.stop)

    def form(self, sess, name):
        resp = self.bridge.form(self.req(sess, query='form=' + name))
        self.assertEqual(resp.status, 200, resp.body)
        return self.body(resp)

    def save(self, sess, name, changes, version):
        return self.bridge.form_save(self.call_req(sess, {'form': name, 'version': version, 'changes': changes}))

    def wait_version(self, area, version):
        for _ in range(200):
            if self.cfg.areas[area][0] >= version:
                return True
            time.sleep(0.01)
        return False

    def test_wider_change_of_another_area_is_written(self):
        sess = self.admin()
        data = self.form(sess, 'mh_cfg')
        fields = {f['path']: f for f in data['fields']}
        self.assertTrue(data['writable'])
        self.assertEqual(fields['mh_cfg.parm_new_call_alarm']['rule'], 'free')
        before = copy.deepcopy(self.cfg.areas['mh_cfg'][1])
        up = before['parm_mh_max_entries'] + 50
        resp = self.save(sess, 'mh_cfg', {'mh_cfg.parm_new_call_alarm': True, 'mh_cfg.parm_mh_max_entries': up},
                         data['version'])
        self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_version('mh_cfg', 2), self.cfg.areas['mh_cfg'])
        want = dict(before, parm_new_call_alarm=True, parm_mh_max_entries=up)
        self.assertEqual(self.cfg.areas['mh_cfg'][1], want)
        self.assertNotIn('***', json.dumps(self.cfg.areas['mh_cfg'][1]))

    def test_a_file_field_needs_the_remote_system_switch(self):
        # off: fixed in the form and refused before the facade; on: the facade's REMOTE_SYSTEM lets it through
        sess = self.admin()
        data = self.form(sess, 'ft_cfg')
        field = {f['path']: f for f in data['fields']}['ft_cfg.rx_dir']
        self.assertEqual((field['rule'], field['system']), ('fixed', True))
        resp = self.save(sess, 'ft_cfg', {'ft_cfg.rx_dir': '/tmp/md1abc-rx'}, data['version'])
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'rule'))
        time.sleep(0.05)
        self.assertEqual(self.cfg.areas['ft_cfg'][0], 1)
        with mock.patch.object(net_admin, 'remote_system_on', lambda: True):
            data = self.form(sess, 'ft_cfg')
            self.assertEqual({f['path']: f for f in data['fields']}['ft_cfg.rx_dir']['rule'], 'free')
            resp = self.save(sess, 'ft_cfg', {'ft_cfg.rx_dir': '/tmp/md1abc-rx'}, data['version'])
            self.assertEqual(resp.status, 200, resp.body)
            self.assertTrue(self.wait_version('ft_cfg', 2), self.cfg.areas['ft_cfg'])
        self.assertEqual(self.cfg.areas['ft_cfg'][1]['rx_dir'], '/tmp/md1abc-rx')

    def test_a_core_only_switch_is_fixed(self):
        sess = self.admin()
        data = self.form(sess, 'mqtt_cfg')
        self.assertEqual({f['path']: f for f in data['fields']}['mqtt_cfg.enabled']['rule'], 'fixed')
        resp = self.save(sess, 'mqtt_cfg', {'mqtt_cfg.enabled': True}, data['version'])
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'rule'))
        self.assertEqual(self.cfg.areas['mqtt_cfg'][0], 1)

    def test_secret_and_local_switch_refused_before_the_facade(self):
        sess = self.admin()
        data = self.form(sess, 'mqtt_cfg')
        fields = {f['path']: f for f in data['fields']}
        self.assertEqual(fields['mqtt_cfg.mqtt_pass']['rule'], 'fixed')
        resp = self.save(sess, 'mqtt_cfg', {'mqtt_cfg.mqtt_pass': 'MD1ABC-new'}, data['version'])
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'rule'))
        web = self.form(sess, 'web')
        resp = self.save(sess, 'web', {'web.sys.sys_actions': True}, web['version'])
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'rule'))
        self.assertEqual([self.cfg.areas[a][0] for a in ('mqtt_cfg', 'web')], [1, 1])

    def test_gui_areas_have_no_form(self):
        sess = self.admin()
        for name in sorted(sys_forms.GUI_AREAS):
            with self.subTest(name=name):
                self.assertEqual(self.bridge.form(self.req(sess, query='form=' + name)).status, 404)


def _candidates(entry, old):
    """ values of the field's type that differ from old: the probes of TestParity """
    kind, out = entry['type'], []
    if kind == 'bool':
        out = [True, False]
    elif entry['choices']:
        out = [c[0] for c in entry['choices']]
    elif kind in ('int', 'float'):
        low, high = entry['range'] or (0, 100)
        out = [high, low + 1 if kind == 'int' else low + 0.5, low]
    elif kind == 'list':
        out = [['MD1ABC'], [1], ['x'], ['192.0.2.7']]
    elif kind == 'path':
        out = ['/tmp/md1abc']
    elif kind == 'host':
        out = ['192.0.2.7']
    else:
        out = ['MD1ABC', 'JO40aa', '12:00', 'x']
    return [v for v in out if v != old]


class TestParity(unittest.TestCase):
    """ System-Web never wider than the remote GUI admin (KOORDINATION 30.12. on W2-4) """

    def probe(self, remote_system):
        from cfg import cfg_schema
        from core.ui_port.commands import COMMANDS
        wider, probes = [], 0
        with mock.patch.object(net_admin, 'remote_system_on', lambda: remote_system), \
                mock.patch.object(sys_forms, 'remote_system_on', lambda: remote_system):
            for name, (area, _group, _title, rules) in sys_forms.FORMS.items():
                stored = _area_of(area)
                with mock.patch.object(net_admin, '_stored', lambda a, s=stored: copy.deepcopy(s)):
                    for path, rule in rules.items():
                        if sys_forms.rule_now(rule) != 'free':
                            continue
                        entry = cfg_schema.find(path)
                        parts = path.split('.')[1:]
                        _found, old = sys_forms.get_path(stored, parts)
                        for value in _candidates(entry, old):
                            ok, norm, _err = cfg_schema.validate(path, value, 1)
                            if not ok or norm == old:
                                continue
                            probes += 1
                            args = {'area': area, 'changes': {'.'.join(parts): norm}, 'base_version': 1}
                            why = net_admin.refusal(COMMANDS['cfg.patch'], 'net', 'admin', args)
                            if why:
                                wider.append((path, norm, why[:50]))
        return wider, probes

    def test_never_wider_than_the_remote_gui(self):
        for remote_system in (False, True):
            with self.subTest(remote_system=remote_system):
                wider, probes = self.probe(remote_system)
                self.assertGreater(probes, 400)
                self.assertEqual(wider, [])

    def test_system_fields_follow_the_switch(self):
        rule = sys_forms.FORMS['ft_cfg'][3]['ft_cfg.rx_dir']
        self.assertEqual(rule, 'system')
        with mock.patch.object(sys_forms, 'remote_system_on', lambda: False):
            self.assertEqual(sys_forms.rule_now(rule), 'fixed')
        with mock.patch.object(sys_forms, 'remote_system_on', lambda: True):
            self.assertEqual(sys_forms.rule_now(rule), 'free')
        for path in ('mqtt_cfg.enabled', 'mqtt_cfg.commands', 'automation_rules_cfg.rules'):
            self.assertEqual(sys_forms.FORMS[path.split('.')[0]][3][path], 'fixed')

    def test_gegenprobe_all_free_is_wider(self):
        free = {name: (a, g, t, {p: 'free' for p in r}) for name, (a, g, t, r) in sys_forms.FORMS.items()}
        with mock.patch.object(sys_forms, 'FORMS', free):
            wider, _probes = self.probe(False)
        self.assertTrue({'mqtt_cfg.enabled', 'ft_cfg.rx_dir', 'automation_rules_cfg.rules'}
                        <= {path for path, _v, _w in wider})


class TestPage(unittest.TestCase):
    def test_free_input_only_for_a_value_of_its_type(self):
        # review W2-4 point 3/4: an untouched input of an unset or odd value must not send a change
        with open('web/static/sys/sys.js', encoding='utf-8') as f:
            js = f.read()
        shown = js[js.index('function freeShown'):js.index('function freeInput')]
        for part in ("f.value === null", "typeof f.value === 'boolean'", "typeof f.value === 'number'"):
            self.assertIn(part, shown)
        self.assertIn("f.rule === 'free' && freeShown(f)", js)
        self.assertNotIn('Von hier nur enger', js)


if __name__ == '__main__':
    unittest.main()
