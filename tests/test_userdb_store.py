"""DEV-UserDB R0: characterization tests of UserDB load/save (UserDB/UserDBmain.py).

Pins the behaviour that stays: JSON round trip, fallback to the old pickle file, unknown fields,
SSID lookup. All calls are invented (MD<n>xxx); everything runs in an empty temp data dir.
"""
import json
import os
import pickle
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from tests.log_assert import assert_no_logs


OLD_FIELDS = (
    'AXIP_reported',                                    # PRIO 122 S2 (UDS1 field A), new field
    'heard_reported',                                   # PRIO 122 S3a (UDS1 field G), new field
    'wp_rev',                                           # PRIO 122 S4 (WP out), new field
    'ansi',                                             # USERDB-139 (auto / yes / no), new field
    'encoding_src',                                     # GCV-55 ('' / sid / auto / manual), new field
    'AXIP', 'Alias', 'BBS', 'CText', 'Call', 'Connects', 'Distance', 'Email', 'Encoding', 'HTTP', 'Info', 'LOC',
    'Land', 'Language', 'Lat', 'Lon', 'NODE', 'Name', 'Other', 'PRmail', 'QRG1', 'QRG2', 'QRG3', 'QRG4', 'QRG5',
    'QTH', 'SSID', 'Software', 'Sysop_Call', 'TYP', 'ZIP', 'auth_password', 'bbs_newUser', 'bbs_pw', 'bbs_pw_type',
    'blocked', 'call_str',
    'cli_sidestop', 'last_conn', 'last_edit', 'max_pac', 'pac_len', 'prp_auto_login', 'prp_cli_esc_always',
    'prp_handshake_always', 'rights', 'routes', 'software_str', 'sys_pw', 'sys_pw_autologin', 'sys_pw_parm', 'sys_pw_type',
    'sys_pw_legacy_popt',                   # U-2 (local only)
    'telnet_access', 'telnet_pw_hash', 'telnet_pw_set',
    'gui_role', 'gui_pw_hash', 'gui_pw_set', 'web_state', 'web_pw_hash', 'web_pw_set',
    'mail_access', 'mail_pw', 'mail_pw_set',  # POP3 (USERDB-68, local only)
    'sys_profile', 'sys_profile_seen',      # PRIO 62 SP1 (local only)
    'game_invite',                          # PRIO 79 (local only)
    'comp_peer',                            # COMP of DEV-FileTransfer (local only)
    'ab_member', 'ab_fav', 'ab_note',       # PRIO 86 E7 address book (local only)
    'mail_hint',                            # PRIO 90 mail footer hint (local only)
    'udb_private',                          # PRIO 91 UDS1 UDB PRIVAT (local only)
    'meta', 'rev',                          # A3 S0 model v2
    'prp_pw_sha256',                        # N169 PRP secret apart from the SYS password (local only)
    'ftp_code_secret', 'ftp_code_set',      # P145 F3 FTP one-time code secret (local only)
    'prp_pw_len_ok',                        # K-4 (R71): bool, the PRP password had >= 10 characters (local only)
)


def _write_json(data, path='data/UserDB.json'):
    with open(path, 'w') as file:
        json.dump(data, file)


def _new_db():
    from UserDB.UserDBmain import UserDB
    return UserDB()


class UserDBLoadTest(TmpDataDirMixin, unittest.TestCase):
    def test_no_files_gives_only_all_entry(self):
        db = _new_db()
        self.assertEqual(list(db.db.keys()), ['ALL'])

    def test_json_roundtrip(self):
        _write_json({'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'Name': 'Erika',
                                'QTH': 'Musterstadt', 'LOC': 'JO50AB', 'Connects': 3}})
        db = _new_db()
        ent = db.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.Name, ent.QTH, ent.LOC, ent.Connects), ('Erika', 'Musterstadt', 'JO50AB', 3))
        db.save_data()
        db2 = _new_db()
        self.assertEqual(db2.get_entry('MD1ABC', add_new=False).Name, 'Erika')

    def test_unknown_fields_are_dropped_on_load(self):
        # Behaviour of all versions so far (report U12); kept until the format round R2.
        _write_json({'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'no_such_field': 1}})
        db = _new_db()
        self.assertFalse(hasattr(db.get_entry('MD1ABC', add_new=False), 'no_such_field'))

    def test_old_pickle_is_read_when_json_is_missing(self):
        with open('data/UserDB.popt', 'wb') as file:
            pickle.dump({'MD2ABC': {'call_str': 'MD2ABC', 'Call': 'MD2ABC', 'SSID': 0, 'Name': 'Otto'}}, file, 2)
        db = _new_db()
        self.assertEqual(db.get_entry('MD2ABC', add_new=False).Name, 'Otto')

    def test_repair_of_call_and_ssid_from_key(self):
        _write_json({'MD3ABC-2': {'call_str': 'MD3ABC-2', 'Name': 'X'}})
        ent = _new_db().get_entry('MD3ABC-2', add_new=False)
        self.assertEqual((ent.Call, ent.SSID), ('MD3ABC', 2))


class UserDBLookupTest(TmpDataDirMixin, unittest.TestCase):
    def test_ssid_lookup_falls_back_to_base_entry(self):
        db = _new_db()
        base = db.get_entry('MD4ABC', add_new=True)
        self.assertIs(db.get_entry('MD4ABC-7', add_new=True), base)

    def test_ssid_entry_is_preferred_when_it_exists(self):
        db = _new_db()
        ssid_ent = db.get_entry('MD5ABC-1', add_new=True)      # heard with SSID first
        base = db._new_entry('MD5ABC')
        self.assertIsNot(ssid_ent, base)
        self.assertIs(db.get_entry('MD5ABC-1', add_new=False), ssid_ent)

    def test_invalid_call_is_not_added(self):
        db = _new_db()
        self.assertFalse(db.get_entry('MD1ABCDEFG', add_new=True))
        self.assertNotIn('MD1ABCDEFG', db.db)


class UserDBSaveTest(TmpDataDirMixin, unittest.TestCase):
    def test_save_writes_all_fields_of_each_entry(self):
        """ B19: a field left out holds the class default (the load gives it back) """
        from UserDB.UserDBmain import Client, SNAPSHOT_KEEP
        db = _new_db()
        db.get_entry('MD6ABC', add_new=True).Name = 'Anna'
        db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as file:
            data = json.load(file)
        self.assertEqual(data['MD6ABC']['Name'], 'Anna')
        fields = {a for a in dir(Client) if '__' not in a and not callable(getattr(Client, a))}
        ent = db.get_entry('MD6ABC', add_new=False)
        for name in fields - set(data['MD6ABC']):
            self.assertNotIn(name, SNAPSHOT_KEEP)
            self.assertEqual(getattr(Client, name), getattr(ent, name), name)
        self.assertLessEqual(SNAPSHOT_KEEP & fields, set(data['MD6ABC']))
        self.assertEqual(sorted(os.listdir('data')), ['UserDB.json', 'userdata'])


class UserDBBrokenFileTest(TmpDataDirMixin, unittest.TestCase):
    """ Report U1: a broken UserDB.json led to an empty DB that the next save wrote over the file. """
    GOOD = {'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'Name': 'Erika'}}

    def _broken(self, content=b'{"MD1ABC": {"Name": "Eri'):
        with open('data/UserDB.json', 'wb') as file:
            file.write(content)

    def test_good_load_writes_backup(self):
        _write_json(self.GOOD)
        _new_db()
        with open('data/UserDB.json.bak', encoding='utf-8') as file:
            self.assertEqual(json.load(file), self.GOOD)

    def test_broken_file_is_kept_and_not_overwritten_by_save(self):
        self._broken()
        db = _new_db()
        corrupt = [n for n in os.listdir('data') if n.startswith('UserDB.json.corrupt-')]
        self.assertEqual(len(corrupt), 1)
        self.assertEqual(self.read_bytes('data/' + corrupt[0]), b'{"MD1ABC": {"Name": "Eri')
        db.save_data()          # the broken original stays available as the copy
        self.assertEqual(self.read_bytes('data/' + corrupt[0]), b'{"MD1ABC": {"Name": "Eri')

    def test_broken_file_loads_backup_of_last_good_start(self):
        _write_json(self.GOOD)
        _new_db()                                   # good start -> backup
        self._broken()
        db = _new_db()
        self.assertEqual(db.get_entry('MD1ABC', add_new=False).Name, 'Erika')

    def test_two_broken_starts_keep_two_copies(self):
        self._broken(b'garbage 1')
        _new_db()
        self._broken(b'garbage 2')
        _new_db()
        corrupt = sorted(n for n in os.listdir('data') if n.startswith('UserDB.json.corrupt-'))
        self.assertEqual(len(corrupt), 2)

    def test_not_a_dict_counts_as_broken(self):
        self._broken(b'[1, 2, 3]')
        db = _new_db()
        self.assertEqual(list(db.db.keys()), ['ALL'])
        self.assertTrue(any(n.startswith('UserDB.json.corrupt-') for n in os.listdir('data')))

    def test_empty_file_is_a_new_db_without_copy(self):
        self._broken(b'')
        db = _new_db()
        self.assertEqual(list(db.db.keys()), ['ALL'])
        self.assertEqual(sorted(os.listdir('data')), ['UserDB.json', 'userdata'])

    def test_empty_file_loads_backup_and_keeps_it(self):
        _write_json(self.GOOD)
        _new_db()                                   # good start -> backup
        for content in (b'', b'  \n'):
            self._broken(content)
            db = _new_db()
            self.assertEqual(db.get_entry('MD1ABC', add_new=False).Name, 'Erika')
            with open('data/UserDB.json.bak', encoding='utf-8') as file:
                self.assertEqual(json.load(file), self.GOOD)

    def test_empty_dict_does_not_replace_backup(self):
        _write_json(self.GOOD)
        _new_db()
        _write_json({})
        _new_db()
        with open('data/UserDB.json.bak', encoding='utf-8') as file:
            self.assertEqual(json.load(file), self.GOOD)

    def test_empty_file_after_empty_start_survives_two_starts(self):
        _write_json(self.GOOD)
        _new_db()
        self._broken(b'')
        db = _new_db()
        db.save_data()                              # writes the restored entries again
        db = _new_db()
        self.assertEqual(db.get_entry('MD1ABC', add_new=False).Name, 'Erika')

    def test_unreadable_file_blocks_saving(self):
        from unittest.mock import patch
        _write_json(self.GOOD)
        real_open = open

        def fake_open(path, *args, **kwargs):
            if path == 'data/UserDB.json' and 'r' in (args[0] if args else kwargs.get('mode', 'r')):
                raise PermissionError(13, 'Permission denied')
            return real_open(path, *args, **kwargs)
        with patch('builtins.open', fake_open):
            db = _new_db()
        db.get_entry('MD9XYZ', add_new=True)
        db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as file:
            self.assertEqual(json.load(file), self.GOOD)

    def test_new_install_logs_no_error(self):
        from cfg.logger_config import logger
        with assert_no_logs(self, logger, level='ERROR'):
            _new_db()


class UserDBTimeFieldsTest(TmpDataDirMixin, unittest.TestCase):
    """ Report U2/U3: save_data wrote 'now' as last connection of never connected stations;
    last_edit of every new entry was the program start. """

    def test_never_connected_stays_empty_after_save_and_load(self):
        db = _new_db()
        db.get_entry('MD1ABC', add_new=True)
        db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as file:
            self.assertIsNone(json.load(file)['MD1ABC']['last_conn'])
        self.assertIsNone(_new_db().get_entry('MD1ABC', add_new=False).last_conn)

    def test_datetime_last_conn_is_still_converted(self):
        from datetime import datetime
        db = _new_db()
        db.get_entry('MD1ABC', add_new=True).last_conn = datetime(2026, 1, 2, 10, 11, 12)
        db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as file:
            self.assertEqual(json.load(file)['MD1ABC']['last_conn'], '02.01.26 10:11:12')

    def test_new_entry_gets_its_own_last_edit(self):
        from unittest.mock import patch
        db = _new_db()
        with patch('UserDB.UserDBmain.conv_time_DE_str', return_value='19.12.26 18:00:00'):
            ent = db.get_entry('MD2ABC', add_new=True)
        self.assertEqual(ent.last_edit, '19.12.26 18:00:00')
        self.assertIn('last_edit', vars(ent))


class ClientDefaultsTest(unittest.TestCase):
    """ Report U4: mutable class defaults were shared between entries. """

    def test_lists_are_not_shared(self):
        from UserDB.UserDBmain import Client
        a, b = Client(), Client()
        for name in ('NODE', 'BBS', 'Other', 'routes', 'sys_pw_parm'):
            getattr(a, name).append('MD1ABC')
            self.assertNotIn('MD1ABC', getattr(b, name), name)
            self.assertNotIn('MD1ABC', getattr(Client, name), name)

    def test_defaults_unchanged(self):
        from UserDB.UserDBmain import Client
        c = Client()
        self.assertEqual((c.NODE, c.BBS, c.Other, c.routes, c.sys_pw_parm), ([], [], [], [], [5, 80, 'SYS']))

    def test_saved_field_names_unchanged(self):
        # field set of a saved entry as of ai-dev@cb98a6f8 (52 fields)
        from cfg.cfg_fnc import convert_obj_to_dict
        from UserDB.UserDBmain import Client
        self.assertEqual(sorted(convert_obj_to_dict(Client())), sorted(OLD_FIELDS))


class UserDBConcurrencyTest(TmpDataDirMixin, unittest.TestCase):
    """ Report U5: entries added by another thread while save_data() iterates. """

    def test_add_from_other_thread_during_save(self):
        import threading
        from UserDB.UserDBmain import Client
        db = _new_db()
        started = []

        class _Trigger(Client):
            @property
            def Name(self):
                # read while save_data() snapshots the entries: a port thread adds a station now
                if not started:
                    worker = threading.Thread(target=db.get_entry, args=('MD9NEW',), kwargs={'add_new': True})
                    started.append(worker)
                    worker.start()
                    worker.join(0.3)        # with the lock it waits until the snapshot is done
                return 'x'

        for n in range(5):
            db.db[f'MD{n}ABC'] = Client()
        db.db['MD1TRG'] = _Trigger()
        from cfg.logger_config import logger
        with self.assertLogs(logger, level='INFO') as logs:
            db.save_data()
        started[0].join(2)
        self.assertFalse([r for r in logs.records if r.levelname == 'ERROR'], logs.output)
        with open('data/UserDB.json', encoding='utf-8') as file:
            saved = json.load(file)
        self.assertIn('MD1TRG', saved)
        self.assertIn('MD9NEW', db.db)


class UserDBLogTest(TmpDataDirMixin, unittest.TestCase):
    def test_new_entry_is_not_logged_on_info(self):
        from cfg.logger_config import logger
        db = _new_db()
        with self.assertLogs(logger, level='DEBUG') as logs:
            db.get_entry('MD7ABC', add_new=True)
        self.assertEqual([r.levelname for r in logs.records], ['DEBUG'])


class _NoCtx:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class UserDBViewTest(TmpDataDirMixin, unittest.TestCase):
    """ R1 / N10 F6/F7: public_info, sysop_info and search for the CLI (USER <call>, UDB). """

    def setUp(self):
        super().setUp()
        from unittest.mock import patch
        from userdb_fixtures import write_userdb_fixture, OWN_LOCATOR
        write_userdb_fixture()
        self.db = _new_db()
        patcher = patch('UserDB.UserDBmain.POPT_CFG.get_guiCFG_locator', return_value=OWN_LOCATOR)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_public_info_free_list(self):
        info = self.db.public_info('md1abc')
        self.assertEqual(info, {'call': 'MD1ABC', 'name': 'Max', 'qth': 'Musterstadt', 'loc': 'JO40AB',
                                'zip': '12345', 'land': 'DL', 'home_bbs': 'MD1ABC@MD1BBS.#XX.YYY.DEU.EU',
                                'http': 'www.example.org', 'typ': 'SYSOP', 'software': 'PoPT-2.127',
                                'distance': info['distance']})
        self.assertIsInstance(info['distance'], float)
        self.assertGreater(info['distance'], 0)

    def test_public_info_never_contains_secrets(self):
        from userdb_fixtures import USERDB_FIXTURE, SECRETS
        for call in USERDB_FIXTURE:
            text = repr(self.db.public_info(call))
            for secret in SECRETS:
                self.assertNotIn(secret, text, call)

    def test_ssid_takes_personal_data_from_base_call(self):
        info = self.db.public_info('MD1ABC-7')
        self.assertEqual((info['call'], info['name'], info['typ'], info['software']),
                         ('MD1ABC-7', 'Max', 'NODE', 'PoPT-Node'))

    def test_unknown_ssid_falls_back_to_base_entry(self):
        info = self.db.public_info('MD1ABC-9')
        self.assertEqual((info['call'], info['name'], info['typ']), ('MD1ABC-9', 'Max', 'SYSOP'))

    def test_ssid_entry_without_base_entry(self):
        info = self.db.public_info('MD2XYZ-3')
        self.assertEqual((info['name'], info['loc']), ('Anna', 'JO41'))

    def test_empty_and_unknown(self):
        self.assertEqual(self.db.public_info('MD3EMP'), {'call': 'MD3EMP'})
        self.assertIsNone(self.db.public_info('MD9NOT'))
        self.assertIsNone(self.db.public_info('ALL'))
        self.assertIsNone(self.db.public_info(''))
        self.assertNotIn('MD9NOT', self.db.db)          # a lookup never creates an entry

    def test_bad_values_are_cleaned(self):
        info = self.db.public_info('MD4BAD')
        self.assertEqual(info['name'], 'Ev il Name-that-is-f')
        self.assertEqual(info['qth'], 'A B')
        self.assertNotIn('loc', info)                   # ZZ99ZZ is no locator
        self.assertNotIn('distance', info)              # no stale Distance value
        self.assertNotIn('software', info)              # a list is no text

    def test_no_distance_without_own_locator(self):
        from unittest.mock import patch
        with patch('UserDB.UserDBmain.POPT_CFG.get_guiCFG_locator', return_value=''):
            self.assertNotIn('distance', self.db.public_info('MD1ABC'))

    def test_sysop_info_adds_private_fields_but_no_passwords(self):
        info = self.db.sysop_info('MD1ABC')
        for key in ('email', 'info', 'axip', 'lat', 'lon', 'rights_level', 'connects', 'node', 'bbs',
                    'telnet_access', 'sysop_call'):
            self.assertIn(key, info)
        self.assertEqual(info['axip'], '192.0.2.17:10093')
        self.assertEqual(info['rights_level'], 'admin')
        self.assertEqual(info['entry'], 'MD1ABC')
        text = repr(info)
        for secret in ('secret-pw', 'auth-secret', 'hash$abc'):
            self.assertNotIn(secret, text)
        info = self.db.sysop_info('MD5SYS')
        self.assertEqual((info['rights_level'], info['blocked']), ('custom', True))
        self.assertIsNone(self.db.sysop_info('MD9NOT'))

    def test_search(self):
        self.assertEqual(self.db.search('md1*'), (['MD1ABC', 'MD1ABC-7'], 2))
        self.assertEqual(self.db.search('MD', 2), (['MD1ABC', 'MD1ABC-7'], 6))
        self.assertEqual(self.db.search('XX'), ([], 0))
        calls, total = self.db.search('')
        self.assertNotIn('ALL', calls)
        self.assertEqual(total, 6)
        self.assertEqual(self.db.search('MD', 0), ([], 6))

    def test_saved_file_unchanged_by_views(self):
        self.db.save_data()
        before = self.read_bytes('data/UserDB.json')
        self.db.public_info('MD1ABC-9')
        self.db.sysop_info('MD1ABC')
        self.db.search('MD')
        self.db.save_data()
        self.assertEqual(self.read_bytes('data/UserDB.json'), before)


class UserDBRightLevelTest(TmpDataDirMixin, unittest.TestCase):
    """ U18: the rights editor shows which entries a rename/delete touches. """

    def test_rename_returns_changed_calls_and_lists_by_level(self):
        db = _new_db()
        for call, rights in (('MD1ABC', 'friends'), ('MD2ABC', 'friends'), ('MD3ABC', 'basic'),
                             ('MD4ABC', {'no_login': []})):
            db.get_entry(call, add_new=True).rights = rights
        self.assertEqual(db.get_calls_by_right_level('friends'), ['MD1ABC', 'MD2ABC'])
        self.assertEqual(db.rename_right_level('friends', 'pals'), ['MD1ABC', 'MD2ABC'])
        self.assertEqual(db.get_calls_by_right_level('pals'), ['MD1ABC', 'MD2ABC'])
        self.assertEqual(db.get_calls_by_right_level('friends'), [])
        self.assertEqual(db.rename_right_level('nothing', 'x'), [])

    def test_clear_right_level_on_delete(self):
        db = _new_db()
        for call, rights in (('MD1ABC', 'friends'), ('MD1ABC-7', 'friends'), ('MD3ABC', 'basic')):
            db.get_entry(call, add_new=True, with_ssid=True).rights = rights
        self.assertEqual(db.clear_right_level('friends'), ['MD1ABC', 'MD1ABC-7'])
        self.assertIsNone(db.get_entry('MD1ABC', add_new=False).rights)
        self.assertEqual(db.get_entry('MD3ABC', add_new=False).rights, 'basic')
        self.assertEqual(db.get_calls_by_right_level('friends'), [])


class UserDBCopySysopDataTest(TmpDataDirMixin, unittest.TestCase):
    """ U16: update_var_fm_dbentry (sysop data onto his node/BBS entries) copied private fields too. """

    def test_private_fields_are_not_copied(self):
        db = _new_db()
        sysop = db.get_entry('MD1ABC', add_new=True)
        sysop.TYP, sysop.Name, sysop.QTH = 'SYSOP', 'Max', 'Musterstadt'
        sysop.rights, sysop.blocked, sysop.auth_password = 'admin', True, 'pw-secret'
        sysop.telnet_access, sysop.telnet_pw_hash, sysop.prp_auto_login = 'password', 'hash$x', True
        node = db.get_entry('MD1NOD', add_new=True)
        node.TYP = 'NODE'
        db.update_var_fm_dbentry('MD1ABC', 'MD1NOD')
        self.assertEqual((node.Name, node.QTH), ('NODE-Max', 'Musterstadt'))     # public data as before
        self.assertIsNone(node.rights)
        self.assertFalse(node.blocked)
        self.assertIsNone(node.auth_password)
        self.assertEqual((node.telnet_access, node.telnet_pw_hash, node.prp_auto_login), ('', None, False))

    def test_local_only_fields_are_client_fields(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS, Client
        self.assertTrue(all(hasattr(Client, f) for f in LOCAL_ONLY_FIELDS))
        for field in ('sys_pw_type', 'bbs_pw', 'bbs_pw_type'):          # BBS login (review R18 S-a)
            self.assertIn(field, LOCAL_ONLY_FIELDS)


class UserDBLoginFieldsTest(TmpDataDirMixin, unittest.TestCase):
    """ GUI/web login fields (DEV-Core §7.8, DEV-Web W1): saved and loaded, old files without them load with
    the defaults, never public, never copied to other entries. Values invented. """

    def test_saved_loaded_and_defaults(self):
        db = _new_db()
        ent = db.get_entry('MD1ABC', add_new=True)
        old = db.get_entry('MD2ABC', add_new=True)
        self.assertEqual((old.gui_role, old.web_state, old.web_pw_hash, old.web_pw_set), ('', '', None, ''))
        ent.gui_role, ent.web_state, ent.web_pw_hash, ent.web_pw_set = 'viewer', 'pending', 'pbkdf2$x', '2026-12-20'
        db.save_data()
        db2 = _new_db()
        ent2 = db2.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent2.gui_role, ent2.web_state, ent2.web_pw_hash, ent2.web_pw_set),
                         ('viewer', 'pending', 'pbkdf2$x', '2026-12-20'))

    def test_private_and_local_only(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        db = _new_db()
        for field in ('gui_role', 'gui_pw_hash', 'gui_pw_set', 'web_state', 'web_pw_hash', 'web_pw_set'):
            self.assertIn(field, LOCAL_ONLY_FIELDS)
            self.assertIn(field, db.not_public_vars)
        sysop = db.get_entry('MD1ABC', add_new=True)
        sysop.TYP, sysop.gui_role, sysop.web_pw_hash = 'SYSOP', 'admin', 'pbkdf2$x'
        node = db.get_entry('MD1NOD', add_new=True)
        node.TYP = 'NODE'
        db.update_var_fm_dbentry('MD1ABC', 'MD1NOD')
        self.assertEqual((node.gui_role, node.web_pw_hash), ('', None))
        info = db.sysop_info('MD1ABC')
        self.assertFalse({'gui_role', 'web_state', 'web_pw_hash', 'web_pw_set'} & set(info))


if __name__ == '__main__':
    unittest.main()
