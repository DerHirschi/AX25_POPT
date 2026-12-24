"""
TkAdapter: serves the methods of today's Tk main window (gui/guiMain) from UI events (S1).

The adapter knows method names only, it imports nothing from gui/ and no toolkit. A method the window does not
have is skipped (like the hasattr checks of the direct calls it replaces). Each S1 job moves its call sites to
events; their kinds are mapped here, so the window keeps working unchanged until DEV-GUI collects the events
itself (U8).
"""
from cfg.logger_config import logger

# alarm name -> (method when on, method when off)
ALARM_METHODS = {
    'dx':        ('dx_alarm', 'reset_dx_alarm'),
    'aprs_mail': ('set_aprsMail_alarm', 'reset_aprsMail_alarm'),
    'pms_mail':  ('pmsMail_alarm', 'reset_pmsMail_alarm'),
    'pms_fwd':   ('pmsFwd_alarm', 'reset_pmsFwd_alarm'),
    'tracer':    ('tracer_alarm', 'reset_tracer_alarm'),
    'diesel':    ('set_diesel', 'reset_diesel'),
    'bell':      ('set_noty_bell', 'reset_noty_bell_alarm'),
}

# aprs_tree 'tree' -> method of the APRS monitor window (S1 U7)
APRS_TREE_METHODS = {
    'igate': 'igate_tree_update',
    'digi':  'digi_tree_update',
}

# channel_changed 'what' -> method
CHANNEL_METHODS = {
    'status':  'ch_status_update',
    'buttons': 'conn_btn_update',
    'channel': 'on_channel_status_change',
}


class TkAdapter:

    def __init__(self, gui):
        self._gui = gui
        self._unknown = set()

    def __call__(self, kind: str, fields: dict):
        fnc = getattr(self, '_ev_' + kind, None)
        if fnc is None:
            if kind not in self._unknown:
                self._unknown.add(kind)
                logger.warning(f"UI events: Tk adapter has no mapping for '{kind}', skipped")
            return
        fnc(fields)

    def _call(self, method: str, *args, **kwargs):
        fnc = getattr(self._gui, method, None)
        if callable(fnc):
            return fnc(*args, **kwargs)
        return None

    # ------------------------------------------------------------ kinds
    def _ev_alarm(self, f: dict):
        on_off = ALARM_METHODS.get(f.get('name'))
        if on_off is None:
            raise ValueError(f"unknown alarm {f.get('name')!r}")
        if not f.get('on'):
            self._call(on_off[1])
        elif f.get('name') == 'bell':
            self._call(on_off[0], f.get('ch_id'), f.get('text', ''))
        else:
            self._call(on_off[0])

    def _ev_sysmsg(self, f: dict):
        if f.get('target', 'monitor') == 'qso':
            self._call('sysMsg_to_qso', data=f.get('text', ''), ch_index=f.get('ch_id'))
        else:
            self._call('sysMsg_to_monitor', f.get('text', ''))

    def _ev_channel_changed(self, f: dict):
        method = CHANNEL_METHODS.get(f.get('what'))
        if method is None:
            raise ValueError(f"unknown channel change {f.get('what')!r}")
        self._call(method)

    def _ev_livepath(self, f: dict):
        if f.get('reset'):
            self._call('resetHome_LivePath_plot', ch_id=f.get('ch_id'))
        else:
            self._call('add_LivePath_plot', node=f.get('node'), ch_id=f.get('ch_id'),
                       port_id=f.get('port_id'), path=list(f.get('path') or ()))

    def _ev_port_block_hit(self, f: dict):
        self._call('set_port_block_warning')

    # ---- APRS (S1 U7): the APRS monitor window of today; no window open -> nothing to do (as before)
    def _aprs_mon(self, method: str, *args):
        mon = self._call('get_ais_mon_gui')
        fnc = getattr(mon, method, None)
        if callable(fnc):
            fnc(*args)

    def _ev_aprs_monitor(self, f: dict):
        self._aprs_mon('pack_to_mon', f.get('pack') or {})

    def _ev_aprs_tree(self, f: dict):
        method = APRS_TREE_METHODS.get(f.get('tree'))
        if method is None:
            raise ValueError(f"unknown APRS tree {f.get('tree')!r}")
        self._aprs_mon(method, f.get('pack') or {})

    def _ev_aprs_tab(self, f: dict):
        if f.get('tab') == 'node':
            self._aprs_mon('update_node_tab', f.get('node'), f.get('obj'))
        elif f.get('tab') == 'igate':
            self._aprs_mon('update_igate_tab', f.get('call', ''))
        else:
            raise ValueError(f"unknown APRS tab {f.get('tab')!r}")

    def _ev_aprs_ais_changed(self, f: dict):
        """ the APRS-IS object was built anew (popt_core): the monitor takes it again """
        self._aprs_mon('set_ais_obj')

    def _ev_aprs_msg(self, f: dict):
        self._call('update_aprs_msg_win', f.get('pack') or {})

    def _ev_save_all(self, f: dict):
        """ U3: autosave of the core. True from the window: its save task requests the config save after the GUI
        state (CONFIG-24). Anything else (quitting, a window without the task): the config save is requested here,
        exactly once, as the core did before when the window did not answer True """
        if self._call('add_save_all_data_task') is not True:
            from cfg.popt_config import POPT_CFG
            POPT_CFG.request_save()

    def _ev_job_done(self, f: dict):
        """ the Tk window has no job display: the caller of submit() learns the result from its own code """
        return None

    def _ev_resync(self, f: dict):
        """ events were lost (queue overflow): refresh what the window shows from the core's state """
        self._call('ch_status_update')
        self._call('conn_btn_update')

    def _ev_prp(self, f: dict):
        """ PRP (U3, U6): handshake init, remote monitor data, response of the remote station """
        kind, uid = f.get('kind'), f.get('uid')
        if kind == 'init':
            self._call('init_popt_remote', uid)
        elif kind == 'remote_mon':
            self._call('remote_monitor_update_gui', f.get('data'), uid)
        elif kind == 'response':
            self._call('prp_response_update', f.get('data'), uid)
        else:
            raise ValueError(f"unknown prp kind {kind!r}")
