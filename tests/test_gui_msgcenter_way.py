"""R50 (KOORDINATION, question 6): PRIO 86 sketch 2.3a stage A - the line 'way of this mail' in the BBS folders of
the message center, from the list row and read() (partner, destination, waiting since / rerouted, queue state,
hold reason). No reroute button before DEV-BBS' stage B. Fit at 1280x720 / 1536x810, 11 languages, +10 % fonts.
Calls MD<n>xxx only. The window part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm
from gui.msgcenter import way_model as wy
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3
import test_gui_msgcenter_window as _mw

KEYS = ('mc_w_title', 'mc_w_to_partner', 'mc_w_for', 'mc_w_since', 'mc_w_waiting', 'mc_w_loaded', 'mc_w_later',
        'mc_w_held', 'mc_tip_way')


def _en(key):
    return get_strTab(key, 1)


class TestModel(unittest.TestCase):
    def test_queue_line(self):
        row = dm.row_of({'bid': '9_MD1BBS', 'partner': 'md2bbs', 'to_call': 'MD5XY', 'to_bbs_call': 'MD5BBS.#BY',
                         'flag': 'F', 'tx_time': '2026-12-23 17:40:00'})
        self.assertEqual(wy.way_parts('fwd_q', row, {}, _en, time_text='23.12. 17:40'),
                         ['goes to MD2BBS', 'for @MD5BBS.#BY', 'waiting since 23.12. 17:40',
                          'waiting for the forward'])

    def test_rerouted_and_states(self):
        row = dm.row_of({'partner': 'MD2BBS', 'flag': 'SW', 'tx_time': None})
        parts = wy.way_parts('fwd_q', row, {}, _en)
        self.assertIn('rerouted', parts)
        self.assertIn('partner: later', parts)
        self.assertIn('in the send list', wy.way_parts('fwd_q', dict(row, flag='$'), {}, _en))
        self.assertEqual(len(wy.way_parts('fwd_q', dict(row, flag='XX'), {}, _en)), 2)   # unknown flag: no text

    def test_hold_reason_from_the_read_mail(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import reason_text
        mail = {'to_bbs': 'MD5BBS', 'reason': 'rule', 'reason_arg': '3'}
        line = wy.way_line('hold', {}, mail, _en, lambda k, a: reason_text(_en, k, a))
        self.assertIn('@MD5BBS', line)
        self.assertIn(reason_text(_en, 'rule', '3'), line)
        self.assertIn(reason_text(_en, 'old', ''), wy.way_line('hold', {}, {}, _en,
                                                                lambda k, a: reason_text(_en, k, a)))

    def test_mail_folders_have_no_way_line(self):
        for folder in ('pms_in', 'drafts', 'trash', 'templates'):
            self.assertEqual(wy.way_parts(folder, {'partner': 'MD2BBS'}, {'to_bbs': 'MD5BBS'}, _en), [], folder)

    def test_destination_from_the_row_when_read_has_none(self):
        self.assertEqual(wy.way_parts('bbs_pn', {'to': 'MD5XY@MD5BBS'}, {}, _en), ['for @MD5BBS'])
        self.assertEqual(wy.way_parts('bbs_pn', {'to': 'MD5XY'}, {}, _en), [])

    def test_texts_in_every_language(self):
        for key in KEYS:
            for lang in range(11):
                text = get_strTab(key, lang)
                self.assertNotEqual(text, key, (key, lang))
                if key in ('mc_w_to_partner', 'mc_w_for', 'mc_w_since', 'mc_w_held'):
                    self.assertEqual(text.count('{}'), 1, (key, lang))


QUEUE_MAIL = {'bid': '9_MD1BBS', 'from_call': 'MD1HST', 'to_call': 'MD5XY', 'to_bbs': 'MD5BBS.#BY',
              'subject': b'Ueber MD2BBS', 'msg': b'Hallo', 'header': b''}


class TestWindow(_mw._Base):
    def _queue_win(self, geo=None):
        win = self.open()
        if geo:
            win.geometry(geo)
        orig = win._facade.read
        win._facade.read = lambda folder, key: dict(QUEUE_MAIL) if folder == 'fwd_q' else orig(folder, key)
        win.show('partner:MD2BBS')
        self.pump(win)
        win._list.selection_set(win._list.get_children()[0])
        self.pump(win, until=lambda: win._mail is not None)
        win.update()
        return win

    def test_queue_mail_shows_its_way(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self._queue_win()
        self.assertTrue(win._way.winfo_ismapped())
        text = win._way.cget('text')
        for part in ('MD2BBS', '@MD5BBS.#BY', win._getTabStr('mc_w_waiting')):
            self.assertIn(part, text)
        self.assertEqual(text, f"{win._getTabStr('mc_w_title')} {win.way_text}")

    def test_hidden_in_mail_folders(self):
        win = self.open()
        win._list.selection_set('0')
        self.pump(win, until=lambda: win._mail is not None)
        win.update()
        self.assertFalse(win._way.winfo_ismapped())
        self.assertEqual(win.way_text, '')

    def test_gone_after_switching_back(self):
        win = self._queue_win()
        win.show('pms_in')
        self.pump(win)
        win.update()
        self.assertFalse(win._way.winfo_ismapped())

    def test_no_reroute_button(self):
        """ coordinator: 'reroute...' only with stage B - no dead button while the write facade lacks it
            (R50 stage B: shown with it, test_gui_msgcenter_reroute) """
        win = self._queue_win()
        win._write_facade = mock.Mock(spec=['dequeue', 'send_now', 'release'])
        win._update_buttons()
        self.assertNotIn(fm.A_REROUTE, win.folder_buttons())
        self.assertFalse(win._buttons[fm.A_REROUTE].winfo_ismapped())


class TestFit(_mw._Base):
    def test_queue_with_way_fits(self):
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        bad = []
        with _bs3.wider_fonts(self.root):
            for geo in ('1280x720', '1536x810'):
                for lang in sorted(LANG_IND.values()):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = TestWindow._queue_win(self, geo)
                        if not win._way.winfo_ismapped():
                            bad.append((geo, lang, 'way not shown'))
                        bad += [dict(r, geo=geo, lang=lang) for r in guiCL_fit.fit_report(win)]
                        if win._preview.winfo_height() < 60:          # the content keeps room to read
                            bad.append((geo, lang, 'preview', win._preview.winfo_height()))
                        win.destroy_win()
        self.assertEqual(bad, [], bad[:5])


for _name in [n for n in dir(_mw._Base) if n.startswith('test')]:
    setattr(TestWindow, _name, None)
    setattr(TestFit, _name, None)

if __name__ == '__main__':
    unittest.main()
