import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
WinSTOP cooperation (planung/WINSTOP_ANALYSE.md, coordinator R39/R40):
  A  station IDs: {WinSTOPConv-..} is a converse (nothing sent), [WinSTOPBox-1.05-] a BBS without flags
  B  name exchange: '?' -> //N, //QTH, //LOC; //SI asked and answered; //CITY, //LOCATOR stored;
     TEL/BIRTHDAY ignored; switches per station (stat_parm_winstop)
  C  character set flags 1 and 2: umlauts written out (codec 'ASCII-AE', 'C64' for now the same)
Real UserCLI on a fake connection; invented calls, places and locators only.
"""
import codecs
import unittest
from unittest import mock
import unittest.mock
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import STATION_ID_ENCODING, STATION_ID_ENCODING_REV, ENCODINGS
from cli import cli_winstop
from cli.cliStationIdent import get_station_id_obj
from cli_fake import make_cli

QTH = 'Musterstadt'
LOC = 'JO00AA12'


class TestStationIds(unittest.TestCase):
    def test_winstop_conv_is_a_converse(self):
        ident = get_station_id_obj('{WinSTOPConv-1.05-0?}')
        self.assertEqual(ident.typ, 'CONVERS')
        self.assertIsNone(ident.knows_me)                   # '?' never makes it send anything
        self.assertEqual(cli_winstop.name_lines(ident, 'Otto', QTH, LOC, dict(cli_winstop.DEFAULTS)), '')

    def test_winstop_box_without_flags(self):
        ident = get_station_id_obj('[WinSTOPBox-1.05-]')
        self.assertEqual(ident.typ, 'BBS')
        self.assertEqual(ident.feat_flag, [])               # no forward
        # other boxes without '$' are still refused
        self.assertIsNone(get_station_id_obj('[FBB-7.0.11-AB1FHMRX]'))
        self.assertIsNone(get_station_id_obj('[FBB-7.0.11-]'))
        self.assertEqual(get_station_id_obj('[FBB-7.0.11-AB1FHMRX$]').typ, 'BBS')

    def test_other_ids_unchanged(self):
        self.assertEqual(get_station_id_obj('{WinSTOP-1.05-0?}').typ, 'SYSOP')
        self.assertEqual(get_station_id_obj('{WinSTOPNode-1.05-0}').typ, 'NODE')


def run(c, sent, line: bytes) -> str:
    sent.clear()
    c.cli_exec(line + b'\r')
    return b''.join(sent).decode('utf-8', 'ignore')


class TestNameExchange(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('SYSOP', call='MD2WIN')
        self.c.change_cli_state(1)
        self.stat = {'stat_parm_Call': 'MD1NODE', 'stat_parm_Name': 'Otto'}
        self.c._connection.get_stat_cfg = self.stat
        self.c._connection.stat_cfg_borrowed = False
        self.ent = self.c._user_db_ent
        self.ent.Name, self.ent.QTH, self.ent.LOC = 'Erna', 'Testort', 'JO11BB'
        self.ent.last_edit = ''
        self.ent.call_str, self.ent.Distance = 'MD2WIN', 0
        p = patch('cli.cli_main.cliMain.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.get_guiCFG_qth.return_value = QTH
        cfg.get_guiCFG_locator.return_value = LOC

    def test_question_mark_sends_name_qth_loc_to_winstop(self):
        out = run(self.c, self.sent, b'{WinSTOP-1.05-0?}')
        self.assertIn('\r//N Otto\r//QTH Musterstadt\r//LOC JO00AA\r', out)
        self.assertNotIn('//SI', out)                       # name, QTH, locator known

    def test_switches_qth_loc_off(self):
        self.stat[cli_winstop.WINSTOP_KEY] = {'qth': False, 'loc': False}
        out = run(self.c, self.sent, b'{WinSTOP-1.05-0?}')
        self.assertIn('//N Otto', out)
        self.assertNotIn('//QTH', out)
        self.assertNotIn('//LOC', out)

    def test_other_terminals_only_name_unless_switched(self):
        out = run(self.c, self.sent, b'{PoPT-2.127.54-4?}')
        self.assertIn('//N Otto', out)
        self.assertNotIn('//QTH', out)
        c, sent = make_cli('SYSOP', call='MD3POP')
        c.change_cli_state(1)
        c._connection.get_stat_cfg = dict(self.stat, stat_parm_winstop={'all_sysop': True})
        c._connection.stat_cfg_borrowed = False
        out = run(c, sent, b'{PoPT-2.127.54-4?}')
        self.assertIn('\r//N Otto\r//QTH Musterstadt\r//LOC ' + LOC + '\r', out)   # PoPT: whole locator

    def test_node_and_converse(self):
        ident = get_station_id_obj('{WinSTOPNode-1.05-0?}')
        # B-0564: a bare 'N <name>' only to node software in NODE_NAME_SW (none confirmed yet)
        self.assertEqual(cli_winstop.name_lines(ident, 'Otto', QTH, LOC, dict(cli_winstop.DEFAULTS)), '')
        with mock.patch.object(cli_winstop, 'NODE_NAME_SW', ('WinSTOPNode',)):
            self.assertEqual(cli_winstop.name_lines(ident, 'Otto', QTH, LOC, dict(cli_winstop.DEFAULTS)), '\rN Otto\r')
        out = run(self.c, self.sent, b'{WinSTOPConv-1.05-0?}')
        self.assertEqual(out, '')

    def test_si_asked_when_data_missing(self):
        self.ent.QTH = ''
        out = run(self.c, self.sent, b'{WinSTOP-1.05-0}')
        self.assertEqual(out.count('//SI'), 1)
        self.assertNotIn('//N', out)                        # it knows our name
        c, sent = make_cli('SYSOP', call='MD3POP')
        c.change_cli_state(1)
        c._connection.get_stat_cfg = dict(self.stat, stat_parm_winstop={'si_ask': False})
        c._connection.stat_cfg_borrowed = False
        c._user_db_ent.QTH = ''
        self.assertNotIn('//SI', run(c, sent, b'{WinSTOP-1.05-0}'))

    def test_si_answered_and_switch(self):
        run(self.c, self.sent, b'{WinSTOP-1.05-0}')
        out = run(self.c, self.sent, b'//SI')
        self.assertIn('\r//NAME Otto\r//QTH Musterstadt\r//LOC JO00AA\r', out)
        self.assertIn('//NAME Otto', run(self.c, self.sent, b'//PERSONAL'))
        self.stat[cli_winstop.WINSTOP_KEY] = {'si_answer': False}
        self.assertNotIn('//NAME', run(self.c, self.sent, b'//SI'))

    def test_city_locator_stored_tel_ignored(self):
        run(self.c, self.sent, b'//CITY Neustadt')
        run(self.c, self.sent, b'//LOCATOR JO22CC')
        self.assertEqual((self.ent.QTH, self.ent.LOC), ('Neustadt', 'JO22CC'))
        for line in (b'//TEL 0123456', b'//BIRTHDAY 01.01.1970', b'//GEB 01.01.1970'):
            out = run(self.c, self.sent, line)
            self.assertNotIn('0123456', out)
            self.assertNotIn('1970', out)
        self.assertFalse(hasattr(self.ent, 'Tel'))

    def test_borrowed_station_sends_nothing(self):
        self.c._connection.stat_cfg_borrowed = True
        self.ent.QTH = ''
        self.assertEqual(run(self.c, self.sent, b'{WinSTOP-1.05-0?}'), '')


class TestCharsetFlags(unittest.TestCase):
    def test_flag_1_and_2_write_umlauts_out(self):
        self.assertEqual(STATION_ID_ENCODING[1], 'ASCII-AE')
        self.assertEqual(STATION_ID_ENCODING[2], 'C64')
        for enc in ('ASCII-AE', 'C64'):
            self.assertEqual('Grüße aus Köln, ÄÖÜ'.encode(enc, 'ignore'), b'Gruesse aus Koeln, AeOeUe')
            self.assertEqual(b'Gruesse'.decode(enc, 'ignore'), 'Gruesse')
            self.assertEqual('a中b'.encode(enc, 'ignore'), b'ab')     # rest dropped as before
            self.assertIn(enc, ENCODINGS)
            codecs.getincrementalencoder(enc)()                            # complete codec
        self.assertRaises(UnicodeEncodeError, '中'.encode, 'ASCII-AE')
        self.assertEqual((STATION_ID_ENCODING_REV['ASCII-AE'], STATION_ID_ENCODING_REV['C64'],
                          STATION_ID_ENCODING_REV['ASCII']), (1, 2, 1))

    def test_station_id_flag_sets_encoding(self):
        ident = get_station_id_obj('{WinSTOP-1.05-1}')
        self.assertEqual(ident.txt_encoding, 'ASCII-AE')
        c, sent = make_cli('SYSOP', call='MD2WIN')
        c.change_cli_state(1)
        c._connection.stat_cfg_borrowed = False
        run(c, sent, b'{WinSTOP-1.05-1}')
        self.assertEqual(c._user_db_ent.Encoding, 'ASCII-AE')
        sent.clear()
        c.send_output('\rSchöne Grüße\r', env_vars=False)
        self.assertIn(b'Schoene Gruesse', b''.join(sent))

    def test_reload_registers_once(self):
        import importlib
        from cfg import charset_codecs
        with unittest.mock.patch('codecs.register') as reg:
            importlib.reload(charset_codecs)
        reg.assert_not_called()
        self.assertEqual('ä'.encode('ASCII-AE'), b'ae')

    def test_cfg_normalized(self):
        self.assertEqual(cli_winstop.winstop_cfg({}), cli_winstop.DEFAULTS)
        cfg = cli_winstop.winstop_cfg({cli_winstop.WINSTOP_KEY: {'qth': False, 'x': 1, 'loc': 'no'}})
        self.assertEqual(cfg, dict(cli_winstop.DEFAULTS, qth=False))
        self.assertFalse(cli_winstop.needs_si(SimpleNamespace(typ='SYSOP', software='TOP'),
                                              SimpleNamespace(Name='', QTH='', LOC=''), cfg))


if __name__ == '__main__':
    unittest.main()
