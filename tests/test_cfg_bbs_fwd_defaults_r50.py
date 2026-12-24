""" R50 (KOORDINATION>CONFIG-70, BBS-84): factory values of two forward partner keys.

- t_o_script = 5 minutes (wait of one connect script step, range 1..60), the same value the BBS check uses
- fwd_node_port = False (hand the partner port to the own node, off by default)
Old partner entries without the keys keep their behaviour: the readers fall back to the same values.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest

from cfg.default_config import getNew_BBS_FWD_cfg
from bbs import bbs_cfg_check as chk


class FactoryValues(unittest.TestCase):

    def test_t_o_script_is_five_minutes(self):
        cfg = getNew_BBS_FWD_cfg()
        self.assertIn('t_o_script', cfg)
        self.assertEqual(cfg['t_o_script'], 5)
        self.assertIs(type(cfg['t_o_script']), int)

    def test_t_o_script_matches_the_bbs_check(self):
        cfg = getNew_BBS_FWD_cfg()
        self.assertEqual(cfg['t_o_script'], chk.SCRIPT_STEP_DEFAULT)
        lo, hi = chk.SCRIPT_STEP_RANGE
        self.assertTrue(lo <= cfg['t_o_script'] <= hi)

    def test_fwd_node_port_off(self):
        cfg = getNew_BBS_FWD_cfg()
        self.assertIn('fwd_node_port', cfg)
        self.assertIs(cfg['fwd_node_port'], False)

    def test_factory_partner_passes_the_check_of_t_o_script(self):
        errors = []
        cfg = getNew_BBS_FWD_cfg()
        value, err = chk.check_int(cfg['t_o_script'], *chk.SCRIPT_STEP_RANGE)
        if err:
            errors.append(err)
        self.assertEqual(errors, [])
        self.assertEqual(value, 5)

    def test_counter_check_out_of_range_is_an_error(self):
        """ Gegenprobe: the range check really rejects a value outside 1..60 """
        _value, err = chk.check_int(61, *chk.SCRIPT_STEP_RANGE)
        self.assertTrue(err)

    def test_fresh_dict_each_call(self):
        a = getNew_BBS_FWD_cfg()
        a['t_o_script'] = 30
        a['fwd_node_port'] = True
        b = getNew_BBS_FWD_cfg()
        self.assertEqual(b['t_o_script'], 5)
        self.assertIs(b['fwd_node_port'], False)


class OldEntries(unittest.TestCase):

    def test_old_entry_without_t_o_script_waits_five_minutes(self):
        old = getNew_BBS_FWD_cfg()
        old.pop('t_o_script')
        self.assertEqual(chk.script_step_minutes(old.get('t_o_script')), 5)


if __name__ == '__main__':
    unittest.main()
