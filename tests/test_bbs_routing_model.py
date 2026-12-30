""" BS4: Tk-free model of a forward partner's routing lists (gui/bbs_gui/bbs_settings/routing_model.py) and
    bbs_cfg_check.check_routing. TESTMATRIX_BBS_EINSTELLUNGEN 4.1-4.3 and 4.5. Invented calls (MD<n>xxx). """
import importlib.util
import os
import unittest

from bbs import bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_FWD_cfg, getNew_BBS_cfg
from cfg.string_tab_bbs import _DE_EN

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'routing_model', os.path.join(_HERE, 'gui', 'bbs_gui', 'bbs_settings', 'routing_model.py'))
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


def cfg_with(**partners):
    cfg = getNew_BBS_cfg()
    cfg['fwd_bbs_cfg'] = {}
    for call, extra in partners.items():
        entry = dict(getNew_BBS_FWD_cfg(), dest_call=call)
        entry.update(extra)
        cfg['fwd_bbs_cfg'][call] = entry
    return cfg


class TestForm(unittest.TestCase):

    def test_round_trip_keeps_everything_else(self):
        cfg = cfg_with(MD2BBS=dict(pn_fwd_h_out=['#HH', 'DEU'], bl_dist_out=['EU'], conn_script=[{'cmd': 'x'}],
                                   unknown_key='stays'))
        form = rm.form_from_cfg(cfg, 'md2bbs')
        self.assertEqual(form['pn_fwd_h_out'], '#HH\nDEU')
        self.assertEqual(form['bl_dist_not_out'], '')
        self.assertTrue(form['pn_fwd'])
        new, errors = rm.collect(cfg, 'MD2BBS', form)
        self.assertEqual(errors, [])
        self.assertEqual(new, cfg)
        self.assertIsNot(new, cfg)
        self.assertEqual(rm.routing_calls(cfg), ['MD2BBS'])

    def test_4_1_normalized(self):
        cfg = cfg_with(MD2BBS={})
        form = dict(rm.form_from_cfg(cfg, 'MD2BBS'),
                    pn_fwd_bbs_out='md3bbs, MD4BBS-2\nmd3bbs', bl_dist_out='eu  ww;EU', bl_top_not_out='',
                    pn_fwd_h_out='#saw.saa\nbay #SAW.SAA', pn_fwd=False)
        new, errors = rm.collect(cfg, 'MD2BBS', form)
        self.assertEqual(errors, [])
        entry = new['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual(entry['pn_fwd_bbs_out'], ['MD3BBS', 'MD4BBS'])
        self.assertEqual(entry['bl_dist_out'], ['EU', 'WW'])
        self.assertEqual(entry['bl_top_not_out'], [])                 # empty = all / nothing blocked
        self.assertEqual(entry['pn_fwd_h_out'], ['#SAW.SAA', 'BAY'])
        self.assertFalse(entry['pn_fwd'])

    def test_only_given_fields_change(self):
        cfg = cfg_with(MD2BBS=dict(bl_top_out=['PR']))
        new, errors = rm.collect(cfg, 'MD2BBS', {'pn_fwd_call_out': 'MD5ABC'})
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['bl_top_out'], ['PR'])
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['pn_fwd_call_out'], ['MD5ABC'])

    def test_unknown_partner(self):
        new, errors = rm.collect(cfg_with(MD2BBS={}), 'MD9BBS', {'pn_fwd': False})
        self.assertEqual(errors, [('MD9BBS.dest_call', 'bbs_err_partner_unknown', 'MD9BBS')])
        self.assertNotIn('MD9BBS', new['fwd_bbs_cfg'])


class TestRules(unittest.TestCase):

    def test_4_2_h_parts_without_continent(self):
        ok, bad = chk.check_h_list('#HH BAY #SAW.SAA DEU EU.X')
        self.assertEqual((ok, bad), (['#HH', 'BAY', '#SAW.SAA', 'DEU', 'EU.X'], []))
        self.assertEqual(chk.check_regio('#SAW.SAA')[1], 'bbs_err_regio_continent')     # the strict rule says no
        self.assertEqual(chk.check_h_list('#H-H TOOLONGPART .DEU #')[1], ['#H-H', 'TOOLONGPART', '.DEU', '#'])

    def test_bad_entry_field_error_old_value_kept(self):
        cfg = cfg_with(MD2BBS=dict(pn_fwd_call_out=['MD6OLD']))
        form = {'pn_fwd_call_out': 'MD5ABC NOCALL! X', 'bl_dist_out': 'EU', 'pn_fwd_h_out': '#H-H'}
        new, errors = rm.collect(cfg, 'MD2BBS', form)
        self.assertEqual(sorted(errors), [('MD2BBS.pn_fwd_call_out', 'bbs_err_list_entry', 'NOCALL!'),
                                  ('MD2BBS.pn_fwd_call_out', 'bbs_err_list_entry', 'X'),
                                  ('MD2BBS.pn_fwd_h_out', 'bbs_err_list_entry', '#H-H')])
        entry = new['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual(entry['pn_fwd_call_out'], ['MD6OLD'], 'a list with a bad entry is not taken half')
        self.assertEqual(entry['bl_dist_out'], ['EU'])

    def test_4_3_allowed_and_blocked_warns(self):
        cfg = cfg_with(MD2BBS=dict(pn_fwd_h_out=['DEU', '#HH'], pn_fwd_not_h_out=['deu'], bl_dist_out=['EU'],
                                   bl_dist_not_out=['WW']))
        self.assertEqual(rm.warnings(cfg, 'MD2BBS'), [('MD2BBS.pn_fwd_h_out', 'bbs_warn_route_both', 'DEU')])
        self.assertEqual(chk.check_routing({})[0:2], ([], []))

    def test_field_states(self):
        st = rm.field_states({'pn_fwd': False, 'bl_fwd': True})
        self.assertFalse(any(st[f] for f in rm.PN_LISTS + ('pn_prio', 'pn_fwd_auto_path')))
        self.assertTrue(all(st[f] for f in rm.BL_LISTS + ('pn_fwd', 'bl_fwd')))
        self.assertFalse(any(rm.field_states({'bl_fwd': False})[f] for f in rm.BL_LISTS))

    def test_balance_switch_58d(self):
        cfg = cfg_with(MD2BBS={})
        form = rm.form_from_cfg(cfg, 'MD2BBS')
        self.assertIs(form['fwd_balance_pn'], False)              # off by default
        new, errors = rm.collect(cfg, 'MD2BBS', dict(form, fwd_balance_pn=True))
        self.assertEqual((errors, new['fwd_bbs_cfg']['MD2BBS']['fwd_balance_pn']), ([], True))
        self.assertFalse(rm.field_states({'pn_fwd': False})['fwd_balance_pn'])
        self.assertIn('fwd_balance_pn', getNew_BBS_FWD_cfg())

    def test_texts(self):
        for key in set(rm.LIST_HINT.values()) | {'bbs_warn_route_both', 'bbs_err_list_entry',
                                                 'bbs_err_partner_unknown'}:
            self.assertIn(key, _DE_EN, key)
        self.assertEqual(set(rm.LIST_FIELDS), set(chk.ROUTING_LISTS))
        self.assertTrue(set(rm.FIELDS) <= set(getNew_BBS_FWD_cfg()))


class TestForwardUnchanged(unittest.TestCase):
    """ 4.5: what the model stores is what the forward reads (upper case lists, '#' kept) """

    def route(self, fwd_cfg, receiver='MD2XYZ', bbs='MD5BBS.#SAW.SAA.DEU.EU'):
        from bbs.bbs_main import BBS
        box = BBS.__new__(BBS)
        box._logTag = 't: '
        box._pms_cfg = {'pn_auto_path': 0}
        box._fwd_cfg = fwd_cfg
        return box._get_fwd_bbs_pn(dict(mid=1, path=[], receiver=receiver, recipient_bbs=bbs,
                                        recipient_bbs_call=bbs.split('.')[0]))

    def test_saved_lists_route_as_before(self):
        import logging
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        cfg = cfg_with(MD2BBS={}, MD3BBS={})
        typed = {'MD2BBS': dict(pn_fwd_h_out='deu', pn_fwd_not_h_out='#saw'),
                 'MD3BBS': dict(pn_fwd_h_out='#SAW', pn_fwd_not_call_out='md4abc')}
        for call, form in typed.items():
            cfg, errors = rm.collect(cfg, call, form)
            self.assertEqual(errors, [])
        fwd = cfg['fwd_bbs_cfg']
        self.assertEqual(self.route(fwd), 'MD3BBS', '#SAW blocked at MD2BBS, routed by #SAW at MD3BBS')
        self.assertEqual(self.route(fwd, receiver='MD4ABC'), '', 'call blocked at MD3BBS, SAW at MD2BBS')
        hand = {'MD2BBS': dict(fwd['MD2BBS'], pn_fwd_h_out=['DEU'], pn_fwd_not_h_out=['#SAW']),
                'MD3BBS': dict(fwd['MD3BBS'], pn_fwd_h_out=['#SAW'], pn_fwd_not_call_out=['MD4ABC'])}
        self.assertEqual(self.route(hand), self.route(fwd))


class TestNoTk(unittest.TestCase):
    def test_no_tk_import(self):
        self.assertNotIn('tkinter', getattr(rm, '__dict__', {}))
        src = open(os.path.join(_HERE, 'gui', 'bbs_gui', 'bbs_settings', 'routing_model.py'), encoding='utf-8').read()
        self.assertNotIn('import tkinter', src)
        self.assertNotIn('from gui', src)


if __name__ == '__main__':
    unittest.main()
