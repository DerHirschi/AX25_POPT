"""
Ende-zu-Ende: echtes PRP-Admin-Fenster (Tk) gegen zwei echte PRP-Gegenstellen über NET/ROM-L4
(Sysop MD2SAW steuert die Node MD1TES). Braucht ein Display (lokal: xvfb-run), sonst übersprungen.

Abgedeckt: Stationsliste, Handshake, Anfrage vor dem Login (nicht gesendet), Login nach einem NACK
(Fehlerbericht: Fenster zeigte nach erfolgreichem Login weiter 'kein Adminrecht'), SYS_INFO,
Remote-Monitor mit Port 1 und Portfilter, Konfigurationsliste, Logout, Fenster schließen mit
offenem Auftrag.
"""
import os
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401,E402  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from cli.cliStationIdent import get_station_id_obj
from prp.prp_const import PRP_VER_ADM_SIG
from tests.test_prp_netrom_l4 import _pair
from tests.display_ok import display_ok

try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    raise unittest.SkipTest('tkinter fehlt')

SYSOP = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'
NODE = '{PoPTNode-' + PRP_VER_ADM_SIG + '-4}'


def setup():
    if not display_ok():
        raise unittest.SkipTest('kein Display (xvfb-run benutzen)')
    try:
        root = tk.Tk()
    except tk.TclError:
        raise unittest.SkipTest('Tk nicht verfügbar')
    root.withdraw()
    from gui.prp.admin.admin_window import PRPAdminWindow
    eng, a, b = _pair()                       # a: Sysop (steuert), b: Node (wird gesteuert)
    a.prp._rights.get_prp_auto_login = lambda call: False      # Login per Knopf, wie im Fehlerbericht
    a.cli.get_own_stat_identy = lambda: get_station_id_obj(SYSOP)
    b.cli.get_own_stat_identy = lambda: get_station_id_obj(NODE)
    a.cli.stat_identifier = get_station_id_obj(NODE)    # Connect-Text der Node: PRP-fähig vor dem Handshake
    b.cli.stat_identifier = None
    a.ch_index, b.ch_index = 1, 13
    mon_buf = {}
    # R56: the window reaches the core only through its UiClient (prp.* of prp/prp_ui_port.py); one core round
    # (snapshots, jobs) per pump step, in this thread as the core tasker
    import prp.prp_ui_port  # noqa: F401  (registers the prp.* names)
    from core.ui_port import LocalClient
    from test_ui_port_s2_facade import fake_core, tasker_round
    core = fake_core({1: a, 13: b})
    # the snapshot is built every 0.2 s of wall time; the test runs core rounds faster: build it in each
    from core.ui_port.queries import SNAPSHOTS
    _snaps = [SNAPSHOTS['prp.station_states'], SNAPSHOTS['prp.admin_jobs'], SNAPSHOTS['prp.logs_fetches']]
    _refresh = [snap.refresh_s for snap in _snaps]
    for snap in _snaps:
        snap.refresh_s = 0.0
    # PRP-137: ... and in each round all of them - the round's REFRESH_BUDGET_S (0.1 s) left the newest for the next
    # round on a slow host, and the window read the old state (flake; also for test_prp_admin_gui_review)
    from unittest import mock
    budget = mock.patch('core.ui_port.queries.REFRESH_BUDGET_S', 60.0)
    budget.start()
    # what the window uses of TkUiCollector: job_waiters (commands), result_waiters (slow queries, commands with a
    # result: admin results, cache, prp.file_save)
    collector = SimpleNamespace(job_waiters={}, result_waiters={}, results_of=lambda _client: True)
    client = LocalClient(core)

    def job_done(_kind, f):         # what TkUiCollector does: the waiting window gets ok, error (and the result)
        done = collector.result_waiters.pop(f.get('id'), None)
        if done is not None:
            done(bool(f.get('ok')), str(f.get('error') or ''), f.get('result'))
            return
        done = collector.job_waiters.pop(f.get('id'), None)
        if done is not None:
            done(bool(f.get('ok')), str(f.get('error') or ''))
    client.subscribe(job_done, kinds={'job_done'})
    gui_root = SimpleNamespace(main_win=root, toplevel_manager=SimpleNamespace(prp_admin_win=None),
                               ui_client=client, ui_collector=collector,
                               channel_index=1, get_remote_monitor_pack_buffer=lambda: mon_buf)
    tasker_round(core)
    win = PRPAdminWindow(gui_root)
    # Rückwege PRP -> GUI wie im Hauptprogramm (popt_core -> guiMain -> ToplevelManager)
    popt = a.prp._port_handler

    def mon_rx(pack, uid):         # R56 2b: the window reads the frames through prp.mon_lines, not from here
        mon_buf.setdefault(uid, []).append(pack)

    def resp(r, uid):
        if gui_root.toplevel_manager.prp_admin_win is not None:
            gui_root.toplevel_manager.prp_admin_win.gui_prp_response_handler(r, uid)
    popt.handle_remote_monitor_rx = mon_rx
    popt.handle_prp_response = resp

    def pump(n=20):
        for _ in range(n):
            a.cron()
            b.cron()
            tasker_round(core)
            client.poll()       # like TkUiCollector.drain: query_async answers (PRIO 167: the remote monitor)
            w = gui_root.toplevel_manager.prp_admin_win
            if w is not None:
                w.tasker()
            root.update()
    yield SimpleNamespace(root=root, win=win, a=a, b=b, eng=eng, pump=pump, gui_root=gui_root, core=core)
    core.ui_jobs.stop(2.0)
    for snap, refresh in zip(_snaps, _refresh):
        snap.refresh_s = refresh
    budget.stop()
    try:
        root.destroy()
    except tk.TclError:
        pass


def _admin_frames(eng):
    return [f for f in eng.sent if len(f) > 2 and f[0] == 0x8D and f[2] & 0x3F == 27]


def _mon_conf(port, frm='CB0SAW', to='MD1TES'):
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=[], axip_add=('', 0)))
    frame.ctl_byte.IcByte()
    frame.pid_byte.pac_types[0xF0]()
    frame.payload = b'Hallo Node'
    frame.encode_ax25frame()
    conf = frame.get_frame_conf()
    conf.update(tx=False, port=port, rx_time=__import__('datetime').datetime.now())
    return conf


def test_full_admin_flow(setup):
    s = setup
    win, a, b = s.win, s.a, s.b
    # == Stationsliste: nur die Node (CH 1), nicht die Gegenrichtung (CH 13)
    assert set(win._st_tree.get_children('')) == {str(a.prp.uid)}
    assert win._prp.uid == str(a.prp.uid)
    assert win._view == 'gate'

    # == Handshake über den Knopf
    win._auth_action()
    s.pump()
    assert a.prp.is_handshake and win._view == 'tabs'
    assert win._station_state(win._prp) == 'handshake'

    # == Anfrage vor dem Login: wird nicht gesendet, Hinweis statt NACK
    sent_before = len(_admin_frames(s.eng))
    overview = win._tabs[0][0]
    assert overview.request('SYS_INFO', {}, label='x') is None
    s.pump(3)
    assert len(_admin_frames(s.eng)) == sent_before
    assert win._status.cget('text')

    # == Fehlerbericht: NACK aus der Zeit vor dem Login darf nach dem Login nicht weiter gelten
    win._client.admin_ok = False
    win._auth_action()                       # Login
    s.pump(30)
    assert a.prp.get_rem_state_by_key('login_ok')
    assert win._client.admin_ok is None
    from gui.prp.admin.theme import tr
    assert win._state_lbl.cget('text') == tr('prpa_state_logged_in')

    # == SYS_INFO nach dem Login: geht raus, Antwort kommt an, Adminrecht bestätigt
    got = []
    job = overview.request('SYS_INFO', {}, label='x', on_done=got.append)
    assert job is not None
    s.pump(40)
    assert got and got[0].ok, getattr(got[0], 'error', None) if got else 'keine Antwort'
    assert win._client.admin_ok is True
    assert win._state_lbl.cget('text') == tr('prpa_state_admin_ok')

    # == Remote-Monitor: Port 1 aus dem Monitor-Tab, Server übernimmt, Portfilter greift
    mon = win._tabs[1][0]
    mon._port_var.set('1')
    mon._toggle_run()
    s.pump(20)
    sm_b = b.prp.prp_state_manager
    assert sm_b.get_own('gui_rem_mon') is True and sm_b.get_own('rem_mon_port') == 1
    count0 = mon._count
    b.prp.remote_monitor_update(_mon_conf(port=1))
    b.prp.remote_monitor_update(_mon_conf(port=0, frm='TEST01'))     # anderer Port: gefiltert
    s.pump(30)
    assert mon._count == count0 + 1
    # Port wechseln während der Monitor läuft
    mon._port_var.set('0')
    mon._apply_filter()
    s.pump(20)
    assert sm_b.get_own('rem_mon_port') == 0

    # == Konfigurationsliste
    cfg = win._tabs[2][0]
    cfg._load_list()
    s.pump(60)
    assert cfg.client.cached(cfg._ck_list), 'Konfigurationsliste nicht angekommen'

    # == Logout: Zustand zurück, Anfragen wieder gesperrt
    win._auth_action()
    s.pump(20)
    assert not a.prp.get_rem_state_by_key('login_ok')
    assert win._client.admin_ok is None
    assert overview.request('SYS_INFO', {}, label='x') is None

    # == Fenster mit offenem Auftrag schließen, Antwort trifft danach ein: kein Fehler
    win._auth_action()
    s.pump(30)
    assert overview.request('SYS_INFO', {}, label='x', on_done=lambda j: overview._sys.clear()) is not None
    client = win._client
    win.destroy_win()
    for _ in range(40):
        a.cron()
        b.cron()
        client.poll()
        s.root.update()


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
