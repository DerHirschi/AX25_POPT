"""
PRIO 58d: bulletin partner groups (off by default, only confirmed groups, decision DEV-Koordination 22.12.).
A bulletin fitting several members of a confirmed group goes to the fastest one only; one that came from a
member goes to no member. Without a group or confirmation every matching partner gets it (flooding as before).
Calls invented (MD<n>xxx).
"""
import logging
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs import bbs_bl_group as blg
from bbs.bbs_main import BBS
from tests.log_assert import assert_no_logs

A, B, C, D = 'MD2BBS', 'MD3BBS', 'MD4BBS', 'MD5BBS'
NOW = 1_800_000_000.0


class TestPure(unittest.TestCase):

    def test_names(self):
        self.assertEqual(blg.norm_name(' nord '), 'NORD')
        for bad in ('', None, 'a b', 'X' * 17, 'ÄÖ', 7.5):
            self.assertEqual(blg.norm_name(bad), '', bad)

    def test_groups_need_confirmation_and_two_members(self):
        cfg = {A: {'fwd_bl_group': 'nord'}, B: {'fwd_bl_group': 'NORD'}, C: {'fwd_bl_group': 'sued'}, D: {}}
        self.assertEqual(blg.groups(cfg, {}), {})
        self.assertEqual(blg.groups(cfg, {'fwd_bl_groups_ok': ['nord', 'SUED']}), {'NORD': [A, B]})
        self.assertEqual(blg.groups(cfg, {'fwd_bl_groups_ok': 'NORD'}), {'NORD': [A, B]})
        self.assertEqual(blg.groups(cfg, {'fwd_bl_groups_ok': 5}), {})
        self.assertEqual(blg.groups({A: None, B: 'x'}, {'fwd_bl_groups_ok': ['NORD']}), {})

    def test_reduce_keeps_order_and_others(self):
        active = {'NORD': [B, C]}
        ret, notes = blg.reduce_targets([A, B, C, D], [], active, lambda cands: cands[-1])
        self.assertEqual(ret, [A, C, D])
        self.assertEqual(len(notes), 1)

    def test_one_member_fits(self):
        ret, notes = blg.reduce_targets([A, C], [], {'NORD': [B, C]}, lambda cands: self.fail('no choice'))
        self.assertEqual((ret, notes), ([A, C], []))

    def test_from_a_member_to_no_member(self):
        ret, notes = blg.reduce_targets([A, C], ['MD9XX', B], {'NORD': [B, C]}, lambda cands: cands[0])
        self.assertEqual(ret, [A])
        self.assertIn(B, notes[0])

    def test_no_group_no_change(self):
        self.assertEqual(blg.reduce_targets([A, B], [], {}, None), ([A, B], []))

    def test_check_groups(self):
        active = {'NORD': [A, B, C]}
        rows = [dict(src_call=A, dst_call=B, n_bl=3), dict(src_call=C, dst_call=A, n_bl=1),
                dict(src_call=A, dst_call=C, n_bl=0), dict(src_call='MD9XX', dst_call=C, n_bl=9),
                dict(src_call=B, dst_call=C, n_bl='x'), None]
        self.assertEqual(blg.check_groups(active, rows), [('NORD', C)])
        self.assertEqual(blg.check_groups(active, []), [])
        self.assertEqual(blg.check_groups({}, rows), [])


class TestBox(unittest.TestCase):
    """ through bbs_main._get_fwd_bbs_bl (rules, loop check) """

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = mock.patch('time.time', return_value=NOW)
        p.start()
        self.addCleanup(p.stop)

    def box(self, groups=None, ok=None):
        box = BBS.__new__(BBS)
        box._logTag = 't: '
        box._pms_cfg = {} if ok is None else {'fwd_bl_groups_ok': ok}
        groups = groups or {}
        box._fwd_cfg = {c: dict({'bl_dist_out': ['DEU']}, **({'fwd_bl_group': groups[c]} if c in groups else {}))
                        for c in (A, B, C, D)}
        box._global_block_list = lambda *_a: []
        box._path_and_heard = lambda msg: list(msg.get('path_calls', []))
        box.send_sysop_msg = mock.Mock()
        return box

    @staticmethod
    def speed(box, call, bps):
        box._st().session_end(call, started=NOW - 1010, now=NOW - 1000, rx=bps * 10)

    @staticmethod
    def route(box, path_calls=()):
        return box._get_fwd_bbs_bl(dict(mid=1, subject='t', receiver='ALLE', recipient_bbs='DEU',
                                         path_calls=list(path_calls)))

    def test_default_floods_all(self):
        box = self.box({B: 'NORD', C: 'NORD'})              # group set, but not confirmed
        self.assertEqual(self.route(box), [A, B, C, D])
        self.assertEqual(self.route(self.box()), [A, B, C, D])

    def test_confirmed_group_gets_one_fastest(self):
        box = self.box({B: 'NORD', C: 'NORD', D: 'NORD'}, ok=['NORD'])
        self.speed(box, B, 300)
        self.speed(box, C, 900)
        self.speed(box, D, 600)
        self.assertEqual(self.route(box), [A, C])
        box.send_sysop_msg.assert_not_called()

    def test_came_from_member_no_route_message(self):
        box = self.box({B: 'NORD', C: 'NORD'}, ok=['NORD'])
        self.assertEqual(self.route(box, path_calls=[B]), [A, D])
        box2 = self.box({A: 'G', B: 'G', C: 'G', D: 'G'}, ok=['G'])
        self.assertEqual(self.route(box2, path_calls=[A]), [])
        box2.send_sysop_msg.assert_not_called()              # it is no routing error

    def test_warnings_from_net_data(self):
        box = self.box({B: 'NORD', C: 'NORD'}, ok=['NORD'])
        db = mock.Mock()
        db.bbs_net_edges_since.return_value = [dict(src_call=B, dst_call=C, n_bl=2)]
        box._db = db
        box._net = mock.Mock()
        box._net_lock = threading.Lock()
        logging.disable(logging.NOTSET)
        with assert_no_logs(self, level='ERROR'):
            self.assertEqual(box.get_bl_group_warnings(now=NOW), [('NORD', B)])
        self.assertEqual(self.box().get_bl_group_warnings(now=NOW), [])


class TestRoutingModel(unittest.TestCase):
    """ PRIO 58d: field and confirm dialog in the routing tab model (gui/bbs_gui/bbs_settings/routing_model.py) """

    def cfg(self):
        return {'fwd_bbs_cfg': {'MD2BBS': {'fwd_bl_group': 'nord', 'bl_fwd': True},
                                'MD3BBS': {'fwd_bl_group': 'NORD'}, 'MD4BBS': {'fwd_bl_group': 'SUED'},
                                'MD5BBS': {}},
                'fwd_bl_groups_ok': ['SUED']}

    def test_form_and_collect(self):
        from gui.bbs_gui.bbs_settings import routing_model as rm
        cfg = self.cfg()
        self.assertEqual((rm.bl_group_from_cfg(cfg, 'MD5BBS'), rm.bl_group_from_cfg(cfg, 'md2bbs')), ('', 'nord'))
        self.assertNotIn('fwd_bl_group', rm.form_from_cfg(cfg, 'MD2BBS'))          # windows without the field
        new, errors = rm.collect(cfg, 'MD5BBS', {'fwd_bl_group': ' nord '})
        self.assertEqual((new['fwd_bbs_cfg']['MD5BBS']['fwd_bl_group'], errors), ('NORD', []))
        new, errors = rm.collect(cfg, 'MD2BBS', {'fwd_bl_group': 'NORD WEST'})
        self.assertEqual(errors, [('MD2BBS.fwd_bl_group', 'bbs_err_bl_group', 'NORD WEST')])
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['fwd_bl_group'], 'nord')        # old value kept
        new, errors = rm.collect(cfg, 'MD2BBS', {'fwd_bl_group': ''})
        self.assertEqual((new['fwd_bbs_cfg']['MD2BBS']['fwd_bl_group'], errors), ('', []))
        self.assertEqual(cfg, self.cfg())                                           # input not changed
        self.assertFalse(rm.field_states({'bl_fwd': False})['fwd_bl_group'])

    def test_overview_and_confirm(self):
        from gui.bbs_gui.bbs_settings import routing_model as rm
        cfg = self.cfg()
        self.assertEqual(rm.bl_groups(cfg), [
            dict(name='NORD', members=['MD2BBS', 'MD3BBS'], confirmed=False, active=False),
            dict(name='SUED', members=['MD4BBS'], confirmed=True, active=False)])
        new = rm.confirm_bl_groups(cfg, ['nord', 'SUED', 'x y', 'NORD'])
        self.assertEqual(new['fwd_bl_groups_ok'], ['NORD', 'SUED'])
        self.assertTrue(rm.bl_groups(new)[0]['active'])
        self.assertEqual(cfg['fwd_bl_groups_ok'], ['SUED'])

    def test_texts_all_languages(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        for key in ('bbs_lbl_fwd_bl_group', 'bbs_tip_fwd_bl_group', 'bbs_err_bl_group', 'bbs_bl_group_confirm_title',
                    'bbs_bl_group_confirm_text', 'bbs_bl_group_single', 'bbs_bl_group_warn_edge'):
            with self.subTest(key=key):
                row = STR_TABLE_BBS[key]
                self.assertEqual(len(row), 11)
                self.assertEqual(len(set(row[2:])), 9)                              # all translated
                self.assertEqual({t.count('{}') for t in row}, {row[0].count('{}')})


if __name__ == '__main__':
    unittest.main()
