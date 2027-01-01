"""
GCV-13 (KOORDINATION>CORE-272, DEV-Testwache): OK without a change on the port page sent cfg.patch port_cfgs.0
with the form's defaults (parm_baud 1200 -> 115200, parm_kiss_is_on True -> False). base_version, epoch and the
read before write (SECURITY-769) all held: they prove the client read the area, not that its values came from it.

cfg.patch takes expect {path: the value the client read there}: a path whose value at the core is another one
refuses the whole patch (Conflict, nothing written, an audit line without values). Old clients without expect
are unchanged; a value read masked ('***') is not compared.
"""
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import cfg_port
from core.ui_port.cfg_port import Conflict, PatchError, check_expect
from core.ui_port.jobs import JobFailed

PORTS = {0: {'parm_PortTyp': 'AXIP', 'parm_baud': 1200, 'parm_kiss_is_on': True, 'parm_T2': 2800,
             'parm_StationCalls': ('MD1ABC',), 'parm_axip': {'host': '***'}}}


class Store:
    def __init__(self):
        self.area = copy.deepcopy(PORTS)
        self.version = 4
        self.writes = []
        self.saves = 0

    def get_area(self, area):
        return self.version, copy.deepcopy(self.area)

    def set_area(self, area, value, base_version):
        self.writes.append(value)
        self.area, self.version = value, self.version + 1

    def request_save(self):
        self.saves += 1


class CheckExpect(unittest.TestCase):
    def test_same_values_pass(self):
        check_expect(PORTS, {'0.parm_T2': 3000, '0.parm_baud': 9600},
                     {'0.parm_T2': 2800, '0.parm_baud': 1200})

    def test_another_value_is_a_conflict(self):
        with self.assertRaises(Conflict) as cm:
            check_expect(PORTS, {'0.parm_baud': 115200}, {'0.parm_baud': 115200})     # the form's default
        self.assertIn('read the area again', str(cm.exception))

    def test_types_count(self):
        for wrong in (1, 'True', None):
            with self.subTest(wrong=wrong):
                with self.assertRaises(Conflict):
                    check_expect(PORTS, {'0.parm_kiss_is_on': False}, {'0.parm_kiss_is_on': wrong})
        with self.assertRaises(Conflict):
            check_expect(PORTS, {'0.parm_T2': 1}, {'0.parm_T2': 2800.0})

    def test_wire_forms_are_the_same_value(self):
        """ over JSON a tuple is a list and a dict key text: no false conflict """
        check_expect(PORTS, {'0.parm_StationCalls': ['MD2ABC']}, {'0.parm_StationCalls': ['MD1ABC']})
        check_expect({0: {'d': {1: 'a'}}}, {'0.d': {}}, {'0.d': {'1': 'a'}})

    def test_masked_read_not_compared(self):
        check_expect(PORTS, {'0.parm_axip': {'host': '***'}}, {'0.parm_axip': {'host': '***'}})

    def test_missing_path_is_a_conflict(self):
        with self.assertRaises(Conflict):
            check_expect(PORTS, {'0.parm_new': 1}, {'0.parm_new': 0})

    def test_without_expect_unchanged(self):
        check_expect(PORTS, {'0.parm_baud': 115200}, None)

    def test_malformed(self):
        for bad in ([], {'0.parm_T2': 1}, {f'p{i}': 1 for i in range(cfg_port.PATCH_MAX + 1)}):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(PatchError):
                    check_expect(PORTS, {'0.parm_baud': 1}, bad)


class Command(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.audits = []
        sec = SimpleNamespace(audit=lambda *a, **kw: self.audits.append((a, kw)))
        for p in (mock.patch.object(cfg_port, '_cfg', return_value=self.store),
                  mock.patch.object(cfg_port, '_check_epoch', lambda cfg, epoch: None),
                  mock.patch.object(cfg_port, '_check_read', lambda client, areas: None),
                  mock.patch.object(cfg_port, '_with_core_fields', lambda cfg, area, value: value),
                  mock.patch('core.security.get_security', return_value=sec)):
            p.start()
            self.addCleanup(p.stop)

    def patch(self, changes, expect):
        cfg_port._cfg_patch(None, 'port_cfgs', changes, 4, client='net3', expect=expect)

    def test_stale_form_refused_nothing_written(self):
        with self.assertRaisesRegex(JobFailed, '^Conflict: '):
            self.patch({'0.parm_baud': 115200, '0.parm_kiss_is_on': False},
                       {'0.parm_baud': 115200, '0.parm_kiss_is_on': False})
        self.assertEqual((self.store.writes, self.store.saves, self.store.area), ([], 0, PORTS))
        [(args, kw)] = [a for a in self.audits if a[0] == ('gui', 'cfg_conflict')]
        self.assertEqual((kw['area'], kw['paths']), ('port_cfgs', ['0.parm_baud', '0.parm_kiss_is_on']))
        self.assertNotIn('115200', repr(self.audits))               # paths only, never a value

    def test_read_form_written(self):
        self.patch({'0.parm_T2': 3000}, {'0.parm_T2': 2800})
        self.assertEqual(self.store.area[0]['parm_T2'], 3000)
        self.assertEqual(self.store.saves, 1)

    def test_old_client_without_expect_written(self):
        self.patch({'0.parm_T2': 3000}, None)
        self.assertEqual(self.store.area[0]['parm_T2'], 3000)

    def test_registered_arg_optional(self):
        from core.ui_port.commands import COMMANDS
        cmd = COMMANDS['cfg.patch']
        self.assertIs(cmd.fnc, cfg_port._cfg_patch)                 # the decorator sits on the command itself
        self.assertEqual(cmd.check_args({'area': 'port_cfgs', 'changes': {'0.parm_T2': 1}, 'base_version': 4},
                                        'local').get('expect'), None)
        got = cmd.check_args({'area': 'port_cfgs', 'changes': {'0.parm_T2': 1}, 'base_version': 4,
                              'expect': {'0.parm_T2': 2800}}, 'net')
        self.assertEqual(got['expect'], {'0.parm_T2': 2800})


if __name__ == '__main__':
    unittest.main()
