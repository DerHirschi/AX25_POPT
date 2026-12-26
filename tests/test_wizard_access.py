"""
Wizard W5 'access and passwords' (DEV-Wizard): own call, PRP admin password (keep/new, rules of
prp_password, plain text note until DEV-PRP O15), Telnet access (keep/off/password/call only, PBKDF2 hash),
stored through the real UserDB rights manager on a fake UserDB. Passwords never in the preview.
The O15 swap point: store_prp_password / prp_stored_hashed. Example values: calls MD<n>xxx.
"""
import types
import unittest
from unittest import mock

from core.wizard import access_wizard
from core.wizard.model import WizardRun

STATIONS = {'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'},
            'MD1ABC-8': {'stat_parm_Call': 'MD1ABC-8', 'stat_parm_cli': 'BOX'}}
PRP_PW = 'lang-genug-1'
TN_PW = 'telnet-pw-2'


class _FakeUserDB:

    def __init__(self):
        self.db = {}
        self.saves = 0
        self._save_blocked = False

    def get_entry(self, call, add_new=True, with_ssid=False):
        call = str(call).upper()
        if call not in self.db and add_new:
            self.db[call] = types.SimpleNamespace(call_str=call)
        return self.db.get(call)

    def save_data(self):
        self.saves += 1


def _walk(state=None, user_db=None):
    run = WizardRun(access_wizard.build(STATIONS, user_db or _FakeUserDB()), state=dict(state or {}))
    for _ in range(8):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


class TestSteps(unittest.TestCase):

    def test_walk_defaults(self):
        run = _walk()
        self.assertEqual([s.id for s in run.visible_steps()],
                         ['call', 'prp', 'level', 'telnet', '_preview', '_done'])
        self.assertEqual((run.get('call'), run.get('prp'), run.get('level'), run.get('tn')),
                         ('MD1ABC', 'keep', 'admin', 'keep'))
        self.assertEqual(run.sends_fields(), [])
        self.assertEqual([c.text_key for c in run.plan()], ['wz_ch_ac_call', 'wz_ch_ac_lv'])
        self.assertEqual([n.text_key for n in run.notes()], ['wz_note_ac_lv_nopw'])

    def test_walk_all_kept_changes_nothing(self):
        run = _walk({'level': 'keep'})
        self.assertEqual([c.text_key for c in run.plan()], ['wz_ch_ac_call'])
        self.assertEqual([n.text_key for n in run.notes()], ['wz_note_ac_nothing'])

    def test_prp_rules_and_repeat(self):
        for pw, pw2, key in (('kurz', 'kurz', 'wz_err_ac_prp'), (PRP_PW, 'anders-123', 'tn_pw_mismatch')):
            with self.subTest(pw=pw):
                run = WizardRun(access_wizard.build(STATIONS, _FakeUserDB()),
                                state={'prp': 'new', 'prp_pw': pw, 'prp_pw2': pw2})
                run.next()
                self.assertFalse(run.next())
                self.assertEqual(list(run.errors.values())[0][0], key)

    def test_plain_text_note_gone_with_n169(self):
        """ N169: the PRP password is stored as a hash, so the plain text note is not shown any more """
        self.assertTrue(access_wizard.prp_stored_hashed())
        run = _walk({'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW})
        self.assertNotIn('wz_note_ac_prp_plain', [n.text_key for n in run.notes()])
        with mock.patch.object(access_wizard, 'prp_stored_hashed', return_value=False):
            self.assertIn('wz_note_ac_prp_plain', [n.text_key for n in run.notes()])

    def test_password_never_in_preview(self):
        run = _walk({'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW,
                     'tn': 'password', 'tn_pw': TN_PW, 'tn_pw2': TN_PW})
        shown = ' '.join(f'{c.shown_old()} {c.shown_new()}' for c in run.plan())
        self.assertNotIn(PRP_PW, shown)
        self.assertNotIn(TN_PW, shown)
        self.assertIn('••••', shown)
        self.assertTrue(all(f.secret for f in run.wizard.steps[1].fields if f.key.startswith('prp_pw')))

    def test_telnet_checks(self):
        run = WizardRun(access_wizard.build(STATIONS, _FakeUserDB()), state={'tn': 'password'})
        run.next()
        run.next()
        run.next()
        self.assertFalse(run.next())                        # no password stored yet: one is needed
        self.assertEqual(run.errors['tn_pw'][0], 'tn_pw_empty')
        run.set('tn_pw', 'abc')
        run.set('tn_pw2', 'abc')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['tn_pw'][0], 'tn_pw_short')
        # call only: a warning in the preview
        run = _walk({'tn': 'call'})
        self.assertIn('wz_note_ac_tn_call', [n.text_key for n in run.notes()])

    def test_telnet_keeps_stored_hash(self):
        from ax25.ax25_ports.telnet.telnet_auth import apply_password
        db = _FakeUserDB()
        apply_password(db.get_entry('MD1ABC'), TN_PW, '', iterations=1000)
        run = _walk({'tn': 'password', 'level': 'keep'}, user_db=db)   # no new password: the stored one stays
        self.assertEqual([c.text_key for c in run.plan()], ['wz_ch_ac_call', 'wz_ch_ac_tn_password'])


def _rights(db, call):
    """ what the station may do after the login: (SEC after SYS, PRP admin after the PRP login) """
    from UserDB.rights_manager import PRPRightsManager
    root = types.SimpleNamespace(userDB=db, connection=None,
                                 prp_auth=types.SimpleNamespace(is_authenticated=lambda _c: True))
    rights = PRPRightsManager(root, prp_root=root)
    rights._send_denied_response = lambda _m: None
    return 'SEC' in rights.get_allowed_cli_commands(call, 'USER', True), rights.is_function_allowed(call, 'prp_admin')


class TestSysopLevel(unittest.TestCase):
    """A2 (audit Testwache 22.12.): the wizard promised 'PRP admin, SYS' but set only the password; after SYS
    SEC was unknown and PRP admin 'not allowed'. Now it sets the level admin on the base call."""

    def test_sets_admin_and_sec_and_prp_admin_work(self):
        db = _FakeUserDB()
        run = _walk({'call': 'md1abc-8', 'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW}, user_db=db)
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish(), [(r.text_key, r.args) for r in run.results])
        self.assertEqual([r.text_key for r in run.results], ['wz_res_ac_prp_hashed', 'wz_res_ac_lv'])
        self.assertEqual(db.db['MD1ABC'].rights, 'admin')            # base call
        self.assertFalse(getattr(db.db.get('MD1ABC-8'), 'rights', None))
        for call in ('MD1ABC', 'MD1ABC-8'):
            self.assertEqual(_rights(db, call), (True, True), call)

    def test_counter_check_password_alone_is_not_enough(self):
        db = _FakeUserDB()
        run = _walk({'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW, 'level': 'keep'}, user_db=db)
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish())
        self.assertEqual([r.text_key for r in run.results], ['wz_res_ac_prp_hashed'])
        self.assertEqual(_rights(db, 'MD1ABC'), (False, False))

    def test_already_admin_is_kept(self):
        db = _FakeUserDB()
        db.get_entry('MD1ABC').rights = 'admin'
        run = _walk(user_db=db)
        self.assertEqual(run.get('level'), 'keep')
        self.assertNotIn('wz_ch_ac_lv', [c.text_key for c in run.plan()])
        run = _walk({'level': 'admin'}, user_db=db)                   # admin again: nothing to store
        self.assertNotIn('wz_ch_ac_lv', [c.text_key for c in run.plan()])
        self.assertIn('wz_note_ac_nothing', [n.text_key for n in run.notes()])

    def test_own_rights_stay_unless_chosen(self):
        custom = {'no_login': ['HELP'], 'with_login': ['SYS']}
        db = _FakeUserDB()
        db.get_entry('MD1ABC').rights = dict(custom)
        run = _walk(user_db=db)
        self.assertEqual(run.get('level'), 'keep')
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish())
        self.assertEqual(db.db['MD1ABC'].rights, custom)
        run = _walk({'level': 'admin'}, user_db=db)
        self.assertIn('wz_note_ac_lv_custom', [n.text_key for n in run.notes()])
        self.assertEqual([c.shown_old() for c in run.plan() if c.text_key == 'wz_ch_ac_lv'], ['custom'])
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish())
        self.assertEqual(db.db['MD1ABC'].rights, 'admin')

    def test_lower_level_set_by_the_sysop_is_raised_by_default(self):
        db = _FakeUserDB()
        db.get_entry('MD1ABC').rights = 'basic'
        run = _walk(user_db=db)
        self.assertEqual(run.get('level'), 'admin')
        self.assertEqual([(c.shown_old(), c.shown_new()) for c in run.plan() if c.text_key == 'wz_ch_ac_lv'],
                         [('basic', 'admin')])

    def test_goes_through_set_rights_level(self):
        """DEV-Rechte: the level is set by rights_manager.set_rights_level (audit, held entries refused)"""
        from UserDB import rights_manager as rm
        got = []
        db = _FakeUserDB()
        run = _walk(user_db=db)
        run.ctx = {'user_db': db}
        with mock.patch.object(rm, 'set_rights_level',
                               new=lambda call, level, user_db=None, by='local': got.append((call, level, by)) or ''):
            self.assertTrue(run.finish())
        self.assertEqual(got, [('MD1ABC', 'admin', 'wizard')])
        self.assertEqual(run.results[0].text_key, 'wz_res_ac_lv')

    def test_refused_level_is_reported(self):
        from UserDB import rights_manager as rm
        db = _FakeUserDB()
        run = _walk(user_db=db)
        run.ctx = {'user_db': db}
        with mock.patch.object(rm, 'set_rights_level', new=lambda *a, **k: 'rights_err_call'):
            self.assertFalse(run.finish())
        self.assertEqual(run.results[-1].text_key, 'wz_res_ac_lv_fail')
        self.assertFalse(getattr(db.db.get('MD1ABC'), 'rights', None))

    def test_no_password_note(self):
        db = _FakeUserDB()
        self.assertIn('wz_note_ac_lv_nopw', [n.text_key for n in _walk(user_db=db).notes()])
        run = _walk({'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW}, user_db=db)
        self.assertNotIn('wz_note_ac_lv_nopw', [n.text_key for n in run.notes()])
        db.get_entry('MD1ABC').prp_pw_sha256 = '0' * 64       # N169: a stored PRP secret
        self.assertNotIn('wz_note_ac_lv_nopw', [n.text_key for n in _walk(user_db=db).notes()])


class TestApply(unittest.TestCase):

    def test_store_both(self):
        from ax25.ax25_ports.telnet.telnet_auth import access_state, verify_password
        db = _FakeUserDB()
        run = _walk({'call': 'md1abc-8', 'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW,
                     'tn': 'password', 'tn_pw': TN_PW, 'tn_pw2': TN_PW}, user_db=db)
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish(), [(r.text_key, r.args) for r in run.results])
        self.assertEqual([r.text_key for r in run.results],
                         ['wz_res_ac_prp_hashed', 'wz_res_ac_lv', 'wz_res_ac_tn_password'])
        entry = db.db['MD1ABC']                             # base call, never the SSID entry
        # N169: only the hash of the PRP password, the SYS field stays as it was
        self.assertEqual(entry.prp_pw_sha256, __import__('hashlib').sha256(PRP_PW.encode()).hexdigest())
        self.assertNotIn(PRP_PW, str(vars(entry)))
        self.assertEqual(access_state(entry)['mode'], 'password')
        self.assertTrue(verify_password(TN_PW, entry.telnet_pw_hash))
        self.assertNotIn(TN_PW, str(vars(entry)))
        self.assertGreaterEqual(db.saves, 2)

    def test_store_goes_through_the_swap_point(self):
        db = _FakeUserDB()
        got = []
        run = _walk({'prp': 'new', 'prp_pw': PRP_PW, 'prp_pw2': PRP_PW}, user_db=db)
        run.ctx = {'user_db': db}
        with mock.patch.object(access_wizard, 'store_prp_password', lambda r, c, p: got.append((c, p)) or ''), \
                mock.patch.object(access_wizard, 'prp_stored_hashed', return_value=True):
            self.assertTrue(run.finish())
        self.assertEqual(got, [('MD1ABC', PRP_PW)])
        self.assertEqual(run.results[0].text_key, 'wz_res_ac_prp_hashed')
        self.assertFalse(hasattr(db.get_entry('MD1ABC'), 'auth_password'))

    def test_telnet_off_and_nothing(self):
        db = _FakeUserDB()
        run = _walk({'tn': 'off', 'level': 'keep'}, user_db=db)
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish())
        self.assertEqual([r.text_key for r in run.results], ['wz_res_ac_tn_off'])
        run = _walk({'level': 'keep'}, user_db=db)
        run.ctx = {'user_db': db}
        self.assertTrue(run.finish())
        self.assertEqual([r.text_key for r in run.results], ['wz_res_ac_nothing'])

    def test_blocked_user_db_refused(self):
        db = _FakeUserDB()
        db._save_blocked = True
        run = _walk({'tn': 'off'}, user_db=db)
        run.ctx = {'user_db': db}
        self.assertFalse(run.finish())
        self.assertEqual(run.results[0].text_key, 'wz_res_ac_db_blocked')
        self.assertEqual(db.saves, 0)

    def test_texts_exist(self):
        import re
        from cfg.string_tab import STR_TABLE
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        with open(access_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-zA-Z0-9_]+|tn_pw_(?:mismatch|rules|plain_hint)|tn_mode_[a-z]+)'", src))):
            self.assertIn(key, STR_TABLE, key)
        for mode in ('off', 'password', 'call'):
            self.assertIn(f'wz_res_ac_tn_{mode}', STR_TABLE_WIZARD)
            self.assertIn(f'tn_mode_{mode}', STR_TABLE)
            self.assertIn(f'wz_ch_ac_tn_{mode}', STR_TABLE_WIZARD)
        for key in ('wz_ac_menu', 'wz_sc_access_help', 'wz_area_access'):
            self.assertIn(key, STR_TABLE_WIZARD)
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_ac_', 'wz_ch_ac_', 'wz_note_ac_', 'wz_res_ac_', 'wz_err_ac_')):
                self.assertEqual(len({t.count('{}') for t in texts}), 1, key)

    def test_no_key_twice_in_the_table(self):
        # a key written twice in the dict literal silently overwrites the first (W5 'wz_aw_title' once
        # replaced the APRS title): every key of cfg/string_tab_wizard.py only once
        import collections
        import re
        from cfg import string_tab_wizard
        with open(string_tab_wizard.__file__, encoding='utf-8') as fh:
            keys = re.findall(r"^    '([A-Za-z0-9_]+)':", fh.read(), re.M)
        self.assertEqual([k for k, n in collections.Counter(keys).items() if n > 1], [])

    def test_menu_and_tile(self):
        from gui.guiMain import menubar_model
        self.assertIn('wizard_access', [a for _h, _l, a, _k in menubar_model.entries()])
        from gui.wizard.center_app import ASSISTANTS
        self.assertIn('access', [a[0] for a in ASSISTANTS])


if __name__ == '__main__':
    unittest.main()
