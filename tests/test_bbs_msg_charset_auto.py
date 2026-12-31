"""MSG center: charset choice 'Auto' in front of the fixed charsets, the default (KOORDINATION 22.12., proposal
DEV-BBS). Auto keeps valid UTF-8 and guesses CP437 / cp1252 / latin-1 like the subject (bbs_charset.display_text);
before, the default UTF-8 with 'ignore' dropped the umlauts of a mail from another box ('Gre' for 'Grüße')."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace

from cfg.constant import ENCODINGS
from gui.bbs_gui.bbs_MSGcenter_gui import msg_charset as mc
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

    def test_hold_view_uses_it(self):
        raw = TEXT.encode('cp437') + b'\r73'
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
            _pms_cfg={'user': 'MD1USR'},
            _from_call_var=_Var(), _msg_typ_var=_Var(), _to_call_var=_Var(), _subject_var=_Var(),
            _var_encoding=_Var('CP437'),
            _text=SimpleNamespace(insert=lambda _i, text: inserted.append(text), focus_set=lambda: None),
            lift=lambda: None, _preset_sender=lambda _call: None,
            _draft_charset=BBS_newMSG._draft_charset, _var_enc_show=_Var(), _enc_menu=None)
        win._enc_refresh = lambda: BBS_newMSG._enc_refresh(win)          # PRIO 211: Auto of the window
        BBS_newMSG._data_for_draft_msg(win)
        win._enc_refresh()                                                 # as the window build after the fill
        self.assertEqual(inserted, [TEXT])
        self.assertEqual(win._var_encoding.get(), 'UTF-8')                 # written in UTF-8, not 'Auto'


class TestCoreSide(unittest.TestCase):
    """ R82 B34 T1 (KOORDINATION>BBS-258): the module is in bbs/, the mail server imports nothing of gui/ """

    def test_gui_re_exports_the_core_module(self):
        import bbs.bbs_msg_charset as core
        for name in ('ENC_AUTO', 'OUT_DEFAULT', 'enc_choices', 'decode_body', 'out_encoding', 'mail_charset',
                     'auto_label', 'is_auto', 'writable', 'out_charset'):
            self.assertIs(getattr(mc, name), getattr(core, name), name)

    def test_maildrop_imports_no_gui(self):
        import ast
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bbs', 'mail_server',
                            'maildrop.py')
        with open(path, encoding='UTF-8') as f:
            tree = ast.parse(f.read())
        names = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module] + \
            [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        self.assertEqual([n for n in names if n == 'gui' or n.startswith('gui.')], [])


if __name__ == '__main__':
    unittest.main()
