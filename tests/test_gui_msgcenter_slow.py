"""R55 (KOORDINATION>GUI-174): the message center on the real way - LocalClient over the fake core of the S2 facade
tests (bbs_facade_world), DEV-BBS' handlers of bbs/bbs_ui_port_center.py, their slow queries run by the job runner,
job_done.result reaching the window through the real TkUiCollector. The mailbox is the FakeFacade of
test_gui_msgcenter_window (as BbsCenterRead of the handlers). R54 had the reads slow while the window asked them
plainly - it got job ids and showed nothing. The window part needs a display (xvfb). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port_center  # noqa: F401  (registers the center's names)
import bbs.bbs_ui_port_msg  # noqa: F401  (bbs.compose_cfg)
from log_assert import assert_no_logs
from core.ui_port.queries import QUERIES

import test_gui_msgcenter_window as _mw

REAL = {n: q for n, q in QUERIES.items() if n.startswith('bbs.')}   # taken now: _mw._Base hides them for its run


class _World(_mw._Base):
    def setUp(self):
        super().setUp()
        reg = mock.patch.dict(QUERIES, REAL)
        reg.start()
        self.addCleanup(reg.stop)
        from bbs_facade_world import FacadeWorld
        from gui.guiMain.ui_events_tk import TkUiCollector
        core_bbs = mock.Mock()
        core_bbs.get_pms_cfg.return_value = {'user': 'MD1HST', 'regio': 'EU'}
        core_bbs.get_status_snapshot.return_value = {'new': 1, 'queue': 3, 'active': 0, 'hold': 0, 'fwd_on': True}
        self.world = FacadeWorld(self, core_bbs)
        self.col = TkUiCollector(SimpleNamespace(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        self.root_win.ui_client = self.world.client
        self.root_win.ui_collector = self.col
        self.pump_hooks = [self.round]

    def round(self):
        """ the core's tasker and worker once, then the Tk thread's drain """
        self.world.pump()
        self.col.drain()


class TestSlowWay(_World):
    def test_tree_list_and_mail(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self.open()
            self.assertTrue(win._port)
            self.assertTrue(win._tree.exists('pms_in') and win._tree.exists('partner:MD2BBS'))
            self.assertIn('(1)', win._tree.item('pms_in', 'text'))
            self.assertEqual(len(win._list.get_children()), 2)
            self.assertEqual(_mw.cell(win, '0', 'from'), 'MD2ABC@MD2BBS')
            win._list.selection_set('0')
            self.pump(win, until=lambda: win._mail is not None)
        self.assertIn('Samstag passt.', win._preview.get('1.0', 'end'))
        self.assertIn('Treffen', win._head_subj.cget('text'))
        self.assertIn('3', win._status.cget('text'))         # the snapshot's queue count
        self.assertIn(('read', 'pms_in', 2), _mw.FakeFacade.calls)     # DEV-BBS' handler read it in the core

    def test_bbs_off_says_so(self):
        self.world.bbs = None
        win = self.open()
        no_data = win._getTabStr('mc_no_data')
        self.assertEqual(win._status.cget('text'), no_data)          # 'BBS is off': the text says 'not ready'
        self.assertEqual(win._count_label.cget('text'), no_data)

    def test_closed_before_the_answer(self):
        win = self.open()
        win._refresh_tree()
        win._list.selection_set('0')
        win.update()
        self.assertTrue(win.busy)
        facade = win._facade
        win.destroy_win()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.round()
            self.round()
        self.assertFalse(facade.busy)


# GUI-176: longer than any reason of DEV-BBS' facade, so that the fit holds with the wider fonts of vps too
LONG_REASON = 'subject: at most 200 characters - ' + 'unknown field xxxxxxxxxxxxxxxx, ' * 3


class TestFit(_mw._Base):
    def test_the_reasons_fit(self):
        """ no window scroll, nothing cut: 'no answer' and a long reason in brackets - the status line wraps it,
        the count shows the short text (the reason in its tip), the preview scrolls in itself;
        at 1280x720 / 1536x810, 11 languages, +10 % fonts """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from cfg.string_tab_msgcenter import STR_TABLE_MC
        from gui.gui_classes import guiCL_fit
        from gui.msgcenter import port_model as pm
        import test_bbs_settings_bs3 as _bs3
        self.assertEqual(len(STR_TABLE_MC['mc_no_answer']), 11)
        bad = []
        with _bs3.wider_fonts(self.root):
            for geo in ('1280x720', '1536x810'):
                for lang in sorted(LANG_IND.values()):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self.open()
                        win.geometry(geo)
                        for reason in (pm.NO_ANSWER, LONG_REASON):
                            text = win._no_data(reason)
                            win._list_error, win._page.failed = reason, True      # the list read failed
                            win._show_rows()
                            win._status.configure(text=text)
                            win._set_preview(text)
                            win.update()
                            self.assertEqual(win._count_tip, text)                # the count's tip says why
                            bad += [dict(r, geo=geo, lang=lang, reason=reason) for r in guiCL_fit.fit_report(win)]
                        win.destroy_win()
        self.assertEqual(bad, [], bad[:5])


if __name__ == '__main__':
    unittest.main()
