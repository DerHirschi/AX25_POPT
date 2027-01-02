"""
R83-1 B6 (KOORDINATION>CORE-346): the charset chosen by hand in the status bar must apply to the RUNNING
connection at once - QSO window (channel_states 'encoding'), sending (chan.send), link holder, CLI - also without a
UserDB entry, and before the automatic finding (GCV-55). Before: the status bar wrote userdb.set_encoding only
(local only, only with an entry); the running link kept its charset, without an entry nothing happened.
Now chan.set_encoding (operator, local only like the link setters; a remote admin by S4) keeps it on the connection
(charset_manual). Harness of tests/test_net_chan_prio108 (net rights). Calls MD<n>xxx.
"""
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port import actions as A
from core.ui_port import commands as C
from core.ui_port.chan_port import state_row
import test_net_chan_prio108 as P


def _set(core, client, ch, enc, **kw):
    return C.COMMANDS['chan.set_encoding'].fnc(core, client, ch_id=ch, encoding=enc, **kw)


class TestRunningConnection(P.Base):
    def setUp(self):
        super().setUp()
        self.local = self.core.ui_clients.register('local', 'admin').id       # the window of this PoPT

    def test_without_userdb_entry_display_and_send(self):
        conn = self.conns[3]
        self.assertIsNone(conn.user_db_ent)
        _set(self.core, self.local, 3, 'LATIN_1')
        self.assertEqual(state_row(conn)['encoding'], 'LATIN_1')          # the QSO window decodes with it
        A._chan_send(self.core, self.local, ch_id=3, text='ä', encoding='', use_prp=True)
        self.assertEqual(conn.sent, [b'\xe4'])                            # sent with it, not UTF-8

    def test_hand_choice_before_the_entry_and_kept_there(self):
        conn = self.conns[3]
        conn.user_db_ent = SimpleNamespace(Encoding='CP437', encoding_src='auto')
        _set(self.core, self.local, 3, 'UTF-8')
        self.assertEqual(state_row(conn)['encoding'], 'UTF-8')
        self.assertEqual((conn.user_db_ent.Encoding, conn.user_db_ent.encoding_src), ('UTF-8', 'manual'))
        conn.user_db_ent.Encoding = 'CP437'                               # the entry changes later (other way)
        self.assertEqual(state_row(conn)['encoding'], 'UTF-8')            # the channel's choice stays

    def test_volatile_or_claimed_entry_not_written(self):
        for kind in ('volatile', 'claimed'):
            with self.subTest(kind):
                conn = self.conns[3]
                conn.user_db_ent = SimpleNamespace(Encoding='CP437', encoding_src='', volatile=kind == 'volatile')
                conn.call_unproven = kind == 'claimed'
                _set(self.core, self.local, 3, 'LATIN_1')
                self.assertEqual(conn.user_db_ent.Encoding, 'CP437')
                self.assertEqual(state_row(conn)['encoding'], 'LATIN_1')

    def test_cli_takes_it_and_no_automatic_change(self):
        from cli.cli_main.cliMain import DefaultCLI
        conn = self.conns[3]
        conn.cli._encoding = ('CP437', 'ignore')
        _set(self.core, self.local, 3, 'LATIN_1')
        self.assertEqual(conn.cli._encoding, ('LATIN_1', 'ignore'))
        fed = []
        fake = SimpleNamespace(_connection=conn, _charset_detect=SimpleNamespace(done=False, feed=fed.append),
                               _encoding=conn.cli._encoding, _logTag='')
        DefaultCLI._charset_feed(fake, 'Grüße'.encode('utf-8'))
        self.assertEqual((fed, fake._encoding), ([], ('LATIN_1', 'ignore')))

    def test_link_holder_sends_with_it(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        written = []
        fake = SimpleNamespace(link_holder_on=True, link_holder_timer=0, link_holder_interval=5,
                               link_holder_text='ä', charset_manual='LATIN_1', user_db_ent=None,
                               tx_buf_rawData=SimpleNamespace(buffer_write=written.append))
        AX25Conn._link_holder_cron(fake)
        self.assertEqual(written, [b'\xe4'])

    def test_unknown_encoding_refused(self):
        with self.assertRaisesRegex(ValueError, 'unknown encoding'):
            _set(self.core, self.local, 3, 'EBCDIC')
        self.assertEqual(getattr(self.conns[3], 'charset_manual', ''), '')


class TestRemote(P.Base):
    ARGS = {'ch_id': 3, 'encoding': 'UTF-8'}

    def test_net_operator_refused_admin_may(self):
        """ local only (no new net name without DEV-Security): a remote operator is refused before anything runs,
            a remote admin reaches it (S4, net_admin.refusal) """
        from core.ui_port import net_admin
        with self.assertRaisesRegex(C.CommandRefused, re.escape(net_admin.LOCAL_TEXT)):
            C.check('net', 'operator', 'chan.set_encoding', dict(self.ARGS))
        cmd, _args = C.check('net', 'admin', 'chan.set_encoding', dict(self.ARGS))
        self.assertIs(cmd, C.COMMANDS['chan.set_encoding'])

    def test_net_admin_and_declared(self):
        _set(self.core, self.admin, 3, 'UTF-8', uid='u3')
        self.assertEqual(state_row(self.conns[3])['encoding'], 'UTF-8')
        cmd = C.COMMANDS['chan.set_encoding']
        self.assertEqual((cmd.role, cmd.local_only), ('operator', True))
        self.assertEqual((cmd.args.get('uid'), cmd.args.get('gen')), ((str, ''), (int, 0)))
        from gui.guiMain.chan_refusal import CONN_BOUND
        self.assertIn('chan.set_encoding', CONN_BOUND)


class TestStatusBar(unittest.TestCase):
    def test_choice_goes_to_the_channel_also_without_entry(self):
        from gui.guiMain.frames import guiMain_ConnStatusFrame as F
        calls = []
        for row in ({'to_call': 'MD5ABC', 'userdb': None}, {'to_call': 'MD5ABC', 'userdb': {'name': 'x'}}):
            with self.subTest(row=bool(row['userdb'])), \
                    mock.patch.object(F, 'chan_call', lambda owner, name, **kw: calls.append((name, kw))), \
                    mock.patch.object(F, 'core_call', lambda *a, **kw: calls.append(('core_call', kw))):
                calls.clear()
                fake = SimpleNamespace(_gui_root=SimpleNamespace(channel_index=2),
                                       _station_with_entry=lambda: (row, bool(row['userdb'])),
                                       _stat_info_encoding_var=SimpleNamespace(get=lambda: 'LATIN_1'))
                F.ConnStatusBar._change_txt_encoding(fake)
                self.assertEqual(calls, [('chan.set_encoding', {'ch_id': 2, 'encoding': 'LATIN_1'})])


if __name__ == '__main__':
    unittest.main()
