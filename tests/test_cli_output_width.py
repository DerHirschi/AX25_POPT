import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
CLI outputs of every command in every frontend (KOORDINATION, R26, like test_cli_help_coverage):
  * no line longer than 79 characters,
  * 7-bit safe: every character is ASCII or one that help_render.transliterate() can spell out for
    a 7-bit terminal (umlauts -> ae, dash -> '-'), apart from the known graphic characters below.
Every command runs with no parameter and with one bad parameter, as user and as sysop, in en and de.
The fake connection has no data, so this covers headers, short answers and error texts; lists with
real data are checked in the tests of the single commands.
"""
import logging
import re
import unittest

from cli.cli_help.help_render import transliterate
from cli_fake import make_cli, CLI_TYPES

WIDTH = 79
LANGS = {'de': 0, 'en': 1}
# commands whose output must contain a non-ASCII character on purpose
NON_ASCII_ON_PURPOSE = {'UMLAUT'}        # asks the user to send an 'ä' (encoding test)
# Graphic characters of the statistics charts (BWSTAT, PSTAT, ...): fine in UTF-8 and CP437, dropped
# for a 7-bit user today. Proposal CLI>KOORDINATION-75: spell them out centrally ('#', '-').
KNOWN_GRAPHICS = set('\u2588\u2500')     # full block, box drawing horizontal


def _lines(text):
    if isinstance(text, bytes):
        text = text.decode('utf-8', 'replace')
    if not isinstance(text, str):
        return []
    # mock values from the fake connection are no real output
    return [line for line in re.split('\r\n|\r|\n', text) if 'Mock' not in line]


def _outputs():
    """ (cli type, command, language, sysop, line) for every output line """
    logging.disable(logging.CRITICAL)
    try:
        for lang, lang_index in LANGS.items():
            for typ in CLI_TYPES:
                for sysop in (False, True):
                    names = sorted(make_cli(typ, sysop=sysop, lang=lang_index)[0]._command_set)
                    for name in names:
                        for params in ([], [b'X']):
                            cli_obj, sent = make_cli(typ, sysop=sysop, lang=lang_index)
                            cli_obj.set_parameter(params)
                            try:
                                out = cli_obj._command_set[name][1]()
                            except Exception:
                                out = ''        # mocks are not real data; errors are not the topic here
                            for text in [out] + list(sent):
                                for line in _lines(text):
                                    yield typ, name, lang, sysop, line
    finally:
        logging.disable(logging.NOTSET)


class TestCliOutputWidthAnd7Bit(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.lines = list(_outputs())

    def test_some_output_was_seen(self):
        self.assertGreater(len(self.lines), 500)

    def test_max_79_characters(self):
        bad = {(typ, name, lang): line for typ, name, lang, _sysop, line in self.lines if len(line) > WIDTH}
        self.assertEqual({}, bad)

    def test_7_bit_safe(self):
        def left(line):
            return ''.join(ch for ch in transliterate(line, 'ascii') if ord(ch) > 126 and ch not in KNOWN_GRAPHICS)
        bad = {(typ, name, lang): line for typ, name, lang, _sysop, line in self.lines
               if name not in NON_ASCII_ON_PURPOSE and left(line)}
        self.assertEqual({}, bad)

    def test_no_control_characters(self):
        ok = {'\t', '\x07'}         # tab, bell (BELL command)
        bad = {(typ, name): line for typ, name, _lang, _sysop, line in self.lines
               if any(ord(ch) < 32 and ch not in ok for ch in line)}
        self.assertEqual({}, bad)


if __name__ == '__main__':
    unittest.main()
