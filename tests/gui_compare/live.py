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


for _area in CFG_FIELDS:
    LIVE[f'live_cfg_{_area}'] = _core_step(_cfg_change(_area))
    LIVE[f'live_cfg_value_{_area}'] = _core_step(_cfg_value(_area))


def register():
    from gui_compare import actions
    actions.ACTIONS.update(LIVE)


register()
