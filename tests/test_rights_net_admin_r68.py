import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R68 (RECHTE>CORE-9): pure checks for the remote admin rules of core/ui_port/net_admin.py.

gui_admins / gui_admins_after: A(1) last admin, A(2) own account (core_only). rights_opening: C (step-up when
gui.step_up is on). change_own_gui_password: D (the old password instead of a step-up).
Calls invented (MD<n>xxx); the user DB is a fake, nothing is written to data/.
"""
import unittest
from unittest import mock

from UserDB import rights_manager as rm

PW = 'netadmin-test-2026'
LEVELS = {
    'guest': {'no_login': ['HELP'], 'with_login': []},
    'basic': {'no_login': ['HELP', 'MH'], 'with_login': ['BOX']},
    'extended': {'no_login': ['HELP', 'MH'], 'with_login': ['BOX', 'SYS']},
    'admin': {'no_login': ['HELP', 'MH'], 'with_login': ['all']},
}


class _FakeDB:
    def __init__(self, entries=None):
        self.db = dict(entries or {})
        self.saved = 0

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        entry = self.db.get(call_str) or self.db.get(call_str.split('-')[0])
        if entry is None and add_new:
            entry = self.db[call_str] = _client(call_str)
        return entry

    def save_data(self):
        self.saved += 1


def _client(call, role='', pw=False, blocked=False, rights=None):
    from UserDB.UserDBmain import Client
    entry = Client()
    entry.call_str = call
    entry.gui_role = role
    entry.gui_pw_hash = 'h' if pw else None
    entry.blocked = blocked
    entry.rights = rights
    return entry


class _Base(unittest.TestCase):
    def setUp(self):
        self.glb = {'default_level': 'basic', 'block_list': []}
        cfg = mock.Mock(global_rights=self.glb, right_level_tab=LEVELS)
        p = mock.patch.object(rm, '_cfg', return_value=cfg)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('core.security.get_security', return_value=mock.Mock())
        p.start()
        self.addCleanup(p.stop)


class TestGuiAdmins(_Base):
    def setUp(self):
        super().setUp()
        self.db = _FakeDB({'MD1AAA': _client('MD1AAA', 'admin', True),
                           'MD2BBB': _client('MD2BBB', 'admin', True),
                           'MD3CCC': _client('MD3CCC', 'operator', True),
                           'MD4DDD': _client('MD4DDD', 'admin', False),          # no own password
                           'MD5EEE': _client('MD5EEE', 'admin', True, blocked=True),
                           'MD6FFF': _client('MD6FFF', 'admin', True),
                           'MD1AAA-7': _client('MD1AAA-7', 'admin', True)})       # SSID: never an account
        self.glb['block_list'] = ['MD6FFF']

    def after(self, cmd, **args):
        return rm.gui_admins_after(cmd, args, self.db)

    def test_admins_in_effect(self):
        self.assertEqual(rm.gui_admins(self.db), {'MD1AAA', 'MD2BBB'})

    def test_role_taken(self):
        self.assertEqual(self.after('userdb.sysweb_access_set', call='MD1AAA', role='viewer', password=''),
                         {'MD2BBB'})
        self.assertEqual(self.after('userdb.sysweb_access_set', call='MD1AAA-3', role='', password=''),
                         {'MD2BBB'})

    def test_role_given(self):
        self.assertEqual(self.after('userdb.sysweb_access_set', call='MD3CCC', role='admin', password=''),
                         {'MD1AAA', 'MD2BBB', 'MD3CCC'})
        # without an own password the role gives no login
        self.assertEqual(self.after('userdb.sysweb_access_set', call='MD7GGG', role='admin', password=''),
                         {'MD1AAA', 'MD2BBB'})
        self.assertEqual(self.after('userdb.sysweb_access_set', call='MD7GGG', role='admin', password=PW),
                         {'MD1AAA', 'MD2BBB', 'MD7GGG'})

    def test_bad_role_changes_nothing(self):
        self.assertEqual(self.after('userdb.sysweb_access_set', call='MD1AAA', role='root', password=''),
                         {'MD1AAA', 'MD2BBB'})

    def test_password_clear(self):
        self.assertEqual(self.after('userdb.sysweb_password_clear', call='MD2BBB'), {'MD1AAA'})

    def test_entry_set_blocked(self):
        self.assertEqual(self.after('userdb.entry_set', call='MD1AAA', fields={'blocked': True}), {'MD2BBB'})
        self.assertEqual(self.after('userdb.entry_set', call='MD5EEE', fields={'blocked': False}),
                         {'MD1AAA', 'MD2BBB', 'MD5EEE'})
        # an SSID entry of its own is not the account; other fields change nothing
        self.assertEqual(self.after('userdb.entry_set', call='MD1AAA-7', fields={'blocked': True}),
                         {'MD1AAA', 'MD2BBB'})
        self.assertEqual(self.after('userdb.entry_set', call='MD1AAA', fields={'Name': 'x'}), {'MD1AAA', 'MD2BBB'})

    def test_entry_set_ssid_without_own_entry_hits_the_base(self):
        self.assertEqual(self.after('userdb.entry_set', call='MD2BBB-2', fields={'blocked': True}), {'MD1AAA'})

    def test_entry_delete(self):
        self.assertEqual(self.after('userdb.entry_delete', calls=['md1aaa', 'MD3CCC']), {'MD2BBB'})
        self.assertEqual(self.after('userdb.entry_delete', calls=['MD1AAA-7']), {'MD1AAA', 'MD2BBB'})

    def test_block_list(self):
        self.assertEqual(self.after('rights.block_list_set', calls=['MD2BBB', 'MD6FFF']), {'MD1AAA'})
        # the new list as a whole: MD6FFF taken off is an admin again
        self.assertEqual(self.after('rights.block_list_set', calls=['MD2BBB']), {'MD1AAA', 'MD6FFF'})
        self.assertEqual(self.after('rights.block_list_set', calls=[]), {'MD1AAA', 'MD2BBB', 'MD6FFF'})

    def test_other_command_as_now(self):
        self.assertEqual(self.after('userdb.prp_password_set', call='MD1AAA', password=PW), {'MD1AAA', 'MD2BBB'})

    def test_bad_args_raise(self):
        with self.assertRaises(Exception):
            rm.gui_admins_after('userdb.sysweb_access_set', {}, self.db)
        with self.assertRaises(Exception):
            rm.gui_admins_after('rights.block_list_set', {'calls': None}, self.db)


class TestRightsOpening(_Base):
    def setUp(self):
        super().setUp()
        from ax25.ax25_ports.telnet.telnet_auth import set_access
        tn_off, tn_pw = _client('MD1AAA'), _client('MD2BBB')
        set_access(tn_pw, 'password')
        self.db = _FakeDB({'MD1AAA': tn_off, 'MD2BBB': tn_pw,
                           'MD3CCC': _client('MD3CCC', blocked=True),
                           'MD4DDD': _client('MD4DDD', rights='guest'),
                           'MD5EEE': _client('MD5EEE', rights='extended')})
        self.glb['block_list'] = ['MD8XXX', 'MD9YYY']

    def opening(self, cmd, **args):
        return rm.rights_opening(cmd, args, self.db)

    def test_telnet(self):
        self.assertEqual(self.opening('userdb.telnet_access_set', call='MD1AAA', mode='password'), 'telnet_open')
        self.assertEqual(self.opening('userdb.telnet_access_set', call='MD1AAA', mode='call'), 'telnet_open')
        self.assertEqual(self.opening('userdb.telnet_access_set', call='MD2BBB', mode='call'), 'telnet_open')
        self.assertEqual(self.opening('userdb.telnet_access_set', call='MD2BBB', mode='password'), '')
        self.assertEqual(self.opening('userdb.telnet_access_set', call='MD2BBB', mode='off'), '')

    def test_unblock(self):
        self.assertEqual(self.opening('userdb.entry_set', call='MD3CCC', fields={'blocked': False}), 'unblock')
        self.assertEqual(self.opening('userdb.entry_set', call='MD1AAA', fields={'blocked': False}), '')
        self.assertEqual(self.opening('userdb.entry_set', call='MD1AAA', fields={'blocked': True}), '')

    def test_entry_rights(self):
        self.assertEqual(self.opening('userdb.entry_set', call='MD4DDD', fields={'rights': 'extended'}),
                         'rights_more')
        self.assertEqual(self.opening('userdb.entry_set', call='MD5EEE', fields={'rights': 'guest'}), '')
        # own 'guest' removed: the station inherits 'basic' - more
        self.assertEqual(self.opening('userdb.entry_set', call='MD4DDD', fields={'rights': None}), 'rights_more')
        self.assertEqual(self.opening('userdb.entry_set', call='MD5EEE', fields={'rights': None}), '')

    def test_block_list(self):
        self.assertEqual(self.opening('rights.block_list_set', calls=['MD8XXX']), 'block_list_shorter')
        self.assertEqual(self.opening('rights.block_list_set', calls=['md8xxx', 'MD9YYY', 'MD7ZZZ']), '')

    def test_delete(self):
        self.assertEqual(self.opening('userdb.entry_delete', calls=['MD3CCC']), 'delete_opens')
        self.assertEqual(self.opening('userdb.entry_delete', calls=['MD4DDD']), 'delete_opens')
        self.assertEqual(self.opening('userdb.entry_delete', calls=['MD5EEE', 'MD1AAA', 'MD7NEW']), '')

    def test_glb_rights(self):
        cfg_set = 'cfg.set'
        self.assertEqual(self.opening(cfg_set, area='glb_rights', value=dict(self.glb, default_level='extended')),
                         'default_level')
        self.assertEqual(self.opening(cfg_set, area='glb_rights', value=dict(self.glb, default_level='guest')), '')
        self.assertEqual(self.opening(cfg_set, area='glb_rights', value=dict(self.glb, block_list=[])),
                         'block_list_shorter')
        self.glb['remote_access_allowed'] = False
        self.assertEqual(self.opening(cfg_set, area='glb_rights', value=dict(self.glb, remote_access_allowed=True)),
                         'remote_access')
        self.assertEqual(self.opening(cfg_set, area='glb_rights',
                                      value=dict(self.glb, login_required_for_extended=False)), 'remote_access')
        self.assertEqual(self.opening(cfg_set, area='glb_rights', value=dict(self.glb)), '')

    def test_level_tab(self):
        more = {k: dict(v) for k, v in LEVELS.items()}
        more['basic'] = {'no_login': ['HELP', 'MH', 'SYS'], 'with_login': ['BOX']}
        self.assertEqual(self.opening('cfg.set', area='right_level_tab', value=more), 'level_more')
        less = {k: dict(v) for k, v in LEVELS.items()}
        less['extended'] = {'no_login': ['HELP'], 'with_login': ['BOX']}
        less['new_one'] = {'no_login': ['all'], 'with_login': ['all']}       # no station has it yet
        self.assertEqual(self.opening('cfg.set', area='right_level_tab', value=less), '')

    def test_other_area_and_command(self):
        self.assertEqual(self.opening('cfg.set', area='gui_main_parm', value={}), '')
        self.assertEqual(self.opening('rights.level_clear', level='extended'), '')

    def test_bad_args_raise(self):
        with self.assertRaises(Exception):
            rm.rights_opening('cfg.set', {'area': 'glb_rights', 'value': []}, self.db)
        with self.assertRaises(Exception):
            rm.rights_opening('userdb.entry_set', {'call': 'MD1AAA'}, self.db)


class TestOwnAccountAndF5(_Base):
    """ SECURITY>RECHTE-40 MUSS 1 / SOLL 2 """

    def setUp(self):
        super().setUp()
        self.db = _FakeDB({'MD1AAA': _client('MD1AAA', 'admin', True),
                           'MD2BBB': _client('MD2BBB', 'admin', True),
                           'MD3CCC': _client('MD3CCC', 'operator', True),
                           'MD1AAA-7': _client('MD1AAA-7')})

    def hit(self, cmd, **args):
        return rm.own_account_hit(cmd, args, 'MD1AAA-2', self.db)

    def test_own_password_over_sysweb_is_a_hit(self):
        """ the admin set stays the same - still the own account: only D may change its password """
        self.assertEqual(rm.gui_admins_after('userdb.sysweb_access_set',
                                             {'call': 'MD1AAA', 'role': 'admin', 'password': PW}, self.db),
                         rm.gui_admins(self.db))
        self.assertTrue(self.hit('userdb.sysweb_access_set', call='MD1AAA', role='admin', password=PW))
        self.assertTrue(self.hit('userdb.sysweb_access_set', call='md1aaa-5', role='admin', password=''))
        self.assertTrue(self.hit('userdb.sysweb_password_clear', call='MD1AAA'))

    def test_own_block_and_delete(self):
        self.assertTrue(self.hit('userdb.entry_set', call='MD1AAA', fields={'blocked': False}))
        self.assertFalse(self.hit('userdb.entry_set', call='MD1AAA-7', fields={'blocked': True}))   # own SSID entry
        self.assertFalse(self.hit('userdb.entry_set', call='MD1AAA', fields={'Name': 'x'}))
        self.assertTrue(self.hit('userdb.entry_delete', calls=['MD3CCC', 'md1aaa']))
        self.assertFalse(self.hit('userdb.entry_delete', calls=['MD1AAA-7']))
        self.assertTrue(self.hit('rights.block_list_set', calls=['MD1AAA-9']))
        self.assertFalse(self.hit('rights.block_list_set', calls=['MD2BBB']))

    def test_other_accounts_no_hit(self):
        self.assertFalse(self.hit('userdb.sysweb_access_set', call='MD2BBB', role='viewer', password=''))
        self.assertFalse(self.hit('userdb.prp_password_set', call='MD1AAA', password=PW))

    def test_bad_args(self):
        with self.assertRaises(Exception):
            rm.own_account_hit('userdb.sysweb_access_set', {}, 'MD1AAA', self.db)
        with self.assertRaises(Exception):
            rm.own_account_hit('userdb.sysweb_access_set', {'call': 'MD2BBB'}, '', self.db)

    def test_f5(self):
        def f5(**args):
            return rm.f5_action('userdb.sysweb_access_set', dict({'password': ''}, **args), 'MD1AAA', self.db)
        self.assertEqual(f5(call='MD3CCC', role='admin'), 'admin_grant')
        self.assertEqual(f5(call='MD9NEW', role='admin', password=PW), 'admin_grant')
        self.assertEqual(f5(call='MD2BBB', role='admin', password=PW), 'admin_pw')
        self.assertEqual(f5(call='MD2BBB', role='viewer', password=PW), 'admin_pw')   # an admin's new password
        self.assertEqual(f5(call='MD2BBB', role='admin'), '')
        self.assertEqual(f5(call='MD3CCC', role='operator', password=PW), '')
        self.assertEqual(f5(call='MD1AAA', role='admin', password=PW), '')          # own: own_account_hit
        # KOORDINATION R71: the PRP (SYS, mail, telnet) password of another admin is F5 too; of a non-admin not
        self.assertEqual(rm.f5_action('userdb.prp_password_set', {'call': 'MD2BBB'}, 'MD1AAA', self.db), 'admin_pw')
        self.assertEqual(rm.f5_action('userdb.prp_password_set', {'call': 'MD3CCC'}, 'MD1AAA', self.db), '')
        self.assertEqual(rm.f5_action('userdb.entry_set', {'call': 'MD2BBB'}, 'MD1AAA', self.db), '')


class TestOpeningKann(_Base):
    """ SECURITY>RECHTE-40 KANN 1 / 2 """

    def setUp(self):
        super().setUp()
        self.db = _FakeDB({})

    def test_missing_keys_are_the_load_values(self):
        self.glb.update(default_level='guest', block_list=['MD8XXX'])
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'glb_rights', 'value': {'block_list': ['MD8XXX']}},
                                           self.db), 'default_level')               # missing -> 'basic'
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'glb_rights',
                                                       'value': {'default_level': 'guest'}}, self.db),
                         'block_list_shorter')                                      # missing -> []

    def test_removed_level_falls_back(self):
        levels = {k: dict(v) for k, v in LEVELS.items()}
        levels['minimal'] = {'no_login': ['HELP'], 'with_login': []}
        levels['tiny'] = {'no_login': [], 'with_login': []}
        less = {k: dict(v) for k, v in levels.items() if k != 'tiny'}
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'right_level_tab', 'value': less}, self.db,
                                           levels=levels), 'level_more')             # 'tiny' -> 'minimal'
        same = {k: dict(v) for k, v in levels.items() if k != 'extended'}
        self.assertEqual(rm.rights_opening('cfg.set', {'area': 'right_level_tab', 'value': same}, self.db,
                                           levels=levels), '')                       # 'extended' -> less


class TestOnlyTwoCommandsWriteTheAccount(unittest.TestCase):
    """ SECURITY (fb6bf73d9 note): own_account_hit / f5_action hold only while no other command writes gui_role or
    gui_pw_hash - the generic entry_set must never take them (the set_gui_access callers: test_rights_sysweb_access) """

    def test_entry_set_fields(self):
        from UserDB.userdb_fields import SET_FIELDS
        for name in ('gui_role', 'gui_pw_hash', 'gui_pw_set'):
            self.assertNotIn(name, SET_FIELDS)

    def test_no_direct_write_outside_rights_manager(self):
        import os
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        pattern = re.compile(r'\.gui_(role|pw_hash)\s*=[^=]|setattr\([^)]*[\'"]gui_(role|pw_hash)[\'"]')
        found = set()
        for top in ('cli', 'web', 'prp', 'ax25', 'core', 'UserDB', 'gui', 'fnc', 'cfg'):
            for folder, _dirs, files in os.walk(os.path.join(root, top)):
                for name in files:
                    if name.endswith('.py'):
                        path = os.path.join(folder, name)
                        with open(path, encoding='utf-8') as file:
                            if pattern.search(file.read()):
                                found.add(os.path.relpath(path, root))
        self.assertEqual(found, {os.path.join('UserDB', 'rights_manager.py')})


class TestChangeOwnPassword(_Base):
    def setUp(self):
        super().setUp()
        self.db = _FakeDB({'MD1AAA': _client('MD1AAA')})
        self.assertEqual(rm.set_gui_access('MD1AAA', 'operator', PW, user_db=self.db), '')

    def test_with_the_old_password(self):
        self.assertEqual(rm.change_own_gui_password('MD1AAA', PW, 'netadmin-neu-2027', user_db=self.db,
                                                    by='MD1AAA (operator)'), '')
        self.assertEqual(rm.check_gui_login('MD1AAA', 'netadmin-neu-2027', self.db), 'operator')
        self.assertEqual(rm.check_gui_login('MD1AAA', PW, self.db), '')

    def test_wrong_old_password(self):
        self.assertEqual(rm.change_own_gui_password('MD1AAA', 'falsch-falsch', 'netadmin-neu-2027',
                                                    user_db=self.db), 'gui_err_old')
        self.assertEqual(rm.check_gui_login('MD1AAA', PW, self.db), 'operator')

    def test_same_and_rule_breaking_new(self):
        self.assertEqual(rm.change_own_gui_password('MD1AAA', PW, PW, user_db=self.db), 'gui_err_same')
        self.assertEqual(rm.change_own_gui_password('MD1AAA', PW, 'kurz', user_db=self.db), 'gui_pw_short')
        self.assertEqual(rm.check_gui_login('MD1AAA', PW, self.db), 'operator')

    def test_role_stays_and_blocked_fails(self):
        self.db.db['MD1AAA'].blocked = True
        self.assertEqual(rm.change_own_gui_password('MD1AAA', PW, 'netadmin-neu-2027', user_db=self.db),
                         'gui_err_old')



class TestAdminMinLength(_Base):
    """ KOORDINATION (SECURITY>KOORDINATION-433): 12 characters for a new or changed admin password; a shorter one
    stored before stays valid, the admin login gets a notice (once per call and day) """

    def setUp(self):
        super().setUp()
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.db = _FakeDB({'MD1AAA': _client('MD1AAA')})

    def notices(self):
        return [c for c in self.sec.notice.call_args_list if c.args[:2] == ('rights', 'gui_pw_short')]

    def test_admin_needs_12(self):
        self.assertEqual(rm.set_gui_access('MD1AAA', 'admin', 'elf-Zeichen', user_db=self.db), 'gui_pw_short_admin')
        self.assertFalse(self.db.db['MD1AAA'].gui_pw_hash)
        self.assertEqual(rm.set_gui_access('MD1AAA', 'operator', 'elf-Zeichen', user_db=self.db), '')
        self.assertEqual(rm.set_gui_access('MD1AAA', 'admin', 'zwoelf-Zeich', user_db=self.db), '')

    def test_own_change_to_short_refused(self):
        self.assertEqual(rm.set_gui_access('MD1AAA', 'admin', PW, user_db=self.db), '')
        self.assertEqual(rm.change_own_gui_password('MD1AAA', PW, 'elf-Zeichen', user_db=self.db),
                         'gui_pw_short_admin')
        self.assertEqual(rm.check_gui_login('MD1AAA', PW, self.db), 'admin')

    def test_stored_short_stays_valid_with_notice(self):
        self.assertEqual(rm.set_gui_access('MD1AAA', 'operator', 'elf-Zeichen', user_db=self.db), '')
        self.assertEqual(rm.set_gui_access('MD1AAA', 'admin', None, user_db=self.db), '')     # role only
        self.assertEqual(rm.check_gui_login('MD1AAA', 'elf-Zeichen', self.db), 'admin')
        notes = self.notices()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].kwargs['args'], {'call': 'MD1AAA', 'n': 12})
        self.assertIn('MD1AAA', notes[0].kwargs['key'])
        self.assertNotIn('elf-Zeichen', repr(notes[0]))

    def test_no_notice_long_or_not_admin_or_failed(self):
        self.assertEqual(rm.set_gui_access('MD1AAA', 'admin', PW, user_db=self.db), '')
        self.assertEqual(rm.check_gui_login('MD1AAA', PW, self.db), 'admin')
        self.assertEqual(rm.check_gui_login('MD1AAA', 'elf-Zeichen', self.db), '')
        self.assertEqual(self.notices(), [])
        self.assertFalse(rm.note_short_admin_password('MD1AAA', 'operator', 'kurz'))

    def test_texts(self):
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        self.assertEqual(len(STR_TABLE_RIGHTS['gui_pw_short_admin']), 11)
        self.assertTrue(all('{call}' in t and '{n}' in t for t in STR_TABLE_RIGHTS['sec_ntc_gui_pw_short']))
        from core.console_access import SYSWEB_ERRORS
        self.assertIn('gui_pw_short_admin', SYSWEB_ERRORS)


if __name__ == '__main__':
    unittest.main()
