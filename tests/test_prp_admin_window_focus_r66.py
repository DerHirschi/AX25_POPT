"""
R66 keyboard sweep, admin main window (KOORDINATION): on opening and on every tab change the active tab's input
takes the focus (the console: its input line), Esc does not close the window. Runs with xvfb-run.
"""
from tkinter import ttk

from gui.prp.admin.tab_console import ConsoleTab
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)


def _spin(s, n=6):
    for _ in range(n):
        s.root.update()


def _focus_of(win):
    return str(win.tk.call('focus', '-lastfor', win._w))


def _hs(s):
    s.win._auth_action(); s.pump()
    assert s.a.prp.is_handshake
    _spin(s)


def _index(s, cls):
    return next(i for i, (t, _k) in enumerate(s.win._tabs) if isinstance(t, cls))


def test_tab_change_to_console_focuses_its_input(setup):
    s = setup
    _hs(s)
    i = _index(s, ConsoleTab)
    s.win._nb.select(i)
    _spin(s)
    assert _focus_of(s.win) == str(s.win._tabs[i][0]._entry)


def test_tab_change_to_a_tab_with_fields_focuses_the_first(setup):
    s = setup
    _hs(s)
    s.win._nb.select(_index(s, ConsoleTab))
    _spin(s)
    for i, (tab, _k) in enumerate(s.win._tabs):
        if isinstance(tab, ConsoleTab):
            continue
        s.win._nb.select(i)
        _spin(s)
        focus = _focus_of(s.win)
        # counter-check: never left on the console's input once another tab is active
        assert focus != str(s.win._tabs[_index(s, ConsoleTab)][0]._entry), (i, focus)
        assert focus.startswith(str(tab) + '.') or focus == str(s.win._nb), (i, focus)


def test_tabs_appear_with_the_focus_in_the_active_tab(setup):
    s = setup
    assert not s.win._nb.winfo_ismapped()
    _hs(s)
    focus = _focus_of(s.win)
    tab = s.win._nb.nametowidget(s.win._nb.select())
    assert focus.startswith(str(tab) + '.') or focus == str(s.win._nb), focus


def test_open_dialog_keeps_the_focus_on_tab_change(setup):
    """ counter-check: a dialog of the window (here not mapped yet) keeps its focus when a tab changes """
    import tkinter as tk
    s = setup
    _hs(s)
    dlg = tk.Toplevel(s.win)
    ent = ttk.Entry(dlg)
    ent.pack()
    ent.focus_set()
    s.win._nb.select(_index(s, ConsoleTab))
    _spin(s)
    assert _focus_of(dlg) == str(ent)
    dlg.destroy()
    _spin(s)
    s.win._nb.select(0)
    s.win._nb.select(_index(s, ConsoleTab))
    _spin(s)
    assert _focus_of(s.win) == str(s.win._tabs[_index(s, ConsoleTab)][0]._entry)       # closed: the tab again


def test_escape_keeps_the_window(setup):
    s = setup
    _hs(s)
    s.win._nb.select(_index(s, ConsoleTab))
    _spin(s)
    entry = s.win._tabs[_index(s, ConsoleTab)][0]._entry
    entry.focus_force()
    _spin(s, 2)
    entry.event_generate('<Escape>')
    _spin(s)
    assert s.win.winfo_exists()
    assert isinstance(entry, ttk.Entry)


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
