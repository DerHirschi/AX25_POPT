"""
R66 keyboard sweep (DEV-GUI-2, like the planner dialogs 4c383301c): the dialogs of the PRP admin window keep the
keyboard. The first field takes the focus, Enter / KP_Enter = OK (on a button: that button, in a multi-line field
a new line), Esc = cancel. Counter-checks: a disabled OK stays off for Enter, Enter in the text adds a line.
Runs with xvfb-run.
"""
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.prp.admin import tab_editor
from gui.prp.admin.common import CallConfirmDialog, dialog_keys, first_field
from gui.prp.admin.stat_text_dialog import StatTextDialog
import prp.prp_admin.port_guard_const as port_guard
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)


def _spin(s, n=6):
    for _ in range(n):
        s.root.update()


def _key(s, widget, seq):
    widget.focus_force()
    _spin(s, 2)
    widget.event_generate(seq)
    _spin(s)


def _focus_of(dlg):
    """ the widget the dialog gives the focus to (Tk keeps it per toplevel, also while another app has it) """
    return str(dlg.tk.call('focus', '-lastfor', dlg._w))


def _alive(w):
    try:
        return bool(w.winfo_exists())
    except tk.TclError:
        return False


def _plain(s):
    """ a small dialog with an entry, a text, OK and cancel buttons and the R66 keys """
    dlg = tk.Toplevel(s.win)                 # as the window's dialogs: below the admin window
    seen = []
    ent = ttk.Entry(dlg)
    ent.pack()
    text = tk.Text(dlg, height=2)
    text.pack()
    other = ttk.Button(dlg, text='other', command=lambda: seen.append('other'))
    other.pack()
    dialog_keys(dlg, ent, lambda: seen.append('ok'))
    _spin(s)
    return dlg, ent, text, other, seen


def test_helper_focus_enter_escape(setup):
    s = setup
    dlg, ent, _text, _other, seen = _plain(s)
    assert _focus_of(dlg) == str(ent)
    _key(s, ent, '<Return>')
    _key(s, ent, '<KP_Enter>')
    assert seen == ['ok', 'ok']
    _key(s, ent, '<Escape>')
    assert not _alive(dlg)


def test_helper_button_and_text_counter_checks(setup):
    s = setup
    dlg, _ent, text, other, seen = _plain(s)
    _key(s, other, '<Return>')
    assert seen == ['other']                 # the focused button, not OK
    other.configure(state='disabled')
    _key(s, other, '<Return>')
    assert seen == ['other']                 # a disabled button stays off
    _key(s, text, '<Return>')
    assert seen == ['other'] and text.get('1.0', 'end-1c') == '\n'      # a new line, no OK
    dlg.destroy()


def test_first_field_skips_disabled(setup):
    s = setup
    frame = ttk.Frame(s.root)
    ttk.Label(frame, text='x').pack()
    off = ttk.Entry(frame)
    off.pack()
    off.configure(state='disabled')
    inner = ttk.Frame(frame)
    inner.pack()
    box = ttk.Combobox(inner)
    box.pack()
    assert first_field(frame) is box
    assert first_field(ttk.Frame(s.root)) is None
    frame.destroy()


def test_call_confirm_enter_only_with_the_call(setup):
    s = setup
    dlg = CallConfirmDialog(s.win, s.win.fonts, 'MD1NOD-2', 'Restart', 'test')
    _spin(s)
    entry = [w for w in dlg.winfo_children()[0].winfo_children() if isinstance(w, ttk.Entry)][0]
    assert _focus_of(dlg) == str(entry)
    _key(s, entry, '<Return>')
    assert _alive(dlg) and not dlg.result     # counter-check: no call typed, Enter does nothing
    entry.insert(0, 'md1nod')
    _key(s, entry, '<KP_Enter>')
    assert dlg.result is True and not _alive(dlg)


def test_call_confirm_escape_cancels(setup):
    s = setup
    dlg = CallConfirmDialog(s.win, s.win.fonts, 'MD1NOD', 'Restart', 'test')
    _spin(s)
    _key(s, dlg, '<Escape>')
    assert not _alive(dlg) and dlg.result is False


def _editor(s):
    return next(t for t, _k in s.win._tabs if isinstance(t, tab_editor.EditorTab) and t.mode == tab_editor.MODE_CONFIG)


def _stat_dialog(s, loaded):
    tab = _editor(s)

    def fake_request(sub_op, args, label='', on_done=None, **_kw):
        job = SimpleNamespace(ok=True, result={'status': 'ok', 'value': loaded}, is_final=True)
        if on_done is not None:
            on_done(job)
        return job
    tab.request = fake_request
    dlg = StatTextDialog(tab, 'MD1NOD')
    _spin(s)
    return dlg


def test_stat_text_focus_and_enter(setup):
    s = setup
    dlg = _stat_dialog(s, 'Hallo')
    assert _focus_of(dlg) == str(dlg._box)
    with mock.patch.object(dlg, 'send') as send:
        _key(s, dlg._box, '<Return>')
        assert not send.called               # counter-check: nothing changed, send is off
        dlg.text.insert('end', 'x')
        _spin(s)
        _key(s, dlg._box, '<Return>')
        assert send.call_count == 1
        _key(s, dlg.text, '<Return>')
        assert send.call_count == 1          # in the text a new line
    _key(s, dlg._box, '<Escape>')
    assert not _alive(dlg)


def test_review_enter_sends_escape_cancels(setup):
    s = setup
    cfg = _editor(s)
    rows = [{'label': 'A (a)', 'before': '0', 'after': '1', 'flag': tab_editor.fields.FLAG_LIVE}]
    sent = []
    cfg._ask_send(rows, lambda: sent.append(1))
    _spin(s)
    win = cfg._review
    focus = win.nametowidget(_focus_of(win))
    assert str(focus.cget('text')) == tab_editor.tr('prpa_ed_send')
    _key(s, win, '<Escape>')
    assert cfg._review is None and not sent
    cfg._ask_send(rows, lambda: sent.append(1))
    _spin(s)
    win = cfg._review
    _key(s, win.nametowidget(_focus_of(win)), '<Return>')
    assert sent == [1] and cfg._review is None


def test_guard_minutes_first_enter_with_fallback(setup):
    s = setup
    cfg = _editor(s)
    with mock.patch.object(cfg, '_do_send') as do_send:
        cfg._ask_guard(port_guard.LEVEL_DANGER, 0)
        _spin(s)
        win = cfg._guard_dialog
        spin = win.nametowidget(_focus_of(win))
        assert isinstance(spin, ttk.Spinbox)
        _key(s, spin, '<Escape>')
        assert cfg._guard_dialog is None and not do_send.called
        cfg._ask_guard(port_guard.LEVEL_DANGER, 0)
        _spin(s)
        win = cfg._guard_dialog
        _key(s, win.nametowidget(_focus_of(win)), '<Return>')
        assert cfg._guard_dialog is None
        assert do_send.call_args.kwargs['guard']['port'] == 0


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
