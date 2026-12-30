"""
PRP-Admin-Fenster, Tab "Programme" (P-11): echtes Fenster gegen zwei echte PRP-Gegenstellen über NET/ROM-L4,
die gesteuerte Station hat DEV-Direwolfs FakeExtManager. Liste laden, Knöpfe je Zustand, Aktion nur nach
Rückfrage (Rufzeichen), Fehlertexte, ältere Station. Braucht DISPLAY (xvfb-run).
"""
import time
from unittest import mock

from core.ext_process import remote as ext_remote
from gui.prp.admin import tab_extproc
from gui.prp.admin.tab_extproc import CK_EXTPROC, allowed_actions, detail_text, reason_text
from gui.prp.admin.theme import tr
from tests.ext_process_mgr_fake import FakeExtManager, run_inline
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)


# KOORDINATION>PRP-141 (R82 full run, busy host: 4 red, 'list not loaded'): the list, the actions and the login
# answer come from core jobs in a worker thread - a fixed number of rounds passed in less wall time than the job
# took (reproduced: 0.3 s per worker job). Each wait is now for its answer, up to WAIT_S (a hang, not a slow host);
# the rounds stop as soon as it is there. With the deadline the list came after 0.4 s there: no lost answer.
WAIT_S = 30.0


def _until(s, done, wait=WAIT_S):
    """ pump until done() is true or wait s are over; done()'s last value """
    deadline = time.monotonic() + wait
    while not done() and time.monotonic() < deadline:
        s.pump(1)
        time.sleep(0.005)       # let the job threads run
    return done()


def _login(s):
    s.win._auth_action()
    assert _until(s, lambda: s.a.prp.is_handshake)
    s.win._auth_action()
    assert _until(s, lambda: s.a.prp.get_rem_state_by_key('login_ok'))


def _tab(s):
    tab = s.win._tabs[-1][0]
    assert isinstance(tab, tab_extproc.ExtProcTab)
    return tab


def _with_mgr(s, states):
    mgr = FakeExtManager(states)
    s.b.prp._port_handler.get_ext_process = lambda: mgr
    rem = ext_remote.ExtProcessRemote(mgr, spawn=run_inline)
    patch = mock.patch.object(ext_remote, 'get_remote', side_effect=lambda m: rem if m is mgr
                              else ext_remote.ExtProcessRemote(m))
    patch.start()
    return mgr, patch


def _load(s, tab):
    """ asks the list and waits until the tab has taken its answer (_on_list: shown or refused) - a refresh waits
    for the new answer, not the cached one; the job ends a round before the window has it """
    seen = []
    shown = tab._on_list
    with mock.patch.object(tab, '_on_list', side_effect=lambda job: (seen.append(job), shown(job))):
        tab._load()
        _until(s, lambda: seen)
    return tab.client.cached(CK_EXTPROC)


def test_tab_is_last_and_titled(setup):
    s = setup
    tab, key = s.win._tabs[-1]
    assert key == 'prpa_tab_extproc'
    assert isinstance(tab, tab_extproc.ExtProcTab)
    assert [k for _, k in s.win._tabs[:8]][7] == 'prpa_tab_console'      # old tabs keep their place


def test_list_and_actions(setup):
    s = setup
    mgr, patch = _with_mgr(s, {'dw1': 'running', 'dw2': 'stopped'})
    try:
        _login(s)
        tab = _tab(s)
        assert _load(s, tab), 'list not loaded'
        rows = tab._tree.get_children('')
        assert [tab._tree.item(i, 'text') for i in rows] == ['dw1', 'dw2']
        assert tab._tree.item(rows[0], 'values')[0] == tr('prpa_ext_st_running')

        # running: stop and restart, not start
        tab._tree.selection_set(rows[0]); tab._on_select()
        assert str(tab._buttons['extproc_start'].cget('state')) == 'disabled'
        assert str(tab._buttons['extproc_stop'].cget('state')) == 'normal'

        # refused confirmation: nothing sent
        with mock.patch.object(tab_extproc, 'confirm_by_call', return_value=False):
            tab._run_action('extproc_stop', 'prpa_ext_stop', 'prpa_ext_stop_txt')
        s.pump(30)
        assert mgr.calls == []

        # confirmed: the station stops dw1, the row is busy until the next refresh
        with mock.patch.object(tab_extproc, 'confirm_by_call', return_value=True) as conf:
            tab._run_action('extproc_stop', 'prpa_ext_stop', 'prpa_ext_stop_txt')
        assert conf.call_args[0][2] == s.a.prp.to_call_str          # typed callsign of the station
        assert 'dw1' in conf.call_args[0][4]
        _until(s, lambda: mgr.calls and tab._selected()['busy'])      # the station first, then its answer
        assert mgr.calls == [('stop', 'dw1')]
        assert tab._selected()['busy'] is True
        assert all(str(b.cget('state')) == 'disabled' for b in tab._buttons.values())

        # refresh: now stopped, start possible, selection kept
        _load(s, tab)
        st = tab._selected()
        assert st['name'] == 'dw1' and st['state'] == 'stopped' and not st['busy']
        assert str(tab._buttons['extproc_start'].cget('state')) == 'normal'
        assert str(tab._buttons['extproc_stop'].cget('state')) == 'disabled'
    finally:
        patch.stop()


def test_unknown_reason_shown(setup):
    s = setup
    mgr, patch = _with_mgr(s, {'dw1': 'running'})
    try:
        _login(s)
        tab = _tab(s)
        _load(s, tab)
        mgr._states.clear()                  # gone on the station since the last list
        with mock.patch.object(tab_extproc, 'confirm_by_call', return_value=True):
            tab._run_action('extproc_restart', 'prpa_ext_restart', 'prpa_ext_restart_txt')
        # until the answer is shown, not a fixed number of rounds (S3.3: 200 ms latency per round)
        want = tr('prpa_ext_r_unknown')
        assert _until(s, lambda: want in s.win._status.cget('text')), s.win._status.cget('text')
    finally:
        patch.stop()


def test_station_without_programs(setup):
    s = setup
    mgr, patch = _with_mgr(s, {})
    try:
        _login(s)
        tab = _tab(s)
        _load(s, tab)
        assert tab._tree.get_children('') == ()
        assert tab._note.cget('text') == tr('prpa_ext_none')
    finally:
        patch.stop()


def test_older_station(setup):
    s = setup
    _login(s)
    tab = _tab(s)
    from prp.prp_admin import prpAdmin_handler
    ops = dict(prpAdmin_handler.SUB_OP_OPS)
    ops[14] = ('sysinfo', ('sysinfo',))                       # station before P-11
    with mock.patch.object(prpAdmin_handler, 'SUB_OP_OPS', ops):
        tab._load()
        _until(s, lambda: tab._note.cget('text') == tr('prpa_ext_r_old'))
    assert tab._note.cget('text') == tr('prpa_ext_r_old')


def test_helpers():
    assert allowed_actions(None) == set()
    assert allowed_actions({'state': 'running', 'busy': True}) == set()
    assert allowed_actions({'state': 'foreign'}) == set()
    assert allowed_actions({'state': 'stopping'}) == set()
    assert allowed_actions({'state': 'running'}) == {'extproc_stop', 'extproc_restart'}
    assert allowed_actions({'state': 'stopped'}) == {'extproc_start', 'extproc_restart'}
    # crashed with a restart pending: stop ends the waiting
    assert allowed_actions({'state': 'crashed', 'next_restart_in': 12.0}) == \
        {'extproc_start', 'extproc_stop', 'extproc_restart'}
    txt = detail_text({'state': 'crashed', 'last_error': 'boom', 'last_rc': 1, 'leftover_pid': 77,
                       'next_restart_in': 5})
    assert 'boom' in txt and '77' in txt and '1' in txt
    assert detail_text(None) == ''
    assert reason_text('busy') == tr('prpa_ext_r_busy')
    assert reason_text("op 'extproc_stop' not allowed for RESTART_POPT") == tr('prpa_ext_r_old')
    assert reason_text('login required') == 'login required'


def test_strings_complete():
    from cfg.string_tab_prp import STR_TABLE_PRP
    for key in [k for k in STR_TABLE_PRP if k.startswith('prpa_ext_')] + ['prpa_tab_extproc']:
        vals = STR_TABLE_PRP[key]
        assert len(vals) == 11 and all(vals), key
    for state in tab_extproc.STATES:
        assert f'prpa_ext_st_{state}' in STR_TABLE_PRP


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
