"""
KOORDINATION>BBS-262 a/b: the pure models of the WP / NETX dialog (netx_model) and of the box dialog
'Exchange / reroute ...' (box_keys_model) over k1_form. K1: missing shows the old value, only a change is written,
a value only in its exact form; 'for all partners'. Every point with its counter test. Invented calls only.
"""
import copy
import unittest

from bbs.bbs_cfg_compat import NEW_KEYS
from gui.bbs_gui.bbs_settings import box_keys_model as bm
from gui.bbs_gui.bbs_settings import k1_form
from gui.bbs_gui.bbs_settings import netx_model as nm


class TestK1Form(unittest.TestCase):
    def test_valid_exact_form(self):
        self.assertTrue(k1_form.valid('netx', True))
        for value in (1, 'on', None):
            self.assertFalse(k1_form.valid('netx', value), value)
        self.assertTrue(k1_form.valid('wp_ask_gap_h', 168))
        for value in (0, 169, True, 6.0, '6'):
            self.assertFalse(k1_form.valid('wp_ask_gap_h', value), value)
        self.assertEqual(k1_form.bounds('netx_change_quiet_min'), (10, 240))
        self.assertEqual(k1_form.bounds('noroute_block_days'), (1, 365))

    def test_parse(self):
        self.assertEqual([k1_form.parse('noroute_block_days', t) for t in ('30', ' 7 ', 'x', '', '-1', '99999', 5)],
                         [30, 7, None, None, None, None, 5])
        self.assertIs(k1_form.parse('netx', True), True)          # no number key: as it is

    def test_apply_writes_only_changes(self):
        rec = {}
        self.assertEqual(k1_form.apply(rec, {'netx': False, 'netx_interval': 'weekly'}, nm.KEYS), [])
        self.assertEqual(rec, {})                                   # K1: still "older"
        self.assertEqual(k1_form.apply(rec, {'netx': True, 'netx_interval': 'x'}, nm.KEYS), ['netx'])
        self.assertEqual(rec, {'netx': True})
        rec = {'netx': 1}                                           # stored in a wrong form: read as False
        self.assertEqual(k1_form.apply(rec, {'netx': False}, nm.KEYS), [])          # no change: not written
        self.assertEqual(k1_form.apply(rec, {'netx': True}, nm.KEYS), ['netx'])
        self.assertIs(rec['netx'], True)


class TestNetxModel(unittest.TestCase):
    def test_keys_and_udb_shown_r83(self):
        self.assertIn('netx_udb', nm.KEYS)              # R83 A6: the kind udb is built
        self.assertIn('netx_udb', nm.NETX_SUB)
        self.assertEqual(set(nm.KEYS) <= set(NEW_KEYS), True)
        self.assertTrue(all(NEW_KEYS[k]['scope'] == 'partner' for k in nm.KEYS))

    def test_form_and_check(self):
        form = nm.form_from_entry({})
        self.assertEqual((form['netx'], form['netx_interval'], form['wp_ask_auto'], form['wp_ask_gap_h']),
                         (False, 'weekly', False, 6))
        self.assertEqual(nm.check_form(dict(form, wp_ask_gap_h=0)), [('wp_ask_gap_h', 'bbs_err_k1_range', '0')])
        self.assertEqual(nm.check_form(dict(form, netx_interval='daily')), [])         # R83 BBS-302: allowed
        self.assertEqual(nm.check_form(dict(form, netx_interval='hourly')),
                         [('netx_interval', 'bbs_err_k1_value', 'hourly')])
        self.assertEqual(nm.check_form(form), [])

    def test_sub_active(self):
        self.assertFalse(nm.netx_sub_active({'netx': False}))
        self.assertFalse(nm.netx_sub_active({'netx': 1}))
        self.assertTrue(nm.netx_sub_active({'netx': True}))

    def test_ask_all(self):
        cfg = {'fwd_bbs_cfg': {'MD2BBX': {}, 'MD3BBS': {'wp_ask_auto': True}, 'MD4BBS': {'wp_ask_auto': False}}}
        self.assertEqual(nm.ask_all(cfg, True), ['MD2BBX', 'MD4BBS'])
        self.assertTrue(all(e['wp_ask_auto'] is True for e in cfg['fwd_bbs_cfg'].values()))
        self.assertEqual(nm.ask_all(cfg, True), [])                 # again: nothing
        self.assertEqual(nm.ask_all(cfg, False), ['MD2BBX', 'MD3BBS', 'MD4BBS'])
        with self.assertRaises(TypeError):
            nm.ask_all(cfg, 1)
        self.assertEqual(nm.ask_all({}, True), [])


class TestBoxKeysModel(unittest.TestCase):
    def test_keys_are_the_box_keys_without_gui(self):
        self.assertEqual(set(bm.KEYS), {'wp_server', 'wp_ask', 'fwd_auto_reroute', 'noroute_reroute', 'noroute_block_days',
                                        'netx_change_update', 'netx_change_quiet_min', 'netx_tell_ip_links',
                                        'pn_auto_path_pn_only', 'pn_auto_path_days',        # PRIO 185 G
                                        'route_auto'})                                      # R83 A6
        self.assertTrue(all(NEW_KEYS[k]['scope'] == 'box' for k in bm.KEYS))
        self.assertEqual(bm.NUMBERS, ('noroute_block_days', 'pn_auto_path_days', 'netx_change_quiet_min'))

    def test_kept_config_shows_old_values(self):
        form = bm.form_from_cfg({})
        self.assertEqual(form, {'wp_server': False, 'wp_ask': False, 'fwd_auto_reroute': False, 'noroute_reroute': False,
                                'noroute_block_days': 30, 'netx_change_update': True, 'netx_change_quiet_min': 30,
                                'netx_tell_ip_links': False, 'pn_auto_path_pn_only': True, 'pn_auto_path_days': 90,
                                'route_auto': 0})                               # R83 A6

    def test_apply_and_errors(self):
        cfg = {'user': 'MD1BBS'}
        before = copy.deepcopy(cfg)
        form = bm.form_from_widgets(dict(bm.form_from_cfg(cfg), noroute_block_days='45', netx_change_quiet_min='5'))
        self.assertEqual(bm.check_form(form), [('netx_change_quiet_min', 'bbs_err_k1_range', '5')])
        form['netx_change_quiet_min'] = 30
        self.assertEqual(bm.check_form(form), [])
        self.assertEqual(bm.apply_form(cfg, form), ['noroute_block_days'])
        self.assertEqual(cfg, dict(before, noroute_block_days=45))
        self.assertEqual(bm.apply_form(cfg, dict(form, wp_server=True)), ['wp_server'])
        self.assertEqual(bm.form_from_widgets({'x': 1, 'noroute_block_days': 'abc'}), {'noroute_block_days': None})

    def test_texts(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS, _TR_BBS
        keys = [g for g, _k in bm.GROUPS] + [bm.label_key(k) for k in bm.KEYS] + [bm.tip_key(k) for k in bm.KEYS]
        keys += ['bbs_bk_btn', 'bbs_bk_tip', 'bbs_bk_title', 'bbs_err_k1_range', 'bbs_err_k1_value']
        keys += ['bbs_netx_grp_netx', 'bbs_netx_netx', 'bbs_netx_routes', 'bbs_netx_links', 'bbs_netx_monthly',
                 'bbs_netx_ask_auto', 'bbs_netx_ask_gap', 'bbs_netx_ask_all', 'bbs_netx_ask_all_done',
                 'bbs_netx_netx_help']
        from cfg.string_tab_netx_auto import STR_TABLE_NETX_AUTO     # R83 A6: full rows of stage 2
        for key in keys:
            with self.subTest(key=key):
                if key in STR_TABLE_NETX_AUTO:
                    self.assertEqual(len(STR_TABLE_NETX_AUTO[key]), 11)
                    continue
                self.assertEqual(len(STR_TABLE_BBS[key]), 11)
                self.assertIn(key, _TR_BBS)


if __name__ == '__main__':
    unittest.main()
