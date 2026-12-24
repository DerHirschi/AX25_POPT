"""PRIO 54 (R52, user wish): 'sysop_msg_to' = CALL@BBS sends every sysop note also as a normal PN with forward to a
sysop elsewhere; '' = off (default). No loop: no copy to the own box, none of a note about a copy (its BID), none
while a copy is being queued (NO ROUTE), none when the CC table covers the address, at most 30 per hour.
Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_cfg_check as chk
from bbs import bbs_main
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg
from gui.bbs_gui.bbs_settings import general_model as gm


def box(copy_to='MD2XYZ@MD2BBS.#BY.DEU.EU', **pms):
    b = object.__new__(BBS)
    b._logTag = 'T: '
    b._pms_cfg = dict(user='MD1BBS', sysop='MD1ABC', sysop_msg_to=copy_to, **pms)
    b._own_bbs_address = 'MD1BBS.#BY.DEU.EU'
    b._port_handler = mock.Mock()
    mids = iter(range(10, 1000))
    b.new_msg = mock.Mock(side_effect=lambda m: next(mids))
    b.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
    bids = iter(range(100, 1000))
    b.add_cli_msg_to_fwd_by_id = mock.Mock(side_effect=lambda mid, cc_check=True: (f'{next(bids)}_MD1BBS', ['MD3HUB']))
    return b


def copies(b):
    return [c[0][0] for c in b.new_msg.call_args_list if c[0][0]['receiver'] != 'MD1ABC']


class TestCopy(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(bbs_main, 'BBS_LOG')
        self.log = p.start()
        self.addCleanup(p.stop)

    def test_same_pn_to_the_remote_sysop(self):
        b = box()
        b.send_sysop_msg('NO ROUTE', 'Msg: 7 no BBS to FWD\n')
        local = b.new_msg.call_args_list[0][0][0]
        (remote,) = copies(b)
        self.assertEqual((remote['receiver'], remote['recipient_bbs'], remote['recipient_bbs_call']),
                         ('MD2XYZ', 'MD2BBS.#BY.DEU.EU', 'MD2BBS'))
        self.assertEqual((remote['subject'], remote['msg']), (local['subject'], local['msg']))
        self.assertEqual(remote['message_type'], 'P')
        b.add_cli_msg_to_fwd_by_id.assert_called_once_with(11, cc_check=False)      # the CC way, no CC of the copy

    def test_off_and_own_box(self):
        for addr in ('', 'MD1ABC@MD1BBS', 'MD7ABC@MD1BBS.#BY.DEU.EU'):
            b = box(addr)
            b.send_sysop_msg('T', 'x')
            self.assertEqual(copies(b), [], addr)

    def test_no_loop_while_queuing(self):
        b = box()
        b.add_cli_msg_to_fwd_by_id = mock.Mock(side_effect=lambda mid, cc_check=True: b.send_sysop_msg('NO ROUTE', 'x'))
        b.send_sysop_msg('FWD ERROR', 'y')
        self.assertEqual(len(copies(b)), 1)              # the NO ROUTE note about the copy stays local
        self.assertEqual(b.new_msg.call_count, 3)
        self.assertFalse(b._sysop_copy_busy)

    def test_note_about_a_copy_stays_local(self):
        b = box()
        b.send_sysop_msg('FIRST', 'x')
        b.send_sysop_msg('FWD REJECTED', 'BID 100_MD1BBS was refused by MD3HUB')
        self.assertEqual(len(copies(b)), 1)
        b.send_sysop_msg('OTHER', 'BID 555_MD1BBS')
        self.assertEqual(len(copies(b)), 2)

    def test_cc_table_covers_it(self):
        for cc in ({'MD1ABC': ['MD2XYZ@MD2BBS.#BY.DEU.EU']}, {'SYSOP': ['MD2XYZ']}):
            b = box(cc_tab=cc)
            b.send_sysop_msg('T', 'x')
            self.assertEqual(copies(b), [], cc)
        b = box(cc_tab={'MD1ABC': ['MD5OTH@MD5BBS']})
        b.send_sysop_msg('T', 'x')
        self.assertEqual(len(copies(b)), 1)

    def test_at_most_30_per_hour(self):
        b = box()
        with mock.patch.object(bbs_main.time, 'time', return_value=1000.0):
            for n in range(35):
                b.send_sysop_msg('T', f'n {n}')
        self.assertEqual(len(copies(b)), 30)
        self.assertEqual(self.log.warning.call_count, 1)
        with mock.patch.object(bbs_main.time, 'time', return_value=1000.0 + 3601):
            b.send_sysop_msg('T', 'later')
        self.assertEqual(len(copies(b)), 31)

    def test_not_queued_is_a_warning(self):
        b = box()
        b.add_cli_msg_to_fwd_by_id = mock.Mock(return_value=None)
        b.send_sysop_msg('T', 'x')
        self.assertTrue(any('not queued' in c[0][0] for c in self.log.warning.call_args_list))


class TestSetting(unittest.TestCase):
    def test_check(self):
        self.assertEqual(chk.check_sysop_msg_to(' md2xyz@md2bbs.#by.deu.eu '), ('MD2XYZ@MD2BBS.#BY.DEU.EU', ''))
        self.assertEqual(chk.check_sysop_msg_to(''), ('', ''))
        for bad in ('MD2XYZ', 'MD2XYZ-1@MD2BBS', 'MD2XYZ@', '@MD2BBS', 'MD2XYZ@MD2BBS@X', 'MD2XYZ@MD2BBS-2'):
            self.assertEqual(chk.check_sysop_msg_to(bad)[1], 'bbs_err_sysop_msg_to', bad)

    def test_check_general(self):
        errors, warnings = chk.check_general(dict(user='MD1BBS', sysop_msg_to='MD1ABC@MD1BBS'))
        self.assertIn(('sysop_msg_to', 'bbs_warn_sysop_msg_to_local', 'MD1ABC@MD1BBS'), warnings)
        errors, _w = chk.check_general(dict(user='MD1BBS', sysop_msg_to='MD1ABC'))
        self.assertIn(('sysop_msg_to', 'bbs_err_sysop_msg_to', 'MD1ABC'), errors)

    def test_default_empty_and_model(self):
        self.assertEqual(getNew_BBS_cfg()['sysop_msg_to'], '')
        old = dict(user='MD1BBS')
        form = gm.form_from_cfg(old)
        self.assertEqual(form['sysop_msg_to'], '')
        self.assertNotIn('sysop_msg_to', gm.collect(old, form)[0])          # an old config stays as it is
        new, errors = gm.collect(old, dict(form, sysop_msg_to='md2xyz@md2bbs'))
        self.assertEqual((new['sysop_msg_to'], errors), ('MD2XYZ@MD2BBS', []))
        _new, errors = gm.collect(old, dict(form, sysop_msg_to='MD2XYZ'))
        self.assertEqual(errors, [('sysop_msg_to', 'bbs_err_sysop_msg_to', 'MD2XYZ')])


if __name__ == '__main__':
    unittest.main()
