import cli  # noqa: F401  (import order: avoids circular imports)
"""
U-2 (Luecken-Audit R42 Teil 6, KOORDINATION>CLI-73, SECURITY>CLI-25/26): auto SYS login to a neighbour that
still runs PoPT 2.127.11 ('Enter password chars> 2 5 1 4 3', no call in the prompt). Only with the switch
sys_pw_legacy_popt of this entry, on our own direct connection, our own SYS once right after the connect,
exactly one answer within the window. Every counter-check: no answer.
"""
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from cli.cli_main import cliMain as M
from cli_fake import make_cli

PW = 'ABCDEFGHIJ'
PROMPT = b'Welcome\rEnter password chars> 2 5 1 4 3\r'
ANSWER = b'BEADC\r'


class Base(unittest.TestCase):
    def setUp(self):
        M.LEGACY_AUTO_NOTE_THROTTLE = M.Throttle(interval=600)

    def cli(self, legacy=True, **conn_attrs):
        c, sent = make_cli('SYSOP', call='MD3NOD')     # auto login: SYSOP CLI only (NODE/BOX/MCAST: off)
        conn = c._connection
        conn.call_unproven = False
        conn.is_incoming_conn = False
        conn.requested_call = 'MD3NOD'
        conn.fixed_rights_level = ''
        conn.call_by_line = False
        conn.call_by_reconnect = False
        conn.call_by_alias = False
        conn._fwd_connect = None
        conn.tx_byte_count = 0
        conn.time_start = datetime.now()
        conn.own_port.is_guest_user = None
        for k, v in conn_attrs.items():
            setattr(conn, k, v)
        self.notes = []
        c._port_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=self.notes.append))
        ent = SimpleNamespace(sys_pw_autologin=True, sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], sys_pw_type='BAYCOM',
                              call_str='MD3NOD')
        if legacy is not None:
            ent.sys_pw_legacy_popt = legacy
        c._user_db_ent = ent
        c._sys_login = None
        c._gui_channel_status_change = lambda: None
        return c, sent

    @staticmethod
    def feed(c, data: bytes) -> str:
        c._raw_input = data
        return c._s6() or ''


class TestLegacyOn(Base):
    def test_own_sys_once_and_one_answer(self):
        c, sent = self.cli()
        self.assertTrue(c._baycom_auto_login())
        self.assertEqual(sent, [b'SYS\r'])                      # our own SYS, once
        c._connection.tx_byte_count = 4
        self.assertEqual(self.feed(c, PROMPT).encode(), ANSWER)
        self.assertIsNone(c._sys_login)
        self.assertEqual(self.feed(c, PROMPT), '')              # a second prompt: never answered
        self.assertEqual(sent, [b'SYS\r'])

    def test_c_text_blocks_before_the_prompt(self):
        c, _ = self.cli()
        c._baycom_auto_login()
        for _ in range(5):
            self.assertEqual(self.feed(c, b'Hello, this is the C-text of MD3NOD\r'), '')
        self.assertEqual(self.feed(c, PROMPT).encode(), ANSWER)

    def test_own_login_command_of_the_entry(self):
        c, sent = self.cli()
        c._user_db_ent.sys_pw_parm = [1, 0, 'PRIV']
        c._baycom_auto_login()
        self.assertEqual(sent, [b'PRIV\r'])


class TestCounterChecks(Base):
    def assertNoSys(self, c, sent):
        c._baycom_auto_login()
        self.assertEqual(sent, [])
        self.assertEqual(self.feed(c, PROMPT), '')

    def test_switch_off_or_missing(self):
        for legacy in (False, None, 1, 'yes'):                  # only True counts; old entries lack the field
            c, sent = self.cli(legacy=legacy)
            self.assertNoSys(c, sent)

    def test_call_changed_or_not_direct(self):
        for attrs in ({'call_by_line': True}, {'call_by_reconnect': True}, {'call_by_alias': True},
                      {'call_unproven': True}, {'_fwd_connect': SimpleNamespace(hops=[('MD4XYZ', 'C')])},
                      {'requested_call': 'MD3NOD-1'}, {'requested_call': None}, {'is_incoming_conn': True}):
            c, sent = self.cli(**attrs)
            self.assertNoSys(c, sent)

    def test_wrong_ssid_of_the_entry(self):
        c, sent = self.cli()
        c._user_db_ent.call_str = 'MD3NOD-2'
        self.assertNoSys(c, sent)

    def test_too_late_or_user_text_before(self):
        for attrs in ({'time_start': datetime.now() - timedelta(seconds=M.LEGACY_AUTO_SEND_S + 5)},
                      {'tx_byte_count': 12}, {'time_start': None}):
            c, sent = self.cli(**attrs)
            self.assertNoSys(c, sent)

    def test_md5_entry_never_takes_the_old_prompt(self):
        c, sent = self.cli()
        c._user_db_ent.sys_pw_type = 'MD5'
        self.assertNoSys(c, sent)

    def test_strict_prompt(self):
        for bad in (b'Enter password chars> 2 5 1 4 11\r', b'Enter password chars> 2 5 1 4\r',
                    b'Enter password chars> 2 5 1 4 3 6\r', b'Enter password chars> 0 5 1 4 3\r',
                    b'Enter password chars> 2 5 1 4 3 [1234567890]\r'):
            c, _ = self.cli()
            c._baycom_auto_login()
            self.assertEqual(self.feed(c, bad), '', bad)

    def test_window_over_and_note(self):
        c, sent = self.cli()
        c._baycom_auto_login()
        c._legacy_auto_until = time.monotonic() - 1
        self.assertEqual(self.feed(c, PROMPT), '')
        self.assertIsNone(c._sys_login)
        self.assertEqual(len(self.notes), 1)
        self.assertIn('MD3NOD', self.notes[0])
        self.assertIn('2.127.11', self.notes[0])
        self.assertNotIn('BEADC', ''.join(self.notes))
        self.assertEqual(self.feed(c, PROMPT), '')              # no new try on this connection
        self.assertEqual(sent, [b'SYS\r'])

    def test_user_typed_after_our_sys(self):
        c, _ = self.cli()
        c._baycom_auto_login()
        c._connection.tx_byte_count = 4 + len(b'C MD4XYZ\r')
        self.assertEqual(self.feed(c, PROMPT), '')
        self.assertEqual(len(self.notes), 1)

    def test_note_throttled(self):
        for _ in range(3):
            c, _ = self.cli()
            c._baycom_auto_login()
            c._legacy_auto_until = time.monotonic() - 1
            self.feed(c, PROMPT)
        self.assertEqual(len(self.notes), 1)

    def test_check_raises_fail_closed(self):
        c, sent = self.cli()
        c._auto_login_allowed = MagicMock(side_effect=RuntimeError('x'))
        self.assertFalse(c._legacy_auto_login_ok())

    def test_without_switch_the_new_prompts_still_work(self):
        """ counter-check: the normal auto login (prompt with the call) is unchanged """
        c, sent = self.cli(legacy=False)
        c._baycom_auto_login()
        self.assertEqual(sent, [])
        self.assertEqual(self.feed(c, b'MD3NOD> 2 5 1 4 3\r').encode(), ANSWER)


if __name__ == '__main__':
    unittest.main()
