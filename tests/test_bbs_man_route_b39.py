"""
B39 (bbs_forward.md 3.27): the fixed route of the message center = the call / BBS rule of one partner. The pure
module (routes, set at exactly one partner, delete, bad arguments), the BBS methods (saved over apply_cfg, nothing
on an error, nothing for a delete without hits), the facade (argument limits, roles), and that the PN lookup takes
a set route over the H rule of an earlier partner. Fake BBS, no DB, no Tk. Invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)

import copy
import unittest
from unittest import mock

from bbs import bbs_man_route as mr
from core.ui_port import COMMANDS, QUERIES
from tests.test_bbs_pn_route import box, part

CFG = {'user': 'MD1BBS', 'fwd_bbs_cfg': {
    'MD2BBS': part(pn_fwd_call_out=['MD5XYZ'], pn_fwd_h_out=['DEU']),
    'MD3BBS': part(pn_fwd_bbs_out=['MD9BOX']),
    'MD4BBS': part(pn_fwd_alter_path=True)}}


class TestPure(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(mr.routes(CFG), [
            {'kind': 'bbs', 'value': 'MD9BOX', 'partner': 'MD3BBS', 'alt_path': False},
            {'kind': 'call', 'value': 'MD5XYZ', 'partner': 'MD2BBS', 'alt_path': False}])
        self.assertEqual(mr.routes({}), [])

    def test_set_moves_to_one_partner(self):
        before = copy.deepcopy(CFG)
        new, moved = mr.set_route(CFG, 'call', 'md5xyz-7', 'md3bbs')
        self.assertEqual(CFG, before)                                   # never in place
        self.assertEqual(moved, ['MD2BBS'])
        self.assertEqual(new['fwd_bbs_cfg']['MD3BBS']['pn_fwd_call_out'], ['MD5XYZ'])
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['pn_fwd_call_out'], [])
        again, moved = mr.set_route(new, 'call', 'MD5XYZ', 'MD3BBS')
        self.assertEqual((again, moved), (new, []))                     # twice: the same

    def test_delete(self):
        new, removed = mr.del_route(CFG, 'bbs', 'MD9BOX')
        self.assertEqual((removed, new['fwd_bbs_cfg']['MD3BBS']['pn_fwd_bbs_out']), (['MD3BBS'], []))
        self.assertEqual(mr.del_route(CFG, 'bbs', 'MD8BOX')[1], [])

    def test_bad_arguments(self):
        for kind, value, partner, what in (('x', 'MD5XYZ', 'MD2BBS', 'kind'), ('call', '', 'MD2BBS', 'value'),
                                           ('call', 'MD5XYZ MD6XYZ', 'MD2BBS', 'value'),
                                           ('call', 'MD5/XYZ', 'MD2BBS', 'value'), ('call', 'MD5XYZ', 'MD7BBS', 'partner')):
            with self.subTest(kind=kind, value=value, partner=partner):
                with self.assertRaises(mr.RouteError) as cm:
                    mr.set_route(CFG, kind, value, partner)
                self.assertEqual(str(cm.exception), what)


class TestBBS(unittest.TestCase):
    def setUp(self):
        from bbs import bbs_main
        self.cfg = mock.MagicMock(get_BBS_cfg=mock.Mock(side_effect=lambda: copy.deepcopy(CFG)))
        patch = mock.patch.object(bbs_main, 'POPT_CFG', self.cfg)
        patch.start()
        self.addCleanup(patch.stop)
        self.b = box()
        self.b.apply_cfg = mock.Mock(return_value=(True, [], False))

    def test_set_saves_over_apply_cfg(self):
        self.assertEqual(self.b.man_route_set('bbs', 'MD9BOX', 'MD2BBS'), (True, [], ['MD3BBS']))
        saved = self.b.apply_cfg.call_args[0][0]
        self.assertEqual(saved['fwd_bbs_cfg']['MD2BBS']['pn_fwd_bbs_out'], ['MD9BOX'])
        self.assertEqual(self.b.apply_cfg.call_args[1], {'way': 'bbs.man_route_set'})       # KOORDINATION>BBS-589
        self.b.man_route_del('bbs', 'MD9BOX')
        self.assertEqual(self.b.apply_cfg.call_args[1], {'way': 'bbs.man_route_del'})

    def test_unchanged_writes_nothing_and_changes_are_audited(self):
        """ SECURITY>BBS-131 KANN 1 (no write when already so); RECHTE>BBS-10 SOLL (audit per change) """
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self.assertEqual(self.b.man_route_set('call', 'MD5XYZ', 'MD2BBS'), (True, [], []))
            self.b.apply_cfg.assert_not_called()
            sec.audit.assert_not_called()
            self.b.man_route_set('call', 'MD5XYZ', 'MD3BBS')
            sec.audit.assert_called_once_with('bbs', 'bbs_man_route_set', kind='call', value='MD5XYZ',
                                              partner='MD3BBS', moved_from=['MD2BBS'])
            self.b.man_route_del('bbs', 'MD9BOX')
            sec.audit.assert_called_with('bbs', 'bbs_man_route_del', kind='bbs', value='MD9BOX',
                                         removed_from=['MD3BBS'])
        with mock.patch('core.security.get_security', side_effect=RuntimeError('off')), \
                self.assertLogs('BBS', 'WARNING'):
            self.assertTrue(self.b.man_route_del('bbs', 'MD9BOX')[0])       # the audit never breaks the change

    def test_errors_pass_through(self):
        self.b.apply_cfg.return_value = (False, [('fwd_bbs_cfg.MD2BBS.pn_fwd_bbs_out', 'bbs_err_pair', 'MD9BOX')], False)
        ok, errors, moved = self.b.man_route_set('bbs', 'MD9BOX', 'MD2BBS')
        self.assertEqual((ok, moved, len(errors)), (False, [], 1))

    def test_delete_without_hit_saves_nothing(self):
        self.assertEqual(self.b.man_route_del('call', 'MD8XYZ'), (True, [], []))
        self.b.apply_cfg.assert_not_called()
        self.assertEqual(self.b.man_route_del('call', 'MD5XYZ'), (True, [], ['MD2BBS']))

    def test_lookup_takes_the_set_route(self):
        """ the moved call rule wins over the H rule of the earlier partner (3.16 pass 1 before pass 2) """
        new, _moved = mr.set_route(CFG, 'call', 'MD5XYZ', 'MD3BBS')
        b = box(fwd_cfg=new['fwd_bbs_cfg'])
        m = {'mid': 7, 'receiver': 'MD5XYZ', 'recipient_bbs': 'MD8FAR.#TST.DEU.EU', 'recipient_bbs_call': 'MD8FAR',
             'bid_mid': 'A1_MD1BBS', 'bid': 'A1_MD1BBS'}
        with mock.patch.object(b, '_path_and_heard', return_value=[]):
            self.assertEqual(b._pn_lookup(m, (), None), 'MD3BBS')
        b = box(fwd_cfg=CFG['fwd_bbs_cfg'])
        with mock.patch.object(b, '_path_and_heard', return_value=[]):
            self.assertEqual(b._pn_lookup(m, (), None), 'MD2BBS')       # before: its own call rule


class TestFacade(unittest.TestCase):
    def test_registered(self):
        import bbs.bbs_ui_port_settings  # noqa: F401
        self.assertEqual(QUERIES['bbs.man_routes'].role, 'admin')
        for name in ('bbs.man_route_set', 'bbs.man_route_del'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)

    def test_limits(self):
        from bbs import bbs_ui_port_settings as port
        core = mock.Mock()
        core.get_bbs.return_value.man_route_set.side_effect = mr.RouteError('partner')
        with self.assertRaises(ValueError):
            port._man_route_set(core, 'h', 'MD5XYZ', 'MD2BBS')
        with self.assertRaises(ValueError):
            port._man_route_set(core, 'call', 'X' * 13, 'MD2BBS')
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(JobFailed):
            port._man_route_set(core, 'call', 'MD5XYZ', 'MD2BBS')
        core.get_bbs.return_value.man_route_del.return_value = (True, [], ['MD2BBS'])
        self.assertEqual(port._man_route_del(core, 'call', 'MD5XYZ'),
                         {'ok': True, 'errors': [], 'removed_from': ['MD2BBS']})


if __name__ == '__main__':
    unittest.main()
