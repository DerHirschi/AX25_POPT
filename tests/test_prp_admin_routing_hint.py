"""
U1 of the PRP gap list (KOORDINATION 22.12.): the section 'routing' is local only for PRP-Admin (L17), but the
node CLI sets all of it over the connection (L +/-, PA, L4, ROUTING). The editor tab says so above the locked
rows instead of leaving the sysop with a section of locks. Other sections get no such line. Runs with xvfb-run.
"""
from gui.prp.admin import tab_editor
from gui.prp.admin.theme import tr
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)


def _editor(s):
    return next(t for t, _k in s.win._tabs if isinstance(t, tab_editor.EditorTab) and t.mode == tab_editor.MODE_CONFIG)


def _texts(tab):
    out = []
    for w in tab._form.winfo_children():
        try:
            out.append(str(w.cget('text')))
        except Exception:      # noqa: BLE001 - widgets without a text option (entries, checkbuttons)
            pass
    return out


def test_routing_section_points_to_cli(setup):
    s = setup
    tab = _editor(s)
    tab._values['routing'] = {'enabled': True, 'node_alias': 'TEST'}
    tab._show('routing')
    s.pump()
    texts = _texts(tab)
    assert texts[0] == tr('prpa_ed_routing_cli'), texts[:3]
    assert 'L +/-' in texts[0] and 'ROUTING' in texts[0]


def test_other_section_no_routing_line(setup):
    s = setup
    tab = _editor(s)
    tab._values['digi_cfg'] = {'MD2PRP': {'digi': False}}
    tab._show('digi_cfg')
    s.pump()
    assert tr('prpa_ed_routing_cli') not in _texts(tab)


def test_routing_hint_in_all_languages():
    from cfg.string_tab_prp import STR_TABLE_PRP
    texts = STR_TABLE_PRP['prpa_ed_routing_cli']
    assert len(texts) == 11 and all(texts)
    assert all('L +/-' in t and 'ROUTING' in t for t in texts)


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
