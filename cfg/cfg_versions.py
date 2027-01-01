"""
cfg/cfg_versions.py: one version number per config area (Fern-GUI S2, SKIZZE_FERN_GUI §3.3, DEV-Config).

An area is a top level key of the main config (port_cfgs, stat_cfgs, bbs_main, aprs_ais, routing ...).
Every writer of Main_CFG counts its areas up by itself (the @_locked wrapper in cfg/popt_config.py looks the
method up in WRITER_AREAS), so the config mirror (cfg/cfg_mirror.py) only compares one int per area to know
whether its copy is still current, and DEV-Core publishes cfg_changed(area, version) from a listener.

Rules:
- A version only grows. It starts at 0 for every area in each process; `epoch` tells two processes apart
  (a remote GUI that sees another epoch reads everything again).
- Listeners run after the write, outside the config lock, in the writer's thread. A listener must be quick;
  an exception in it is logged (throttled) and never reaches the writer.
- Nested writers (a locked setter calling another one) fire once, when the outermost one returns.
"""
import logging
import threading
import uuid

logger = logging.getLogger(__name__)

# Main_CFG writer -> areas it changes. ARG0 marks set_CFG_by_key: the area is its first argument.
ARG0 = object()
WRITER_AREAS = {
    'set_routing_cfg':          ('routing',),
    'set_security_cfg':         ('security',),
    'set_logging_cfg':          ('log_cfg',),
    'set_unit_cfg':             ('unit_cfg',),
    'set_converse_cfg':         ('converse',),
    'set_dx_mode_cfg':          ('dx_mode_cfg',),
    'set_automation_rules_cfg': ('automation_rules_cfg',),
    'set_planner_cfg':          ('planner_cfg',),
    'set_net_inventory_cfg':    ('net_inventory',),
    'set_guestbook_cfg':        ('guestbook',),
    'set_printer_cfg':          ('printer_cfg',),
    'set_ext_process_cfg':      ('ext_process',),
    'set_txlock_cfg':           ('txlock_cfg',),
    'set_ft_cfg':               ('ft_cfg',),
    'set_db_cfg':               ('db_cfg',),
    'set_db_maint_cfg':         ('db_maint_cfg',),
    'set_web_cfg':              ('web',),
    'set_web_listener':         ('web',),
    'set_notify_cfg':           ('notify',),
    'set_mqtt_cfg':             ('mqtt_cfg',),
    'set_plot_export_cfg':      ('plot_export_cfg',),
    'set_cli_alias_cfg':        ('cli_alias',),
    'set_rx_echo_links':        ('rx_echo_cfg',),
    'set_rx_echo_cfg':          ('rx_echo_cfg',),
    'set_CFG_by_key':           ARG0,
    'set_first_setup':          ('first_setup',),
    'set_CFG_MH':               ('mh_cfg',),
    'set_CFG_aprs_ais':         ('aprs_ais',),
    'set_CFG_aprs_srv':         ('aprs_srv',),
    'set_station_info_cfg':     ('station_info',),
    'set_CFG_mail_srv':         ('bbs_mail_servers',),
    'set_CFG_aprs_igate':       ('aprs_igate',),
    'set_CFG_aprs_digi':        ('aprs_digi',),
    'set_guiCFG_style_name':    ('gui_main_parm',),
    'set_guiCFG_language':      ('gui_main_parm',),
    'set_guiCFG_locator':       ('gui_main_parm',),
    'set_guiCFG_qth':           ('gui_main_parm',),
    'save_guiPARM_main':        ('gui_main_parm',),
    'set_guiPARM_main':         ('gui_main_parm',),
    'set_f_text_f_id':          ('gui_main_parm',),
    'save_guiCH_VARS':          ('gui_channel_vars',),
    'set_pacman_data':          ('gui_pacman',),
    'set_netplan_data':         ('netplan',),
    'set_net_live_edges':       ('net_live_edges',),
    'set_Beacon_tasks':         ('beacon_tasks',),
    'set_dualPort_CFG':         ('dualPort_cfg',),
    'set_portGroup_CFG':        ('portGroup_cfg', 'dualPort_cfg'),
    'set_digi_CFG':             ('digi_cfg',),
    'set_digi_CFG_f_call':      ('digi_cfg',),
    'del_digi_CFG_fm_call':     ('digi_cfg',),
    'del_pipe_CFG_fm_CallPort': ('pipe_cfgs',),
    'set_pipe_CFG':             ('pipe_cfgs',),
    'del_pipe_CFG':             ('pipe_cfgs',),
    'del_pipe_CFG_fm_call':     ('pipe_cfgs',),
    'set_stat_CFG_fm_conf':     ('stat_cfgs',),
    'del_stat_CFG_fm_call':     ('stat_cfgs', 'digi_cfg', 'pipe_cfgs'),
    'set_port_CFG_fm_id':       ('port_cfgs',),
    'add_station_call_to_port': ('port_cfgs', 'stat_cfgs'),
    'del_port_CFG_fm_id':       ('port_cfgs', 'portGroup_cfg', 'dualPort_cfg'),
    'set_MCast_CFG':            ('mcast_cfg',),
    'set_1wire_sensor_cfg':     ('1wire_cfg',),
    'set_1wire_loop_timer':     ('1wire_cfg',),
    'set_gpio_cfg':             ('gpio_cfg',),
    'set_BBS_cfg':              ('bbs_main',),
    'set_fwd_statistics':       ('bbs_fwd_statistics',),
    'set_conn_hist':            ('conn_history',),
    'set_block_list':           ('block_list',),
    'set_global_rights':        ('glb_rights',),
    'set_prp_cfg':              ('prp_cfg',),
    'set_right_level_tab':      ('right_level_tab',),
    'merge_into_right_level_tab': ('right_level_tab',),
}


def writer_areas(name: str, args: tuple) -> tuple:
    """ Areas the Main_CFG method `name` changes with positional `args`; () for a reader. """
    areas = WRITER_AREAS.get(name, ())
    if areas is ARG0:
        return (args[0],) if args and isinstance(args[0], str) else ()
    return areas


class AreaVersions:
    """ Version counter per area, thread safe. Main_CFG owns one (POPT_CFG.versions). """

    def __init__(self):
        self._lock = threading.Lock()
        self._versions = {}
        self._listeners = []
        self._local = threading.local()        # per thread: nesting depth + areas waiting to be announced
        self.epoch = uuid.uuid4().hex[:12]

    # -- reading
    def get(self, area: str) -> int:
        return self._versions.get(area, 0)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._versions)

    # -- counting (Main_CFG writers; DEV-Core needs none of these)
    def enter(self):
        self._local.depth = getattr(self._local, 'depth', 0) + 1

    def leave(self):
        """ End of one writer call. The outermost one announces the changed areas (outside the config lock). """
        depth = getattr(self._local, 'depth', 1) - 1
        self._local.depth = depth
        if depth > 0:
            return
        pending = getattr(self._local, 'pending', None)
        if not pending:
            return
        self._local.pending = []
        for area, version in pending:
            self._announce(area, version)

    def bump(self, *areas) -> dict:
        """ Count each area up by one. Inside a writer the announcement waits for leave(), else it runs now. """
        done = {}
        with self._lock:
            for area in areas:
                if not isinstance(area, str) or area in done:
                    continue
                version = self._versions.get(area, 0) + 1
                self._versions[area] = version
                done[area] = version
        if getattr(self._local, 'depth', 0) > 0:
            pending = getattr(self._local, 'pending', None)
            if pending is None:
                pending = self._local.pending = []
            pending.extend(done.items())
        else:
            for area, version in done.items():
                self._announce(area, version)
        return done

    # -- listeners (DEV-Core: cfg_changed on the bus)
    def add_listener(self, fn):
        """ fn(area, version) after every change; runs in the writer's thread, outside the config lock. """
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def remove_listener(self, fn):
        with self._lock:
            if fn in self._listeners:
                self._listeners.remove(fn)

    def _announce(self, area: str, version: int):
        with self._lock:
            listeners = tuple(self._listeners)
        for fn in listeners:
            try:
                fn(area, version)
            except Exception as e:      # a listener never breaks a config writer
                from cfg.log_helpers import log_throttled
                log_throttled(logger, logging.WARNING, f'cfg_versions_listener:{getattr(fn, "__name__", fn)}',
                              f"Config versions: listener {getattr(fn, '__name__', fn)!r} failed: {e!r}")
