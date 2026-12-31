"""
PRIO 176 live updates (KOORDINATION>TESTWACHE-204): the triggers of tests/test_gui_compare_live_p176.py - steps
'do:live_<name>@<side>' that change something while both GUIs hold the same window (drive.py do:hold / do:take).
On the station side (local) they reach the core of process A (station.py: __main__.core / .listener / .line) or the
local GUI's own way to it (ui_access.core_call over the local client); on the remote side the remote GUI's way
(core_call over its NetClient). Every trigger finishes with {'at': wall time of the change, ...}.

Test data: calls MD<n>xxx, addresses loopback (ports 10093+n), nothing reaches a radio. GPIO: only reads, unless
POPT_FUNK_GC_GPIO_OUT names the one output pin the test may switch (KOORDINATION 31.12.: not without release).
"""
import os
import sys
import time

from gui_compare.seed import STATION

LIVE_CALL = 'MD6LIV'
UDB_CALL = 'MD6UDB'
PEER_CALL = 'MD6PEE'
PEER_PORT = 10099               # nothing listens there: the connect stays in its setup (SABM retries)
PRE_TEXT = 'gc live pre-write'
PRE_TEXT_REMOTE = 'gc live pre-write from the remote GUI'
CFG_STEP = 7
# TESTWACHE-204 / GCV-28: a number of a settings page's area that the core changes while the page is open
CFG_FIELDS = {'dx_mode_cfg': 'tail_min', 'shutdown_cfg': 'disconnect_timeout', 'ft_cfg': 'history_max'}
GUEST_TEXT = 'gc live guestbook entry'


def _main():
    return sys.modules['__main__']


def _core():
    return getattr(_main(), 'core', None)


def _call(gui, cmd_name, /, **args):
    from gui.guiMain.ui_access import core_call_try
    job, why = core_call_try(gui, cmd_name, **args)
    return {'job': job, 'why': str(why)[:300]}


def _cmd(cmd_name, /, **args):
    """ a trigger that is one command of the GUI's own client (either side) """
    def act(gui, finish):
        at = time.time()
        finish(dict(_call(gui, cmd_name, **args), at=at))
    return act


def _core_step(fnc):
    """ a trigger in the core of process A (station side only) """
    def act(gui, finish):
        core = _core()
        if core is None:
            finish({'error': 'no core in this process (station side only)'})
            return
        at = time.time()
        out = fnc(core) or {}
        finish(dict(out, at=at))
    return act


def _mh_new(core):
    """ a new station heard on port 0 (as seed.seed_mh; x1 / x10: into the bloated list of tw_bloat_p147) """
    from datetime import datetime
    from gui_compare.seed import _ui
    from test_ax25_eax_passive import decode
    mh = core.get_mh()
    conf = decode(_ui('CQ', LIVE_CALL, 'gc live'))
    conf['rx_time'] = datetime.now()
    try:
        mh.mh_input(conf, 0, tx=False)
        return {'way': 'mh_input'}
    except Exception as ex:         # noqa: BLE001 - the bloated list lacks parts of MHList.__init__
        from ax25.ax25_util.ax25MHList import MyHeard
        e = MyHeard()
        e.own_call, e.port_id, e.port = LIVE_CALL, 0, 'PORT0-AXIP'
        e.first_seen = e.last_seen = datetime.now()
        mh._MH_db.setdefault(0, {})[LIVE_CALL] = e
        return {'way': f'MH_db ({type(ex).__name__})'}


def _alarm_on(setter):
    """ an alarm of the status bar on, as the core's own part sets it (core_api: set_pmsMailAlarm a new box mail,
        set_tracerAlarm the APRS tracer) - the DX alarm shows only with the GUI's own DX switch on (values seed: off) """
    def step(core):
        getattr(core.api, setter)(True)
        return {'setter': setter}
    return step


def _cfg_area(area):
    from cfg.popt_config import POPT_CFG
    version, value = POPT_CFG.get_area(area)
    return POPT_CFG, version, dict(value or {})


def _cfg_change(area):
    def step(core):
        cfg, version, value = _cfg_area(area)
        old = value.get(CFG_FIELDS[area])
        value[CFG_FIELDS[area]] = int(old or 0) + CFG_STEP
        new_version = cfg.set_area(area, value, version)
        return {'area': area, 'old': old, 'new': value[CFG_FIELDS[area]], 'version': new_version}
    return step


def _cfg_value(area):
    def step(core):
        _cfg, version, value = _cfg_area(area)
        return {'value': value.get(CFG_FIELDS[area]), 'version': version}
    return step


APRS_FROM = 'MD6APR'
APRS_TEXT = 'gc live aprs message'


def _aprs_msg(core):
    """ an APRS message to the station's call heard on port 0, as aprslib decodes it, into the core's message part
        (APRSsms.aprs_sms_rx: pool, event aprs_msg); no message number - no ack goes out """
    from datetime import datetime
    aprs = core.get_aprs_ais()
    sms = getattr(aprs, 'aprs_sms', None)
    if sms is None:
        return {'error': f'no APRS message part ({type(aprs).__name__})'}
    pack = {'format': 'message', 'from': APRS_FROM, 'to': 'APRS', 'addresse': STATION, 'message_text': APRS_TEXT,
            'path': [], 'via': '', 'port_id': 0, 'rx_time': datetime.now(), 'raw': f'{APRS_FROM}>APRS::{STATION:9}:'
            f'{APRS_TEXT}', 'locator': '', 'distance': 0}
    return {'taken': bool(sms.aprs_sms_rx(pack))}


def _listener_stop(core):
    _main().listener.stop()
    return {}


def _listener_start(core):
    m = _main()
    m.listener.cfg['port'] = 0
    problem = m.listener.start()
    m.line.target = ('127.0.0.1', m.listener.address[1])
    return {'problem': problem}


def _lock(on):
    """ the station's remote lock (the test lock of station.py's GuiApi, as remote_lock.set_remote_locked does it):
        on ends every remote login at the listener's next tick (remote_off), off lets a new login in """
    def step(core):
        mod = getattr(_main().api, '_lock_mod', None)
        if mod is None:
            return {'error': 'no test lock'}
        mod.locked = bool(on)
        mod.gen += 1
        return {'locked': mod.locked}
    return step


def reconnect(gui, finish):
    """ remote side: the band's 'Reconnect ...' - the password dialog on the same client, filled with the test
        password (accounts.PW, the test station's own) and confirmed as its button does """
    import tkinter as tk
    from gui_compare.accounts import PW
    from gui_compare.drive import _toplevels
    link = getattr(gui, 'remote_link', None)
    if link is None:
        finish({'error': 'no remote link'})
        return
    before = set(map(str, _toplevels(gui.main_win)))
    at = time.time()
    got = link.reconnect()
    dialog = got if isinstance(got, tk.Misc) else None
    if dialog is None:
        new = [w for w in _toplevels(gui.main_win) if str(w) not in before]
        dialog = new[-1] if new else None
    if dialog is None:
        finish({'error': f'no dialog ({type(got).__name__})', 'at': at})
        return
    field = getattr(dialog, '_pw', None)
    if field is None or not callable(getattr(dialog, 'send', None)):
        finish({'error': f'not the connect dialog ({type(dialog).__name__})', 'at': at})
        return
    field.delete(0, tk.END)
    field.insert(0, PW)
    dialog.send()

    def report(n=0):
        session = getattr(link, 'session', None)
        state = getattr(session, 'state', None)
        if state in ('connected', 'working') and n > 2 or n > 25:
            texts = []
            stack = [dialog]
            while stack:
                w = stack.pop()
                try:
                    if w.winfo_class() in ('Label', 'TLabel') and str(w.cget('text')).strip():
                        texts.append(str(w.cget('text'))[:120])
                    stack.extend(w.winfo_children())
                except tk.TclError:
                    pass
            finish({'pressed': 'send', 'at': at, 'again': getattr(dialog, '_again', None), 'state': state,
                    'asks_password': getattr(session, 'asks_password', None), 'why': str(getattr(session, 'why', ''))[:120],
                    'dialog_texts': texts[-6:]})
        else:
            gui.main_win.after(400, lambda: report(n + 1))
    gui.main_win.after(400, report)
    return


def _gpio_read(gui, finish):
    """ station side: the pins of gpio_cfg and their states as the core reads them (nothing switched) """
    core = _core()
    at = time.time()
    try:
        from cfg.popt_config import POPT_CFG
        pins = sorted((POPT_CFG.get_gpio_cfg() or {}).keys())
    except Exception as ex:         # noqa: BLE001 - a report
        pins = [f'error {ex!r}']
    finish({'pins': pins, 'core': core is not None, 'at': at})


def _gpio_out_step(value):
    """ station side: the ONE output pin named by POPT_FUNK_GC_GPIO_OUT (released by the coordination) set to value
        in the core's GPIO (poptGPIO_main.set_pin_val) - without the variable nothing is switched """
    def act(gui, finish):
        pin = os.environ.get('POPT_FUNK_GC_GPIO_OUT', '')
        at = time.time()
        if not pin.isdigit():
            finish({'skipped': 'POPT_FUNK_GC_GPIO_OUT not set: no output switched', 'at': at})
            return
        gpio = getattr(_core(), '_gpio', None)
        if gpio is None:
            finish({'error': 'no GPIO in the core', 'at': at})
            return
        try:
            out = gpio.set_pin_val(int(pin), bool(value))
        except Exception as ex:     # noqa: BLE001 - goes into the result
            finish({'error': repr(ex), 'at': at, 'pin': int(pin)})
            return
        finish({'at': at, 'pin': int(pin), 'value': bool(value), 'written': repr(out)[:80]})
    return act


LIVE = {
    'live_mh': _core_step(_mh_new),
    'live_mail_on': _core_step(_alarm_on('set_pmsMailAlarm')),
    'live_mail_off': _cmd('alarm.reset', name='pms_mail'),
    'live_tracer_on': _core_step(_alarm_on('set_tracerAlarm')),
    'live_tracer_off': _cmd('alarm.reset', name='tracer'),
    'live_connect': _cmd('chan.connect', ch_id=1, dest_call=PEER_CALL, own_call=STATION, port_id=0,
                         axip_host='127.0.0.1', axip_port=PEER_PORT),
    'live_disco': _cmd('chan.disconnect', ch_id=1),
    'live_pre': _cmd('pre.set', ch_id=1, text=PRE_TEXT),
    'live_pre_remote': _cmd('pre.set', ch_id=1, text=PRE_TEXT_REMOTE),
    'live_pre_clear': _cmd('pre.set', ch_id=1, text=''),
    'live_udb': _cmd('userdb.entry_new', call=UDB_CALL),
    'live_udb_del': _cmd('userdb.entry_delete', calls=[UDB_CALL]),
    'live_block': _cmd('port.block_all', state=1),
    'live_unblock': _cmd('port.unblock_all', confirm=True),
    'live_guest': _cmd('guestbook.add', call=STATION, text=GUEST_TEXT),
    'live_listener_stop': _core_step(_listener_stop),
    'live_listener_start': _core_step(_listener_start),
    'live_aprs_msg': _core_step(_aprs_msg),
    'live_lock': _core_step(_lock(True)),
    'live_unlock': _core_step(_lock(False)),
    'live_reconnect': reconnect,
    'live_gpio_read': _gpio_read,
    'live_gpio_on': _gpio_out_step(True),
    'live_gpio_off': _gpio_out_step(False),
}


# ---------------------------------------------------------------------------------------------- TESTWACHE-205
# real triggers: frames into the station's own AXIP port (the receive way of a radio port), the local GUI's own
# commands, and the peer station P (gui_compare/peer.py, run by the test)
def axip_frame(dest: str, src: str, vias=(), info: bytes = b'', pid=0xF0) -> bytes:
    """ one UI frame as an AXIP datagram (AX.25 + CRC-16/X.25 low byte first); vias: (call, ssid, repeated) """
    from ax25 import crc_x25
    from test_ax25_eax_passive import addr
    out = addr(dest, c=True) + addr(src, last=not vias)
    for i, (call, ssid, done) in enumerate(vias):
        out += addr(call, ssid, c=done, last=i == len(vias) - 1)
    out += bytes([0x03, pid]) + info
    crc = crc_x25(out)
    return out + bytes([crc & 0xFF, crc >> 8])


def _axip_in(datagram: bytes) -> dict:
    """ one datagram to the station's port 0 (AXIP, 127.0.0.1) from a socket of the test """
    import socket
    from cfg.popt_config import POPT_CFG
    host, port = POPT_CFG.get_port_CFG_fm_id(0)['parm_PortParm']
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1', 0))
        s.sendto(datagram, ('127.0.0.1', int(port)))
    return {'sent': len(datagram), 'to_port': int(port)}


def _tracer(core):
    aprs = core.get_aprs_ais()
    return getattr(aprs, '_aprs_tracer', None)


def _tracer_pos(core):
    """ the digi's position beacon (MD6DIG, seed.TRACER_DIGI_POS) heard on port 0: its place in the node table """
    from fnc.loc_fnc import decimal_degrees_to_aprs
    from gui_compare.seed import TRACER_DIGI, TRACER_DIGI_POS
    lat, lon = decimal_degrees_to_aprs(*TRACER_DIGI_POS)
    return _axip_in(axip_frame('APRS', TRACER_DIGI, info=f'!{lat}/{lon}#gc live digi'.encode()))


def _tracer_echo(core):
    """ the echo of the station's tracer beacon as the digi MD6DIG repeated it (MD6DIG*, WIDE1*) - the comment of
        the beacon the station sent last (aprs.tracer_send before), else a fresh stamp """
    from ax25aprs.aprs_constant import APRS_SW_ID, APRS_TRACER_COMMENT
    from cfg.popt_config import POPT_CFG
    from fnc.loc_fnc import decimal_degrees_to_aprs
    from gui_compare.seed import TRACER_DIGI
    tracer = _tracer(core)
    comment = str(getattr(tracer, '_be_tracer_tx_trace_packet', '') or '')
    sent = bool(comment)
    ais = POPT_CFG.get_CFG_aprs_ais()
    if not comment:
        comment = f"{APRS_TRACER_COMMENT} #{ais.get('ais_loc', '')}#{time.time()}#"
    lat, lon = decimal_degrees_to_aprs(ais.get('ais_lat', 0.0), ais.get('ais_lon', 0.0))
    frame = axip_frame(APRS_SW_ID, STATION, vias=((TRACER_DIGI, 0, True), ('WIDE1', 0, True)),
                       info=f'={lat}/{lon}%{comment}'.encode())
    return dict(_axip_in(frame), beacon_sent=sent, comment=comment[:60])


def _peer_udp() -> int:
    return int(os.environ.get('GC_PEER_UDP') or 0)


def _connect_peer(gui, finish):
    """ local GUI: 'New connection' to the peer's node over AXIP (chan.connect as the connect window sends it) """
    from gui_compare import peer
    at = time.time()
    finish(dict(_call(gui, 'chan.connect', ch_id=1, dest_call=peer.P_NODE, own_call=STATION, port_id=0,
                      axip_host='127.0.0.1', axip_port=_peer_udp()), at=at))


def _prp_handshake(gui, finish):
    """ local GUI: the PRP side bar's 'Handshake' of channel 1 (prp.chan_states for the link's uid, then
        prp.chan_handshake as the side bar sends it) """
    from gui.guiMain.ui_access import core_query
    at = time.time()
    states = core_query(gui, 'prp.chan_states') or {}
    row = states.get('1') or {}
    if not row.get('uid'):
        finish({'error': f'no PRP link on channel 1: {sorted(states)}', 'at': at})
        return
    finish(dict(_call(gui, 'prp.chan_handshake', ch_id=1, uid=str(row['uid'])), at=at, row_before={
        k: row.get(k) for k in ('call', 'state', 'handshake', 'hs_pending', 'listed')}))


BBS_TEXT = 'gc live local mail'


def _bbs_write(gui, finish):
    """ local GUI: a PN written in 'New message' and sent (bbs.msg_save send=True, as the window's Send) - to the
        peer's node at the peer's box: the forward queue of the station gets it """
    from gui.guiMain.ui_access import core_query_then
    from gui_compare import peer
    at = time.time()
    msg = {'sender': STATION, 'sender_bbs': f'{peer.A_BOX}.{peer.REGIO}', 'receiver': peer.P_NODE,
           'recipient_bbs': f'{peer.P_BOX}.{peer.REGIO}', 'subject': f'{BBS_TEXT} {time.strftime("%H%M%S")}',
           'cc_add': '', 'message_type': 'P', 'encoding': 'UTF-8', 'text': f'{BBS_TEXT}\r'}

    def done(ok, error, result):
        finish({'at': at, 'ok': ok, 'error_text': str(error or '')[:200], 'result': str(result)[:200]})
    ticket = core_query_then(gui, 'bbs.msg_save', done, msg=msg, send=True)
    if not ticket:
        finish({'error': 'bbs.msg_save not sent', 'at': at})


def _peer_report(core):
    """ what the station's core holds of the peer (a report for the log, nothing changed) """
    out = {}
    try:
        eng = core.get_routing_engine()
        out['links_up'] = sorted(str(p.call) for p in eng.db.peers if getattr(p, 'conn', None) is not None)
        out['nodes'] = sorted(str(n) for n in (eng.db.nodes or {}))[:40]
    except Exception as ex:      # noqa: BLE001 - a report
        out['routing'] = repr(ex)[:200]
    try:
        out['conns'] = [f'{c.my_call_str}>{c.to_call_str}' for c in core.get_all_connections().values()]
    except Exception as ex:      # noqa: BLE001
        out['conns'] = repr(ex)[:200]
    try:
        bbs = core.get_bbs()
        snap = dict(bbs.get_status_snapshot() or {}) if bbs is not None else {}
        out['bbs'] = {k: snap.get(k) for k in ('new', 'hold', 'queue', 'active')}
        out['bbs']['pn_new_station'] = bbs.get_new_pn_count_by_call(STATION) if bbs is not None else None
        out['bbs']['partners'] = [{k: p.get(k) for k in ('call', 'state', 'q_pn', 'q_bl', 'last_ok')}
                                  for p in snap.get('partners') or []]
    except Exception as ex:      # noqa: BLE001
        out['bbs'] = repr(ex)[:200]
    try:
        tr = _tracer(core)
        out['traces'] = len(tr.tracer_traces_get()) if tr is not None else None
    except Exception as ex:      # noqa: BLE001
        out['traces'] = repr(ex)[:200]
    return out


def _w1_step(milli):
    """ TESTWACHE R83 (onewire_view): the good sensor of the fake bus (GC_ONEWIRE_FAKE) gets a new reading, None =
        gone from the bus - nothing else; the sensor manager reads it at its interval (seed.W1_LOOP_S) """
    def act(gui, finish):
        from gui_compare import seed
        if not os.environ.get('GC_ONEWIRE_FAKE'):
            finish({'error': 'no fake 1-Wire bus (GC_ONEWIRE_FAKE): nothing written', 'at': time.time()})
            return
        at = time.time()
        finish({'at': at, 'dev': seed.W1_GOOD[-4:], 'wrote': seed.w1_fake_write(seed.W1_GOOD, milli)})
    return act


def _w1_watch(gui, finish):
    """ TESTWACHE R83 (onewire_view, real bus): nothing changes - the test only watches the readings """
    finish({'at': time.time(), 'watch': True})


def _w1_cfg(core):
    """ GCV-41 check: the core's 1-Wire config (read interval, sensors var -> path) """
    from cfg.popt_config import POPT_CFG
    return {'loop_timer': POPT_CFG.get_1wire_loop_timer(),
            'sensors': {k: str((v or {}).get('device_path', ''))[-4:] for k, v in POPT_CFG.get_1wire_sensor_cfg().items()}}


W1_SAVE_LOAD_S = 6.0
W1_SAVE_AFTER_S = 8.0


def _w1_save(gui, finish):
    """ GCV-41 check (remote side): the 1-Wire page of the settings window - what it shows (sensors, read interval),
        then another field changed (the last sensor taken off the list) and Save; the dialogs and monitor lines that
        come within W1_SAVE_AFTER_S """
    from tkinter import messagebox
    tm = gui.toplevel_manager if hasattr(gui, 'toplevel_manager') else None
    win = tm.open_settings_window('all_sett') if tm is not None else None
    if win is None or not win.show_tab('1-Wire'):
        finish({'error': 'settings window / page 1-Wire not there', 'at': time.time(),
                'tabs': sorted(getattr(win, '_win_tab', {}) or {})[:40] if win is not None else None})
        return
    seen, saved = [], {}

    def wrap(obj, name):
        old = getattr(obj, name)

        def rec(*a, **kw):
            seen.append(f'{name}: {" | ".join(str(x) for x in a[:2])}'[:300])
            return old(*a, **kw)
        setattr(obj, name, rec)
        saved[(obj, name)] = old

    def press():
        page = win.page('1-Wire')
        if page is None:
            finish({'error': 'page 1-Wire not built', 'at': time.time()})
            return
        shown = {k: str((v or {}).get('device_path', ''))[-4:] for k, v in dict(getattr(page, '_sensors', {})).items()}
        view = {k: str((v or {}).get('device_path', ''))[-4:]
                for k, v in dict(page.cfg_view().get_1wire_sensor_cfg()).items()}
        timer = page._timer_var.get()
        covered = [str(c) for c in page.winfo_children() if 'gcv20' in str(c)] + \
                  [str(c) for c in _children(page) if str(c).endswith('gcv20_unread_note')]
        for name in ('showwarning', 'showerror', 'showinfo'):
            wrap(messagebox, name)
        wrap(gui, 'sysMsg_to_monitor')
        if shown:
            last = sorted(shown)[-1]
            page._sensors = {k: v for k, v in page._sensors.items() if k != last}
            change = f'sensor {last} taken off'
        else:
            change = 'no sensor on the page: nothing to take off'
        at = time.time()
        ok = win._save_btn()

        def report():
            for (obj, name), old in saved.items():
                setattr(obj, name, old)
            finish({'at': at, 'shown_sensors': shown, 'cfg_view_sensors': view, 'timer_shown': timer,
                    'covered': covered, 'change': change, 'save_btn': ok, 'seen': seen[:8]})
        gui.main_win.after(int(W1_SAVE_AFTER_S * 1000), report)
    gui.main_win.after(int(W1_SAVE_LOAD_S * 1000), press)


def _children(w):
    out, stack = [], [w]
    while stack:
        cur = stack.pop()
        try:
            kids = cur.winfo_children()
        except Exception:       # noqa: BLE001 - a widget that went
            kids = []
        out.extend(kids)
        stack.extend(kids)
    return out


LIVE.update({
    'live_w1_cfg': _core_step(_w1_cfg),
    'live_w1_save': _w1_save,
    'live_w1_value': _w1_step(23400),
    'live_w1_gone': _w1_step(None),
    'live_w1_back': _w1_step(21500),
    'live_w1_watch': _w1_watch,
})


LIVE.update({
    'live_tracer_send': _cmd('aprs.tracer_send'),
    'live_tracer_pos': _core_step(_tracer_pos),
    'live_tracer_echo': _core_step(_tracer_echo),
    'live_peer_connect': _connect_peer,
    'live_prp_handshake': _prp_handshake,
    'live_bbs_write': _bbs_write,
    'live_peer_report': _core_step(_peer_report),
})


for _area in CFG_FIELDS:
    LIVE[f'live_cfg_{_area}'] = _core_step(_cfg_change(_area))
    LIVE[f'live_cfg_value_{_area}'] = _core_step(_cfg_value(_area))


def register():
    from gui_compare import actions
    actions.ACTIONS.update(LIVE)


register()
