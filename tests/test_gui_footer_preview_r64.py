"""R64 PRIO 90 (doc/protokolle/bbs_mail_fusszeile.md E6): the grey, not editable preview of the mail footer in the
compose window, below the text. Data only over the query bbs.footer_preview(typ, encoding) of DEV-BBS, asked
asynchronously; nothing when the config has on=False or the text carries 7PLUS code; the block never goes into
the editor's text. Model Tk-free; the window part needs a display (xvfb). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.msgcenter import footer_preview as fp
from tests.display_ok import display_ok

BLOCK = ('\r\r' + '-' * 40 + '\r** This message is generated with PoPT 2.127.80\r'
         'PoPT: v=1 sw=2.127.80 cs=4 f=7N\r')
SHOWN = '-' * 40 + '\n** This message is generated with PoPT 2.127.80\nPoPT: v=1 sw=2.127.80 cs=4 f=7N'


class Core:
    """ bbs.footer_preview as the core answers it ({text, on}); held back with answer=False """

    def __init__(self, on=True, answer=True, job=1):
        self.on = on
        self.answer = answer
        self.job = job
        self.asked = []
        self.waiting = []

    def ask(self, name, done, **args):
        assert name == 'bbs.footer_preview', name
        self.asked.append(args)
        result = {'text': BLOCK.replace('2.127.80', '2.127.80' if args['typ'] == 'P' else '2.127') if self.on
                  else '', 'on': self.on}
        if self.job and self.answer:
            done(True, '', result)
        elif self.job:
            self.waiting.append(lambda: done(True, '', result))
        return self.job

    def release(self):
        for call in self.waiting:
            call()
        self.waiting = []


def model(core):
    shown = []
    return fp.FooterPreview(core.ask, shown.append), shown


class TestModel(unittest.TestCase):

    def test_shown_once_per_type_and_encoding(self):
        core = Core()
        prev, shown = model(core)
        prev.update('P', 'UTF-8', 'Hallo')
        prev.update('p', 'UTF-8', 'Hallo du')
        self.assertEqual(core.asked, [{'typ': 'P', 'encoding': 'UTF-8'}])
        self.assertEqual(shown, [SHOWN])
        prev.update('B', 'UTF-8')
        prev.update('P', 'UTF-8')
        self.assertEqual(len(core.asked), 2)            # known: no second query
        self.assertEqual(shown[-1], SHOWN)
        self.assertIn('2.127\n', shown[-2] + '\n')

    def test_off_shows_nothing(self):
        prev, shown = model(Core(on=False))
        prev.update('P', 'UTF-8')
        self.assertEqual((prev.text(), shown), ('', []))

    def test_asynchronous_answer(self):
        core = Core(answer=False)
        prev, shown = model(core)
        prev.update('P', 'UTF-8')
        prev.update('P', 'UTF-8')
        self.assertEqual((len(core.asked), shown), (1, []))     # asked once, nothing yet
        core.release()
        self.assertEqual(shown, [SHOWN])

    def test_answer_after_the_type_changed(self):
        core = Core(answer=False)
        prev, shown = model(core)
        prev.update('P', 'UTF-8')
        prev.update('B', 'UTF-8')
        core.waiting[0]()                               # the answer for P: B is shown, still unknown
        self.assertEqual(shown, [])
        core.waiting[1]()
        self.assertEqual(len(shown), 1)
        self.assertIn('PoPT 2.127\n', shown[0])

    def test_7plus_hides_it(self):
        prev, shown = model(Core())
        prev.update('P', 'UTF-8', 'text\r go_7+. 001 of 002 file.zip')
        self.assertEqual(shown, [])
        prev.body_changed('text only')
        self.assertEqual(shown, [SHOWN])
        prev.body_changed('xx GO_7+. 001')                 # any case (spec 3.2)
        self.assertEqual(shown, [SHOWN, ''])

    def test_refused_or_no_client(self):
        core = Core(job=0)
        prev, shown = model(core)
        prev.update('P', 'UTF-8')
        self.assertEqual((prev.text(), shown), ('', []))
        prev, _shown = model(SimpleNamespace(ask=mock.Mock(side_effect=RuntimeError('x'))))
        with self.assertLogs('PoPT', level='WARNING'):
            prev.update('P', 'UTF-8')

    def test_closed_window_shows_nothing(self):
        core = Core(answer=False)
        prev, shown = model(core)
        prev.update('P', 'UTF-8')
        prev.close()
        core.release()
        self.assertEqual(shown, [])

    def test_tk_free(self):
        import ast
        with open(fp.__file__, encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertFalse({m for m in mods if m.split('.')[0] in ('tkinter', 'bbs', 'core')}, mods)


def has_real_query() -> bool:
    try:
        import bbs.bbs_ui_port_msg  # noqa: F401
        from core.ui_port.queries import QUERIES
    except ImportError:
        return False
    return fp.QUERY in QUERIES


class TestTheCoreQuery(unittest.TestCase):
    """ the query of DEV-BBS (feature/bbs-r64-footer): the same name and answer form """

    @unittest.skipUnless(has_real_query(), 'bbs.footer_preview not merged yet (feature/bbs-r64-footer)')
    def test_answer_form(self):
        import bbs.bbs_ui_port_msg as port
        from bbs import bbs_footer_out
        with mock.patch.object(bbs_footer_out, 'config', return_value={'on': True}):
            got = port._footer_preview(None, 'P', 'UTF-8')
        self.assertEqual(set(got), {'text', 'on'})
        self.assertTrue(got['on'])
        self.assertIn('** This message is generated with PoPT', fp.shown_text(got['text']))
        with mock.patch.object(bbs_footer_out, 'config', return_value={'on': False}):
            self.assertEqual(port._footer_preview(None, 'B', 'UTF-8'), {'text': '', 'on': False})


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestComposeWindow(unittest.TestCase):

    def setUp(self):
        import test_bbs_settings_bs3 as _bs3
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        self.parent = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                      text_size=10, toplevel_manager=SimpleNamespace(newPMS_MSG_win=None),
                                      on_bbsTab_select=lambda *_a: None)

    def open(self, core, reply=None):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        from gui.guiMain import ui_access
        query0 = ui_access.core_query_then

        def core_query_then(owner, name, done, /, **args):
            if name == fp.QUERY:
                return core.ask(name, done, **args)
            return query0(owner, name, done, **args)
        patch = mock.patch('gui.guiMain.ui_access.core_query_then', core_query_then)
        patch.start()
        self.addCleanup(patch.stop)
        unfold = mock.patch.object(BBS_newMSG, '_sig_open_cfg', return_value=True)   # R71: the preview unfolded
        unfold.start()
        self.addCleanup(unfold.stop)
        win = BBS_newMSG(self.parent, reply)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        return win

    def test_grey_below_the_text_never_in_it(self):
        win = self.open(Core(), {'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC',
                                 'to_bbs': 'MD2BBS', 'subject': 'Runde', 'msg': 'Hallo'})
        lbl = win._footer_lbl
        self.assertTrue(lbl.winfo_ismapped())
        self.assertEqual(lbl.cget('text'), SHOWN)
        self.assertEqual(str(lbl.cget('foreground')), 'grey50')
        self.assertNotIn('PoPT:', win._body())                      # the block is not part of the text
        self.assertGreaterEqual(lbl.winfo_rooty(), win._text.winfo_rooty() + win._text.winfo_height())
        self.assertNotIn(lbl.winfo_class(), ('Text', 'Entry', 'TEntry'))   # not editable

    def test_type_change_asks_again_and_7plus_hides(self):
        core = Core()
        win = self.open(core)
        self.assertEqual(core.asked, [{'typ': 'P', 'encoding': 'UTF-8'}])
        win._msg_typ_var.set('B')
        win.update()
        self.assertEqual(core.asked[-1], {'typ': 'B', 'encoding': 'UTF-8'})
        self.assertIn('PoPT 2.127\n', win._footer_lbl.cget('text'))
        win._text.insert('end', 'x go_7+. 001 of 001')
        win.update()
        self.assertFalse(win._footer_lbl.winfo_ismapped())
        win._text.delete('1.0', 'end')
        win.update()
        self.assertTrue(win._footer_lbl.winfo_ismapped())

    def test_off_no_preview(self):
        win = self.open(Core(on=False))
        self.assertFalse(win._footer_lbl.winfo_ismapped())

    def test_answer_after_close(self):
        core = Core(answer=False)
        win = self.open(core)
        win._close()
        core.release()                                              # no TclError, nothing shown


if __name__ == '__main__':
    unittest.main()
