import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > MCast with channels and members fits without a scroll bar (user 22.12., approved sketch 'Einstellungen
ohne Scrollbalken'). The general settings page test builds the page with a MagicMock server: no channel tab. Here the
server holds two channels with members, and the fields of the gap audit 22.12. (notices max/min, member frames/s,
notice text) are on the page. Rooms 1280x720 and 1536x810, every GUI language, normal and 10 % wider fonts.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx."""
import time
import unittest
from types import SimpleNamespace

from settings_fit_base import PageFitTest, ROOMS, all_langs
from mcast_fake import mcast_cfg, IP_A, IP_B, IP_C, settings_owner, answer_jobs
from fit_themes import each_theme  # noqa: E402


def fake_server():
    cfg = mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094), 'MD3CCC': (IP_C, 10095)},
                    channels={0: ['MD1AAA', 'MD2BBB'], 1: ['MD3CCC']},
                    mcast_welcome_max_per_min=7, mcast_member_max_pps=50,
                    mcast_welcome_text='Hi $destCall, please connect $serverCall first ' * 4)
    now = time.time()
    fixed = {'MD2BBB'}

    def release(call):
        if call not in fixed:
            return False
        fixed.discard(call)
        return True
    return SimpleNamespace(get_mcast_cfgs=lambda: cfg, reinit_mcast_cfgs=lambda: None, fixed=fixed,
                           get_mcast_timeout_list=lambda: {call: now - 90 for call in cfg['mcast_axip_list']},
                           is_fixed=lambda call: call in fixed, release_fixed=release)


def owner():
    win = settings_owner(fake_server())     # R56: mcast.state / mcast.* over the facade
    win.server = win.ui_client.core.get_mcast_server()
    return win


def page_cls():
    from gui.settings.guiMCastSettings import MulticastSettings
    return MulticastSettings


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestMcastSettingsFit(PageFitTest):

    def test_fits(self):
        self.assertFits(page_cls(), owner=owner(), langs=all_langs())

    def test_fits_with_ten_percent_wider_fonts(self):
        self.assertFitsWiderFonts(page_cls(), owner=owner(), langs=all_langs())

    def test_fields_filled_from_the_server(self):
        _top, page = self.build(page_cls(), *ROOMS[0], owner=owner())
        self.assertEqual((page._notice_max_var.get(), page._member_pps_var.get()), ('7', '50'))
        self.assertTrue(page._notice_text_var.get().startswith('Hi $destCall'))
        self.assertEqual(sorted(page._tab_list), [0, 1])

    def test_notice_text_entry_takes_one_ui_frame(self):
        _top, page = self.build(page_cls(), *ROOMS[0], owner=owner())
        entry = [w for w in self.widgets(page) if w.winfo_class() == 'TEntry'
                 and str(w.cget('textvariable')) == str(page._notice_text_var)][0]
        entry.delete(0, 'end')
        for _ in range(300):                    # typed: stops at 256 bytes
            entry.insert('end', 'x')
        self.assertEqual(len(page._notice_text_var.get()), 256)
        entry.insert('end', 'ä')
        self.assertEqual(len(page._notice_text_var.get()), 256)

    def test_default_channel_choice(self):
        """ gap L-M1: choice of the existing channels; the chosen one cannot be set private """
        _top, page = self.build(page_cls(), *ROOMS[0], owner=owner())
        self.assertEqual(list(page._default_ch_box.cget('values')), ['0', '1'])
        self.assertEqual(page._default_ch_var.get(), '0')
        page._tab_list[1]._ch_private.set(True)
        page._default_ch_var.set('1')
        page._default_ch_selected()
        self.assertEqual(str(page._tab_list[1]._private_chb.cget('state')), 'disabled')
        self.assertFalse(page._tab_list[1]._ch_private.get())
        self.assertEqual(str(page._tab_list[0]._private_chb.cget('state')), 'normal')

    def test_fixed_column_and_release(self):
        """ gap L-M2: the list shows who has a fixed address; 'Release fixed' ends it without deleting the member """
        win = owner()
        _top, page = self.build(page_cls(), *ROOMS[0], owner=win)
        tab = page._tab_list[0]
        rows = {tab._tree.item(i)['values'][0]: tab._tree.item(i)['values'][3] for i in tab._tree.get_children()}
        self.assertEqual(rows, {'MD1AAA': '', 'MD2BBB': '✓'})
        tab._selected_entry = 'MD2BBB'
        tab._release_fixed_btn()
        self.assertEqual(win.ui_client.calls, [('mcast.release_fixed', {'member_call': 'MD2BBB'})])
        self.assertEqual(win.server.fixed, set())                           # the core's handler ran
        answer_jobs(win)                                                    # its job_done: the list follows
        rows = {tab._tree.item(i)['values'][0]: tab._tree.item(i)['values'][3] for i in tab._tree.get_children()}
        self.assertEqual(rows, {'MD1AAA': '', 'MD2BBB': ''})
        self.assertIn('MD2BBB', [tab._tree.item(i)['values'][0] for i in tab._tree.get_children()])

    def test_tab_change_keeps_typed_values(self):
        """ every change of the channel tab reset all fields to the server state: unsaved input was lost """
        _top, page = self.build(page_cls(), *ROOMS[0], owner=owner())
        typed = {'_member_to_var': '15', '_init_to_var': '3', '_notice_cd_var': '30', '_notice_max_var': '9',
                 '_member_pps_var': '40', '_notice_text_var': 'typed', '_default_ch_var': '1'}
        for attr, value in typed.items():
            getattr(page, attr).set(value)
        page._reg_new_user.set(False)
        page._tab_change()
        page._tabControl.select(1)
        page.update()
        self.assertEqual({attr: getattr(page, attr).get() for attr in typed}, typed)
        self.assertFalse(page._reg_new_user.get())

    @staticmethod
    def widgets(w):
        out = [w]
        for child in w.winfo_children():
            out += TestMcastSettingsFit.widgets(child)
        return out


if __name__ == '__main__':
    unittest.main()
