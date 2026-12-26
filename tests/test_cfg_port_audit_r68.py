import cli  # noqa: F401
"""
R68 L2 (KOORDINATION>CORE-131, AUDIT_EINSTELLUNGSSEITEN_RECHTE L2): cfg.set and cfg.set_many write one audit line
per changed area - service cfg, action area_set, area, changed top-level keys, by = who ran the command; never a
value. Against the real Main_CFG in a temporary data folder. Inventions only.
"""
import copy
import unittest
from unittest import mock

from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import cfg_port
from core.ui_port.actor import running
from core.ui_port.jobs import JobFailed

SECRET = 'pw-10093-invented'


class TestCfgSetAudit(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda *a, **k: None
        p = mock.patch.object(cfg_port, '_cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def area(self, name):
        version, value = self.cfg.get_area(name)
        return version, copy.deepcopy(value)

    def lines(self):
        return [(c.args, c.kwargs) for c in self.sec.audit.call_args_list]

    def a_dict_area(self):
        for name in ('glb_rights', 'beacon_tasks', 'notify', 'web', 'digi_cfg'):
            try:
                _v, value = self.area(name)
            except ValueError:
                continue
            if isinstance(value, dict) and value:
                return name
        self.skipTest('no dict area in this config')

    def changed(self, name):
        """ (version, value with one top-level key changed, that key) """
        version, value = self.area(name)
        key = sorted(k for k in value if isinstance(value[k], (str, int, bool)) and not isinstance(value[k], bool))
        key = key[0] if key else sorted(value)[0]
        old = value[key]
        value[key] = (old + 1) if isinstance(old, int) else (str(old) + 'x')
        return version, value, key

    def test_one_line_keys_no_values(self):
        name = self.a_dict_area()
        version, value, key = self.changed(name)
        with running('MD1ABC (admin)'):
            cfg_port._cfg_set(None, name, value, version)
        self.assertEqual(len(self.lines()), 1)
        args, kw = self.lines()[0]
        self.assertEqual(args, ('cfg', 'area_set'))
        self.assertEqual(kw['area'], name)
        self.assertEqual(kw['keys'], [key])
        self.assertEqual(kw['by'], 'MD1ABC (admin)')
        self.assertEqual(set(kw), {'by', 'area', 'keys'})          # never a value

    def test_value_never_in_the_line(self):
        name = self.a_dict_area()
        version, value, key = self.changed(name)
        if isinstance(value[key], str):
            value[key] = SECRET
        cfg_port._cfg_set(None, name, value, version)
        self.assertNotIn(SECRET, repr(self.lines()))

    def test_outside_a_command_is_system(self):
        name = self.a_dict_area()
        version, value, _key = self.changed(name)
        cfg_port._cfg_set(None, name, value, version)
        self.assertEqual(self.lines()[0][1]['by'], 'system')

    def test_same_value_no_line(self):
        name = self.a_dict_area()
        version, value = self.area(name)
        cfg_port._cfg_set(None, name, value, version)
        self.assertEqual(self.lines(), [])

    def test_stale_no_line(self):
        name = self.a_dict_area()
        version, value, _key = self.changed(name)
        with self.assertRaises(JobFailed):
            cfg_port._cfg_set(None, name, value, version + 7)
        self.assertEqual(self.lines(), [])

    def test_set_many_one_line_per_changed_area(self):
        name = self.a_dict_area()
        version, value, key = self.changed(name)
        names = [n for n in ('glb_rights', 'beacon_tasks', 'notify', 'web', 'digi_cfg') if n != name]
        other = None
        for n in names:
            try:
                other = (n,) + self.area(n)
                break
            except ValueError:
                continue
        items = [{'area': name, 'value': value, 'base_version': version}]
        if other is not None:
            items.append({'area': other[0], 'value': other[2], 'base_version': other[1]})   # unchanged
        with running('console'):
            cfg_port._cfg_set_many(None, items)
        self.assertEqual([(a, kw['area'], kw['keys'], kw['by']) for a, kw in self.lines()],
                         [(('cfg', 'area_set'), name, [key], 'console')])

    def test_set_many_stale_no_line(self):
        name = self.a_dict_area()
        version, value, _key = self.changed(name)
        with self.assertRaises(JobFailed):
            cfg_port._cfg_set_many(None, [{'area': name, 'value': value, 'base_version': version + 7}])
        self.assertEqual(self.lines(), [])

    def test_audit_error_never_stops_the_write(self):
        name = self.a_dict_area()
        version, value, key = self.changed(name)
        self.sec.audit.side_effect = RuntimeError('audit down')
        with self.assertLogs('PoPT', 'WARNING'):
            cfg_port._cfg_set(None, name, value, version)
        self.assertEqual(self.cfg.get_area(name)[1][key], value[key])


class TestChangedKeys(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(cfg_port._changed_keys({'a': 1, 'b': 2}, {'a': 1, 'b': 3, 'c': 0}), ['b', 'c'])
        self.assertEqual(cfg_port._changed_keys({'a': 1, 'x': 0}, {'a': 1}), ['x'])
        self.assertEqual(cfg_port._changed_keys({'a': None}, {}), ['a'])
        self.assertEqual(cfg_port._changed_keys([1], [2]), ['*'])
        self.assertEqual(cfg_port._changed_keys([1], [1]), [])

    def test_many_keys_cut(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            cfg_port._audit_area('x', {}, {f'k{i:02}': i for i in range(25)})
        keys = sec.audit.call_args.kwargs['keys']
        self.assertEqual(len(keys), cfg_port.AUDIT_KEYS_MAX + 1)
        self.assertEqual(keys[-1], '+5')

    def test_control_characters_out(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            cfg_port._audit_area('we\x1bb', {}, {'k\r\nX': 1})
        kw = sec.audit.call_args.kwargs
        self.assertNotIn('\x1b', kw['area'])
        self.assertFalse(any(c in kw['keys'][0] for c in '\r\n'))


if __name__ == '__main__':
    unittest.main()
