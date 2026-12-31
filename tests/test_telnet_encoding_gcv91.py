"""
GCV-91 (Blackbox R83 E17.16, KOORDINATION>CORE-300): a new Telnet station got CP437 (the entry default), the
handbook (chapter 4) says UTF-8 is the default; with LANG RU / UA the texts came as blanks, because characters the
encoding cannot show were dropped silently ('ignore').
- A NEW Telnet station (no entry, or a held guest's volatile entry) gets UTF-8; a stored value stays; a radio /
  AX.25 station keeps the entry default as before.
- A character without a spelling is sent as '?' (visible) and counted; the CLI logs it once per connection.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from cli.cli_help.help_render import UNSHOWN, transliterate, transliterate_count
from cli.cli_main import cliMain


class _Ent:
    def __init__(self, enc='CP437', volatile=False):
        self.Encoding = enc
        if volatile:
            self.volatile = True


class _UDB:
    def __init__(self, db=None, held=()):
        self.db, self.held = dict(db or {}), set(held)

    def get_entry(self, call, add_new=True):
        if call in self.db:
            return self.db[call]
        if not add_new:
            return None
        if call in self.held:
            return _Ent(volatile=True)         # never stored, a new object each time
        self.db[call] = _Ent()
        return self.db[call]


def _conn(kind: str, udb: _UDB, call='MD3TLN'):
    c = object.__new__(AX25Conn)
    c.own_port = SimpleNamespace(port_kind=kind)
    c._userDB = udb
    c.to_call_str = call
    return c


class TelnetEncoding(unittest.TestCase):
    def test_new_telnet_station_gets_utf8(self):
        udb = _UDB()
        self.assertEqual(_conn('TELNET', udb)._get_user_db_ent().Encoding, 'UTF-8')
        self.assertEqual(udb.db['MD3TLN'].Encoding, 'UTF-8')

    def test_held_guest_gets_utf8_every_time(self):
        c = _conn('TELNET', _UDB(held=('MD3TLN',)))
        self.assertEqual(c._get_user_db_ent().Encoding, 'UTF-8')
        self.assertEqual(c._get_user_db_ent().Encoding, 'UTF-8')

    def test_stored_value_stays(self):
        for enc in ('CP437', 'LATIN_1', 'KOI8-R'):
            udb = _UDB({'MD3TLN': _Ent(enc)})
            self.assertEqual(_conn('TELNET', udb)._get_user_db_ent().Encoding, enc, enc)

    def test_radio_station_keeps_the_default(self):
        """ counter-check: AX.25 ports unchanged (CP437 as before) """
        for kind in ('AXIP', 'KISSSER', 'PORT', ''):
            self.assertEqual(_conn(kind, _UDB())._get_user_db_ent().Encoding, 'CP437', kind)

    def test_second_call_keeps_what_the_first_set(self):
        """ _set_user_db_ent later (same connection): the entry exists now, a changed value (ENC) stays """
        udb = _UDB()
        c = _conn('TELNET', udb)
        c._get_user_db_ent().Encoding = 'LATIN_1'
        self.assertEqual(c._get_user_db_ent().Encoding, 'LATIN_1')


class Unshown(unittest.TestCase):
    def test_cyrillic_in_cp437_is_visible(self):
        text, n = transliterate_count('Привет, MD3TLN', 'CP437')
        self.assertEqual(text, UNSHOWN * 6 + ', MD3TLN')
        self.assertEqual(n, 6)
        self.assertNotIn(b'  ', text.encode('CP437', 'ignore'))

    def test_spellings_stay_and_are_not_counted(self):
        self.assertEqual(transliterate_count('Grüße █', 'ascii'), ('Gruesse #', 0))
        self.assertEqual(transliterate('Grüße', 'UTF-8'), 'Grüße')
        self.assertEqual(transliterate_count('Привет', 'UTF-8'), ('Привет', 0))
        self.assertEqual(transliterate_count('Привет', 'KOI8-R'), ('Привет', 0))

    def test_unknown_encoding_name_unchanged(self):
        self.assertEqual(transliterate_count('Привет', 'NO-SUCH-CODEC'), ('Привет', 0))


class SendOutputLogsOnce(unittest.TestCase):
    """ DefaultCLI.send_output: '?' on the wire, one INFO line per connection (not per output) """

    def setUp(self):
        for name, val in (('cli_sidestop', False), ('state_index', 0), ('no_sidestop', lambda _s: True)):  # no stop
            p = mock.patch.object(cliMain.DefaultCLI, name, val)
            p.start()
            self.addCleanup(p.stop)

    def _cli(self, enc):
        cli = object.__new__(cliMain.DefaultCLI)
        cli._encoding = enc, 'ignore'
        cli._to_call = 'MD3TLN'
        cli.can_sidestop = False
        cli._connection = object()
        return cli

    def test_cp437_station_gets_question_marks_and_one_log_line(self):
        cli = self._cli('CP437')
        sent = []
        with mock.patch.object(cliMain, 'send_cli', lambda conn, data, **kw: sent.append(data)), \
                self.assertLogs(cliMain.logger.name, 'INFO') as logs:
            cli.send_output('Привет\r', env_vars=False)
            cli.send_output('Пока\r', env_vars=False)
        self.assertEqual(sent, [b'??????\r', b'????\r'])
        self.assertEqual(len([r for r in logs.output if "sent as '?'" in r]), 1, logs.output)

    def test_utf8_station_unchanged_no_log(self):
        cli = self._cli('UTF-8')
        sent = []
        with mock.patch.object(cliMain, 'send_cli', lambda conn, data, **kw: sent.append(data)), \
                mock.patch.object(cliMain.logger, 'info') as info:
            cli.send_output('Привет\r', env_vars=False)
        self.assertEqual(sent, ['Привет\r'.encode('UTF-8')])
        info.assert_not_called()


if __name__ == '__main__':
    unittest.main()
