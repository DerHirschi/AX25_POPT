"""
R82 (KOORDINATION>CORE-251, user decision 2026-12-30): station ID flag A (shows ANSI) and the send filter,
doc/protokolle/cli_station_ident_login.md 2.1 / 2.5.
- own ID: A in every PoPT {..} ID (user correction 30.12.: no switch), order digit D C L A ?, never PoPTMCast
- event peer_ansi (ch_id, uid, gen) once per link when the peer has A or user DB 'yes': the window switches the
  channel's ANSI display on (local and remote GUI, the net only for its own channels)
- reading: A counts only from PoPT names; ID forms of TNN, BPQ, FBB and old PoPT are read as before
- decision per text: user DB 'ansi' yes/no/auto; auto: A in this link's ID, before it the stored software_str
- filter (fnc/ansi_strip): CSI, OSC, DCS, ESC <final>, a single ESC go; BEL CR LF TAB and the bytes 0x80-0x9f
  (CP437 letters, UTF-8) stay; a sequence cut between two texts goes as a whole (held up to 64 bytes)
- send_data of AX25Conn and of the NET/ROM L4 session filter text, never file transfers, links, pipes,
  app bindings or a BBS forward; beacons always; one QSO note per connection
Without the change every class here is red (no fnc/ansi_strip, no flag A, the text goes out with its ESC).
Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from classes.CLbuffers import ListBuffer
from cli import cliStationIdent as csi
from fnc import ansi_strip as an

E = b'\x1b'


class TestFilter(unittest.TestCase):
    def strip(self, data):
        return an.AnsiStrip().feed(data)

    def test_sequences_go_text_stays(self):
        cases = [
            (E + b'[1;31mred' + E + b'[0m', b'red'),
            (b'a' + E + b'[2J' + E + b'[H' + b'b', b'ab'),                     # cursor, erase
            (b'x' + E + b']0;title\x07y', b'xy'),                               # OSC up to BEL
            (b'x' + E + b']8;;http://192.0.2.7/' + E + b'\\y', b'xy'),          # OSC up to ST
            (b'x' + E + b'P1$r' + E + b'\\y', b'xy'),                           # DCS
            (b'x' + E + b'cy', b'xy'),                                          # ESC <final> (reset)
            (b'x' + E + b'(By', b'xy'),                                         # ESC intermediate final
            (b'x' + E, b'x'),                                                   # a single ESC at the end
            (b'x' + E + E + b'[31my', b'xy'),
        ]
        for data, want in cases:
            self.assertEqual(an.strip_ansi_bytes(data), want, data)

    def test_controls_and_8bit_stay(self):
        data = b'\x07bell\rline\n\ttab ' + 'ä ¢ Ü'.encode('cp437') + ' ä€'.encode('utf-8') + b'\x9b31m'
        self.assertEqual(self.strip(data), data)
        self.assertEqual(an.strip_ansi_bytes(data), data)

    def test_broken_csi_keeps_the_byte(self):
        self.assertEqual(self.strip(b'a' + E + b'[12\rb'), b'a\rb')
        self.assertEqual(self.strip(b'a' + E + b'\rb'), b'a\rb')

    def test_cut_between_two_texts(self):
        f = an.AnsiStrip()
        self.assertEqual(f.feed(b'start' + E + b'[1;3'), b'start')
        self.assertTrue(f.removed)
        self.assertEqual(f.feed(b'1mred'), b'red')
        self.assertEqual(f.feed(b'plain'), b'plain')
        self.assertFalse(f.removed)
        self.assertEqual(f.feed(b'o' + E), b'o')
        self.assertEqual(f.feed(b']2;t\x07k'), b'k')

    def test_endless_start_is_dropped_then_text(self):
        f = an.AnsiStrip()
        out = f.feed(b'a' + E + b']' + b'x' * (an.PENDING_MAX + 10))
        self.assertTrue(out.startswith(b'a'))
        self.assertNotIn(E, out)
        self.assertLess(len(out), an.PENDING_MAX + 11)
        self.assertEqual(f.feed(b'next'), b'next')

    def test_fuzz_never_an_esc(self):
        import random
        rnd = random.Random(82)
        for _ in range(300):
            f = an.AnsiStrip()
            alphabet = b'\x1b[]\\0;31mPX^_\x07\r\nab\x9b'
            parts = [bytes(rnd.choice(alphabet) for _ in range(rnd.randint(1, 40))) for _ in range(4)]
            out = b''.join(f.feed(part) for part in parts)
            self.assertNotIn(E, out)


class TestC1Utf8(unittest.TestCase):
    """ SECURITY>CORE-184 KANN: C1 controls written as UTF-8 (C2 80..C2 9F) go when the station's text is UTF-8;
    in CP437 those bytes are letters and stay """
    CSI8 = '\x9b31mred \x9d0;t\x9c©'.encode('utf-8')         # U+009B CSI, U+009D OSC, U+009C ST, U+00A9

    def test_utf8_drops_c1_keeps_letters(self):
        out = an.AnsiStrip(utf8=True).feed(self.CSI8)
        self.assertEqual(out.decode('utf-8'), '31mred 0;t©')
        for cp in range(0x80, 0xA0):
            self.assertEqual(an.strip_ansi_bytes(('a' + chr(cp) + 'b').encode('utf-8'), utf8=True), b'ab', hex(cp))
        self.assertEqual(an.strip_ansi_bytes('ä © ¢ é'.encode('utf-8'), utf8=True), 'ä © ¢ é'.encode('utf-8'))

    def test_split_pair_and_lone_c2(self):
        f = an.AnsiStrip(utf8=True)
        self.assertEqual(f.feed(b'x\xc2'), b'x')
        self.assertEqual(f.feed(b'\x9by'), b'y')
        self.assertEqual(f.feed(b'z\xc2'), b'z')
        self.assertEqual(f.feed(b'\xa9!'), '©!'.encode('utf-8'))
        self.assertEqual(an.strip_ansi_bytes(b'end\xc2', utf8=True), b'end\xc2')

    def test_cp437_and_default_keep_them(self):
        data = b'\xc2\x9b\xc2\x80'
        self.assertEqual(an.AnsiStrip().feed(data), data)
        self.assertEqual(an.strip_ansi_bytes(data), data)

    def test_conn_by_encoding(self):
        utf = _conn('{TNN-1.79-4}')
        utf.user_db_ent.Encoding = 'UTF-8'
        self.assertEqual(an.conn_text_out(utf, 'a\x9bb'.encode('utf-8')), b'ab')
        cp = _conn('{TNN-1.79-4}')
        cp.user_db_ent.Encoding = 'CP437'
        self.assertEqual(an.conn_text_out(cp, b'a\xc2\x9bb'), b'a\xc2\x9bb')
        keep = _conn('{PoPT-2.127.83-4A}')
        keep.user_db_ent.Encoding = 'UTF-8'
        self.assertEqual(an.conn_text_out(keep, 'a\x9bb'.encode('utf-8')), 'a\x9bb'.encode('utf-8'))


class TestDecision(unittest.TestCase):
    def test_table(self):
        p = an.peer_shows_ansi
        self.assertTrue(p('yes'))
        self.assertFalse(p('no', '{PoPT-2.127.83-4A}'))
        self.assertTrue(p('auto', '{PoPT-2.127.83-4DCLA}'))
        self.assertTrue(p('auto', '{PoPT-Conv-2.127.83-4A}'))
        self.assertFalse(p('auto', '{PoPTMCast-2.127.83-4A}'))      # not from MCast
        self.assertFalse(p('auto', '{TNN-1.79-4A}'))                # a foreign A never counts
        self.assertFalse(p('auto', '[FBB-7.00-AB1FHMRX$]'))         # BBS SID: A there is an FBB feature
        self.assertFalse(p('auto', '{PoPT-2.127.41-4D?}'))          # old PoPT
        self.assertFalse(p('auto'))
        self.assertTrue(p('auto', '', '{PoPTNode-2.127.83-4A?}'))   # before the ID: the stored software_str
        self.assertFalse(p('auto', '{PoPT-2.127.83-4}', '{PoPT-2.127.83-4A}'))  # this link's ID wins
        self.assertTrue(p('weird', '{PoPT-2.127.83-4A}'))            # unknown value = auto
        self.assertFalse(p(None, 'garbage'))


class TestIdent(unittest.TestCase):
    """ ID forms as they come from the stations (TNN, BPQ, FBB, old and new PoPT): read as before, A only from
    PoPT names """
    FORMS = ['{PoPT-2.127.41-4}', '{PoPTNode-2.127.41-0D?}', '{PoPT-2.127.53-4DC}', '{PoPT-Conv-2.127.60-4C}',
             '{PoPTMCast-2.127.41-4}', '[FBB-7.00-AB1FHMRX$]', '[BPQ-6.0.23.1-B1FHIM$]', '[OpenBCM-1.08-AB1FHMRX$]']

    def test_forms_read_as_before(self):
        for form in self.FORMS:
            obj = csi.get_station_id_obj(form)
            self.assertIsNotNone(obj, form)
            self.assertFalse(getattr(obj, 'ansi', False), form)
        old = csi.get_station_id_obj('{PoPT-2.127.53-4DC?}')
        new = csi.get_station_id_obj('{PoPT-2.127.83-4DCLA?}')
        for attr in ('didadit', 'comp_offer', 'knows_me', 'txt_encoding'):
            self.assertEqual(getattr(old, attr), getattr(new, attr), attr)
        self.assertTrue(new.ansi)
        self.assertFalse(old.ansi)
        self.assertFalse(csi.get_station_id_obj('{PoPTMCast-2.127.83-4A}').ansi)

    def own(self, sw_id):
        from cli.cli_main import cliMain
        fake = SimpleNamespace(sw_id=sw_id, _user_db_ent=SimpleNamespace(Name='x', Encoding=''),
                               _didadit_rx_ok=lambda: True, _comp_offer_ok=lambda: True)
        with mock.patch.object(cliMain, 'VER', '2.127.83'):
            return cliMain.DefaultCLI._get_own_identy_str(fake)

    def test_own_flag_always_from_popt_names(self):
        """ user 30.12.: A = this PoPT can show ANSI, in every PoPT {..} ID, no switch """
        self.assertEqual(self.own('PoPT'), '{PoPT-2.127.83-4DCLA}')
        self.assertTrue(csi.get_station_id_obj(self.own('PoPTNode')).ansi)    # we read our own A
        self.assertNotIn('A', self.own('PoPTMCast').split('-')[-1])

    def test_no_global_switch(self):
        from cfg import default_config
        from cfg.schema import general
        self.assertFalse(hasattr(default_config, 'getNew_ansi_cfg'))
        self.assertFalse([e for e in general.ENTRIES if e['path'].startswith('ansi_cfg')])


def _conn(ident='', ansi='auto', stored='', **kw):
    # R83-2 D5: the own station sends ANSI here ('send ANSI' on); off is the factory value (test_station_ansi_r83_2)
    c = SimpleNamespace(to_call_str='MD2AAA', is_link=False, pipe=None, bbs_connection=None,
                        _stat_cfg={'stat_parm_ansi': True},
                        cli=SimpleNamespace(stat_identifier=SimpleNamespace(id_str=ident) if ident else None),
                        user_db_ent=SimpleNamespace(ansi=ansi, software_str=stored), notes=[])
    c._send_gui_QSO_sysMsg = c.notes.append
    for k, v in kw.items():
        setattr(c, k, v)
    return c


class TestConnOut(unittest.TestCase):
    TXT = b'hi ' + E + b'[1;32mgreen' + E + b'[0m\r'

    def test_peer_without_a_one_note(self):
        c = _conn('{TNN-1.79-4}')
        self.assertEqual(an.conn_text_out(c, self.TXT), b'hi green\r')
        self.assertEqual(an.conn_text_out(c, self.TXT), b'hi green\r')
        self.assertEqual(len(c.notes), 1)
        self.assertIn('MD2AAA', c.notes[0])

    def test_peer_with_a_or_yes_keeps(self):
        self.assertEqual(an.conn_text_out(_conn('{PoPT-2.127.83-4A}'), self.TXT), self.TXT)
        self.assertEqual(an.conn_text_out(_conn('{TNN-1.79-4}', ansi='yes'), self.TXT), self.TXT)

    def test_c_text_before_the_id_uses_software_str(self):
        self.assertEqual(an.conn_text_out(_conn('', stored='{PoPT-2.127.83-4A}'), self.TXT), self.TXT)
        self.assertEqual(an.conn_text_out(_conn(''), self.TXT), b'hi green\r')

    def test_links_and_machines_untouched(self):
        for kw in (dict(is_link=True), dict(pipe=object()), dict(bbs_connection=object()), dict(app_bind=object())):
            c = _conn('{TNN-1.79-4}', **kw)
            self.assertEqual(an.conn_text_out(c, self.TXT), self.TXT, kw)
            self.assertEqual(c.notes, [])

    def test_broken_entry_fails_closed(self):
        class Bad:
            @property
            def ansi(self):
                raise RuntimeError('x')
        c = _conn('{PoPT-2.127.83-4A}')
        c.user_db_ent = Bad()
        self.assertEqual(an.conn_text_out(c, self.TXT), b'hi green\r')


class TestSendPaths(unittest.TestCase):
    def test_ax25_send_data_text_and_file(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        c = _conn('{TNN-1.79-4}', _await_disco=False, ft_obj=None, is_incoming_conn=True,
                  tx_buf_rawData=ListBuffer(), prp_active=lambda: False, _link_holder_reset=lambda: None)
        echo = []
        c._send_gui_QSO_tx = echo.append
        self.assertTrue(AX25Conn.send_data(c, TestConnOut.TXT))
        self.assertTrue(AX25Conn.send_data(c, TestConnOut.TXT, file_trans=True))
        self.assertEqual(c.tx_buf_rawData.buffer_read_all(), [b'hi green\r', TestConnOut.TXT])
        self.assertEqual(echo, [b'hi green\r', TestConnOut.TXT])     # the QSO shows what went out
        self.assertTrue(AX25Conn.send_data(c, E + b'[0m'))             # only a sequence: nothing goes out
        self.assertTrue(c.tx_buf_rawData.is_empty)

    def test_l4_send_data(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session as L4Session
        sent = []
        engine = SimpleNamespace(l4_send=lambda circuit, data: sent.append(data) or True)
        c = _conn('{TNN-1.79-4}', _disconnected=False, ft_obj=None, _has_prp=False, circuit=object(),
                  tx_pack_count=0, tx_byte_count=0, _link_holder_reset=lambda: None, _get_engine=lambda: engine,
                  _send_gui_QSO_tx=lambda d: None,
                  _onward_tx=lambda data, gap: None)   # GCV-76: not an operator's onward session here
        self.assertTrue(L4Session.send_data(c, TestConnOut.TXT))
        self.assertTrue(L4Session.send_data(c, TestConnOut.TXT, file_trans=True))
        self.assertEqual(sent, [b'hi green\r', TestConnOut.TXT])

    def test_beacon(self):
        from schedule.tasks import BeaconTask as bt
        got = []
        handler = SimpleNamespace(api=SimpleNamespace(send_UI=lambda cfg: got.append(cfg) or True),
                                  port_manager=SimpleNamespace(get_port_by_id=lambda pid: None))
        task = bt.BeaconTask.__new__(bt.BeaconTask)
        task._port_handler = handler
        task._conf = {'port_id': 0, 'own_call': 'MD1AAA', 'dest_call': 'MD2BBB', 'via_calls': []}
        task._text = 'CQ \x1b[5mblink\x1b[0m de MD1AAA \x9b2J©'
        with mock.patch.object(bt, 'replace_StringVARS', side_effect=lambda text, port=None: text):
            self.assertTrue(task._send_UI())
        self.assertEqual(got[0]['text'], 'CQ blink de MD1AAA 2J©'.encode('utf-8'))     # beacons are UTF-8


class _Bus:
    def __init__(self):
        self.got = []

    def publish(self, kind, **f):
        self.got.append((kind, f))


class TestAnnounce(unittest.TestCase):
    def test_a_in_the_id_once(self):
        bus = _Bus()
        c = _conn('{PoPT-2.127.83-4DCLA}', ch_index=3, uid='MD2AAA:MD1XYZ')
        self.assertTrue(an.announce_peer_ansi(c, bus))
        self.assertFalse(an.announce_peer_ansi(c, bus))
        self.assertEqual([k for k, _f in bus.got], ['peer_ansi'])
        f = bus.got[0][1]
        self.assertEqual((f['ch_id'], f['uid']), (3, 'MD2AAA:MD1XYZ'))
        self.assertIn('gen', f)

    def test_user_db_yes_no_and_stored(self):
        bus = _Bus()
        self.assertTrue(an.announce_peer_ansi(_conn('', ansi='yes', ch_index=2, uid='u'), bus))
        self.assertFalse(an.announce_peer_ansi(_conn('{PoPT-2.127.83-4A}', ansi='no', ch_index=2, uid='u'), bus))
        # the stored software_str decides only the filter, it switches no display on
        self.assertFalse(an.announce_peer_ansi(_conn('', stored='{PoPT-2.127.83-4A}', ch_index=2, uid='u'), bus))
        self.assertFalse(an.announce_peer_ansi(_conn('{TNN-1.79-4A}', ch_index=2, uid='u'), bus))
        self.assertFalse(an.announce_peer_ansi(_conn('{PoPT-2.127.83-4A}', ch_index=0, uid='u'), bus))
        self.assertFalse(an.announce_peer_ansi(_conn('{PoPT-2.127.83-4A}', ch_index=2, uid='u', is_link=True), bus))
        self.assertFalse(an.announce_peer_ansi(_conn('{PoPT-2.127.83-4A}', ch_index=2, uid='u'), None))
        self.assertEqual(len(bus.got), 1)

    def test_event_in_the_catalogue_and_the_window(self):
        from core.ui_port.events import KINDS
        from core.ui_port.roles import KIND_ROLE
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.assertEqual(KINDS['peer_ansi'], ('ch_id',))
        self.assertEqual(KIND_ROLE['peer_ansi'], 'operator')
        calls = []
        col = TkUiCollector.__new__(TkUiCollector)
        col._gui = SimpleNamespace(set_peer_ansi=lambda **kw: calls.append(kw))
        col._ev_peer_ansi({'ch_id': 4, 'uid': 'u', 'gen': 2})
        self.assertEqual(calls, [{'ch_id': 4, 'uid': 'u', 'gen': 2}])
        col._gui = SimpleNamespace()                    # a window without the method yet: nothing happens
        col._ev_peer_ansi({'ch_id': 4, 'uid': 'u', 'gen': 2})

    def test_manager_and_cli_announce(self):
        """ the two places: connection_manager.accept_new_connection (user DB yes) and the CLI when the peer's ID
        came - both call announce_peer_ansi with the core's bus """
        import inspect
        from core import connection_manager as cm
        from cli.cli_main import cliMain
        self.assertIn('announce_peer_ansi(connection', inspect.getsource(cm.ConnectionManager.accept_new_connection))
        self.assertIn('announce_peer_ansi(self._connection', inspect.getsource(cliMain.DefaultCLI._software_identifier))


if __name__ == '__main__':
    unittest.main()
