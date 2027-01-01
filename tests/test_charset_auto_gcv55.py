"""
GCV-55 (user decision 31.12., KOORDINATION>PLAN-AUTOMATION-53): the charset of a station is found from its text.
  1. valid UTF-8 (with bytes above 0x7F) -> UTF-8, else CP437; the first umlauts decide, stored per station in the
     user DB; a value set by hand is never overwritten
  2. the digit of the station ID is a hint; SID and finding disagree -> the finding wins
  3. an automatic change: a short note in the lower status bar of the main window (UI event charset_auto)
  4. what is stored already is not repaired, only new data
Units of fnc/charset_detect, the CLI hook (cliMain._charset_feed) on a stand-in, and the real link in the three forms
of tests/cli_states_harness.py at a SYSOP station (as tests/test_station_data_states_tw.py, TESTWACHE-208).
Without the fix: the UTF-8 station's '//N Jörg' is stored as 'J├╢rg' (GCV-55) - the link classes are red.
"""
import random
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from fnc import charset_detect as cd

UML_UTF8 = 'Jörg'.encode('utf-8')           # b'J\xc3\xb6rg'
UML_CP437 = 'Jörg'.encode('cp437')          # b'J\x94rg'


class TestDetect(unittest.TestCase):
    def feed(self, *frames):
        d = cd.CharsetDetect()
        out = None
        for f in frames:
            out = d.feed(f)
        return out

    def test_utf8_station(self):
        self.assertEqual(self.feed(b'//N ' + UML_UTF8 + b'\r'), 'UTF-8')

    def test_cp437_station(self):
        self.assertEqual(self.feed(b'//N ' + UML_CP437 + b'\r'), 'CP437')

    def test_latin1_and_cp1252(self):
        """ GCV-64: the Latin-1 umlauts (cp1252 the same) are Latin-1, not CP437 """
        self.assertEqual(self.feed('Jürgen'.encode('latin-1')), 'LATIN_1')
        self.assertEqual(self.feed('Größe'.encode('cp1252')), 'LATIN_1')
        self.assertEqual(self.feed('Jürgen'.encode('cp437')), 'CP437')

    def test_each_over_the_frame_border(self):
        for text, want in (('Jürgen Größe', 'UTF-8'), ('Jürgen Größe', 'LATIN_1'), ('Jürgen Größe', 'CP437')):
            data = text.encode({'UTF-8': 'utf-8', 'LATIN_1': 'latin-1', 'CP437': 'cp437'}[want])
            cut = data.index(b'rgen') - 1 if want != 'UTF-8' else data.index(b'rgen') - 1
            self.assertEqual(self.feed(data[:cut], data[cut:]), want, (want, data[:cut], data[cut:]))

    def test_ascii_only_decides_nothing(self):
        self.assertIsNone(self.feed(b'//N Joerg\r', b'#QTH# Berlin\r'))

    def test_umlaut_over_the_frame_border(self):
        self.assertIsNone(self.feed(b'//N J\xc3'))
        self.assertEqual(self.feed(b'//N J\xc3', b'\xb6rg\r'), 'UTF-8')
        # a cut 3-byte sequence (the euro sign) over three frames
        self.assertEqual(self.feed(b'x \xe2', b'\x82', b'\xac\r'), 'UTF-8')

    def test_cut_sequence_then_ascii_is_not_clear(self):
        self.assertIsNone(self.feed(b'J\xc3', b'rg\r'))         # 0xC3 is no umlaut of CP437 or Latin-1

    def test_mixture_ends_unclear(self):
        d = cd.CharsetDetect()
        self.assertIsNone(d.feed(b'J\xc3 \x94 \xe4n'))          # not UTF-8, CP437 and Latin-1 umlauts
        self.assertTrue(d.done)
        self.assertIsNone(d.feed(UML_UTF8))                      # stays unclear for the connection

    def test_detect_bytes(self):
        self.assertEqual(cd.detect_bytes(UML_UTF8), 'UTF-8')
        self.assertEqual(cd.detect_bytes(UML_CP437), 'CP437')
        self.assertEqual(cd.detect_bytes('Jürgen'.encode('latin-1')), 'LATIN_1')
        self.assertIsNone(cd.detect_bytes(b'plain ascii'))
        self.assertIsNone(cd.detect_bytes(b'\x94 \xe4n'))
        self.assertIsNone(cd.detect_bytes(None))

    def test_mixed_the_first_umlaut_decides(self):
        self.assertEqual(self.feed(UML_UTF8, UML_CP437), 'UTF-8')
        self.assertEqual(self.feed(UML_CP437, UML_UTF8), 'CP437')

    def test_x10_random_cuts(self):
        """ x10: an UTF-8 text cut at random places is always UTF-8, a CP437 text always CP437 """
        rnd = random.Random(55)
        text = 'Grüße aus Görlitz, Straße 5 – Jörg\r'
        for _ in range(10):
            for enc, want in (('utf-8', 'UTF-8'), ('cp437', 'CP437'), ('latin-1', 'LATIN_1'), ('cp1252', 'LATIN_1')):
                data = text.replace('–', '-').encode(enc) if enc in ('cp437', 'latin-1') else text.encode(enc)
                cuts = sorted(rnd.sample(range(1, len(data)), 4))
                frames = [data[a:b] for a, b in zip([0] + cuts, cuts + [len(data)])]
                self.assertEqual(self.feed(*frames), want, (enc, frames))


class TestBoxGraphicsGcv69(unittest.TestCase):
    """ GCV-69 (KOORDINATION>PLAN-AUTOMATION-56): CP437 frames and blocks (0xB0-0xDF, C4 = ─) are never Latin-1 """
    SINGLE = '┌──────┐\r│ Box  │\r└──────┘\r'.encode('cp437')
    DOUBLE = '╔══════╗\r║ Box  ║\r╚══════╝\r'.encode('cp437')
    BLOCKS = '░░▒▒▓▓██ ▀▀▄▄\r'.encode('cp437')
    LINE = ('─' * 20 + '\r').encode('cp437')

    def test_frames_without_umlaut_never_latin1(self):
        for art in (self.SINGLE, self.DOUBLE, self.BLOCKS, self.LINE, b'MD1ABC ' + self.LINE):
            self.assertNotEqual(cd.detect_bytes(art), 'LATIN_1', art)
            d = cd.CharsetDetect()
            self.assertNotEqual(d.feed(art), 'LATIN_1', art)

    def test_frames_with_cp437_umlaut(self):
        self.assertEqual(cd.detect_bytes(self.SINGLE + 'Grüße'.encode('cp437')), 'CP437')

    def test_latin1_word_start(self):
        self.assertEqual(cd.detect_bytes('Ärger am Ölberg'.encode('latin-1')), 'LATIN_1')
        self.assertEqual(cd.detect_bytes('Über'.encode('latin-1')), 'LATIN_1')

    def test_mixture_is_none(self):
        self.assertIsNone(cd.detect_bytes(self.SINGLE + 'Ärger'.encode('latin-1')))
        self.assertIsNone(cd.detect_bytes('ü'.encode('cp437') + b' ' + 'Ärger'.encode('latin-1')))

    def test_lone_or_run_of_c4_is_no_word(self):
        self.assertIsNone(cd.detect_bytes(b' \xc4 '))
        self.assertIsNone(cd.detect_bytes(b'ab\xc4\xc4\xc4cd'))

    def test_frames_over_the_frame_border(self):
        """ 'ab' + C4 at the frame end, the line goes on in the next frame: never Latin-1, also not at once """
        d = cd.CharsetDetect()
        self.assertIsNone(d.feed(b'MD1ABC\xc4'))
        self.assertIsNone(d.feed(b'\xc4\xc4\xc4\xbf\r'))
        self.assertFalse(d.done)
        self.assertEqual(d.feed('Grüße'.encode('cp437')), 'CP437')

    def test_latin1_umlaut_at_the_frame_end_waits(self):
        d = cd.CharsetDetect()
        self.assertIsNone(d.feed(b'J\xfc'))
        self.assertEqual(d.feed(b'rgen\r'), 'LATIN_1')

    def test_c_text_with_box_does_not_switch_the_station(self):
        from tests.test_charset_auto_gcv55 import TestCliHook
        h = TestCliHook('test_utf8_found_stored_and_noted')
        c, ent, ev = h.cli(enc='UTF-8', src='sid')
        c._charset_feed(self.SINGLE)
        self.assertEqual((c._encoding[0], ent.Encoding), ('UTF-8', 'UTF-8'))
        ev.publish.assert_not_called()


class TestDecide(unittest.TestCase):
    def test_hand_value_stays(self):
        self.assertIsNone(cd.decide('manual', 'LATIN_1', 'UTF-8'))

    def test_new_entry_takes_the_finding(self):
        self.assertEqual(cd.decide('', 'CP437', 'UTF-8'), ('UTF-8', 'auto'))

    def test_sid_vs_finding_the_finding_wins(self):
        self.assertEqual(cd.decide('sid', 'CP437', 'UTF-8'), ('UTF-8', 'auto'))
        self.assertFalse(cd.sid_may_set('auto'))

    def test_sid_is_a_hint(self):
        self.assertTrue(cd.sid_may_set(''))
        self.assertTrue(cd.sid_may_set('sid'))
        self.assertFalse(cd.sid_may_set('manual'))

    def test_gcv64_known_8bit_charset_stays(self):
        """ GCV-64: invalid UTF-8 proves only 'not UTF-8' - Latin-1 (station ID 3), KOI8 stay; UTF-8 becomes CP437 """
        self.assertEqual(cd.decide('sid', 'LATIN_1', 'LATIN_1'), ('LATIN_1', 'auto'))
        self.assertEqual(cd.decide('sid', 'UTF-8', 'LATIN_1'), ('LATIN_1', 'auto'))

    def test_gcv64_old_entry_counts_as_hand_value(self):
        """ KOORDINATION>PLAN-AUTOMATION-55 point 1: src '' with an own charset (not the class default) stays """
        self.assertIsNone(cd.decide('', 'LATIN_1', 'UTF-8'))
        self.assertIsNone(cd.decide('', 'KOI8-R', 'CP437'))
        self.assertFalse(cd.may_change('', 'LATIN_1'))
        self.assertTrue(cd.may_change('', 'CP437'))
        self.assertEqual(cd.decide('', 'CP437', 'LATIN_1'), ('LATIN_1', 'auto'))

    def test_same_value_only_the_source(self):
        self.assertEqual(cd.decide('sid', 'UTF-8', 'UTF-8'), ('UTF-8', 'auto'))
        self.assertIsNone(cd.decide('', 'UTF-8', 'UTF-8'))             # an old own value is not touched
        self.assertIsNone(cd.decide('auto', 'UTF-8', 'UTF-8'))


class TestCliHook(unittest.TestCase):
    """ cliMain._charset_feed on a stand-in: session, user DB entry and the UI event """

    def cli(self, enc='CP437', src='', unproven=False):
        from cli.cli_main.cliMain import DefaultCLI
        ent = SimpleNamespace(Encoding=enc, encoding_src=src)
        events = mock.Mock()
        c = DefaultCLI.__new__(DefaultCLI)
        c.__dict__.update(_charset_detect=cd.CharsetDetect(), _user_db_ent=ent, _encoding=(enc, 'ignore'),
                          _port_handler=SimpleNamespace(ui_events=events), _to_call_str='MD1ABC', _logTag='T: ')
        c.call_unproven = lambda: unproven
        return c, ent, events

    def test_utf8_found_stored_and_noted(self):
        c, ent, ev = self.cli()
        c._charset_feed(b'//N ' + UML_UTF8)
        self.assertEqual((c._encoding[0], ent.Encoding, ent.encoding_src), ('UTF-8', 'UTF-8', 'auto'))
        ev.publish.assert_called_once_with('charset_auto', call='MD1ABC', enc='UTF-8')

    def test_cp437_found_no_change_no_note(self):
        c, ent, ev = self.cli()
        c._charset_feed(UML_CP437)
        self.assertEqual((ent.Encoding, ent.encoding_src), ('CP437', 'auto'))
        ev.publish.assert_not_called()

    def test_gcv64_latin1_session_stays(self):
        c, ent, ev = self.cli(enc='LATIN_1', src='sid')
        c._charset_feed('Jürgen'.encode('latin-1'))
        self.assertEqual((c._encoding[0], ent.Encoding), ('LATIN_1', 'LATIN_1'))
        ev.publish.assert_not_called()

    def test_gcv64_old_latin1_entry_stays(self):
        c, ent, ev = self.cli(enc='LATIN_1', src='')
        c._charset_feed(UML_UTF8)
        self.assertEqual((c._encoding[0], ent.Encoding, ent.encoding_src), ('LATIN_1', 'LATIN_1', ''))
        ev.publish.assert_not_called()

    def test_ascii_and_unclear_change_nothing(self):
        for data in (b'//N Joerg', b'J\x94 \xe4n'):
            c, ent, ev = self.cli(enc='UTF-8', src='sid')
            c._charset_feed(data)
            self.assertEqual((c._encoding[0], ent.Encoding, ent.encoding_src), ('UTF-8', 'UTF-8', 'sid'), data)
            ev.publish.assert_not_called()

    def test_hand_value_never_changed(self):
        c, ent, ev = self.cli(enc='LATIN_1', src='manual')
        c._charset_feed(UML_UTF8)
        self.assertEqual((c._encoding[0], ent.Encoding, ent.encoding_src), ('LATIN_1', 'LATIN_1', 'manual'))
        ev.publish.assert_not_called()

    def test_unproven_call_session_only(self):
        c, ent, ev = self.cli(unproven=True)
        c._charset_feed(UML_UTF8)
        self.assertEqual((c._encoding[0], ent.Encoding, ent.encoding_src), ('UTF-8', 'CP437', ''))
        ev.publish.assert_not_called()

    def test_decided_once_per_connection(self):
        c, ent, ev = self.cli()
        c._charset_feed(UML_UTF8)
        c._charset_feed(UML_CP437)
        self.assertEqual(ent.Encoding, 'UTF-8')
        self.assertEqual(ev.publish.call_count, 1)


class TestManualSetters(unittest.TestCase):
    def test_um_and_encoder_mark_manual(self):
        import inspect
        from cli.cli_commands import cli_cmd_cliCfg
        src = inspect.getsource(cli_cmd_cliCfg)
        self.assertEqual(src.count("encoding_src = 'manual'"), 2)

    def test_remote_set_encoding_marks_manual(self):
        import inspect
        from core.ui_port import conn_port
        self.assertIn("encoding_src = 'manual'", inspect.getsource(conn_port._userdb_set_encoding))

    def test_event_kind_and_role(self):
        from core.ui_port.events import KINDS
        from core.ui_port.roles import KIND_ROLE
        self.assertIn('charset_auto', KINDS)
        self.assertEqual(KIND_ROLE['charset_auto'], 'operator')

    def test_text_in_all_languages(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        row = STR_TABLE_GUI_R83['gui_charset_auto']
        self.assertEqual(len(row), 11)
        for t in row:
            self.assertEqual(t.count('{}'), 2, t)
            self.assertLessEqual(len(t.format('MD1ABC-15', 'UTF-8')), 52, t)


# ---------------------------------------------------------------- the real link (TESTWACHE-208 harness)
def udb_enc(core, call):
    from UserDB.UserDBmain import USER_DB
    ent = USER_DB.get_entry(call, add_new=False)
    return None if not ent else {'Name': ent.Name, 'Encoding': ent.Encoding, 'encoding_src': ent.encoding_src}


try:
    from cli_states_harness import PairCase, form_classes
    from station_data_hooks import SYS_CALL
except ImportError:         # pragma: no cover - the harness is on the 207 base
    PairCase = None


if PairCase is not None:
    import time

    class _Link(PairCase):
        S_CFG = {'hook': 'station_data_hooks:setup_sysop'}
        USERS = {'MD1TUA': {'attrs': {'Name': ''}}, 'MD1TUB': {'attrs': {'Name': ''}},
                 'MD1TUC': {'attrs': {'Name': ''}},
                 'MD1TUD': {'attrs': {'Name': '', 'Encoding': 'CP437', 'encoding_src': 'manual'}}}

        def start(self, call):
            s = self.pair.open(call, SYS_CALL)
            s.prompt_call = None
            ctext = s.expect(r'CTX-END', msg=call + ' C text')
            sid = re.search(r'\{PoPT-[^}\r]*\}', ctext)
            if self.FORM != 'mock' and sid and sid.group(0).endswith('?}'):
                # real/delay: the user side is a PoPT terminal; S's '?' makes it send '//N TW207 <call>' by itself
                # (as tests/test_station_data_states_tw.py) - wait for it, so the test's own line comes after it
                s.expect(r': TW207\r', msg=call + ' automatic //N of the PoPT terminal')
            return s

        def stored(self, call, **want):
            got = {}
            for _ in range(50):
                got = self.pair.hook('test_charset_auto_gcv55:udb_enc', call=call) or {}
                if all(got.get(k) == v for k, v in want.items()):
                    return got
                time.sleep(0.1)
            self.fail('%s: want %r, stored %r' % (call, want, got))

        def test_utf8_station_name_stored_right(self):
            s = self.start('MD1TUA')
            s.send(b'//N ' + UML_UTF8)
            self.stored('MD1TUA', Name='Jörg', Encoding='UTF-8', encoding_src='auto')
            s.disc()

        def test_cp437_station_name_stored_right(self):
            s = self.start('MD1TUB')
            s.send(b'//N ' + UML_CP437)
            self.stored('MD1TUB', Name='Jörg', Encoding='CP437', encoding_src='auto')
            s.disc()

        # KNOWN (GCV-44/48, line rule 4 of KOORDINATION>ALLE 31.12.): the SYSOP CLI runs '//N J\xc3' at the frame
        # end as a whole line instead of waiting for the rest; the finding itself is right (unit test above)
        @unittest.expectedFailure
        def test_umlaut_over_frame_border(self):
            if self.FORM != 'mock':     # real/delay: the terminal U joins the two sends into one frame
                raise unittest.SkipTest('frame border only in the mock-up')
            s = self.start('MD1TUC')
            s.send(b'//N J\xc3', eol=b'')
            s.send(b'\xb6rg')
            self.stored('MD1TUC', Name='Jörg', Encoding='UTF-8')
            s.disc()

        def test_hand_value_stays(self):
            s = self.start('MD1TUD')
            s.send(b'//N ' + UML_UTF8)
            # the line ran, read with the hand value CP437 (so the UTF-8 umlaut is two signs), nothing changed it
            self.stored('MD1TUD', Name='J├╢rg', Encoding='CP437', encoding_src='manual')
            s.disc()

    globals().update(form_classes(_Link))


if __name__ == '__main__':
    unittest.main()
