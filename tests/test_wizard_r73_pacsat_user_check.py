"""
R73 PRIO 110 (setup check, berichte/SKIZZE_PRUEFREGELN_PRIO108_109.md X1-X8): stations with the right pacsat_tx
(FS PACSAT, DEV-FileTransfer ax25_ft/pacsat/pb_user) that can not use it, limits that do not apply as set,
broadcasts nobody hears of.

  share_off   holders, the file area off: no FS, no PACSAT                   WARN  settings/ft_share
  tx_off      holders, the PACSAT server off or without a port               WARN  files
  no_pw       a holder without a SYS password (FS PACSAT needs the login)    WARN  userdb
  book        out_owner.json not readable: put refuses for everyone          WARN  (no button)
  limit       a user limit above the server's (pb_user.put takes the min)    INFO  files
  silent      holders, the notice pacsat_user (or all notices) off           INFO  settings/notify
Without holders nothing is said. X6 dropped (explicit_only: the level admin never has it), X7 dropped.
"""
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from core.wizard import setup_check as sc

TX = {'share_enabled': True, 'pb_tx_enabled': True, 'pb_tx_ports': [1]}
NOTIFY_ON = {'enabled': True, 'categories': {'pacsat_user': True}}
HOLD = {'holders': ['MD1ABC'], 'no_pw': [], 'book_broken': False}


def _ck(ft, facts=HOLD, notify=NOTIFY_ON):
    return [(f.text_key, f.args, f.fix, f.area) for f in sc._check_pacsat_user(ft, notify, facts)]


class TestRules(unittest.TestCase):
    def test_all_well(self):
        self.assertEqual(_ck(TX), [])

    def test_no_holders_no_words(self):
        bad = {'pb_tx_user_max_files': 63, 'pb_tx_max_files': 16}
        for facts in (None, {}, {'holders': []}, {'holders': [], 'no_pw': ['MD1ABC'], 'book_broken': True}):
            self.assertEqual(_ck(bad, facts, {'enabled': False}), [])

    def test_share_off(self):
        self.assertIn(('wz_ck_pbu_share_off', ('MD1ABC',), 'settings', 'ft_share'),
                      _ck(dict(TX, share_enabled=False)))

    def test_tx_off(self):
        hit = ('wz_ck_pbu_tx_off', ('MD1ABC',), 'files', 'ft')
        self.assertIn(hit, _ck(dict(TX, pb_tx_enabled=False)))
        self.assertIn(hit, _ck(dict(TX, pb_tx_ports=[])))
        self.assertNotIn(hit, _ck(TX))

    def test_holders_listed(self):
        facts = dict(HOLD, holders=['MD1ABC', 'MD2ABC', 'MD3ABC', 'MD4ABC', 'MD5ABC'])
        self.assertIn(('wz_ck_pbu_tx_off', ('MD1ABC, MD2ABC, MD3ABC (+2)',), 'files', 'ft'),
                      _ck(dict(TX, pb_tx_enabled=False), facts))

    def test_no_pw(self):
        self.assertIn(('wz_ck_pbu_no_pw', ('MD2ABC',), 'userdb', 'userdb'),
                      _ck(TX, dict(HOLD, holders=['MD1ABC', 'MD2ABC'], no_pw=['MD2ABC'])))

    def test_book(self):
        self.assertIn(('wz_ck_pbu_book', (), '', 'ft'), _ck(TX, dict(HOLD, book_broken=True)))
        self.assertEqual(_ck(TX, dict(HOLD, book_broken=None)), [])

    def test_limits(self):
        out = _ck(dict(TX, pb_tx_user_max_files=16, pb_tx_max_files=16))
        self.assertIn(('wz_ck_pbu_limit', ('pb_tx_user_max_files', 16, 15), 'files', 'ft'), out)
        self.assertEqual(_ck(dict(TX, pb_tx_user_max_files=15, pb_tx_max_files=16)), [])   # counter-check
        out = _ck(dict(TX, pb_tx_user_max_kb=4096, pb_tx_max_size_kb=2048, pb_tx_user_total_kb=8192))
        self.assertEqual(out, [('wz_ck_pbu_limit', ('pb_tx_user_max_kb', 4096, 2048), 'files', 'ft')])
        out = _ck(dict(TX, pb_tx_user_max_kb=256, pb_tx_user_total_kb=100))
        self.assertEqual(out, [('wz_ck_pbu_limit', ('pb_tx_user_max_kb', 256, 100), 'files', 'ft')])
        self.assertEqual(_ck(dict(TX, pb_tx_user_max_kb='x', pb_tx_max_size_kb=None)), [])

    def test_silent(self):
        hit = ('wz_ck_pbu_silent', (), 'settings', 'notify')
        self.assertIn(hit, _ck(TX, notify={'enabled': True, 'categories': {'pacsat_user': False}}))
        self.assertIn(hit, _ck(TX, notify={'enabled': False}))
        self.assertNotIn(hit, _ck(TX, notify=NOTIFY_ON))
        self.assertNotIn(hit, _ck(TX, notify={'enabled': True, 'categories': {}}))      # default on
        self.assertNotIn(hit, _ck(TX, notify=None))                                      # not known

    def test_through_check_setup(self):
        out = sc.check_setup({}, {}, [], '', ft_cfg=dict(TX, pb_tx_enabled=False), notify_cfg=NOTIFY_ON,
                             pacsat=HOLD)
        self.assertIn('wz_ck_pbu_tx_off', [f.text_key for f in out])


class _Entry:
    def __init__(self, rights=None):
        self.rights = rights


class _Rights:
    """ stand-in of PRPRightsManager: holders and passwords by call """
    HOLDERS = set()
    PW = set()

    def __init__(self, _ns):
        pass

    def is_cli_right(self, call, right, is_auth):
        return right == 'pacsat_tx' and is_auth is True and call in self.HOLDERS

    def get_auth_password(self, call):
        return 'x' if call in self.PW else None


class TestFacts(unittest.TestCase):
    def _facts(self, db, holders, pw, book=None):
        _Rights.HOLDERS, _Rights.PW = set(holders), set(pw)
        fake = types.ModuleType('ax25.ax25_ft.pacsat.pb_user')

        class BookBroken(Exception):
            pass
        fake.BookBroken = BookBroken

        def load(_root):
            if book == 'broken':
                raise BookBroken('shape')
            return {}
        fake._load = load
        import ax25.ax25_ft.pacsat as pkg
        with mock.patch('UserDB.UserDBmain.USER_DB', SimpleNamespace(db=db)), \
                mock.patch('UserDB.rights_manager.PRPRightsManager', _Rights), \
                mock.patch.dict(sys.modules, {'ax25.ax25_ft.pacsat.pb_user': fake}), \
                mock.patch.object(pkg, 'pb_user', fake, create=True):
            return sc.pacsat_facts()

    def test_holders_only_from_own_rights(self):
        db = {'MD1ABC': _Entry({'x': 1}), 'MD2ABC': _Entry({'x': 1}), 'MD3ABC': _Entry('admin'),
              'MD4ABC': _Entry(None)}
        out = self._facts(db, holders={'MD1ABC', 'MD2ABC', 'MD3ABC', 'MD4ABC'}, pw={'MD1ABC'})
        self.assertEqual(out['holders'], ['MD1ABC', 'MD2ABC'])       # a level text or nothing: never explicit
        self.assertEqual(out['no_pw'], ['MD2ABC'])
        self.assertIs(out['book_broken'], False)

    def test_book_broken(self):
        out = self._facts({'MD1ABC': _Entry({'x': 1})}, {'MD1ABC'}, {'MD1ABC'}, book='broken')
        self.assertIs(out['book_broken'], True)

    def test_no_holders_book_not_read(self):
        out = self._facts({'MD1ABC': _Entry({'x': 1})}, set(), set(), book='broken')
        self.assertEqual(out, {'holders': [], 'no_pw': []})

    def test_userdb_error(self):
        with mock.patch('UserDB.rights_manager.PRPRightsManager', side_effect=RuntimeError('x')):
            self.assertEqual(sc.pacsat_facts(), {})

    def test_check_popt_cfg_reads_them(self):
        with mock.patch.object(sc, 'pacsat_facts', return_value=HOLD) as pf, \
                mock.patch('cfg.popt_config.POPT_CFG.get_ft_cfg', return_value=dict(TX, pb_tx_enabled=False)):
            out = sc.check_popt_cfg()
        pf.assert_called_once()
        self.assertIn('wz_ck_pbu_tx_off', [f.text_key for f in out])


class TestRealCore(unittest.TestCase):
    """ with DEV-FileTransfer's FS PACSAT in the tree: the names the rules lean on are there """

    def setUp(self):
        try:
            from ax25.ax25_ft.pacsat import pb_user
        except ImportError:
            self.skipTest('FS PACSAT (pb_user) not in this tree yet')
        self.pb_user = pb_user

    def test_book_api(self):
        self.assertTrue(callable(getattr(self.pb_user, '_load', None)))
        self.assertTrue(issubclass(self.pb_user.BookBroken, Exception))

    def test_right_registered_explicit_only(self):
        from core.rights.registry import FUNCTION_RIGHTS
        self.assertIn('pacsat_tx', FUNCTION_RIGHTS)

    def test_limits_and_category(self):
        from cfg import ft_cfg, notify_cfg
        defaults = ft_cfg.getNew_ft_cfg() if hasattr(ft_cfg, 'getNew_ft_cfg') else {}
        for key in ('pb_tx_user_max_kb', 'pb_tx_user_max_files', 'pb_tx_user_total_kb', 'pb_tx_max_files',
                    'pb_tx_max_size_kb'):
            self.assertIn(key, ft_cfg.RANGES)
        self.assertIn('pacsat_user', notify_cfg.CATEGORIES)
        if defaults:
            self.assertEqual(_ck(dict(defaults, share_enabled=True, pb_tx_enabled=True, pb_tx_ports=[1])), [])


class TestTexts(unittest.TestCase):
    ARGS = {'wz_ck_pbu_share_off': ('MD1ABC',), 'wz_ck_pbu_tx_off': ('MD1ABC',), 'wz_ck_pbu_no_pw': ('MD1ABC',),
            'wz_ck_pbu_book': (), 'wz_ck_pbu_limit': ('pb_tx_user_max_files', 16, 15), 'wz_ck_pbu_silent': ()}

    def test_eleven_languages(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key, args in self.ARGS.items():
            texts = STR_TABLE_WIZARD[key]
            self.assertEqual(len(texts), 11, key)
            for nr, text in enumerate(texts):
                self.assertLessEqual(len(text.format(*args)), 120, (key, nr))

    def test_silent_names_the_category_as_the_page(self):
        try:
            from gui.settings import notify_model
            labels = [notify_model.category_label('pacsat_user', nr) for nr in range(11)]
        except (ImportError, KeyError):
            self.skipTest('category pacsat_user not in this tree yet')
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for nr, text in enumerate(STR_TABLE_WIZARD['wz_ck_pbu_silent']):
            self.assertIn(labels[nr], text)


if __name__ == '__main__':
    unittest.main()
