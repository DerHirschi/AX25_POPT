import cli  # noqa: F401  (import order: avoids circular imports)
"""
KOORDINATION>PRP-49 (DEV-GUI 22.12.): the PRP page of the side frame was 340-420 px high as soon as channels were
in use - 137...260 px below the edge at 1280x720 / 1536x810 (fit rule: no scrolling, else inner tabs). R43: lights
and state text in one row, the buttons in three one-row inner tabs, login/logout share one slot.
R48 (user 23.12., KOORDINATION>GUI-2-39): one view again, no inner tabs - a row each for connection, remote monitor
and admin (monitor and admin in one row were 600...680 px wide in RU). Measured in the main window (ws, xvfb): the
PRP page has 178 px at 1280x720 and 223 px at 1536x810; the view asks at most 391 x 175 px (classic, +10 %).
"""
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.prp import guiPRP_control as gc
from tests.test_gui_side_pages import _themes

MAX_W, MAX_H = 425, 178          # a page of the main row of the side frame: 178 px high at 1280x720 (R48 measured)
LANGS = range(11)


class FakePRP:
    def __init__(self, hs=True, login=False, mon=False):
        self.is_handshake, self.is_handshake_pending = hs, False
        self.st = {'login_ok': login, 'gui_rem_mon': mon}
        self.rem_mon_wish = {}

    def get_rem_state_by_key(self, k):
        return self.st.get(k)

    @property
    def get_rem_states(self):
        return dict(self.st)


class _Base(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def build(self, prp, lang=0):
        holder = tk.Frame(self.root)
        with mock.patch.object(gc.POPT_CFG, 'get_guiCFG_language', return_value=lang):
            c = gc.PRP_ControlFrame(holder, main_gui=NS(), get_station=lambda: prp, frame_title='PRP',
                                    polling_fallback=True)
        c.pack(fill='both', expand=True)
        holder.pack()
        self.root.update_idletasks()
        return holder, c


class TestFit(_Base):
    def test_fits_all_themes_and_languages(self):
        self.assertEqual(self._over(), [], f'over {MAX_W}x{MAX_H}')

    def test_fits_with_fonts_10_percent_wider(self):
        """ R43 (GUI-2>PRP-6): +10 % was 1...25 px over (classic UA/RU, 'no PRP' on three lines) """
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self._over(), [], f'over {MAX_W}x{MAX_H} at +10 %')
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def _over(self):
        over = []
        for theme in _themes(self.root):
            _style = ttk.Style(self.root)
            __import__('fit_themes').ready(_style)          # GUI-2-101: awdark/awlight loaded
            _style.theme_use(theme)
            for lang in LANGS:
                for name, prp in (('no PRP', None), ('connected', FakePRP(hs=False)),
                                  ('logged in, monitor', FakePRP(login=True, mon=True))):
                    holder, c = self.build(prp, lang)
                    w, h = c.winfo_reqwidth(), c.winfo_reqheight()
                    if w > MAX_W or h > MAX_H:
                        over.append(f'{theme} lang {lang} {name}: {w}x{h}')
                    holder.destroy()
        return over

    def test_old_layout_would_not_fit(self):
        """ Gegenprobe: the measure catches a page with the old rows (state text, 4 button rows, check, admin) """
        holder = tk.Frame(self.root)
        lf = ttk.LabelFrame(holder, text='PRP')
        lf.pack(padx=10, pady=10)
        ttk.Label(lf, text='No PRP station on this channel. Connect to a PoPT station.', wraplength=330
                  ).grid(row=0, column=0, columnspan=2)
        for row in range(1, 5):
            ttk.Button(lf, text='Button').grid(row=row, column=1, pady=2)
        ttk.Checkbutton(lf, text='Send CLI output compressed (CLI-ESC)').grid(row=5, column=0, columnspan=2)
        ttk.Button(lf, text='Open admin window').grid(row=6, column=0, pady=(6, 5))
        holder.pack()
        self.root.update_idletasks()
        self.assertGreater(holder.winfo_reqheight(), MAX_H)


class TestContent(_Base):
    def test_every_control_kept(self):
        _h, c = self.build(FakePRP())
        for name in ('_handshake_btn', '_login_btn', '_logout_btn', '_disco_btn', '_start_btn', '_stop_btn',
                     '_update_btn', '_admin_btn'):
            btn = getattr(c, name)
            self.assertIsInstance(btn, ttk.Button, name)
            self.assertTrue(str(btn.cget('command')), name)
        # user 23.12. (KOORDINATION>GUI-2-39): one view again, no inner tabs
        stack, books = [c], []
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            books += [w] if isinstance(w, ttk.Notebook) else []
        self.assertEqual(books, [])
        self.assertEqual(str(c._cli_esc_box.cget('variable')), str(c._prp_cli_esc_var))

    def test_login_slot_shows_the_usable_one(self):
        prp = FakePRP(login=False)
        _h, c = self.build(prp)
        self.assertEqual(c._login_btn.winfo_manager(), 'grid')
        self.assertEqual(c._logout_btn.winfo_manager(), '')
        self.assertEqual(str(c._login_btn.cget('state')), 'normal')
        prp.st['login_ok'] = True
        c.refresh()
        self.assertEqual(c._logout_btn.winfo_manager(), 'grid')
        self.assertEqual(c._login_btn.winfo_manager(), '')
        self.assertEqual(str(c._logout_btn.cget('state')), 'normal')
        prp.st['login_ok'] = False
        c.refresh()
        self.assertEqual(c._login_btn.winfo_manager(), 'grid')
        self.assertEqual(c._logout_btn.winfo_manager(), '')

    def test_monitor_slot_shows_the_usable_one(self):
        prp = FakePRP(mon=False)
        _h, c = self.build(prp)
        self.assertEqual((c._start_btn.winfo_manager(), c._stop_btn.winfo_manager()), ('grid', ''))
        prp.st['gui_rem_mon'] = True
        c.refresh()
        self.assertEqual((c._start_btn.winfo_manager(), c._stop_btn.winfo_manager()), ('', 'grid'))
        self.assertEqual(str(c._stop_btn.cget('state')), 'normal')

    def test_unlisted_link_offers_the_handshake_only(self):
        """ R56 2b (KOORDINATION option b): a link the station list does not take - only the handshake """
        prp = FakePRP(hs=False)
        prp.listed = True
        _h, c = self.build(prp)
        self.assertEqual(str(c._login_btn.cget('state')), 'normal')
        prp.listed = False
        c.refresh()
        self.assertEqual(str(c._handshake_btn.cget('state')), 'normal')
        for name in ('_login_btn', '_logout_btn', '_disco_btn', '_start_btn', '_stop_btn', '_update_btn',
                     '_admin_btn'):
            self.assertEqual(str(getattr(c, name).cget('state')), 'disabled', name)
        prp.is_handshake = True
        c.refresh()
        self.assertEqual(str(c._handshake_btn.cget('state')), 'disabled')

    def test_no_prp_short_line_full_sentence_as_tooltip(self):
        from fnc.str_fnc import get_strTab
        _h, c = self.build(None)
        self.assertEqual(c._state_lbl.cget('text'), get_strTab('prpa_ctl_st_none_short', 0))
        self.assertEqual(c._state_tip._text, get_strTab('prpa_ctl_st_none', 0))

    def test_no_prp_shows_login_disabled(self):
        _h, c = self.build(None)
        self.assertEqual(c._login_btn.winfo_manager(), 'grid')
        self.assertEqual(str(c._login_btn.cget('state')), 'disabled')

    def test_admin_tab_string_in_all_languages(self):
        from cfg import string_tab_prp
        for key in ('prpa_ctl_tab_admin', 'prpa_ctl_st_none_short'):
            found = [d[key] for d in vars(string_tab_prp).values() if isinstance(d, dict) and key in d]
            self.assertTrue(found, key)
            self.assertEqual(len(found[0]), 11, key)
            self.assertTrue(all(found[0]), key)


if __name__ == '__main__':
    unittest.main()
