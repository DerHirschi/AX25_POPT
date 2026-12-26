"""R69 (user via coordination 26.12.): the main monitor shows the APRS symbol as a line of the APRS block
('├►SYMBOL       : (/-)'), not in front of the frame header. This side (ax25aprs/aprs_dec): the line and the offset
where the GUI puts the image. Packets without a symbol get no line; the APRS monitor window keeps its text.
Calls MD<n>xxx, no network."""
import cli  # noqa: F401  (test convention: import cli first)
import unittest

from ax25aprs import aprs_dec
from ax25aprs.aprs_dec import SYMBOL_FIELD, format_aprs_f_monitor, symbol_field_offset, symbol_line


def ui(payload: bytes, **kw):
    frame = {'ctl_flag': 'UI', 'from_call_str': 'MD1ABC', 'to_call_str': 'APDW17', 'via_calls_str_c_bit': [],
             'payload': payload}
    frame.update(kw)
    return frame


HEAD = '┌──┴─▶ APRS▽'                         # head line of the APRS block
POS = b'!5130.00N/00730.00E-test'           # table '/', code '-'
POS_ALT = b'=5130.00N\\00730.00E>car'       # alternate table '\', code '>'
STATUS = b'>just a status'                   # no symbol


class TestSymbolLine(unittest.TestCase):
    def test_line_in_the_block(self):
        text = format_aprs_f_monitor(ui(POS))
        self.assertIn(f"{SYMBOL_FIELD}(/-)\n", text)
        self.assertEqual(text.count(SYMBOL_FIELD), 1)

    def test_alternate_table(self):
        self.assertIn(f"{SYMBOL_FIELD}(\\>)\n", format_aprs_f_monitor(ui(POS_ALT)))

    def test_after_format_before_latitude(self):
        text = format_aprs_f_monitor(ui(POS))
        lines = text.splitlines()
        sym = next(i for i, ln in enumerate(lines) if ln.startswith(SYMBOL_FIELD))
        fmt = next(i for i, ln in enumerate(lines) if ln.startswith('├►FORMAT'))
        lat = next(i for i, ln in enumerate(lines) if ln.startswith('├►LATITUDE'))
        self.assertEqual(sym, fmt + 1)
        self.assertLess(sym, lat)

    def test_same_form_as_the_other_fields(self):
        text = format_aprs_f_monitor(ui(POS))
        lat = next(ln for ln in text.splitlines() if ln.startswith('├►LATITUDE'))
        self.assertEqual(lat.index(':'), SYMBOL_FIELD.index(':'))

    def test_no_symbol_no_line(self):
        self.assertNotIn(SYMBOL_FIELD, format_aprs_f_monitor(ui(STATUS)))
        self.assertEqual(symbol_line({}), '')
        self.assertEqual(format_aprs_f_monitor({'ctl_flag': 'I', 'payload': POS}), '')

    def test_header_has_no_symbol_key(self):
        """ the head line of the block stays as it was (the GUI no longer puts the image there) """
        head = format_aprs_f_monitor(ui(POS)).splitlines()[0]
        self.assertTrue(head.startswith('┌──┴─▶ APRS▽'))
        self.assertNotIn('(/-)', head)

    def test_aprs_monitor_window_unchanged(self):
        pack = aprs_dec.parse_aprs_fm_ax25frame(ui(POS))
        self.assertNotIn(SYMBOL_FIELD, format_aprs_f_monitor(aprs_pack=pack))

    def test_offset(self):
        text = 'xx\n' + format_aprs_f_monitor(ui(POS))
        off = symbol_field_offset(text)
        self.assertEqual(text[off:off + 4], '(/-)')
        self.assertIsNone(symbol_field_offset(format_aprs_f_monitor(ui(STATUS))))
        self.assertIsNone(symbol_field_offset(''))

    def test_payload_or_comment_with_a_symbol_field_does_not_move_the_image(self):
        """ DEV-GUI GUI>APRS-29: received text that looks like the field - in the payload lines in front of the
        block, in the comment behind it, or as a fake block head - never takes the image """
        fake = SYMBOL_FIELD + '(X)'
        block = format_aprs_f_monitor(ui(POS + b' ' + fake.encode()))
        for text in (f"hd\n├►{fake}\n└►{HEAD} x\n└──┐\n" + block,   # payload lines first
                     f"hd\n{fake}\n└──┐\n" + block):                                       # field without prefix
            with self.subTest(text=text[:40]):
                off = symbol_field_offset(text)
                self.assertEqual(text[off:off + 4], '(/-)')
                line_start = text.rfind('\n', 0, off) + 1
                self.assertGreater(line_start, text.index(HEAD + ' '))
        self.assertIsNone(symbol_field_offset(f"hd\n{fake}\n"))       # no APRS block: no image at all


if __name__ == '__main__':
    unittest.main()
