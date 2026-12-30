import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
ANSI flag A and the send filter (R82, user decision 2026-12-30; spec doc/protokolle/cli_station_ident_login.md 2.1
and 2.5, CORE>TESTWACHE-19). Tests from the spec, written before the code (red until DEV-Core's
feat/core-r82-ansi-flag is in):
- read: A counts only in {...} and only from PoPT, PoPTNode, PoPT-Conv (COMP_OFFER_SW_IDS); never from PoPTMCast,
  never in a BBS SID (FBB's own feature flag 'A' in [FBB-7.0.10-AB1FHMRX$] is not ANSI); the other flags of a line
  with A are read as before; captured forms of TNN, BPQ, FBB, WinSTOP and PoPT before R82 still parse unchanged;
- filter (fnc/ansi_strip.py, Tk-free, on the bytes that go out): CSI, OSC (BEL or ESC \\), two-byte ESC <char>
  and a single ESC are removed; BEL, CR, LF, TAB and all other bytes stay (0x80-0x9f too: CP437 letters, UTF-8);
  a sequence cut between two sends goes as a whole, an unfinished start is held at most PENDING_MAX = 64 bytes;
- own ID: A only with ansi_cfg.display on, order digit D C L A ?, never from PoPTMCast;
- decision per connection (peer_shows_ansi, conn_text_out): user DB ansi yes/no/auto; auto: the A of this
  connection's {...}, before it the stored software_str, else filtered; one QSO note per connection;
- not covered: file transfer (file_trans, ft_obj), links that carry other stations' bytes; beacons always filtered.
Names from DEV-Core (CORE>TESTWACHE-20, code 8eab4a305); the tests follow the spec, not that code.
Calls made up (MD<n>xxx).
"""
import importlib
import unittest

from cli import cliStationIdent as SI
from cfg.constant import COMP_OFFER_SW_IDS

READ_ATTR = 'ansi'              # DefaultID.ansi: the peer's {...} has A from a PoPT name (CORE>TESTWACHE-20)


def shows_ansi(sid):
    """ the A of a read identification; a reader without the attribute (before the code) is red, not green """
    if not hasattr(sid, READ_ATTR):
        raise AssertionError(f'{type(sid).__name__} has no {READ_ATTR} (flag A not read yet)')
    return getattr(sid, READ_ATTR)


def strip_mod():
    try:
        return importlib.import_module('fnc.ansi_strip')
    except ImportError as ex:
        raise AssertionError(f'fnc/ansi_strip.py missing (spec 2.5): {ex}')


ESC = '\x1b'


class TestReadFlagA(unittest.TestCase):
    def test_a_from_the_popt_names(self):
        self.assertEqual(set(COMP_OFFER_SW_IDS) >= {'PoPT', 'PoPTNode', 'PoPT-Conv'}, True)
        for line in ('{PoPT-2.127.83-4DCLA}', '{PoPTNode-2.127.83-4A}', '{PoPT-Conv-2.127.83-4A?}'):
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertIs(shows_ansi(sid), True, line)

    def test_spec_example_other_flags_unchanged(self):
        """ 9. Examples: {PoPT-2.127.83-4DCLA} - UTF-8, DIDADIT, COMP offer, link request, shows ANSI """
        sid = SI.get_station_id_obj('{PoPT-2.127.83-4DCLA}')
        self.assertEqual((sid.software, sid.version, sid.txt_encoding), ('PoPT', '2.127.83', 'UTF-8'))
        self.assertTrue(sid.didadit)
        self.assertTrue(sid.comp_offer)
        self.assertTrue(sid.knows_me)
        self.assertFalse(sid.e)

    def test_a_before_the_question_mark(self):
        sid = SI.get_station_id_obj('{PoPT-2.127.83-0DA?}')
        self.assertEqual(sid.txt_encoding, SI.STATION_ID_ENCODING[0])
        self.assertTrue(sid.didadit)
        self.assertFalse(sid.knows_me)
        self.assertIs(shows_ansi(sid), True)

    def test_without_a_no_ansi(self):
        for line in ('{PoPT-2.127.92-4DCL?}', '{PoPT-2.123.64-4}', '{PoPTNode-2.127-4C}', '{PoPT-Conv-2.127-4C}'):
            self.assertIs(shows_ansi(SI.get_station_id_obj(line)), False, line)

    def test_a_never_from_mcast_or_foreign_names(self):
        for line in ('{PoPTMCast-2.127.83-4A}', '{WinSTOP-2.0-4A}', '{WinSTOPNode-1.05-0A?}', '{TNN-1.79-4A}'):
            sid = SI.get_station_id_obj(line)
            if sid is None:
                continue                                    # not an identification at all: no ANSI either
            self.assertIs(shows_ansi(sid), False, line)

    def test_fbb_a_flag_in_a_bbs_sid_is_not_ansi(self):
        """ the BBS SID never carries A (8.); FBB's 'A' (ACK) there must not count """
        for line in ('[FBB-7.0.10-AB1FHMRX$]', '[WB-3.02-AB1D1FHMR$]', '[OpenBCM-1.08-AB1D1FHMRW$]',
                     '[XB-1.0-ABD1FHM$]', '[PoPTBOX-2.127.58-BFMH$]'):
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertFalse(getattr(sid, READ_ATTR, False), line)


class TestCapturedFormsUnchanged(unittest.TestCase):
    """ 2.1: flags are a set - a reader that knows A reads every older or foreign line exactly as before """
    FORMS = {
        '{PoPT-2.123.64-4}': ('PoPT', 'UTF-8', False, False, True),
        '{PoPT-2.127.92-4DCL?}': ('PoPT', 'UTF-8', True, True, False),
        '{PoPT-2.127-4DC?}': ('PoPT', 'UTF-8', True, True, False),
        '{PoPTNode-2.127-4C}': ('PoPTNode', 'UTF-8', False, True, True),
        '{WinSTOP-1.05-0?}': ('WinSTOP', SI.STATION_ID_ENCODING[0], False, False, False),
        '{WinSTOP-2.0-4C}': ('WinSTOP', 'UTF-8', False, False, True),
    }

    def test_identifications(self):
        for line, (sw, enc, dida, comp, knows) in self.FORMS.items():
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertEqual((sid.software, sid.txt_encoding, bool(sid.didadit), sid.comp_offer, sid.knows_me),
                             (sw, enc, dida, comp, knows), line)
            self.assertFalse(sid.e, line)

    def test_bbs_sids_still_parse(self):
        for line in ('[FBB-7.0.10-AB1FHMRX$]', '[FBB-7.0.15-AB1FHM$]', '[OpenBCM-1.08-AB1D1FHMRW$]',
                     '[PoPTBOX-2.127.58-BFMH$]', '[XR-505c-HM$]', '[TOP-2.1-H$]', '[WinSTOPBox-1.05-]'):
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertFalse(sid.e, line)

    def test_tnn_and_bpq_prompts_are_no_identification(self):
        """ TNN and BPQ send no {...}: their prompts and texts never give an identification object """
        for line in ('MD2:MD2XYZ> 12 4 33 7 20', 'MD2:MD2XYZ} 12 4 33 7 20', 'MD2XYZ> [4711081512]',
                     'TNN:MD2XYZ> ', '(TNN) 1.79mh', 'BPQ32 6.0.23', ''):
            self.assertIsNone(SI.get_station_id_obj(line), line)


class TestStrip(unittest.TestCase):
    """ 2.5 removed / kept, on one whole text (strip_ansi_bytes; the split case: TestSendFilter) """
    def strip(self, text):
        return strip_mod().strip_ansi_bytes(text.encode('utf-8')).decode('utf-8')

    def test_csi_colours_and_cursor(self):
        self.assertEqual(self.strip(f'{ESC}[1;31mrot{ESC}[0m normal'), 'rot normal')
        self.assertEqual(self.strip(f'a{ESC}[2Jb{ESC}[10;5Hc{ESC}[?25l'), 'abc')
        self.assertEqual(self.strip(f'{ESC}[38;5;196mx{ESC}[48;2;1;2;3my'), 'xy')

    def test_osc_with_bel_or_st(self):
        self.assertEqual(self.strip(f'v{ESC}]0;Titel\x07n'), 'vn')
        self.assertEqual(self.strip(f'v{ESC}]8;;http://x{ESC}\\link{ESC}]8;;{ESC}\\n'), 'vlinkn')

    def test_two_byte_escapes_and_single_esc(self):
        self.assertEqual(self.strip(f'a{ESC}7b{ESC}8c{ESC}Md'), 'abcd')
        self.assertEqual(self.strip(f'Ende{ESC}'), 'Ende')
        self.assertEqual(self.strip(f'{ESC}'), '')

    def test_controls_and_text_kept(self):
        text = 'Zeile 1\rZeile 2\nTab\there\x07 Glocke äöü ▲ #'
        self.assertEqual(self.strip(text), text)
        self.assertEqual(self.strip(f'\x07{ESC}[0m\r\n\t'), '\x07\r\n\t')

    def test_no_sequence_no_change(self):
        for text in ('', 'plain', '[0m without ESC', '{PoPT-2.127.83-4DCLA}'):
            self.assertEqual(self.strip(text), text)

    def test_tk_free(self):
        """ the module is used in the core send path: no tkinter import """
        import sys
        mod = strip_mod()
        src = open(mod.__file__, encoding='utf-8').read()
        self.assertNotIn('tkinter', src)
        self.assertIn('fnc.ansi_strip', sys.modules)


E = b'\x1b'


class TestSendFilter(unittest.TestCase):
    """ 2.5: the filter object of one connection (AnsiStrip) - a sequence cut between two sends goes as a whole """
    def filt(self):
        return strip_mod().AnsiStrip()

    def test_csi_split_over_two_sends(self):
        f = self.filt()
        self.assertEqual(f.feed(b'vor' + E + b'[1;3'), b'vor')
        self.assertEqual(f.feed(b'1mrot' + E + b'[0m nach'), b'rot nach')

    def test_split_right_after_esc_and_osc_split(self):
        f = self.filt()
        self.assertEqual(f.feed(b'a' + E), b'a')
        self.assertEqual(f.feed(b'[2Jb'), b'b')
        self.assertEqual(f.feed(b'c' + E + b']0;Ti'), b'c')
        self.assertEqual(f.feed(b'tel\x07d'), b'd')
        self.assertEqual(f.feed(E + b']8;;x' + E), b'')
        self.assertEqual(f.feed(b'\\e'), b'e')

    def test_unfinished_start_held_at_most_64_bytes(self):
        mod = strip_mod()
        self.assertEqual(mod.PENDING_MAX, 64)
        f = self.filt()
        # an OSC that never ends: its start (ESC ] plus parameters) is dropped up to the limit, then text again
        out = f.feed(E + b']' + b'x' * 200)
        self.assertLess(len(out), 200)
        self.assertGreaterEqual(len(out), 200 - mod.PENDING_MAX)
        self.assertTrue(set(out) <= {ord('x')})
        self.assertEqual(f.feed(b'Text'), b'Text')          # the bytes after it are text again

    def test_8bit_bytes_kept(self):
        """ 0x80-0x9f are characters in the station's charset (CP437 letters, UTF-8 continuation bytes) """
        f = self.filt()
        data = bytes(range(0x80, 0xa0)) + 'äöü ▲ Привет'.encode('utf-8') + 'Ç'.encode('cp437')
        self.assertEqual(f.feed(data), data)
        self.assertEqual(f.feed(b'\x07\r\n\t'), b'\x07\r\n\t')

    def test_per_connection_state(self):
        """ one object per connection: a held start of one never eats the text of another """
        a, b = self.filt(), self.filt()
        self.assertEqual(a.feed(b'x' + E + b'[3'), b'x')
        self.assertEqual(b.feed(b'1mY'), b'1mY')
        self.assertEqual(a.feed(b'1mZ'), b'Z')

    def test_removed_flag(self):
        f = self.filt()
        f.feed(b'plain')
        self.assertFalse(f.removed)
        f.feed(b'a' + E + b'[0mb')
        self.assertTrue(f.removed)

    def test_beacon_text_cut_off_sequence_goes(self):
        mod = strip_mod()
        self.assertEqual(mod.strip_ansi_bytes(b'Bake ' + E + b'[1;3'), b'Bake ')
        self.assertEqual(mod.strip_ansi_bytes(b'Bake ohne'), b'Bake ohne')


class TestOwnIdentA(unittest.TestCase):
    """ 2.1 (user correction 30.12., 4bc88ceef): A in every {...} of PoPT, PoPTNode, PoPT-Conv - no switch;
        order digit D C L A ?; never from PoPTMCast """
    def ident(self, typ, name='x'):
        from cli_fake import make_cli
        from types import SimpleNamespace
        from unittest.mock import patch
        c, _ = make_cli(typ)
        c._user_db_ent = SimpleNamespace(Encoding='UTF-8', Name=name, comp_peer='')
        with patch('cli.cli_main.cliMain.DefaultCLI._didadit_rx_ok', return_value=True), \
                patch('cli.cli_main.cliMain.DefaultCLI._comp_offer_ok', return_value=True):
            return c._get_own_identy_str()

    def test_order_with_a(self):
        from cfg.constant import VER
        self.assertEqual(self.ident('SYSOP'), '{PoPT-' + VER + '-4DCLA}')
        self.assertEqual(self.ident('NODE'), '{PoPTNode-' + VER + '-4DCLA}')
        self.assertEqual(self.ident('SYSOP', name=''), '{PoPT-' + VER + '-4DCLA?}')

    def test_a_without_the_other_flags(self):
        from cfg.constant import VER
        from cli_fake import make_cli
        from types import SimpleNamespace
        from unittest.mock import patch
        c, _ = make_cli('SYSOP')
        c._user_db_ent = SimpleNamespace(Encoding='CP437', Name='', comp_peer='')
        with patch('cli.cli_main.cliMain.DefaultCLI._didadit_rx_ok', return_value=False), \
                patch('cli.cli_main.cliMain.DefaultCLI._comp_offer_ok', return_value=False):
            got = c._get_own_identy_str()
        self.assertEqual(got, '{PoPT-' + VER + '-0LA?}')

    def test_no_global_switch(self):
        """ there is no ansi_cfg any more: a channel's display switch never changes the own A """
        import cfg.default_config as dc
        self.assertFalse(hasattr(dc, 'getNew_ansi_cfg'), 'ansi_cfg is gone (user correction)')
        from unittest.mock import patch
        with patch('cfg.popt_config.POPT_CFG.get_CFG_by_key', return_value={'display': False}):
            self.assertIn('A', SI.split_ident(self.ident('SYSOP')[1:-1])[2])

    def test_never_from_mcast(self):
        got = self.ident('MCAST')
        if got:
            sw, _v, flags = SI.split_ident(got[1:-1])
            self.assertNotIn('A', flags, got)

    def test_own_line_reads_back(self):
        """ what PoPT sends, a PoPT reader takes as A """
        self.assertIs(shows_ansi(SI.get_station_id_obj(self.ident('SYSOP'))), True)


class TestDecision(unittest.TestCase):
    """ 2.5 table: user DB ansi yes / no / auto; auto: the {...} of this connection, before it software_str """
    def shows(self, user_ansi, ident='', stored=''):
        return strip_mod().peer_shows_ansi(user_ansi, ident, stored)

    def test_yes_and_no_beat_everything(self):
        self.assertIs(self.shows('yes'), True)
        self.assertIs(self.shows('yes', '{TNN-1.79-4}', '[FBB-7.0.10-AB1FHMRX$]'), True)
        self.assertIs(self.shows('no', '{PoPT-2.127.83-4DCLA}', '{PoPT-2.127.83-4A}'), False)

    def test_auto_this_connection_first(self):
        self.assertIs(self.shows('auto', '{PoPT-2.127.83-4DCLA}'), True)
        self.assertIs(self.shows('auto', '{PoPT-Conv-2.127.83-4A}'), True)
        # the {...} of this connection came without A: the stored one with A does not count any more
        self.assertIs(self.shows('auto', '{PoPT-2.127.92-4DCL?}', '{PoPT-2.127.83-4DCLA}'), False)

    def test_auto_before_the_line_the_stored_software_str(self):
        self.assertIs(self.shows('auto', '', '{PoPT-2.127.83-4DCLA}'), True)
        self.assertIs(self.shows('auto', '', '{PoPT-2.127.92-4DCL}'), False)

    def test_auto_neither_or_foreign_no(self):
        self.assertIs(self.shows('auto'), False)
        for line in ('{PoPTMCast-2.127.83-4A}', '{WinSTOP-2.0-4A}', '[FBB-7.0.10-AB1FHMRX$]', 'TNN', 'garbage{'):
            self.assertIs(self.shows('auto', line), False, line)
            self.assertIs(self.shows('auto', '', line), False, line)

    def test_unknown_value_is_auto(self):
        self.assertIs(self.shows('', '{PoPT-2.127.83-4A}'), True)
        self.assertIs(self.shows(None, '', '{PoPT-2.127.83-4A}'), True)
        self.assertIs(self.shows('maybe'), False)


class _Conn:
    """ the parts of a connection conn_text_out reads (AX25Conn / NetRomL4Session) """
    def __init__(self, ansi='no', ident='', stored='', **kw):
        from types import SimpleNamespace
        self.user_db_ent = SimpleNamespace(ansi=ansi, software_str=stored)
        self.cli = SimpleNamespace(stat_identifier=SimpleNamespace(id_str=ident) if ident else None)
        self.to_call_str = 'MD2ABC'
        self.is_link = False
        self.pipe = None
        self.bbs_connection = None
        self.notes = []
        self.__dict__.update(kw)

    def _send_gui_QSO_sysMsg(self, text):
        self.notes.append(text)


class TestConnection(unittest.TestCase):
    TEXT = b'Hallo ' + E + b'[1;31mrot' + E + b'[0m\r'

    def out(self, conn, data=None):
        return strip_mod().conn_text_out(conn, self.TEXT if data is None else data)

    def test_no_ansi_filtered_and_one_note_per_connection(self):
        c = _Conn('no')
        for _ in range(5):
            self.assertEqual(self.out(c), b'Hallo rot\r')
        self.assertEqual(len(c.notes), 1, c.notes)
        self.assertIn('ANSI removed', c.notes[0])
        self.assertIn('MD2ABC', c.notes[0])
        self.assertEqual(len(_Conn('no').notes), 0)          # a new connection: its own note later
        c2 = _Conn('no')
        self.out(c2)
        self.assertEqual(len(c2.notes), 1)

    def test_text_without_sequence_no_note(self):
        c = _Conn('no')
        self.assertEqual(self.out(c, b'plain\r'), b'plain\r')
        self.assertEqual(c.notes, [])

    def test_shows_ansi_unchanged(self):
        for c in (_Conn('yes'), _Conn('auto', ident='{PoPT-2.127.83-4DCLA}'),
                  _Conn('auto', stored='{PoPTNode-2.127.83-4A}')):
            self.assertEqual(self.out(c), self.TEXT)
            self.assertEqual(c.notes, [])

    def test_auto_foreign_station_filtered(self):
        """ TNN, BPQ, FBB, LinPac send no A: with auto they get no ANSI (C text too, before any {...}) """
        for c in (_Conn('auto'), _Conn('auto', ident='{TNN-1.79-4A}'), _Conn('auto', stored='[FBB-7.0.10-AB1FHMRX$]')):
            self.assertEqual(self.out(c), b'Hallo rot\r')

    def test_decision_follows_the_identification(self):
        """ C text goes before the peer's {...}: filtered; once the {...} with A is there, ANSI goes out """
        from types import SimpleNamespace
        c = _Conn('auto')
        self.assertEqual(self.out(c), b'Hallo rot\r')
        c.cli.stat_identifier = SimpleNamespace(id_str='{PoPT-2.127.83-4DCLA}')
        self.assertEqual(self.out(c), self.TEXT)

    def test_split_sequence_over_two_sends(self):
        c = _Conn('no')
        self.assertEqual(self.out(c, b'a' + E + b'[3'), b'a')
        self.assertEqual(self.out(c, b'1mb'), b'b')

    def test_links_carrying_other_stations_bytes_untouched(self):
        for kw in ({'is_link': True}, {'pipe': object()}, {'bbs_connection': object()}, {'app_bind': object()}):
            c = _Conn('no', **kw)
            self.assertEqual(self.out(c), self.TEXT, kw)

    def test_broken_entry_fails_closed(self):
        c = _Conn('no')
        c.__class__ = type('Broken', (_Conn,), {'user_db_ent': property(lambda s: 1 / 0)})   # entry raises
        self.assertEqual(self.out(c), b'Hallo rot\r')


class TestSendPath(unittest.TestCase):
    """ 2.5 covered / not covered on the real send_data of AX25Conn and the NET/ROM L4 session """
    TEXT = b'x' + E + b'[1my\r'

    def fake_ax25(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        c = _Conn('no')
        c._await_disco = False
        c.ft_obj = None
        c.is_incoming_conn = True
        c._link_holder_reset = lambda: None
        c.prp_active = lambda: False
        c.tx_buf_rawData = SimpleNamespace(data=[], buffer_write=lambda d: c.tx_buf_rawData.data.append(bytes(d)))
        c._send_gui_QSO_tx = MagicMock()
        return c

    def send(self, conn, data, **kw):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        return AX25Conn.send_data(conn, data, **kw)

    def test_text_filtered(self):
        c = self.fake_ax25()
        self.assertTrue(self.send(c, self.TEXT))
        self.assertEqual(c.tx_buf_rawData.data, [b'xy\r'])

    def test_file_transfer_byte_for_byte(self):
        c = self.fake_ax25()
        self.assertTrue(self.send(c, self.TEXT, file_trans=True))
        self.assertEqual(c.tx_buf_rawData.data, [self.TEXT])

    def test_bin_chat_during_a_transfer_untouched(self):
        """ #BIN# sender: operator text goes as chat frames of the file transfer object - not covered """
        from unittest.mock import MagicMock
        c = self.fake_ax25()
        c.ft_obj = MagicMock()
        c.ft_obj.send_chat.return_value = True
        self.send(c, self.TEXT)
        c.ft_obj.send_chat.assert_called_once_with(self.TEXT)

    def test_only_a_sequence_sends_nothing(self):
        c = self.fake_ax25()
        self.assertTrue(self.send(c, E + b'[0m'))
        self.assertEqual(c.tx_buf_rawData.data, [])

    def test_netrom_l4_same_rule(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        import inspect
        src = inspect.getsource(NetRomL4Session.send_data)
        self.assertIn('conn_text_out', src)                  # the L4 counterpart uses the same filter
        self.assertIn('file_trans', src.split('conn_text_out')[0])


class TestBeacon(unittest.TestCase):
    """ 2.5: beacons (UI frames to all, no peer): ESC sequences always removed """
    def test_beacon_text_without_sequences(self):
        from unittest.mock import MagicMock, patch
        from schedule.tasks import BeaconTask as bt
        task = bt.BeaconTask.__new__(bt.BeaconTask)
        task._text = 'CQ ' + '\x1b[1;32mgruen\x1b[0m de MD2ABC'
        task._conf = {'port_id': 0, 'own_call': 'MD2ABC', 'dest_call': 'BEACON', 'via_calls': []}
        task._port_handler = MagicMock()
        with patch.object(bt, 'replace_StringVARS', side_effect=lambda text, **kw: text):
            task._send_UI()
        sent = task._port_handler.api.send_UI.call_args[0][0]['text']
        self.assertEqual(sent, b'CQ gruen de MD2ABC')


class _Events:
    def __init__(self):
        self.got = []

    def publish(self, kind, **kw):
        self.got.append((kind, kw))


class TestAnnounce(unittest.TestCase):
    """ 2.5 receiving: the channel's ANSI display turns on by itself when the peer shows ANSI - user DB 'yes' (at
        the connect) or 'auto' and A in this connection's {...}; the stored software_str switches nothing on; UI
        event 'peer_ansi' (ch_id, uid, gen), once per connection, role operator """
    def conn(self, ansi='auto', ident='', stored='', ch=3, **kw):
        c = _Conn(ansi, ident, stored, **kw)
        c.ch_index = ch
        c.uid = 'u1'
        return c

    def announce(self, conn, events):
        return strip_mod().announce_peer_ansi(conn, events)

    def test_yes_at_the_connect(self):
        ev = _Events()
        self.assertTrue(self.announce(self.conn('yes'), ev))
        self.assertEqual([k for k, _ in ev.got], ['peer_ansi'])
        kw = ev.got[0][1]
        self.assertEqual((kw['ch_id'], kw['uid']), (3, 'u1'))
        self.assertIn('gen', kw)

    def test_auto_with_a_of_this_connection(self):
        ev = _Events()
        self.assertTrue(self.announce(self.conn('auto', ident='{PoPT-2.127.83-4DCLA}'), ev))
        self.assertEqual(len(ev.got), 1)

    def test_once_per_connection(self):
        ev, c = _Events(), self.conn('yes')
        self.announce(c, ev)
        self.assertFalse(self.announce(c, ev))
        self.assertEqual(len(ev.got), 1)
        self.assertTrue(self.announce(self.conn('yes'), ev))   # a new connection: its own event
        self.assertEqual(len(ev.got), 2)

    def test_stored_software_str_switches_nothing_on(self):
        ev = _Events()
        self.assertFalse(self.announce(self.conn('auto', stored='{PoPT-2.127.83-4DCLA}'), ev))
        self.assertEqual(ev.got, [])

    def test_no_event(self):
        ev = _Events()
        cases = [self.conn('no', ident='{PoPT-2.127.83-4A}'), self.conn('auto'),
                 self.conn('auto', ident='{TNN-1.79-4A}'), self.conn('auto', ident='{PoPTMCast-2.127.83-4A}'),
                 self.conn('yes', ch=0)]
        cases += [self.conn('yes', **kw) for kw in ({'is_link': True}, {'pipe': object()},
                                                    {'bbs_connection': object()}, {'app_bind': object()})]
        for c in cases:
            self.assertFalse(self.announce(c, ev))
        self.assertEqual(ev.got, [])
        self.assertFalse(self.announce(self.conn('yes'), None))

    def test_never_raises(self):
        class Bad:
            def publish(self, *a, **kw):
                raise RuntimeError('bus')
        self.assertFalse(self.announce(self.conn('yes'), Bad()))

    def test_check_rule_without_event(self):
        rule = strip_mod().peer_announces_ansi
        self.assertIs(rule('yes'), True)
        self.assertIs(rule('auto', '{PoPT-Conv-2.127.83-4A}'), True)
        self.assertIs(rule('', '{PoPTNode-2.127.83-4A}'), True)
        self.assertIs(rule('no', '{PoPT-2.127.83-4A}'), False)
        self.assertIs(rule('auto', '{WinSTOP-2.0-4A}'), False)
        self.assertIs(rule('auto'), False)

    def test_event_in_the_catalogue(self):
        from core.ui_port import events, roles
        self.assertEqual(events.KINDS['peer_ansi'][:1], ('ch_id',))
        self.assertEqual(roles.KIND_ROLE.get('peer_ansi'), 'operator')

    def test_display_off_by_hand_does_not_change_the_filter(self):
        """ the sysop switches the display off: the send filter still goes by the peer (2.5) """
        c = self.conn('auto', ident='{PoPT-2.127.83-4DCLA}')
        c.ansi_display = False
        self.assertEqual(strip_mod().conn_text_out(c, b'a' + E + b'[1mb'), b'a' + E + b'[1mb')


def _mail_beacon_filters() -> bool:
    """ DEV-BBS's fix (KOORDINATION 30.12.: the BBS mail beacon is filtered too) is in: the module uses the filter """
    try:
        import inspect
        from bbs import bbs_mail_beacon
        return 'ansi_strip' in inspect.getsource(bbs_mail_beacon)
    except Exception:   # noqa: BLE001
        return False


@unittest.skipUnless(_mail_beacon_filters(), 'BBS mail beacon filter not in yet (DEV-BBS after the core pick)')
class TestBbsMailBeacon(unittest.TestCase):
    """ 2.5: beacons always without ESC sequences - the FBB style mail beacon (bbs/bbs_mail_beacon.py) too """
    CFG = '%30\n! MAIL\n\x1b[1;33m$d $T Mailbox $O $c\x1b[0m $N msgs.\nMessages for$W$Q\n'

    def frames(self, cfg, values, paclen=40):
        from bbs.bbs_mail_beacon import build_beacon, CallRotation
        _paths, frames = build_beacon(cfg, ['MD2ABC', 'MD3DEF'], values, CallRotation(), paclen=paclen,
                                      now=__import__('time').gmtime(0))
        return frames

    def test_template_and_values_without_sequences(self):
        frames = self.frames(self.CFG, {'O': 'MD2BOX', 'c': '\x1b]0;x\x07Ort', 'N': 3})
        data = b''.join(frames)
        self.assertNotIn(b'\x1b', data)
        self.assertIn(b'Mailbox MD2BOX Ort 3 msgs.', data)
        self.assertIn(b'MD2ABC', data)

    def test_sequence_on_a_frame_border_goes_whole(self):
        """ filtered before the frames are cut: no half sequence at the start of the next frame """
        cfg = '%30\n! MAIL\n' + 'x' * 38 + '\x1b[1;31mrot\x1b[0m Ende\n'
        frames = self.frames(cfg, {}, paclen=40)
        data = b''.join(frames)
        self.assertNotIn(b'\x1b', data)
        self.assertNotIn(b'[1;31m', data)
        self.assertIn(b'xrot Ende', data)
        self.assertTrue(all(len(f) <= 40 for f in frames))

    def test_latin1_text_kept(self):
        frames = self.frames('%30\n! MAIL\nMailbox Köln \x1b[0m\n', {})
        self.assertEqual(b''.join(frames), 'Mailbox Köln \r'.encode('latin-1'))


if __name__ == '__main__':
    unittest.main()
