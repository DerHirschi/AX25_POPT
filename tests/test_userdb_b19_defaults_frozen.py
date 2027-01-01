""" B19 KANN (SECURITY>USERDB-65): UserDB.json leaves out values at the class default of Client, so the
load of a later version gives that version's default back. A changed default must be a decision: this test
freezes them. Change FROZEN only together with a note why a stored station may take the new value (for a field
outside SNAPSHOT_KEEP every saved entry takes it). """
import unittest

from UserDB.UserDBmain import Client, SNAPSHOT_KEEP

FROZEN = {
    'AXIP': ('', 0),
    'AXIP_reported': '',
    'Alias': '',
    'BBS': [],
    'CText': '',
    'Call': 'NOCALL',
    'Connects': 0,
    'Distance': 0,
    'Email': '',
    'Encoding': 'CP437',
    'encoding_src': '',             # GCV-55: new field, '' = not known how the value came (old entries too)
    'HTTP': '',
    'Info': '',
    'LOC': '',
    'Land': '',
    'Language': -1,
    'Lat': 0,
    'Lon': 0,
    'NODE': [],
    'Name': '',
    'Other': [],
    'PRmail': '',
    'QRG1': '',
    'QRG2': '',
    'QRG3': '',
    'QRG4': '',
    'QRG5': '',
    'QTH': '',
    'SSID': 0,
    'Software': '',
    'Sysop_Call': '',
    'TYP': '',
    'ZIP': '',
    'ab_fav': False,
    'ab_member': False,
    'ab_note': '',
    'auth_password': None,
    'bbs_newUser': True,
    'bbs_pw': '',
    'bbs_pw_type': 'OFF',
    'blocked': False,
    'call_str': 'NOCALL',
    'cli_sidestop': 20,
    'comp_peer': '',
    'ftp_code_secret': None,
    'ftp_code_set': None,
    'game_invite': 'off',
    'gui_pw_hash': None,
    'gui_pw_set': '',
    'gui_role': '',
    'heard_reported': '',
    'last_conn': None,
    'mail_access': False,
    'mail_hint': {},
    'mail_pw': '',
    'mail_pw_set': '',
    'ansi': 'auto',     # USERDB-139: new; a station stored without it means auto (the core decides), as before
    'max_pac': 0,
    'meta': {},
    'pac_len': 0,
    'prp_auto_login': False,
    'prp_cli_esc_always': None,
    'prp_handshake_always': None,
    'prp_pw_len_ok': None,
    'prp_pw_sha256': None,
    'rev': 0,
    'rights': None,
    'routes': [],
    'software_str': '',
    'sys_profile': '',
    'sys_profile_seen': '',
    'sys_pw': '',
    'sys_pw_autologin': False,
    'sys_pw_legacy_popt': False,
    'sys_pw_parm': [5, 80, 'SYS'],
    'sys_pw_type': 'BAYCOM',
    'telnet_access': '',
    'telnet_pw_hash': None,
    'telnet_pw_set': '',
    'udb_private': False,
    'web_pw_hash': None,
    'web_pw_set': '',
    'web_state': '',
    'wp_rev': 0,
}


class TestClientDefaultsFrozen(unittest.TestCase):
    def test_defaults_unchanged(self):
        now = {k: getattr(Client, k) for k in FROZEN}
        self.assertEqual(FROZEN, now)

    def test_no_new_field_unfrozen(self):
        """ a new class field gets its default here (or SNAPSHOT_KEEP when the load must always see it) """
        names = {n for n in vars(Client) if '__' not in n and not callable(getattr(Client, n))
                 and not isinstance(vars(Client)[n], (staticmethod, classmethod, property))}
        self.assertEqual(set(), names - set(FROZEN) - SNAPSHOT_KEEP)

    def test_login_switches_kept(self):
        for name in ('sys_pw_type', 'bbs_pw_type', 'sys_pw_legacy_popt', 'prp_handshake_always',
                     'prp_cli_esc_always'):
            self.assertIn(name, SNAPSHOT_KEEP)


if __name__ == '__main__':
    unittest.main()
