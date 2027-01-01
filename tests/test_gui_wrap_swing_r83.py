import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-2-200 (R83, B find, macOS): the digipeater page (NL, basic settings, 'Stroomregeling') swung
for minutes at 98 % CPU - <Configure> of the group set wraplength = width - pad, the new wrap resized the group, a
new <Configure> came, the last word of the hint jumped a line up and down. Every label of gui/ that follows a
width now wraps through guiCL_wrap.set_wrap / follow_wrap, which cannot swing (a swing is seen and kept at its
smallest wrap, and at most MAX_CHANGES changes a second whatever the pattern).
  - TestSetWrap: a feedback that swings (direct configure: every round a change) stops at once with set_wrap;
    real new widths are still followed.
  - TestNoDirectWrap: no <Configure> binding and no handler in gui/ sets wraplength itself.
  - TestDigiPageSettles: the digipeater page in 11 languages x the themes, normal and 15 % wider fonts (Mac
    metrics), three window widths: after the layout no hint changes its wrap again.
Needs a display (xvfb) for the Tk parts."""
import glob
import os
import re
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from gui.gui_classes import guiCL_wrap as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# wraplength set once from data or a constant (no <Configure> loop) - every other site goes through set_wrap
STATIC_WRAP = {
    'gui/gui_classes/guiCL_wrap.py',            # the helper itself
    'gui/guiMain/gpio_status_view.py',          # at the table's measured width, after the rows are in
    'gui/settings/guiPRPSettings.py',           # fixed 1000
    'gui/settings/prp_ui_section.py',           # once, when the rows are built
    'gui/wizard/tk_wizard.py',                  # at build time from the page width constant
    'gui/UserDB/guiUserDB_peer_params.py',      # fixed constants
}


def swinging(wrap: int) -> int:
    """ a frame whose width depends on the wrap like the Mac digi group: wide wrap -> narrow frame and back """
    return 500 if wrap >= 480 else 530


class TestSetWrap(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.label = ttk.Label(self.root, text='MD2ABC ' * 20, wraplength=200)

    def _run(self, feedback, rounds=200, direct=False):
        changes = 0
        for _ in range(rounds):
            width = feedback(W.current_wrap(self.label))
            wrap = width - 30
            if direct:
                if W.current_wrap(self.label) != wrap:
                    self.label.configure(wraplength=wrap)
                    changes += 1
            elif W.set_wrap(self.label, wrap, width):
                changes += 1
        return changes

    def test_the_old_form_swings(self):
        self.assertEqual(self._run(swinging, direct=True), 200)      # the find: a change every round

    def test_a_swing_stops_at_the_smaller_wrap(self):
        self.assertLessEqual(self._run(swinging), 2 * W.SWING_REPEAT)
        self.assertEqual(W.current_wrap(self.label), 470)
        self.assertEqual(W.guard_of(self.label).swings, 1)

    def test_a_three_size_cycle_stops(self):
        cycle = {470: 520, 490: 540, 510: 500}

        def feedback(wrap):
            return cycle.get(wrap, 500)
        self.assertLessEqual(self._run(feedback), 3 * W.SWING_REPEAT + 1)

    def test_new_widths_are_followed(self):
        for width in range(300, 901, 50):
            self.assertTrue(W.set_wrap(self.label, width - 30, width), width)
        self.assertEqual(W.current_wrap(self.label), 870)

    def test_back_to_an_earlier_size_is_no_swing(self):
        """ a window resized back and forth (the fit reports visit 1280 and 1536 twice) follows every time """
        for width in (1264, 1520, 1264, 1520):
            self.assertTrue(W.set_wrap(self.label, width - 40, width), width)
        self.assertEqual(W.guard_of(self.label).swings, 0)

    def test_a_new_width_frees_the_lock(self):
        self._run(swinging)
        self.assertTrue(W.set_wrap(self.label, 770, 800))
        self.assertEqual(W.current_wrap(self.label), 770)

    def test_any_loop_ends(self):
        """ a loop over 40 sizes that comes back: its first round, then nothing (500 rounds asked) """
        changed = sum(W.set_wrap(self.label, 200 + 7 * (i % 40), 1000 + i % 40) for i in range(500))
        self.assertLessEqual(changed, max(W.MAX_CHANGES, 40))

    def test_a_long_convergence_still_follows_the_real_size(self):
        """ GUI-2-176 lost banner: a window shrinking to its content converges in 31 steps; the next real
        size (1280) is followed all the same """
        for i in range(40):
            W.set_wrap(self.label, 900 - 20 * i, 1100 - 20 * i)
        self.assertTrue(W.set_wrap(self.label, 900, 1280))
        self.assertEqual(W.current_wrap(self.label), 900)

    def test_a_layout_switch_stops_swinging(self):
        """ allow_switch (the connection bar's one line / two lines, win/mac test_gui_r65_fit_f3): a switch back
        at a width of the last switches is a swing - it stays at the narrower layout (True) """
        state, changes = False, 0
        for i in range(100):
            width = 300 if state else 320           # two lines make the bar narrower, one line wider
            value = W.allow_switch(self.label, 'lines', not state, state, width)
            if value is not None and value != state:
                state, changes = value, changes + 1
        self.assertLessEqual(changes, 2 * W.SWING_REPEAT)
        self.assertTrue(state)
        self.assertEqual(W.allow_switch(self.label, 'lines', False, True, 900), False)     # a new width: free

    def test_follow_wrap_on_configure(self):
        frame = ttk.Frame(self.root)
        label = ttk.Label(frame, text='MD3ABC ' * 30)
        W.follow_wrap(frame, (label,), lambda w: max(120, w - 24))
        frame.event_generate('<Configure>', width=400, height=50)
        self.assertEqual(W.current_wrap(label), 376)


class TestNoDirectWrap(unittest.TestCase):
    def test_every_width_following_wrap_goes_through_set_wrap(self):
        found = []
        for path in sorted(glob.glob(os.path.join(ROOT, 'gui', '**', '*.py'), recursive=True)):
            rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
            if rel in STATIC_WRAP:
                continue
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for m in re.finditer(r"\.(?:configure|config)\(\s*wraplength\s*=", text):
                found.append(f'{rel}:{text.count(chr(10), 0, m.start()) + 1}')
            for m in re.finditer(r"bind\(\s*'<Configure>'[^\n]*\n?[^\n]*wraplength", text):
                found.append(f'{rel}:{text.count(chr(10), 0, m.start()) + 1} (binding)')
        self.assertEqual(found, [], 'wraplength set directly - use guiCL_wrap.set_wrap / follow_wrap')


class TestDigiPageSettles(unittest.TestCase):
    WIDTHS = (900, 1200, 1536)
    SCALES = (1.0, 1.15)            # 1.15: wider fonts, like the Mac metrics of the find

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.style = ttk.Style(self.root)
        self.themes = __import__('fit_themes').ready(self.style)

    def _hints(self, widget):
        found = []
        for child in widget.winfo_children():
            if isinstance(child, ttk.Label) and isinstance(child.master, ttk.LabelFrame):
                found.append(child)
            found += self._hints(child)
        return found

    @staticmethod
    def _cut(hint) -> str:
        """ why letters of the hint are lost, else '' (user, GUI-2-200: the last 2-3 letters stayed below):
        Tk breaks inside a word only when the word is wider than the wrap; a label narrower than it asks for is
        cut off at the right """
        import tkinter.font as tkfont
        font = tkfont.nametofont(str(hint.cget('font') or ttk.Style(hint).lookup('TLabel', 'font') or 'TkDefaultFont'))
        wrap = W.current_wrap(hint)
        for word in str(hint.cget('text')).split():
            if wrap and font.measure(word) > wrap:
                return f'word {word!r} {font.measure(word)} px > wrap {wrap}'
        if hint.winfo_width() + 1 < hint.winfo_reqwidth():
            return f'label {hint.winfo_width()} px < asks {hint.winfo_reqwidth()}'
        return ''

    def test_no_hint_changes_its_wrap_after_the_layout(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        from gui.settings import settings_base
        from gui.settings.guiDigiSettings import DIGI_cfg_Tab
        restless = []
        swings = 0
        for scale in self.SCALES:
            if scale != 1.0:
                guiCL_fit.scale_fonts(self.root, scale / 1.0)
            for theme in self.themes:
                self.style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with mock.patch.object(settings_base.POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        tab = DIGI_cfg_Tab(self.root, {})
                    tab.pack(fill='both', expand=True)
                    try:
                        for width in self.WIDTHS:
                            self.root.geometry(f'{width}x700')
                            for page in tab._pages.tabs():
                                tab._pages.select(page)
                                for _ in range(4):
                                    self.root.update()
                                hints = [h for h in self._hints(tab) if h.winfo_ismapped()]
                                before = [W.current_wrap(h) for h in hints]
                                for _ in range(20):         # a swing shows here: the wraps keep changing
                                    self.root.update()
                                after = [W.current_wrap(h) for h in hints]
                                if before != after:
                                    restless.append((scale, theme, lang, width, page, before, after))
                                for hint in hints:
                                    cut = self._cut(hint)
                                    if cut:
                                        restless.append((scale, theme, lang, width, page, cut))
                        swings += sum(W.guard_of(h).swings for h in self._hints(tab))
                    finally:
                        tab.destroy()
        print(f'WRAP-SWING digi: {len(restless)} restless layouts, swings broken {swings}')
        self.assertEqual(restless, [])


if __name__ == '__main__':
    unittest.main()
