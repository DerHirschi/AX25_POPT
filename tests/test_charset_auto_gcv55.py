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

    def test_latin1_is_not_utf8(self):
        self.assertEqual(self.feed('Jörg'.encode('latin-1')), 'CP437')

    def test_ascii_only_decides_nothing(self):
        self.assertIsNone(self.feed(b'//N Joerg\r', b'#QTH# Berlin\r'))

    def test_umlaut_over_the_frame_border(self):
        self.assertIsNone(self.feed(b'//N J\xc3'))
        self.assertEqual(self.feed(b'//N J\xc3', b'\xb6rg\r'), 'UTF-8')
        # a cut 3-byte sequence (the euro sign) over three frames
        self.assertEqual(self.feed(b'x \xe2', b'\x82', b'\xac\r'), 'UTF-8')

    def test_cut_sequence_then_ascii_is_cp437(self):
        self.assertEqual(self.feed(b'J\xc3', b'rg\r'), 'CP437')

    def test_mixed_the_first_umlaut_decides(self):
        self.assertEqual(self.feed(UML_UTF8, UML_CP437), 'UTF-8')
        self.assertEqual(self.feed(UML_CP437, UML_UTF8), 'CP437')

    def test_x10_random_cuts(self):
        """ x10: an UTF-8 text cut at random places is always UTF-8, a CP437 text always CP437 """
        rnd = random.Random(55)
        text = 'Grüße aus Görlitz, Straße 5 – Jörg\r'
        for _ in range(10):
            for enc, want in (('utf-8', 'UTF-8'), ('cp437', 'CP437')):
                data = text.replace('–', '-').encode(enc) if enc == 'cp437' else text.encode(enc)
                cuts = sorted(rnd.sample(range(1, len(data)), 4))
                frames = [data[a:b] for a, b in zip([0] + cuts, cuts + [len(data)])]
                self.assertEqual(self.feed(*frames), want, (enc, frames))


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

    def test_same_value_only_the_source(self):
        self.assertEqual(cd.decide('', 'UTF-8', 'UTF-8'), ('UTF-8', 'auto'))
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
