""" KOORDINATION>CORE-181 (TESTBBS>KOORDINATION-149): cfg.patch paths name the int keys of port_cfgs - '0.parm_T2'
is port 0, never a new str key '0' beside the port ids """
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  import order of PoPT
from cfg import cfg_mirror
from core.ui_port import wire
from core.ui_port.cfg_port import PatchError, apply_patch

PORTS = {0: {'parm_PortTyp': 'AXIP', 'parm_PortName': 'P0', 'parm_T2': 2800, 'parm_StationCalls': ['MD1ABC']},
         1: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'P1', 'parm_T2': 1500, 'parm_StationCalls': []}}


class TestIntKeys(unittest.TestCase):
    def test_digit_part_names_the_int_key(self):
        out = apply_patch(PORTS, {'0.parm_T2': 3000, '1.parm_PortName': 'P1b'})
        self.assertEqual(set(out), {0, 1})
        self.assertEqual((out[0]['parm_T2'], out[1]['parm_PortName']), (3000, 'P1b'))
        self.assertEqual(PORTS[0]['parm_T2'], 2800)                 # the stored area is not touched

    def test_whole_record_replaced_under_its_int_key(self):
        rec = dict(PORTS[1], parm_T2=1700)
        out = apply_patch(PORTS, {'1': rec})
        self.assertEqual(set(out), {0, 1})
        self.assertEqual(out[1]['parm_T2'], 1700)

    def test_new_digit_key_in_an_int_dict_is_int(self):
        out = apply_patch(PORTS, {'5': {'parm_PortTyp': 'AXIP'}})
        self.assertIn(5, out)
        self.assertNotIn('5', out)

    def test_unknown_port_below(self):
        with self.assertRaises(PatchError) as cm:
            apply_patch(PORTS, {'7.parm_T2': 1})
        self.assertIn('is not there', str(cm.exception))

    def test_str_keyed_dicts_unchanged(self):
        area = {'gui': {'max_gui': 3}, '10': {'x': 1}}
        out = apply_patch(area, {'gui.max_gui': 2, '10.x': 2, '11': 'new'})
        self.assertEqual(out, {'gui': {'max_gui': 2}, '10': {'x': 2}, '11': 'new'})

    def test_lists_unchanged(self):
        out = apply_patch({'0': {'parm_StationCalls': ['MD1ABC', 'MD2ABC']}}, {'0.parm_StationCalls.1': 'MD3ABC'})
        self.assertEqual(out['0']['parm_StationCalls'], ['MD1ABC', 'MD3ABC'])

    def test_only_ascii_digits(self):
        """ SECURITY>CORE-143 KANN: '²' or '٣' are no index - a PatchError or a str key, never port 3 """
        out = apply_patch(PORTS, {'\u0663': {'parm_PortTyp': 'AXIP'}})
        self.assertNotIn(3, out)
        for path in ('\u00b2.parm_T2', '\u0663.parm_T2'):
            with self.assertRaises(PatchError):
                apply_patch(PORTS, {path: 1})
        with self.assertRaises(PatchError):
            apply_patch({'a': [1, 2]}, {'a.\u00b9': 5})

    def test_bool_keys_are_no_int_keys(self):
        out = apply_patch({True: 1, 'a': 2}, {'1': 3})
        self.assertEqual(out, {True: 1, 'a': 2, '1': 3})

    def test_patched_ports_pass_the_record_check(self):
        """ before CORE-181 the patch could not reach a port; cfg.set's record check takes the result """
        cfg = SimpleNamespace(get_CFG_by_key=lambda area: PORTS, get_default_CFG_by_key=lambda area: None)
        out = apply_patch(PORTS, {'0.parm_T2': 3000})
        self.assertEqual(cfg_mirror._check_records(cfg, 'port_cfgs', out), '')

    def test_wire_keeps_int_keys_for_cfg_set(self):
        """ cfg.set over the wire: port_cfgs from cfg.get comes back with int keys (wire __int_keys__) """
        back = wire.loads(wire.dumps(PORTS))
        self.assertEqual(set(back), {0, 1})


if __name__ == '__main__':
    unittest.main()
