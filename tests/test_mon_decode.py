import cli  # noqa: F401  (import order: avoids circular imports)
""" User report 22.12.: monitor decoding UTF-8, a node help text with umlauts / frame characters showed
'Payload (UnicodeDecodeError)' and '<BIN> 207 Bytes'. A decode error now falls back (UTF-8, CP437 / Latin-1);
<BIN> only for real binary data. """
import datetime
import inspect
import unittest

from fnc import mon_decode as md

ART = ('┌──────┬──────┐\r'
       '│ Port │ Call │\r'
       '├──────┼──────┤\r'
       '│ 1    │ MD1ABC │\r'
       '└──────┴──────┘\r'
       '░▒▓█ Grüße aus Köln, Größe 5°\r')
ART_437 = ART.encode('cp437')
LATIN = 'Hilfe: Befehle für den Knoten, Übersicht der Rufzeichen, Grüße und Größe\r'.encode('latin-1')
UTF8 = 'Grüße ┌─┐ €\r'.encode('utf-8')


class TestText(unittest.TestCase):
    def test_cp437_art_with_utf8_chosen(self):
        text, label = md.payload_text(ART_437, 'UTF-8')
        self.assertEqual(text, ART)
        self.assertEqual(label, 'UTF-8→CP437')

    def test_cp437_art_auto(self):
        text, label = md.payload_text(ART_437, 'Auto')
        self.assertEqual(text, ART)
        self.assertEqual(label, 'Auto: CP437')

    def test_latin1_umlauts(self):
        text, label = md.payload_text(LATIN, 'UTF-8')
        self.assertIn('Grüße und Größe', text)
        self.assertEqual(label, 'UTF-8→LATIN_1')

    def test_latin1_capitals_and_sz(self):
        self.assertEqual(md.guess_8bit('Ärger, Öl, Übel, Maß'.encode('latin-1')), 'LATIN_1')

    def test_cp437_blocks_only(self):
        self.assertEqual(md.guess_8bit('░░▒▒▓▓ ██ ┌──┐ └──┘'.encode('cp437')), 'CP437')

    def test_cp437_umlauts_only(self):
        data = 'Grüße aus Köln, Übersicht\r'.encode('cp437')      # 0x81, 0x94, 0x9a: C1 in Latin-1
        self.assertEqual(md.payload_text(data, 'UTF-8')[0], 'Grüße aus Köln, Übersicht\r')

    def test_utf8_stays_utf8(self):
        self.assertEqual(md.payload_text(UTF8, 'UTF-8'), ('Grüße ┌─┐ €\r', 'UTF-8'))
        self.assertEqual(md.payload_text(UTF8, 'Auto'), ('Grüße ┌─┐ €\r', 'Auto: UTF-8'))

    def test_mixed_utf8_and_cp437_is_shown(self):
        text, label = md.payload_text(UTF8 + ART_437, 'UTF-8')
        self.assertNotIn('<BIN>', text)
        self.assertTrue(label.startswith('UTF-8→'))

    def test_chosen_8bit_encoding_is_kept(self):
        self.assertEqual(md.payload_text(LATIN, 'CP437')[1], 'CP437')

    def test_plain_ascii_no_arrow(self):
        self.assertEqual(md.payload_text(b'Hello\r', 'UTF-8'), ('Hello\r', 'UTF-8'))
        self.assertEqual(md.payload_text(b'Hello\r', 'ASCII'), ('Hello\r', 'ASCII'))

    def test_ansi_escape_and_tabs_are_text(self):
        data = b'\x1b[1;32mGREEN\x1b[0m\tcol\r\n\x07'
        self.assertEqual(md.binary_kind(data), '')

    def test_trailing_nul_is_text(self):
        self.assertEqual(md.payload_text(b'Text\r\x00', 'UTF-8')[0], 'Text\r\x00')

    def test_unknown_encoding_name_is_auto(self):
        self.assertEqual(md.payload_text(ART_437, 'NO-SUCH')[0], ART)


class TestBinary(unittest.TestCase):
    def test_zip_header(self):
        self.assertEqual(md.payload_text(b'PK\x03\x04' + b'abc' * 20, 'UTF-8'), ('<BIN> 64 Bytes', 'BIN'))

    def test_lzh_header(self):
        self.assertEqual(md.binary_kind(b'\x1f\x00-lh5-' + b'x' * 30), 'BIN')

    def test_lzhuf_block(self):
        block = bytes((i * 37 + 11) % 256 for i in range(200))       # compressed data: all byte values
        self.assertEqual(md.binary_kind(block), 'BIN')

    def test_nul_inside(self):
        self.assertEqual(md.binary_kind(b'abc\x00def'), 'BIN')

    def test_seven_plus(self):
        data = b' go_7+. 001 of 003 test.zip 0000123 1234 (7PLUS v2.2) \r' + b'x' * 60
        self.assertEqual(md.payload_text(data, 'Auto')[1], '7PLUS')

    def test_threshold_is_a_parameter(self):
        data = b'text\x01\x02' + b'y' * 14          # 2 of 20 = 10 %
        self.assertEqual(md.binary_kind(data), '')
        self.assertEqual(md.binary_kind(data, ctrl_ratio=0.05), 'BIN')


class TestMonitors(unittest.TestCase):
    def _frame(self, payload):
        return {'payload': payload, 'ctl_flag': 'I', 'pid_hex': '0xf0', 'pid_flag': 'F0', 'from_call_str': 'MD1ABC',
                'to_call_str': 'MD2ABC', 'via_calls_str_c_bit': [], 'port': 0, 'tx': False,
                'rx_time': datetime.datetime(2026, 12, 22, 4, 48, 0), 'payload_len': len(payload)}

    def test_text_monitor(self):
        from ax25.ax25_util.ax25monitor import monitor_frame_inp
        out = monitor_frame_inp(self._frame(ART_437), {'decoding': 'UTF-8', 'distance': False})
        self.assertNotIn('<BIN>', out)
        self.assertIn('UTF-8→CP437', out)
        self.assertIn('░▒▓█', out)
        out = monitor_frame_inp(self._frame(b'PK\x03\x04' + b'z' * 40), {'decoding': 'UTF-8', 'distance': False})
        self.assertIn('<BIN> 44 Bytes', out)

    def test_cli_monitor(self):
        from ax25.ax25_util.ax25monitor import cli_monitor_frame_inp
        out = cli_monitor_frame_inp(self._frame(LATIN), {'decoding': 'UTF-8', 'distance': False})
        self.assertIn('Grüße und Größe', out)
        self.assertIn('UTF-8→LATIN_1', out)

    def test_no_strict_decode_left(self):
        from ax25.ax25_util import ax25monitor
        src = inspect.getsource(ax25monitor)
        self.assertEqual(src.count('payload_text('), 2)
        # bytes go through the chain before the old strict decode (left only for str payloads)
        for start in (src.index('def monitor_frame_inp'), src.index('def cli_monitor_frame_inp')):
            part = src[start:]
            self.assertLess(part.index('payload_text('), part.index("decoding = 'UnicodeDecodeError'"))

    def test_table_monitor_takes_the_text_monitor_encoding(self):
        from types import SimpleNamespace
        from gui.guiMain.frames.guiMain_MonTreeFrame import mon_encoding_of
        self.assertEqual(mon_encoding_of(SimpleNamespace(setting_mon_encoding=SimpleNamespace(get=lambda: 'UTF-8'))),
                         'UTF-8')
        self.assertEqual(mon_encoding_of(None), 'Auto')

    def test_table_monitor(self):
        from gui.guiMain.frames import guiMain_MonTreeFrame
        src = inspect.getsource(guiMain_MonTreeFrame.MonitorTreeFrame.monitor_tree_update_task)
        self.assertIn('payload_text(', src)
        self.assertNotIn(".decode('UTF-8', 'ignore')", src)


if __name__ == '__main__':
    unittest.main()
