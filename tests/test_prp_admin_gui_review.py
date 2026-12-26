"""
PRP-Admin-Fenster: Befunde der Code-Prüfung (Login ohne Passwort, Editor-Änderungen, schnelles
Neuverbinden, Konsole mit Binäranteil, Download beim Stationswechsel). Braucht DISPLAY (xvfb-run).
"""
import time
from types import SimpleNamespace
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)


def _hs(s):
    s.win._auth_action(); s.pump()
    assert s.a.prp.is_handshake


def test_login_no_password(setup):
    s = setup
    _hs(s)
    s.a.prp._rights.get_auth_password = lambda c: ''
    s.a.prp._rights.get_prp_secret = lambda c: None         # N169: no stored PRP secret
    s.a.prp._rights.get_sys_password = lambda c: ''
    s.win._auth_action()
    s.pump(30)
    # nichts gesendet: kein 120-s-Warten, sondern sofort ein Hinweis
    assert str(s.win._auth_btn.cget('state')) != 'disabled'
    assert s.win._login_sent == 0.0 or time.time() - s.win._login_sent > 60
    assert s.a.prp.to_call_str in s.win._status.cget('text')


def test_login_nack_feedback(setup):
    s = setup
    _hs(s)
    s.a.prp._rights.get_auth_password = lambda c: 'falsch'
    s.a.prp._rights.get_prp_secret = lambda c: __import__('hashlib').sha256(b'falsch').digest()     # N169: H
    s.win._auth_action()
    s.pump(40)
    end = time.time() + 3.0                 # R56: the window gives the snapshot LOGIN_GRACE_S to show login_ok
    while not s.win._login_failed and time.time() < end:
        s.pump(1)
        time.sleep(0.02)
    assert not s.a.prp.get_rem_state_by_key('login_ok')
    assert s.win._login_failed > 0.0


def test_login_own_route_message(setup):
    """ R37: our own server's challenge came back over a foreign way - the window says why at once """
    from cfg.string_tab_prp import STR_TABLE_PRP
    s = setup
    _hs(s)
    s.win._login_sent = time.time()
    s.a.prp.prp_auth.login_refusal = 'own_route'
    s.pump(1)                                       # R56: the window sees it in the next snapshot
    assert s.win._login_sent == 0.0 and s.win._login_failed > 0.0
    texts = STR_TABLE_PRP['prpa_login_own_route']
    assert s.win._status.cget('text') in texts


def test_editor_changes_lost_without_login(setup):
    s = setup
    _hs(s)
    ed = s.win._tabs[2][0]
    ed._values['x'] = {'a': 1}
    ed._changes['x.a'] = 2
    ed._send_changes()
    s.pump(3)
    assert ed._changes == {'x.a': 2}       # nicht angemeldet, nichts gesendet: Änderung bleibt


def test_stale_prp_after_fast_reconnect(setup):
    s = setup
    win = s.win
    old = win._prp
    from tests.test_prp_netrom_l4 import _pair
    # simulate: connection gone and a new one with the same PRP uid in between two scans
    eng2, a2, b2 = _pair()
    a2.prp._uid = old.uid
    a2.cli.get_own_stat_identy = s.a.cli.get_own_stat_identy
    b2.cli.get_own_stat_identy = s.b.cli.get_own_stat_identy
    a2.cli.stat_identifier = s.a.cli.stat_identifier
    a2.ch_index = 1
    s.core.conns = {1: a2}                  # R56: the window sees the core's connections in prp.station_states
    s.pump(1)
    assert win._prp is not old and win._prp.inst == a2.prp._facade_inst     # neue Instanz, nicht die tote
    assert win._client is not None and win._client.station is win._prp     # R56 2a: its ClientProxy


def test_console_raw_result(setup):
    s = setup
    con = s.win._tabs[7][0]
    job = SimpleNamespace(done_at=1.0, sent_at=0.5, created=0.0, sub_op='GET_LOGS', rx_total=10,
                          result={'status': 'ok', '_raw': b'log line\n'}, ok=True, error='')
    con._on_done(job)
    assert 'log line' in con._out.get('1.0', 'end')


def test_files_switch_does_not_cancel(setup):
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    files = s.win._tabs[5][0]
    job = files.request('SYS_INFO', {}, label='x', on_done=lambda j: None)   # stands in for a running range job
    files._dl = {'client': files.client, 'job': job, 'path': 'p', 'name': 'n', 'target': 'x.part',
                 'chunks': 1, 'size': 1, 'next': 0, 'have': 0, 'range': 0, 'meta': None, 'wire': 0, 'received': 0,
                 'started': 0}
    s.pump(1)                          # R56 2a: the request runs in the core
    s.win._select(None)
    assert job.is_final                # Gegenstation bekommt CANCEL, Auftrag ist zu
    s.pump(1)                          # the cancel runs in the core
    from prp.prp_admin.prpAdmin_client import get_admin_client
    core_job = [j for j in get_admin_client(s.a.prp).get_jobs() if getattr(j, 'facade_token', '') == job.token]
    assert core_job and core_job[0].is_final
    assert core_job[0].seq not in s.a.prp.prp_admin._pending_requests


def test_files_fetch_logs_end_to_end(setup):
    """ PRIO 17 P4: 'Logs holen' over the real link: all log files, compressed, secrets masked """
    import os
    import shutil
    import tempfile
    from unittest import mock
    from prp.prp_admin.prp_admin_modules import prpAdminMod_log
    from gui.prp.admin import tab_files
    from gui.prp.admin.theme import tr
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    tmp = tempfile.mkdtemp(prefix='popt_logs_gui_')
    try:
        logs, dest = os.path.join(tmp, 'logs'), os.path.join(tmp, 'dest')
        os.makedirs(logs)
        os.makedirs(dest)
        text = ''.join(f'2026-12-21 10:00:{i % 60:02d} INFO PoPT: MD1ABC connected to MD2XYZ on port 1, '
                       f'channel {i % 9}\n' for i in range(600)).encode()
        with open(os.path.join(logs, 'popt.log'), 'wb') as fh:
            fh.write(text + b'login password=geheim77\n')
        with open(os.path.join(logs, 'popt.log.1'), 'wb') as fh:
            fh.write(text)
        with open(os.path.join(logs, 'popt_debug_X.zip'), 'wb') as fh:
            fh.write(b'PK')
        files = s.win._tabs[5][0]
        with mock.patch.object(prpAdminMod_log, 'CFG_logging_path', logs + '/'), \
                mock.patch.object(tab_files.filedialog, 'askdirectory', return_value=dest), \
                mock.patch.object(tab_files, 'ASK_ABOVE_SECONDS', 0), \
                mock.patch.object(tab_files.messagebox, 'askokcancel', return_value=True) as ask:
            files._logs_start()
            for _ in range(60):
                s.pump(10)
                if files._logs is not None and not files._logs.active:
                    break
        fetch = files._logs
        assert fetch.state == 'done', fetch.error
        assert ask.call_count == 1          # once for the whole download, not per range
        assert sorted(os.listdir(fetch.dir)) == ['popt.log', 'popt.log.1']
        with open(os.path.join(fetch.dir, 'popt.log'), 'rb') as fh:
            got = fh.read()
        assert b'geheim77' not in got and got.endswith(b'password=***\n')
        assert fetch.ratio is not None and fetch.ratio < 50, (fetch.raw, fetch.wire)
        assert str(files._logs_btn.cget('state')) == 'normal'
        assert tr('prpa_logs_masked').format(1) in files._logs_state.cget('text')
    finally:
        shutil.rmtree(tmp, True)


def test_files_fetch_logs_station_switch_cancels_on_the_old_station(setup):
    import os
    import shutil
    import tempfile
    from unittest import mock
    from prp.prp_admin.prp_admin_modules import prpAdminMod_log
    from gui.prp.admin import tab_files
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    tmp = tempfile.mkdtemp(prefix='popt_logs_gui_')
    try:
        logs = os.path.join(tmp, 'logs')
        os.makedirs(logs)
        with open(os.path.join(logs, 'popt.log'), 'wb') as fh:
            fh.write(b'x' * 200 + b'\n')
        files = s.win._tabs[5][0]
        old_client = files.client
        with mock.patch.object(prpAdminMod_log, 'CFG_logging_path', logs + '/'), \
                mock.patch.object(tab_files.filedialog, 'askdirectory', return_value=tmp):
            files._logs_start()
            fetch = files._logs
            # R56 2b: the core starts the fetch, the window sees its job; the remote is held (no b.cron), so the
            # list request is still open when the station changes
            from test_ui_port_s2_facade import tasker_round
            for _ in range(20):
                s.a.cron()
                tasker_round(s.core)
                s.win.tasker()
                s.root.update()
                if fetch.job is not None:
                    break
            job = fetch.job
            assert job is not None and not job.is_final
            s.win._select(None)              # station change while the list request runs
        assert fetch.state == 'stopped'
        assert job.is_final and job.state == 'cancelled'
        assert old_client.get_jobs(include_final=False) == []
        assert files._logs is None
    finally:
        shutil.rmtree(tmp, True)


def test_config_editor_labels_locks_and_review(setup):
    """ PRIO 17 P1a: schema labels, units, groups, locks, range check, review before sending """
    from unittest import mock
    from tkinter import ttk
    from gui.prp.admin import tab_editor
    from prp.prp_admin import prpAdmin_fields
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    cfg = s.win._tabs[2][0]
    value = {'parm_distance_alarm': 0, 'parm_new_call_alarm': False, 'parm_mh_max_entries': 5000,
             'parm_alarm_ports': [0], 'dx_alarm_hist': [], 'parm_unknown_x': 'a'}
    with mock.patch.object(tab_editor, 'gui_lang', return_value=0), \
            mock.patch.object(prpAdmin_fields, 'allowlist_areas', return_value=frozenset({'mh_cfg'})):
        cfg._take_value('mh_cfg', {'value': value})
        cfg._show('mh_cfg')
        s.root.update()
        texts = [w.cget('text') for w in cfg._form.winfo_children() if isinstance(w, ttk.Label)]
        assert 'Alarm ab Entfernung' in texts and 'parm_distance_alarm' in texts and 'km' in texts
        assert 'MH-Liste und Stations-Alarm' in texts                     # group heading
        assert tab_editor.tr('prpa_ed_expert') in texts             # unknown key below
        assert any(t.endswith('MH: höchstens Einträge') and t.startswith('🔒') for t in texts)
        # unknown key: below the expert heading, locked in an allowlist area (mh_cfg)
        assert texts.index('Alarm ab Entfernung') < texts.index('🔒 parm_unknown_x')
        # locked field: entry disabled
        locked = [w for w in cfg._form.winfo_children() if isinstance(w, ttk.Entry)
                  and str(w.cget('textvariable')) == str(cfg._form_vars['mh_cfg.parm_mh_max_entries'])]
        assert locked and str(locked[0].cget('state')) == 'disabled'
        # range check from the schema
        cfg._form_vars['mh_cfg.parm_distance_alarm'].set('30000')
        assert 'mh_cfg.parm_distance_alarm' in cfg._invalid and not cfg._changes
        assert str(cfg._send_btn.cget('state')) == 'disabled'
        cfg._form_vars['mh_cfg.parm_distance_alarm'].set('500')
        assert cfg._changes == {'mh_cfg.parm_distance_alarm': 500} and not cfg._invalid
        assert str(cfg._row_labels['mh_cfg.parm_distance_alarm'].cget('style')) == 'PRPAir.TLabel'
        cfg._form_vars['mh_cfg.parm_alarm_ports'].set('0, 2')
        assert cfg._changes['mh_cfg.parm_alarm_ports'] == [0, 2]       # typed like the original
        assert cfg._item_text('mh_cfg', True) == 'MH-Liste und Stations-Alarm (mh_cfg)  *'
        assert cfg._item_text('no_such_cfg') == 'no_such_cfg'
        # review first: the real window, cancel sends nothing
        with mock.patch.object(cfg, '_do_send') as do_send:
            cfg._send_changes()
            s.root.update()
            win = cfg._review
            assert win is not None and win.winfo_exists()
            tree = [w for w in win.winfo_children()[0].winfo_children() if isinstance(w, ttk.Treeview)][0]
            rows = [tree.item(i) for i in tree.get_children()]
            assert [r['text'] for r in rows] == ['Alarm-Ports (parm_alarm_ports)',
                                                 'Alarm ab Entfernung (parm_distance_alarm)']
            assert rows[1]['values'][0:2] == ['0 km', '500 km']
            win.event_generate('<Escape>')
            s.root.update()
            assert cfg._review is None and not do_send.called
            # OK sends
            cfg._send_changes()
            s.root.update()
            btn = [w for w in cfg._review.winfo_children()[0].winfo_children()[-1].winfo_children()
                   if str(w.cget('text')) == tab_editor.tr('prpa_ed_send')][0]
            btn.invoke()
            assert do_send.call_count == 1 and cfg._review is None
        reqs = cfg._set_requests()
        assert [a['key'] for a, _l, _t, _p in reqs] == ['mh_cfg.parm_alarm_ports', 'mh_cfg.parm_distance_alarm']
        assert reqs[1][0]['value'] == 500


def test_config_editor_access_port_guard(setup):
    """ PRIO 17 P3: a change on the access port asks for the rollback and sends one guarded SET;
    the answer leaves a confirm bar, confirm sends op 'confirm' """
    from unittest import mock
    from tkinter import ttk
    from gui.prp.admin import tab_editor
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    cfg = s.win._tabs[2][0]
    tab_editor.PENDING_GUARDS.clear()
    port = {'parm_PortName': 'P0', 'parm_T2': 1500, 'parm_dama_master': False, 'parm_kiss_TXD': (1, 2)}
    with mock.patch.object(tab_editor, 'gui_lang', return_value=0):
        cfg._take_value('port_cfgs', {'value': {'0': port, '1': dict(port)}})
        cfg._show('port_cfgs')
        s.root.update()
        cfg._guard_access = (cfg.prp, {0})
        sent = []

        def fake_request(sub_op, args=None, label='', on_done=None, **kw):
            sent.append(args)
            return None
        with mock.patch.object(cfg, 'request', side_effect=fake_request):
            # other port: no dialog
            cfg._changes = {'port_cfgs.1.parm_dama_master': True}
            cfg._guard_then_send()
            assert cfg._guard_dialog is None and sent[-1]['key'] == 'port_cfgs.1.parm_dama_master'
            assert 'guard' not in sent[-1]
            # access port, dangerous key: dialog without "without rollback"
            cfg._changes = {'port_cfgs.0.parm_dama_master': True, 'port_cfgs.0.parm_T2': 1700}
            cfg._guard_then_send()
            s.root.update()
            win = cfg._guard_dialog
            assert win is not None
            texts = [w.cget('text') for w in win.winfo_children()[0].winfo_children()[-1].winfo_children()]
            assert tab_editor.tr('prpa_guard_without') not in texts and tab_editor.tr('prpa_guard_with') in texts
            btn = [w for w in win.winfo_children()[0].winfo_children()[-1].winfo_children()
                   if w.cget('text') == tab_editor.tr('prpa_guard_with')][0]
            btn.invoke()
            s.root.update()
            req = sent[-1]
            assert req['key'] == 'port_cfgs.0' and req['guard'] == {'timeout': 300}
            assert req['value']['parm_dama_master'] is True and req['value']['parm_T2'] == 1700
            assert req['value']['parm_kiss_TXD'] == {'__t__': 't', 'v': [1, 2]}      # typed like the original
            # warning only: "without rollback" offered
            n = len(sent)
            cfg._changes = {'port_cfgs.0.parm_T2': 1800}
            cfg._guard_then_send()
            s.root.update()
            win = cfg._guard_dialog
            btns = win.winfo_children()[0].winfo_children()[-1].winfo_children()
            [w for w in btns if w.cget('text') == tab_editor.tr('prpa_guard_without')][0].invoke()
            assert len(sent) == n + 1 and 'guard' not in sent[-1]
            # two ports at once on the access port without knowing it: refused
            cfg._guard_access = None
            cfg._changes = {'port_cfgs.0.parm_dama_master': True, 'port_cfgs.1.parm_dama_master': True}
            with mock.patch.object(cfg, '_guard_query', side_effect=lambda then=None: then()), \
                    mock.patch.object(tab_editor.messagebox, 'showwarning') as warn:
                cfg._guard_then_send()
            assert warn.called and len(sent) == n + 1
        # answer with guard -> confirm bar, confirm request
        job = mock.Mock(ok=True, result={'status': 'ok', 'apply': 'live', 'guard': {'id': 'abc123', 'timeout': 300,
                                                                                    'deadline': 0}},
                        args={'key': 'port_cfgs.0'}, label='x')
        cfg._on_set(job, 'port_cfgs', {'port_cfgs.0.parm_dama_master': True})
        assert tab_editor.PENDING_GUARDS[cfg.call.split('-')[0].upper()]['id'] == 'abc123'
        cfg._guard_tick(0)
        s.root.update()
        assert cfg._guard_bar.winfo_manager() == 'grid'
        with mock.patch.object(cfg, 'request', side_effect=fake_request):
            cfg._guard_confirm()
        assert sent[-1] == {'op': 'confirm', 'id': 'abc123'}
    tab_editor.PENDING_GUARDS.clear()


def test_config_editor_port_mask(setup):
    """ PRIO 17 P1b: the local port form in the admin window - snapshot only, never the local config;
    allowed fields go into the changes, a locked field takes over nothing """
    import json
    from unittest import mock
    from tkinter import ttk
    from cfg.default_config import getNew_port_cfg
    from cfg.popt_config import POPT_CFG
    from gui.prp.admin import tab_editor, port_mask
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_encode
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    cfg = s.win._tabs[2][0]
    port = getNew_port_cfg()
    port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='AXIP', parm_PortParm=('192.0.2.10', 10093),
                parm_StationCalls=['MD1ABC'], parm_T2=1500, parm_PacLen=128)
    wire = json.loads(json.dumps(_cfg_encode({0: port})))

    def descendants(w):
        for c in w.winfo_children():
            yield c
            yield from descendants(c)
    with mock.patch.object(tab_editor, 'gui_lang', return_value=0), \
            mock.patch.object(POPT_CFG, 'set_port_CFG_fm_id', side_effect=AssertionError('local write')), \
            mock.patch.object(POPT_CFG, 'get_port_CFG_fm_id', side_effect=AssertionError('local read')):
        cfg._take_value('port_cfgs', {'value': wire})
        cfg._show('port_cfgs')
        assert str(cfg._mask_btn.cget('state')) == 'disabled'      # the section, not a port
        cfg._show('port_cfgs.0')
        assert str(cfg._mask_btn.cget('state')) == 'normal'
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        tab = dlg.port_tab
        assert tab._remote and tab._port_obj is None
        # type and connection read only, the 🔒 note is there
        boxes = [w for w in descendants(dlg) if isinstance(w, ttk.Combobox)]
        assert boxes and all('disabled' in str(b.cget('state')) for b in boxes[:1])
        p1 = [w for w in descendants(dlg) if isinstance(w, ttk.Entry)
              and str(w.cget('textvariable')) == str(tab._vars['param1'])]
        assert p1 and 'disabled' in str(p1[0].cget('state'))
        # allowed fields -> editor changes
        tab._vars['t2'].set('2700')
        tab._vars['paclen'].set('200')
        assert dlg.apply() is True
        assert cfg._changes == {'port_cfgs.0.parm_T2': 2700, 'port_cfgs.0.parm_PacLen': 200}
        assert cfg._mask is None
        # second opening shows what is pending; back to the original drops that change
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        assert dlg.port_tab._vars['t2'].get() == '2700'
        dlg.port_tab._vars['t2'].set('1500')
        assert dlg.apply() is True
        assert cfg._changes == {'port_cfgs.0.parm_PacLen': 200}
        # a locked field (address): nothing is taken over, the user is told
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        dlg.port_tab._vars['param1'].set('192.0.2.99')
        dlg.port_tab._vars['n2'].set('7')
        with mock.patch.object(port_mask.messagebox, 'showerror') as err:
            assert dlg.apply() is False
        assert err.called and 'parm_PortParm' in err.call_args[0][1]
        assert cfg._changes == {'port_cfgs.0.parm_PacLen': 200}
        dlg.destroy()
        s.root.update()
        # review list as before (labels from the schema)
        rows = cfg.review_rows()
        assert len(rows) == 1
        # S1 (GUI>PRP-5): a KISS port - the KISS button is read only, the KISS dialog takes the remote source
        kiss = dict(port, parm_PortNr=1, parm_PortName='P1', parm_PortTyp='KISSTCP')
        cfg._take_value('port_cfgs', {'value': json.loads(json.dumps(_cfg_encode({0: port, 1: kiss})))})
        cfg._changes.clear()
        cfg._show('port_cfgs.1')
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        btns = [w for w in descendants(dlg) if isinstance(w, ttk.Button)
                and w.cget('text') == dlg.port_tab._get('pset_kiss_btn')]
        assert btns and all('disabled' in str(b.cget('state')) for b in btns)
        dlg.destroy()
        # R37 (45a): a KISS serial port - the TNC probe is not built remotely; a changed probe value (form
        # tampered with) is refused, not taken over
        ser = dict(port, parm_PortNr=2, parm_PortName='P2', parm_PortTyp='KISSSER',
                   parm_PortParm=('/dev/ttyS1', 9600), parm_tnc_probe=False)
        cfg._take_value('port_cfgs', {'value': json.loads(json.dumps(_cfg_encode({0: port, 1: kiss, 2: ser})))})
        cfg._show('port_cfgs.2')
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        assert 'tnc_probe' not in dlg.port_tab._vars and 'tnc_probe_kiss_exit' not in dlg.port_tab._vars
        assert 'parm_tnc_probe' in dlg.port_tab.remote_denied_keys()
        dlg.port_tab._form.setdefault('device', {})['tnc_probe'] = True
        with mock.patch.object(port_mask.messagebox, 'showerror') as err:
            assert dlg.apply() is False
        assert err.called and 'parm_tnc_probe' in err.call_args[0][1]
        assert not any('tnc_probe' in p for p in cfg._changes)
        dlg.destroy()
        cfg._show('port_cfgs.1')
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        from gui.settings.guiKISS_Settings import GuiKissSettings
        kd = object.__new__(GuiKissSettings)
        kd._src = dlg.port_tab._src
        assert kd._master_cfg(0)['parm_PortName'] == 'P0' and kd._language() == 0
        dlg.destroy()


def test_config_editor_digi_mask(setup):
    """ PRIO 17 P1b: the local Digipeater tab in the admin window - snapshot only, changes into the editor """
    import json
    from unittest import mock
    from cfg.default_config import getNew_digi_cfg
    from cfg.popt_config import POPT_CFG
    from gui.prp.admin import tab_editor, section_mask
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_encode
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    cfg = s.win._tabs[2][0]
    digi = getNew_digi_cfg()
    digi.update(max_n2=4, digi_enabled=True, managed_digi=True)
    wire = json.loads(json.dumps(_cfg_encode({'MD1ABC': digi})))
    with mock.patch.object(tab_editor, 'gui_lang', return_value=0), \
            mock.patch.object(POPT_CFG, 'get_digi_CFG', side_effect=AssertionError('local read')), \
            mock.patch.object(POPT_CFG, 'set_digi_CFG', side_effect=AssertionError('local write')):
        cfg._take_value('digi_cfg', {'value': wire})
        cfg._show('digi_cfg')
        assert str(cfg._mask_btn.cget('state')) == 'normal'
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        assert isinstance(dlg, section_mask.SectionMaskDialog)
        assert dlg.tab.save_config() is False                       # a remote tab never writes
        assert dlg.tab.remote_changes() == ({}, [])                 # defaults of collect() are no change
        dlg.tab._tab_list['MD1ABC']._vars['max_n2'].set('7')
        assert dlg.apply() is True
        assert cfg._changes == {'digi_cfg.MD1ABC.max_n2': 7}
        # invalid value: the tab shows it, nothing is taken over
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        assert dlg.tab._tab_list['MD1ABC']._vars['max_n2'].get() == '7'      # pending change shown
        dlg.tab._tab_list['MD1ABC']._vars['max_n2'].set('99')
        assert dlg.apply() is False and dlg.tab.errors
        assert cfg._changes == {'digi_cfg.MD1ABC.max_n2': 7}
        dlg.destroy()


def test_config_editor_general_mask(setup):
    """ PRIO 17 P1b: the local Allgemein tab - five sections, missing ones are loaded before it opens """
    import json
    from types import SimpleNamespace
    from unittest import mock
    from cfg.guestbook_cfg import getNew_guestbook_cfg
    from cfg.popt_config import POPT_CFG
    from gui.prp.admin import tab_editor, section_mask
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_encode
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    cfg = s.win._tabs[2][0]
    guestbook = getNew_guestbook_cfg()
    remote = {'gui_main_parm': {'gui_lang': 0, 'gui_cfg_qth': 'Testort', 'gui_cfg_locator': 'JO40AA',
                                'param_autosave': 60},
              'unit_cfg': {}, 'log_cfg': {}, 'shutdown_cfg': {'disconnect_timeout': 10}, 'guestbook': guestbook}
    wire = {key: json.loads(json.dumps(_cfg_encode(value))) for key, value in remote.items()}
    requested = []

    def fake_request(top):
        requested.append(top)
        cfg._on_item(SimpleNamespace(ok=True, result={'value': wire[top]}), top)

    def local(*_a, **_k):
        raise AssertionError('local config')
    with mock.patch.object(tab_editor, 'gui_lang', return_value=0), \
            mock.patch.object(cfg, '_request_item', side_effect=fake_request), \
            mock.patch.object(POPT_CFG, 'load_guiPARM_main', side_effect=local), \
            mock.patch.object(POPT_CFG, 'get_guestbook_cfg', side_effect=local), \
            mock.patch.object(POPT_CFG, 'set_guiPARM_main', side_effect=local), \
            mock.patch.object(POPT_CFG, 'set_guestbook_cfg', side_effect=local):
        cfg._take_value('gui_main_parm', {'value': wire['gui_main_parm']})
        cfg._show('gui_main_parm')
        assert str(cfg._mask_btn.cget('state')) == 'normal'
        cfg._open_mask()
        s.root.update()
        assert sorted(requested) == ['guestbook', 'log_cfg', 'shutdown_cfg', 'unit_cfg']
        dlg = cfg._mask
        assert isinstance(dlg, section_mask.SectionMaskDialog)
        tab = dlg.tab
        assert tab._vars['qth'].get() == 'Testort' and tab._vars['shutdown_timeout'].get() == '10'
        assert tab.save_config() is False
        assert tab.remote_changes() == ({}, [])
        tab._vars['qth'].set('Neuort')
        tab._vars['gb_keep'].set(str(guestbook['keep'] + 1))
        assert dlg.apply() is True
        assert cfg._changes == {'gui_main_parm.gui_cfg_qth': 'Neuort', 'guestbook.keep': guestbook['keep'] + 1}
        cfg._open_mask()                    # everything loaded: opens at once, pending changes shown
        s.root.update()
        assert cfg._mask.tab._vars['qth'].get() == 'Neuort'
        cfg._mask.tab._vars['locator'].set('XX')
        assert cfg._mask.apply() is False and cfg._mask.tab.errors
        cfg._mask.destroy()


def test_config_editor_beacon_mask(setup):
    """ PRIO 17 P1b: the local beacon tab - list by index, no new/deleted beacon, the file field stays local """
    import json
    from unittest import mock
    from cfg.default_config import getNew_BEACON_cfg
    from cfg.popt_config import POPT_CFG
    from gui.prp.admin import tab_editor, section_mask
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_encode
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    cfg = s.win._tabs[2][0]
    tasks = []
    for call, text in (('MD1ABC', 'Bake eins'), ('MD2ABC', 'Bake zwei')):
        beacon = getNew_BEACON_cfg()
        beacon.update(own_call=call, port_id=1, text=text, typ='Text', text_filename='')
        tasks.append(beacon)
    wire = json.loads(json.dumps(_cfg_encode(tasks)))

    def local(*_a, **_k):
        raise AssertionError('local config')
    with mock.patch.object(tab_editor, 'gui_lang', return_value=0), \
            mock.patch.object(POPT_CFG, 'get_Beacon_tasks', side_effect=local), \
            mock.patch.object(POPT_CFG, 'set_Beacon_tasks', side_effect=local), \
            mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', side_effect=local):
        cfg._take_value('beacon_tasks', {'value': wire})
        cfg._show('beacon_tasks')
        assert str(cfg._mask_btn.cget('state')) == 'normal'
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        assert isinstance(dlg, section_mask.SectionMaskDialog)
        tab = dlg.tab
        assert tab.is_remote and len(tab.tab_list) == 2
        assert tab.save_config() is False
        assert tab.remote_changes() == ({}, [])
        second = tab.tab_list[1]
        second.b_text_ent.delete('1.0', 'end')
        second.b_text_ent.insert('end', 'Neuer Text')
        assert dlg.apply() is True
        assert cfg._changes == {'beacon_tasks.1.text': 'Neuer Text'}
        assert cfg.remote_path_value('beacon_tasks.1.text') == 'Bake zwei'
        # the pending change is shown again; a file name (local only field) refuses the take-over
        cfg._open_mask()
        s.root.update()
        dlg = cfg._mask
        assert dlg.tab.tab_list[1].b_text_ent.get('1.0', 'end-1c') == 'Neuer Text'
        dlg.tab.tab_list[0].be_txt_filename_var.set('/tmp/geheim.txt')
        with mock.patch.object(section_mask.messagebox, 'showerror') as err:
            assert dlg.apply() is False
        assert 'beacon_tasks.0.text_filename' in err.call_args[0][1]
        assert cfg._changes == {'beacon_tasks.1.text': 'Neuer Text'}
        dlg.destroy()
        # GUI>PRP-7: before sending the list is fetched again; a moved entry is not sent
        from types import SimpleNamespace
        answers = []

        def fake_request(_sub, args, label='', on_done=None, **_kw):
            on_done(SimpleNamespace(ok=True, result={'value': answers.pop(0)}))
        with mock.patch.object(cfg, 'request', side_effect=fake_request), \
                mock.patch.object(cfg, '_ask_send') as ask, \
                mock.patch.object(tab_editor.messagebox, 'showerror') as err:
            answers.append(json.loads(json.dumps(_cfg_encode(tasks[1:]))))       # first beacon deleted over there
            cfg._send_changes()
            assert not ask.called and 'beacon_tasks.1.text' in err.call_args[0][1]
            assert cfg._changes == {'beacon_tasks.1.text': 'Neuer Text'}
            answers.append(wire)                                                 # unchanged: review as before
            cfg._send_changes()
            assert ask.called


def test_general_remote_hides_display_and_colors(setup):
    """ P1b KANN 1: Anzeige and Farben are local screen matters - the remote form has neither group, never
    sends their keys and is not blocked by a bad stored colour of that station """
    from tkinter import ttk
    from unittest import mock
    from cfg.guestbook_cfg import getNew_guestbook_cfg
    from cfg.popt_config import POPT_CFG
    from gui.settings.cfg_source import RemoteCfgSource
    from gui.settings.guiGeneralSettings import GeneralSettings
    s = setup
    gui = {'gui_lang': 0, 'gui_cfg_qth': 'Testort', 'gui_cfg_locator': 'JO40AA', 'param_autosave': 60,
           'gui_parm_style_name': 'default', 'gui_cfg_txtWin_pos': (0, 1, 2),
           'gui_cfg_vor_tx_col': 'kaputt', 'gui_cfg_vor_col': '#ffffff', 'gui_cfg_vor_bg_col': '#000000'}
    sections = {'gui_main_parm': gui, 'unit_cfg': {}, 'log_cfg': {}, 'shutdown_cfg': {'disconnect_timeout': 10},
                'guestbook': getNew_guestbook_cfg()}

    def local(*_a, **_k):
        raise AssertionError('local config')
    book = ttk.Notebook(s.root)
    try:
        with mock.patch.object(POPT_CFG, 'load_guiPARM_main', side_effect=local), \
                mock.patch.object(POPT_CFG, 'set_guiPARM_main', side_effect=local):
            tab = GeneralSettings(book, None, source=RemoteCfgSource(sections=sections))

            def frames(widget):
                for child in widget.winfo_children():
                    if isinstance(child, ttk.LabelFrame):
                        yield str(child.cget('text'))
                    yield from frames(child)
            titles = (tab._get('cfg_gen_display'), tab._get('cfg_gen_colors'))
            shown = list(frames(tab))
            assert shown and not any(t in titles for t in shown), shown
            assert tab.remote_changes() == ({}, [])
            tab._vars['style'].set('clam')
            tab.set_color('gui_cfg_vor_bg_col', '#123456')     # no preview, no error
            tab._vars['qth'].set('Neuort')
            assert tab.remote_changes() == ({'gui_main_parm.gui_cfg_qth': 'Neuort'}, [])
        local_tab = GeneralSettings(book, None)                 # the own settings window keeps both groups
        titles = (local_tab._get('cfg_gen_display'), local_tab._get('cfg_gen_colors'))
        shown = list(frames(local_tab))
        assert sum(t in titles for t in shown) == 2, shown
    finally:
        book.destroy()


# unittest: run the test functions above (tests/fn_testcase.py)

def test_files_download_written_by_the_core(setup):
    """ R56 2a: a download over the real link - the core writes it (prp.file_save), 0600, outside the data
    folder; the window never holds the data """
    import os
    import shutil
    import stat
    import tempfile
    from unittest import mock
    from prp.prp_admin.prp_admin_modules import prpAdminMod_files
    from gui.prp.admin import tab_files
    s = setup
    _hs(s); s.win._auth_action(); s.pump(30)
    tmp = tempfile.mkdtemp(prefix='popt_dl_gui_')
    try:
        remote, dest = os.path.join(tmp, 'remote'), os.path.join(tmp, 'dest')
        os.makedirs(remote)
        os.makedirs(dest)
        blob = bytes(range(256)) * 90                   # 23 kB: more than one range
        with open(os.path.join(remote, 'blob.bin'), 'wb') as fh:
            fh.write(blob)
        target = os.path.join(dest, 'blob.bin')
        files = s.win._tabs[5][0]
        with mock.patch.object(prpAdminMod_files, 'CFG_data_path', remote + '/'), \
                mock.patch.object(tab_files.filedialog, 'asksaveasfilename', return_value=target), \
                mock.patch.object(tab_files.messagebox, 'askokcancel', return_value=True):
            files._selected = ('blob.bin', len(blob), 0)
            files._folder = ''
            files._start()
            # the core writes on its job thread (prp.file_save, slow): bounded by time, not by pump rounds, so a
            # loaded host does not end the wait before the worker had its turn (R67 flake, Testwache)
            deadline, rounds = time.monotonic() + 60, 0
            while files._dl is not None and time.monotonic() < deadline:
                s.pump(5)
                rounds += 1
                if rounds > 80:
                    time.sleep(0.02)     # beyond the old 80 rounds: give the job thread the CPU
        assert files._dl is None, f"{files._state.cget('text')} (after {rounds} rounds)"
        with open(target, 'rb') as fh:
            assert fh.read() == blob, files._state.cget('text')
        assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
        assert sorted(os.listdir(dest)) == ['blob.bin']
        for job in files.client.get_jobs():
            if job.sub_op == 'FILE_CHUNK_REQ':
                assert '_raw' not in (job.result or {}) and 'data' not in (job.result or {})
    finally:
        shutil.rmtree(tmp, True)

def test_live_log_read_through_the_facade(setup):
    """ R56 2a: the log tab reads the live log of the remote through prp.log_lines, not the live stream """
    import datetime
    s = setup
    _hs(s)
    logs = s.win._tabs[4][0]
    stream = s.a.prp.prp_log_stream                     # what the remote sent (client side of the link)
    with stream._rx_lock:
        for i in range(3):
            stream._rx_seq += 1
            stream._rx.append((stream._rx_seq, {'time': datetime.datetime(2026, 12, 24, 12, 0, i), 'level': 20,
                                                'src': 1, 'text': f'MD1ABC line {i}'}))
    assert logs._stream() is not stream
    assert logs._pull_live()
    assert [line[0].split()[-1] for line in logs._live_lines[-3:]] == ['0', '1', '2']
    assert not logs._pull_live(), 'nothing new'


from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})


