"""MSG center: charset choice 'Auto' in front of the fixed charsets, the default (KOORDINATION 22.12., proposal
DEV-BBS). Auto keeps valid UTF-8 and guesses CP437 / cp1252 / latin-1 like the subject (bbs_charset.display_text);
before, the default UTF-8 with 'ignore' dropped the umlauts of a mail from another box ('Gre' for 'Grüße')."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import ENCODINGS
from gui.bbs_gui.bbs_MSGcenter_gui import msg_charset as mc
from gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_base import MSG_Center_base
from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import body_text

TEXT = 'Grüße aus Köln'


class _Var:
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class TestAuto(unittest.TestCase):
    def test_choices_auto_first(self):
        self.assertEqual(mc.enc_choices(), ['Auto'] + list(ENCODINGS))

    def test_auto_reads_every_charset_of_the_corpus(self):
        for charset in ('utf-8', 'cp437', 'cp1252', 'latin-1'):
            self.assertEqual(mc.decode_body(TEXT.encode(charset)), TEXT, charset)
        self.assertEqual(mc.decode_body('Grüße, 5 € MD1ABC'.encode('cp1252')), 'Grüße, 5 € MD1ABC')
        self.assertEqual(mc.decode_body(b'plain ASCII'), 'plain ASCII')
        self.assertEqual(mc.decode_body(b''), '')

    def test_fixed_charset_as_before(self):
        """ Gegenprobe: the old default (UTF-8, 'ignore') drops the umlauts of a CP437 mail """
        self.assertEqual(mc.decode_body(TEXT.encode('cp437'), 'UTF-8'), 'Gre aus Kln')
        self.assertEqual(mc.decode_body(TEXT.encode('cp437'), 'CP437'), TEXT)
        self.assertEqual(mc.decode_body(TEXT.encode('cp437'), 'NO-SUCH-CHARSET'), TEXT)     # unknown: guessed

    def test_message_and_hold_view_use_it(self):
        raw = TEXT.encode('cp437') + b'\r73'
        self.assertEqual(MSG_Center_base._decode_msg(raw, 'Auto'), TEXT + '\n73')
        self.assertEqual(MSG_Center_base._decode_msg(raw, 'Auto', bbs_style=True), TEXT + '\n73')
        self.assertEqual(body_text(raw), TEXT + '\n73')                  # default Auto
        self.assertEqual(body_text(raw, 'CP437'), TEXT + '\n73')

    def test_reply_never_writes_auto(self):
        self.assertEqual(mc.out_encoding('Auto'), 'UTF-8')
        self.assertEqual(mc.out_encoding(''), 'UTF-8')
        self.assertEqual(mc.out_encoding('CP437'), 'CP437')

    def test_reply_draft_quotes_the_guessed_text(self):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        inserted = []
        win = SimpleNamespace(
            _reply_msg={'to_call': 'MD2ABC', 'to_bbs': '', 'from_call': 'MD1USR', 'typ': 'P',
                        'subject': 'Re: x', 'msg': TEXT.encode('cp437'), 'enc': 'Auto'},
            _bbs_obj=mock.Mock(get_pms_cfg=lambda: {'user': 'MD1USR'}),
            _from_call_var=_Var(), _msg_typ_var=_Var(), _to_call_var=_Var(), _subject_var=_Var(),
            _var_encoding=_Var('CP437'),
            _text=SimpleNamespace(insert=lambda _i, text: inserted.append(text), focus_set=lambda: None),
            lift=lambda: None)
        BBS_newMSG._data_for_draft_msg(win)
        self.assertEqual(inserted, [TEXT])
        self.assertEqual(win._var_encoding.get(), 'UTF-8')                 # written in UTF-8, not 'Auto'


if __name__ == '__main__':
    unittest.main()
