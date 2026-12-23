"""
B3 (R43) client side: the config editor offers 'station texts' per station of stat_cfgs; the dialog loads one
text by GET stat_cfgs.<CALL>.<field>, sends by SET with the same path, keeps the send button off for a text
the server would refuse (length, control characters), shows the variable hint (MUSS 2) and asks with length
and first line only. Runs with xvfb-run.
"""
from types import SimpleNamespace
from unittest import mock

from gui.prp.admin import tab_editor
from gui.prp.admin.stat_text_dialog import StatTextDialog
from gui.prp.admin.theme import tr
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import STAT_TEXT_MAX_CHARS
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)


def _editor(s):
    return next(t for t, _k in s.win._tabs if isinstance(t, tab_editor.EditorTab) and t.mode == tab_editor.MODE_CONFIG)


def _dialog(s, loaded='Hallo\nWelt'):
    tab = _editor(s)
    calls = []

    def fake_request(sub_op, args, label='', on_done=None, **_kw):
        calls.append((sub_op, dict(args)))
        job = SimpleNamespace(ok=True, result={'status': 'ok', 'value': loaded}, is_final=True)
        if on_done is not None:
            on_done(job)
        return job
    tab.request = fake_request
    dlg = StatTextDialog(tab, 'MD1NOD')
    s.pump()
    return tab, dlg, calls


def test_editor_offers_buttons_for_stations(setup):
    s = setup
    tab = _editor(s)
    tab.client.remote_stat_texts = lambda: True
    tab._values['stat_cfgs'] = {'MD1NOD': {'stat_parm_Call': 'MD1NOD'}, 'MD1BOX': {'stat_parm_Call': 'MD1BOX'}}
    tab._show('stat_cfgs')
    s.pump()
    bar = tab._form.winfo_children()[0]
    texts = sorted(str(b.cget('text')) for b in bar.winfo_children())
    assert texts == sorted(tr('prpa_st_btn').format(c) for c in ('MD1BOX', 'MD1NOD')), texts


def test_older_station_keeps_texts_locked(setup):
    """ spec c570aeb8 (4): below PRP_VER_STAT_TEXT no dialog, a lock line with the version instead """
    from prp.prp_const import PRP_VER_STAT_TEXT
    s = setup
    tab = _editor(s)
    tab.client.remote_stat_texts = lambda: False
    tab._values['stat_cfgs'] = {'MD1NOD': {'stat_parm_Call': 'MD1NOD'}}
    tab._show('stat_cfgs')
    s.pump()
    first = tab._form.winfo_children()[0]
    assert str(first.cget('text')) == '🔒 ' + tr('prpa_st_old').format(PRP_VER_STAT_TEXT)


def test_client_threshold():
    from prp.prp_admin.prpAdmin_client import PRPAdminClient
    from prp.prp_const import PRP_VER_STAT_TEXT
    for ver, ok in (('2.127.11', False), (None, True), (PRP_VER_STAT_TEXT, True), ('9.0.0', True)):
        c = SimpleNamespace(remote_version=lambda v=ver: v)
        assert PRPAdminClient.remote_stat_texts(c) is ok, ver


def test_load_edit_send_same_path(setup):
    s = setup
    _tab, dlg, calls = _dialog(s)
    assert calls[0] == ('GET_CONFIG', {'op': 'get', 'key': 'stat_cfgs.MD1NOD.stat_parm_ctext'})
    assert dlg.get_text() == 'Hallo\nWelt'
    assert str(dlg._send_btn.cget('state')) == 'disabled'          # nothing changed yet
    dlg.text.insert('end', '\n$ver')
    dlg._on_modified()
    assert str(dlg._send_btn.cget('state')) == 'normal'
    dlg.send(ask=False)
    assert calls[-1] == ('SET_CONFIG', {'op': 'set', 'key': 'stat_cfgs.MD1NOD.stat_parm_ctext',
                                        'value': 'Hallo\nWelt\n$ver'})
    dlg.destroy()


def test_too_long_or_control_chars_not_sendable(setup):
    s = setup
    _tab, dlg, calls = _dialog(s)
    for bad in ('x' * (STAT_TEXT_MAX_CHARS + 1), 'ESC \x1b[2J'):
        dlg._set_text(bad)
        assert str(dlg._send_btn.cget('state')) == 'disabled'
        assert str(dlg._count.cget('style')) == 'PRPDanger.TLabel'
        with mock.patch('gui.prp.admin.stat_text_dialog.messagebox') as box:
            assert dlg.send(ask=False) is None
            box.showerror.assert_called_once()
    assert all(c[0] != 'SET_CONFIG' for c in calls)
    dlg.destroy()


def test_variable_hint_and_short_confirmation(setup):
    s = setup
    _tab, dlg, _calls = _dialog(s)
    texts = [str(w.cget('text')) for w in dlg.winfo_children()[0].winfo_children()
             if 'text' in w.keys()]
    assert tr('prpa_st_vars') in texts
    question = dlg.confirm_text('Erste Zeile\nGEHEIMER REST')
    assert 'Erste Zeile' in question and 'GEHEIMER REST' not in question and '25' in question
    dlg.destroy()


def test_strings_complete():
    from cfg.string_tab_prp import STR_TABLE_PRP
    for key in ('prpa_st_old', 'prpa_st_btn', 'prpa_st_title', 'prpa_st_vars', 'prpa_st_count', 'prpa_st_send', 'prpa_st_close',
                'prpa_st_ask', 'prpa_st_invalid', 'prpa_st_sent', 'prpa_st_f_ctext', 'prpa_st_f_btext',
                'prpa_st_f_itext', 'prpa_st_f_litext', 'prpa_st_f_atext'):
        texts = STR_TABLE_PRP[key]
        assert len(texts) == 11 and all(texts), key
        assert len({t.count('{}') for t in texts}) == 1, key


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
