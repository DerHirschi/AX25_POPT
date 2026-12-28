"""
PRIO 58e FWDNEG in bbs_main: environment of side B from the config (off by default), S&F password only for a
BBS entry, the draft is kept and the sysop gets a PN, no partner is ever entered. Calls invented (MD<n>xxx).
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs.bbs_main import BBS

A = 'MD1BBS'


class UserDB:
    def __init__(self, entries):
        self.entries = entries

    def get_entry(self, call, add_new=False):
        return self.entries.get(call)


def box(pms=None, entries=None):
    b = BBS.__new__(BBS)
    b._logTag = 't: '
    b._pms_cfg = dict({'user': 'MD2BBS', 'regio': '#AB.DEU.EU'}, **(pms or {}))
    b._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
    b._fwd_cfg = {}
    b.get_userDB = lambda: UserDB(entries or {})
    b.send_sysop_msg = mock.Mock()
    return b


class TestEnv(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_off_by_default(self):
        env = box().fwdneg_env()
        self.assertFalse(env['enabled'])
        self.assertTrue(env['send_path'])
        self.assertEqual(env['caps']['haddr'], 'MD2BBS.#AB.DEU.EU')
        self.assertEqual(env['caps']['bin'], ['B'])

    def test_switches(self):
        env = box({'fwdneg_accept': True, 'fwdneg_block': ['md3bbs-2'], 'bin_mode': False,
                   'fwdneg_send_path': False}).fwdneg_env(via_digi=True)
        self.assertEqual((env['enabled'], env['via_digi'], env['blocked'], env['caps']['bin'], env['send_path']),
                         (True, True, {'MD3BBS'}, [], False))

    def test_shared_state_per_box(self):
        b = box()
        self.assertIs(b.fwdneg_env()['rate'], b.fwdneg_env()['rate'])
        self.assertIs(b.fwdneg_env()['busy'], b.fwdneg_env()['busy'])

    def test_password_only_for_bbs_entries(self):
        b = box(entries={A: SimpleNamespace(TYP='BBS', bbs_pw='x7'), 'MD3USR': SimpleNamespace(TYP='', bbs_pw='y')})
        self.assertEqual(b.fwdneg_sf_password(A + '-1'), 'x7')
        self.assertEqual(b.fwdneg_sf_password('MD3USR'), '')
        self.assertEqual(b.fwdneg_sf_password('MD9XX'), '')

    def test_password_for_sys_bbs_too(self):
        """ A17 (Lücken-Audit R42): 'SYS-BBS' entries keep their S&F password; other types still give none """
        b = box(entries={A: SimpleNamespace(TYP='SYS-BBS', bbs_pw='x8'),
                         'MD3NOD': SimpleNamespace(TYP='NODE', bbs_pw='z')})
        self.assertEqual(b.fwdneg_sf_password(A), 'x8')
        self.assertEqual(b.fwdneg_sf_password('MD3NOD'), '')

    def test_userdb_error_fails_closed(self):
        b = box()

        def broken():
            raise OSError('db')
        b.get_userDB = broken
        self.assertEqual(b.fwdneg_sf_password(A), '')

    def test_code(self):
        b = box()
        code = b.fwdneg_issue_code('md1bbs-3')
        self.assertEqual(len(code), 8)
        self.assertEqual(b.fwdneg_issue_code(''), '')


class TestDraft(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_draft_kept_pn_sent_nothing_stored(self):
        b = box()
        draft = dict(call=A, side='B', haddr='MD1BBS.#AB.DEU.EU', path=[], bin=['B'], pn=True, bl=False,
                     dist_out=[], topic_out=[], window='', source='fwdneg')
        self.assertTrue(b.fwdneg_draft(draft))
        self.assertEqual(b._fwd_cfg, {})                      # no partner entered
        self.assertEqual(b.send_sysop_msg.call_args[0][0], 'FWDNEG')
        self.assertIn('Nothing is stored yet', b.send_sysop_msg.call_args[0][1])
        self.assertEqual([d['call'] for d in b.get_fwdneg_drafts()], [A])
        b.fwdneg_draft(dict(draft, pn=False))                 # a newer one replaces the older one
        self.assertEqual(len(b.get_fwdneg_drafts()), 1)
        self.assertFalse(b.get_fwdneg_drafts()[0]['pn'])
        self.assertTrue(b.drop_fwdneg_draft(A))
        self.assertEqual(b.get_fwdneg_drafts(), [])

    def test_bad_draft(self):
        b = box()
        self.assertFalse(b.fwdneg_draft(None))
        self.assertFalse(b.fwdneg_draft({'call': ''}))
        b.send_sysop_msg.assert_not_called()

    def test_limit(self):
        b = box()
        for i in range(b.FWDNEG_DRAFTS_MAX + 5):
            b.fwdneg_draft(dict(call=f'MD{i % 9 + 1}B{chr(65 + i)}'))          # valid calls only (127 a)
        self.assertEqual(len(b.get_fwdneg_drafts()), b.FWDNEG_DRAFTS_MAX)


if __name__ == '__main__':
    unittest.main()
