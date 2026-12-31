"""
cfg/cfg_mirror.py: config mirror on the GUI side (Fern-GUI S2, SKIZZE_FERN_GUI §3.3, DEV-Config).

The GUI reads the config only through a CfgMirror. It has the same reading methods as POPT_CFG
(get_port_CFGs, get_CFG_aprs_ais, global_rights ...), so a GUI module changes only its import. Writing goes
through the command cfg.set (DEV-Core, core/ui_port): CfgMirror.set(area, value).

Local (S2): a thin wrapper over the real POPT_CFG.
- It keeps one deep copy per reading call (method + arguments) together with the version of its area
  (cfg/cfg_versions.py). A read compares one int; a new copy is made only after the area changed, so reads in
  tick loops (system scheme, side bar) stay cheap.
- The copy is shared by all callers of the same reading call: never change it in place. tampered() finds copies
  that were changed anyway (watch of DEV-Testwache, DEV-Core SOLL S2).
Remote (PRIO 172): a network client's mirror reads a copy of the core's config (cfg/cfg_remote_copy.py: cfg.get per
area, the core's versions and epoch; on_cfg_changed reads the area again); writes go as cfg.patch of the changed
paths with version and epoch. The GUI's own areas (GUI_AREAS) stay those of this computer.

For DEV-Core (cfg.get / cfg.set / cfg_changed in core/ui_port, names agreed in CORE>CONFIG-31):
- POPT_CFG.cfg_areas()                          -> tuple of area names
- POPT_CFG.get_area(area)                       -> (version, copy in wire form); ValueError for an unknown area
- POPT_CFG.set_area(area, value, base_version)  -> new version; StaleVersion(ValueError) if base_version is old,
  ValueError for an unknown area, a GUI/meta area or a wrong value. Applied through the area's own setter
  (normalized), not saved: the caller plans the autosave. Taking it over into running parts (port.apply_cfg,
  security reload ...) stays with DEV-Core.
- POPT_CFG.set_areas([{'area', 'value', 'base_version'}, ...]) -> {area: new version}; all or nothing: everything
  checked first, then written (cfg.set_many). StaleVersion names every stale area.
- POPT_CFG.add_change_listener(fn(area, version)): after every change of an area, from the writer's thread,
  outside the config lock; fn must not block.
Module level, same rules: read_area(area) -> {'area', 'version', 'value'}, apply_set(...) -> (ok, error, version).

Wire form (to_wire / from_wire): the facade carries plain data only (core/ui_port/plain: str, int, float, bool,
None, dict, list). The config has bytes (KISS init/end commands, AUTOMAIL header) and tuples (parm_PortParm,
axip_add, ...) that must come back as they were (a socket address must stay a tuple). get_area hands the value
out in wire form; set_area / set_areas / apply_set* take the wire form or the plain config value alike (from_wire
leaves a value without tags as it is). A bytes value becomes {WIRE_BYTES: hex}, a tuple {WIRE_TUPLE: [...]}, a
config dict that happens to look like a tag {WIRE_DICT: {...}}. KOORDINATION>CORE-273 (live: cfg.get failed with
'not plain data: datetime'): a datetime becomes {WIRE_DATETIME: isoformat}, a date {WIRE_DATE: isoformat}, a
timedelta {WIRE_TIMEDELTA: [days, seconds, microseconds]} - back as the same type, never a one-way str().

Writing from a window (Fern-GUI S2 Auftrag 4): CfgMirror.transaction().
    with mirror.transaction() as tx:            # nested calls (settings window + its tabs) share one transaction
        tx.set_digi_CFG(new)                    # every Main_CFG method, writing and reading, on a copy
        tx.get_digi_CFG()                       # reads see the writes of this transaction
    # end of the outermost block: one cfg.set per changed area (base version: the one at the start), GUI areas
    # locally (set_gui). An exception in the block discards everything.
The writers run unchanged (same normalizing, same areas) on a copy of the config, in a class whose file and
logging side effects are switched off (TX_NOOP_FUNCS / TX_NOOP_METHODS); the core repeats them when it applies
the area (set_area -> the area setter). Removing a port or station record is refused by cfg.set (own commands).
Without a client (no UI port: tests, a window without the main window) the areas are applied here through
apply_set, synchronously, the same checks as the core's cfg.set.
"""
import contextlib
import copy
import datetime
import functools
import hashlib
import logging
import pickle
import threading
import types

from cfg.cfg_migrate import SCHEMA_KEY, STEPS_KEY

logger = logging.getLogger(__name__)

WIRE_BYTES = '__bytes__'        # wire form (to_wire): {WIRE_BYTES: hex}
WIRE_TUPLE = '__tuple__'        # {WIRE_TUPLE: [items]}
WIRE_DICT = '__dict__'          # {WIRE_DICT: {...}}: a config dict whose only key is one of these tags
WIRE_DATETIME = '__datetime__'  # {WIRE_DATETIME: isoformat()} (CORE-273)
WIRE_DATE = '__date__'          # {WIRE_DATE: isoformat()}
WIRE_TIMEDELTA = '__timedelta__'    # {WIRE_TIMEDELTA: [days, seconds, microseconds]}
WIRE_TAGS = (WIRE_BYTES, WIRE_TUPLE, WIRE_DICT, WIRE_DATETIME, WIRE_DATE, WIRE_TIMEDELTA)


def to_wire(value):
    """ the config value as plain data for the facade (new objects; see the module text).
    GCV-80 (live: cfg.get 'not plain data: datetime.datetime'): core/ui_port/plain walks every dict, list and tuple
    (isinstance), so this walks them alike - an OrderedDict / defaultdict, a list subclass or a namedtuple of the
    config with a datetime in it comes as a plain dict / list / tagged tuple, its datetime tagged; a datetime
    subclass as a datetime """
    if isinstance(value, (dict, types.MappingProxyType)):
        out = {key: to_wire(item) for key, item in value.items()}
        if len(out) == 1 and next(iter(out)) in WIRE_TAGS:
            return {WIRE_DICT: out}
        return out
    if isinstance(value, list):
        return [to_wire(item) for item in value]
    if isinstance(value, tuple):
        return {WIRE_TUPLE: [to_wire(item) for item in value]}
    if isinstance(value, (bytes, bytearray)):
        return {WIRE_BYTES: bytes(value).hex()}
    if isinstance(value, datetime.datetime):         # before date: a datetime is a date
        return {WIRE_DATETIME: value.isoformat()}
    if isinstance(value, datetime.date):
        return {WIRE_DATE: value.isoformat()}
    if isinstance(value, datetime.timedelta):
        return {WIRE_TIMEDELTA: [value.days, value.seconds, value.microseconds]}
    return value


def from_wire(value):
    """ the config value back from its wire form; a value without tags comes back as a deep copy of itself """
    kind = type(value)
    if kind is dict:
        if len(value) == 1:
            (key, item), = value.items()
            if key == WIRE_BYTES and type(item) is str:
                return bytes.fromhex(item)
            if key == WIRE_TUPLE and type(item) in (list, tuple):
                return tuple(from_wire(x) for x in item)
            if key == WIRE_DICT and type(item) is dict:
                return {k: from_wire(x) for k, x in item.items()}
            back = _time_from_wire(key, item)
            if back is not None:
                return back
        return {key: from_wire(item) for key, item in value.items()}
    if kind is list:
        return [from_wire(item) for item in value]
    if kind is tuple:
        return tuple(from_wire(item) for item in value)
    return copy.deepcopy(value)

def _time_from_wire(key, item):
    """ CORE-273: a datetime / date / timedelta tag back as its type; None if it is none (then a plain dict).
    A malformed one is a ValueError (set_area: ERR_INVALID), as a bytes tag that is no hex """
    if key == WIRE_DATETIME and type(item) is str:
        return datetime.datetime.fromisoformat(item)
    if key == WIRE_DATE and type(item) is str:
        return datetime.date.fromisoformat(item)
    if key == WIRE_TIMEDELTA and type(item) in (list, tuple) and len(item) == 3 \
            and all(type(x) is int for x in item):
        try:
            return datetime.timedelta(days=item[0], seconds=item[1], microseconds=item[2])
        except OverflowError:
            raise ValueError('timedelta out of range') from None
    return None


VERSION_KEY = 'popt_ver'        # same key as cfg/popt_config.VERSION_KEY (no import: that module loads the config)
CONST = None                    # reading call that does not depend on any area (factory values)
ARG0 = 'arg0'                   # the area is the first argument (get_CFG_by_key)

# reading method of Main_CFG -> area it reads
READER_AREAS = {
    'get_routing_cfg':          'routing',
    'get_security_cfg':         'security',
    'get_logging_cfg':          'log_cfg',
    'get_unit_cfg':             'unit_cfg',
    'get_converse_cfg':         'converse',
    'get_dx_mode_cfg':          'dx_mode_cfg',
    'get_automation_rules_cfg': 'automation_rules_cfg',
    'get_planner_cfg':          'planner_cfg',
    'get_net_inventory_cfg':    'net_inventory',
    'get_guestbook_cfg':        'guestbook',
    'get_printer_cfg':          'printer_cfg',
    'get_ext_process_cfg':      'ext_process',
    'get_txlock_cfg':           'txlock_cfg',
    'get_ft_cfg':               'ft_cfg',
    'get_db_cfg':               'db_cfg',
    'get_db_maint_cfg':         'db_maint_cfg',
    'get_web_cfg':              'web',
    'get_notify_cfg':           'notify',
    'get_mqtt_cfg':             'mqtt_cfg',
    'get_plot_export_cfg':      'plot_export_cfg',
    'get_cli_alias_cfg':        'cli_alias',
    'get_rx_echo_links':        'rx_echo_cfg',
    'get_CFG_by_key':           ARG0,
    'get_default_CFG_by_key':   CONST,
    'get_first_setup':          'first_setup',
    'get_CFG_MH':               'mh_cfg',
    'get_CFG_aprs_ais':         'aprs_ais',
    'get_CFG_aprs_srv':         'aprs_srv',
    'get_station_info_cfg':     'station_info',     # station map MAP (P159)
    'get_CFG_mail_srv':         'bbs_mail_servers',
    'get_APRS_beacon_cfg':      'aprs_ais',
    'get_CFG_aprs_igate':       'aprs_igate',
    'get_CFG_aprs_digi':        'aprs_digi',
    'get_guiCFG_style_name':    'gui_main_parm',
    'get_guiCFG_language':      'gui_main_parm',
    'get_guiCFG_text_size':     'gui_main_parm',
    'get_guiCFG_textWin_pos':   'gui_main_parm',
    'get_guiCFG_locator':       'gui_main_parm',
    'get_guiCFG_qth':           'gui_main_parm',
    'load_guiPARM_main':        'gui_main_parm',
    'get_guiPARM_main_param_by_key': 'gui_main_parm',
    'get_f_text_fm_id':         'gui_main_parm',
    'load_guiCH_VARS':          'gui_channel_vars',
    'get_pacman_data':          'gui_pacman',
    'get_netplan_data':         'netplan',
    'get_net_live_edges':       'net_live_edges',   # runtime area of the core (NETZ_LAGEBILD 4.4); cfg.* stays local
    'get_Beacon_tasks':         'beacon_tasks',
    'get_dualPort_CFG':         'dualPort_cfg',
    'get_portGroup_CFG':        'portGroup_cfg',
    'get_digi_CFG':             'digi_cfg',
    'get_digi_CFG_for_Call':    'digi_cfg',
    'get_digi_is_enabled':      'digi_cfg',
    'get_digi_default_CFG':     CONST,
    'get_pipe_CFG':             'pipe_cfgs',
    'get_pipe_CFG_fm_UID':      'pipe_cfgs',
    'get_conn_pipe_CFG':        'pipe_cfgs',
    'get_stat_CFGs_by_typ':     'stat_cfgs',
    'get_stat_CFGs':            'stat_cfgs',
    'get_stat_CFG_fm_call':     'stat_cfgs',
    'get_station_text_cfg':     'stat_cfgs',
    'get_stat_CFG_keys':        'stat_cfgs',
    'get_port_CFGs':            'port_cfgs',
    'get_port_CFG_fm_id':       'port_cfgs',
    'get_stationCalls_fm_port': 'port_cfgs',
    'get_all_stationCalls':     'port_cfgs',
    'get_MCast_CFG':            'mcast_cfg',
    'get_MCast_CH_CFGs':        'mcast_cfg',
    'get_MCast_server_call':    'stat_cfgs',
    'get_1wire_sensor_cfg':     '1wire_cfg',
    'get_1wire_loop_timer':     '1wire_cfg',
    'get_gpio_cfg':             'gpio_cfg',
    'get_BBS_cfg':              'bbs_main',
    'get_BBS_FWD_cfg':          'bbs_main',
    'get_BBS_AutoMail_cfg':     'bbs_main',
    'get_fwd_statistics':       'bbs_fwd_statistics',
    'get_conn_hist':            'conn_history',
    'get_block_list':           'block_list',
    'get_block_list_by_id':     'block_list',
}
# properties of Main_CFG (read without call)
PROPERTY_AREAS = {
    'global_rights':    'glb_rights',
    'prp_cfg':          'prp_cfg',
    'right_level_tab':  'right_level_tab',
}

# GUI's own config (Art H): read through the mirror, but never sent to the core with cfg.set. It moves into a
# file on the GUI computer later (Q12); until then the GUI writes it locally (CfgMirror.set_gui).
GUI_AREAS = frozenset(('gui_main_parm', 'gui_channel_vars', 'gui_pacman', 'netplan'))
# layout keys of the file: never set from outside
META_AREAS = frozenset((SCHEMA_KEY, STEPS_KEY, VERSION_KEY, 'cli_rights'))

# area -> setter of Main_CFG that takes the whole area value (normalizing). Others: set_CFG_by_key.
AREA_SETTERS = {
    'routing':              'set_routing_cfg',
    'security':             'set_security_cfg',
    'log_cfg':              'set_logging_cfg',
    'unit_cfg':             'set_unit_cfg',
    'converse':             'set_converse_cfg',
    'dx_mode_cfg':          'set_dx_mode_cfg',
    'automation_rules_cfg': 'set_automation_rules_cfg',
    'planner_cfg':          'set_planner_cfg',
    'net_inventory':        'set_net_inventory_cfg',
    'guestbook':            'set_guestbook_cfg',
    'printer_cfg':          'set_printer_cfg',
    'ext_process':          'set_ext_process_cfg',
    'ft_cfg':               'set_ft_cfg',
    'db_cfg':               'set_db_cfg',
    'db_maint_cfg':         'set_db_maint_cfg',
    'web':                  'set_web_cfg',
    'notify':               'set_notify_cfg',
    'mqtt_cfg':             'set_mqtt_cfg',
    'plot_export_cfg':      'set_plot_export_cfg',
    'cli_alias':            'set_cli_alias_cfg',
    'rx_echo_cfg':          'set_rx_echo_cfg',
    'first_setup':          'set_first_setup',
    'mh_cfg':               'set_CFG_MH',
    'aprs_ais':             'set_CFG_aprs_ais',
    'aprs_srv':             'set_CFG_aprs_srv',
    'station_info':         'set_station_info_cfg',     # P159: normalized, audited
    'bbs_mail_servers':     'set_CFG_mail_srv',
    'aprs_igate':           'set_CFG_aprs_igate',
    'aprs_digi':            'set_CFG_aprs_digi',
    'beacon_tasks':         'set_Beacon_tasks',
    'dualPort_cfg':         'set_dualPort_CFG',
    'portGroup_cfg':        'set_portGroup_CFG',
    'digi_cfg':             'set_digi_CFG',
    'mcast_cfg':            'set_MCast_CFG',
    'gpio_cfg':             'set_gpio_cfg',
    'bbs_main':             'set_BBS_cfg',
    'conn_history':         'set_conn_hist',
    'block_list':           'set_block_list',
    'glb_rights':           'set_global_rights',
    'prp_cfg':              'set_prp_cfg',
    'right_level_tab':      'set_right_level_tab',
}
# records of these areas are set one by one; removing one has its own command (it removes more than the record)
RECORD_AREAS = ('port_cfgs', 'stat_cfgs')

# Main_CFG methods for DEV-Core's facade (no reading method of the mirror)
FACADE_METHODS = ('cfg_areas', 'get_area', 'set_area', 'set_areas', 'add_change_listener',
                  'remove_change_listener')

ERR_UNKNOWN = 'unknown_area'
ERR_NOT_SETTABLE = 'not_settable'
ERR_STALE = 'stale'
ERR_INVALID = 'invalid'


class StaleVersion(ValueError):
    """ cfg.set with a base_version that is no longer the current one (another GUI, Web, console or the core
    changed the area meanwhile): read again, then set. """


class MirrorWriteError(RuntimeError):
    """ A GUI module called a writing method on the mirror: writing goes through cfg.set (CfgMirror.set). """


def _main_cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def known_areas(cfg=None) -> frozenset:
    cfg = cfg or _main_cfg()
    found = set(getattr(cfg, '_default_cfg_tab', {})) | set(getattr(cfg, '_config', {}))
    found.update(a for a in READER_AREAS.values() if a not in (CONST, ARG0))
    found.update(PROPERTY_AREAS.values())
    return frozenset(found)


def _area_value(cfg, area):
    value = cfg.get_CFG_by_key(area)
    if value is None:
        value = cfg.get_default_CFG_by_key(area)
    return value


def read_area(area: str, cfg=None) -> dict:
    """ cfg.get: the whole area as a deep copy with its version, both read under the config lock.
    Unknown area: value None, version 0. """
    cfg = cfg or _main_cfg()
    if area not in known_areas(cfg):
        return {'area': area, 'version': 0, 'value': None}
    with cfg._cfg_lock:
        version = cfg.versions.get(area)
        value = copy.deepcopy(_area_value(cfg, area))
    return {'area': area, 'version': version, 'value': value}


def _same_kind(new, old) -> bool:
    if old is None:
        return True
    if isinstance(old, bool) or isinstance(new, bool):
        return isinstance(new, bool) and isinstance(old, bool)
    for kind in (dict, list, tuple, str, int, float):
        if isinstance(old, kind):
            return isinstance(new, (list, tuple)) if kind in (list, tuple) else isinstance(new, kind)
    return True


def _check_paths(area, value, old=None) -> str:
    """ CORE-264 (E13.88): '' or why a pipe area cannot be set - the path rule of core/pipe/paths at every way that
    stores it (cfg.set, cfg.patch, cfg.set_many; the same rule as pipe.save and the local dialog, no more). Only
    the pipe key, the field and the reason, never the path. Errors: refused (fail closed) """
    from cfg.dir_rule import DIR_FIELDS, area_refusal as dir_refusal
    if area in DIR_FIELDS:              # R83: rx_dir / backup_dir never inside the PoPT folder or data/
        return dir_refusal(area, value, old)
    if area != 'pipe_cfgs':
        return ''
    from core.pipe.paths import area_refusal
    return area_refusal(value)


def _check_records(cfg, area, value) -> str:
    """ '' if the records of port_cfgs/stat_cfgs can be set as they are, else the reason """
    current = _area_value(cfg, area) or {}
    missing = [k for k in current if k not in value]
    if missing:
        return f"records missing (removing has its own command): {missing!r}"
    for key, rec in value.items():
        if not isinstance(rec, dict) or not rec:
            return f"record {key!r} is no dict"
        if area == 'port_cfgs':
            if not isinstance(key, int) or isinstance(key, bool) or not rec.get('parm_PortTyp', ''):
                return f"port {key!r}: no port id or no port type"
        elif rec.get('stat_parm_Call', '') != key:
            return f"station {key!r}: stat_parm_Call differs"
    return ''


def _apply(cfg, area, value) -> bool:
    if area == 'port_cfgs':
        return all(cfg.set_port_CFG_fm_id(pid, rec) is not False for pid, rec in value.items())
    if area == 'stat_cfgs':
        return all(cfg.set_stat_CFG_fm_conf(rec) is not False for rec in value.values())
    if area in ('pms_signatures', 'pms_quote'):
        from cfg import pms_compose_cfg as pms
        norm = pms.normalize_pms_signatures_cfg if area == 'pms_signatures' else pms.normalize_pms_quote_cfg
        cfg.set_CFG_by_key(area, norm(value))
        return True
    if area == 'pms_footer':
        from cfg import pms_footer_cfg
        cfg.set_CFG_by_key(area, pms_footer_cfg.normalize(value))      # mail footer (PRIO 90)
        return True
    setter = AREA_SETTERS.get(area)
    if setter:
        return getattr(cfg, setter)(value) is not False
    cfg.set_CFG_by_key(area, value)
    return True


def set_area(cfg, area: str, value, base_version: int) -> int:
    """ Main_CFG.set_area (DEV-Core's cfg.set): apply a whole area, return its new version. No save: the caller
    plans the autosave. Raises StaleVersion if base_version is old, ValueError for any other refusal. """
    ok, error, version = apply_set(area, value, base_version, cfg=cfg, save=False)
    if ok:
        return version
    if error == ERR_STALE:
        raise StaleVersion(f"{area}: base version {base_version}, current {version}")
    raise ValueError(f"{area}: {error}")


def apply_set(area: str, value, base_version: int, cfg=None, save=True) -> tuple:
    """ cfg.set: apply a whole area if base_version is still the current version. -> (ok, error, version)
    The caller (DEV-Core) runs it in the core tick and does the takeover into running parts after ok. """
    cfg = cfg or _main_cfg()
    versions = cfg.versions
    if area not in known_areas(cfg):
        return False, ERR_UNKNOWN, 0
    if area in META_AREAS or area in GUI_AREAS:
        return False, ERR_NOT_SETTABLE, versions.get(area)
    try:
        value = from_wire(value)
    except ValueError:                  # a bytes tag that is no hex
        return False, ERR_INVALID, versions.get(area)
    versions.enter()        # announce cfg_changed after the lock is released
    try:
        with cfg._cfg_lock:
            current = versions.get(area)
            if base_version != current:
                return False, ERR_STALE, current
            if not _same_kind(value, _area_value(cfg, area)):
                return False, ERR_INVALID, current
            if area in RECORD_AREAS:
                reason = _check_records(cfg, area, value)
                if reason:
                    logger.warning(f"Config mirror: cfg.set {area} refused: {reason}")
                    return False, ERR_INVALID, current
            reason = _check_paths(area, value, _area_value(cfg, area))
            if reason:
                logger.warning(f"Config mirror: cfg.set {area} refused: {reason}")
                return False, f"{ERR_INVALID}: {reason}", current
            before = copy.deepcopy(_area_value(cfg, area))
            try:
                ok = _apply(cfg, area, value)
            except (TypeError, ValueError, KeyError, AttributeError) as e:
                logger.warning(f"Config mirror: cfg.set {area} failed: {e!r}")
                return False, ERR_INVALID, versions.get(area)
            if not ok:
                return False, ERR_INVALID, versions.get(area)
            if versions.get(area) == current:   # setter without own count (should not happen): count here
                versions.bump(area)
            version = versions.get(area)
    finally:
        versions.leave()
    _note_dirs([(area, before, value)])
    if save:
        cfg.request_save()
    return True, '', version


def _note_dirs(changes):
    """ R83 (cfg/dir_rule): a new target folder outside the PoPT folder - a warning in the log and the audit """
    from cfg.dir_rule import DIR_FIELDS, note_set
    for area, old, new in changes:
        if area in DIR_FIELDS:
            try:
                from core.ui_port.actor import current
                by = current()
            except Exception:       # noqa: BLE001  no facade (tools): no name
                by = ''
            note_set(area, old, new, by=by)


def apply_set_many(items, cfg=None, save=True) -> tuple:
    """ cfg.set_many: several areas, all or nothing. items: [{'area', 'value', 'base_version'}, ...].
    Everything is checked first (unknown, not settable, twice, stale, kind, records), then written in the order
    given. -> (ok, error, {area: version}); error 'stale: a, b' names every stale area. Only if a setter refuses
    a value that passed the checks (normalizer) the areas written before it get their old values back (their
    version goes up once more, cfg_changed tells the readers). """
    cfg = cfg or _main_cfg()
    versions = cfg.versions
    known = known_areas(cfg)
    areas = [item.get('area') if isinstance(item, dict) else None for item in items]
    if not items or None in areas:
        return False, ERR_INVALID, {}
    if len(set(areas)) != len(areas):
        return False, f"{ERR_INVALID}: area twice", {}
    unknown = [a for a in areas if a not in known]
    if unknown:
        return False, f"{ERR_UNKNOWN}: {', '.join(unknown)}", {}
    fixed = [a for a in areas if a in META_AREAS or a in GUI_AREAS]
    if fixed:
        return False, f"{ERR_NOT_SETTABLE}: {', '.join(fixed)}", {}
    try:
        values = [from_wire(item.get('value')) for item in items]
    except ValueError:                  # a bytes tag that is no hex
        return False, ERR_INVALID, {}
    versions.enter()
    try:
        with cfg._cfg_lock:
            current = {a: versions.get(a) for a in areas}
            stale = [item['area'] for item in items if item.get('base_version') != current[item['area']]]
            if stale:
                return False, f"{ERR_STALE}: {', '.join(stale)}", current
            for area, value in zip(areas, values):
                if not _same_kind(value, _area_value(cfg, area)):
                    return False, f"{ERR_INVALID}: {area}", current
                if area in RECORD_AREAS:
                    reason = _check_records(cfg, area, value)
                    if reason:
                        logger.warning(f"Config mirror: cfg.set_many {area} refused: {reason}")
                        return False, f"{ERR_INVALID}: {area}", current
                reason = _check_paths(area, value, _area_value(cfg, area))
                if reason:
                    logger.warning(f"Config mirror: cfg.set_many {area} refused: {reason}")
                    return False, f"{ERR_INVALID}: {area}: {reason}", current
            old = {a: copy.deepcopy(cfg._config[a]) for a in areas if a in cfg._config}
            done = []
            for area, value in zip(areas, values):
                try:
                    ok = _apply(cfg, area, value)
                except (TypeError, ValueError, KeyError, AttributeError) as e:
                    logger.warning(f"Config mirror: cfg.set_many {area} failed: {e!r}")
                    ok = False
                if not ok:
                    _restore(cfg, done, old)
                    return False, f"{ERR_INVALID}: {area}", {a: versions.get(a) for a in areas}
                if versions.get(area) == current[area]:
                    versions.bump(area)
                done.append(area)
            result = {a: versions.get(a) for a in areas}
    finally:
        versions.leave()
    _note_dirs([(area, old.get(area), value) for area, value in zip(areas, values)])
    if save:
        cfg.request_save()
    return True, '', result


def _restore(cfg, areas, old):
    """ the old values of areas back (under the config lock), counted as a change """
    for area in areas:
        if area in old:
            cfg._config[area] = old[area]
        else:
            cfg._config.pop(area, None)
    if areas:
        cfg.versions.bump(*areas)


def set_areas(cfg, items) -> dict:
    """ Main_CFG.set_areas (DEV-Core's cfg.set_many): -> {area: new version}. Raises StaleVersion naming every stale
    area, ValueError for any other refusal. Not saved: the caller plans the autosave. """
    ok, error, result = apply_set_many(items, cfg=cfg, save=False)
    if ok:
        return result
    if error.startswith(ERR_STALE):
        raise StaleVersion(error.split(': ', 1)[-1])
    raise ValueError(error)


def _digest(value) -> bytes:
    try:
        raw = pickle.dumps(value, protocol=4)
    except (pickle.PicklingError, TypeError, AttributeError):
        raw = repr(value).encode('utf-8', 'replace')
    return hashlib.sha1(raw).digest()


class CfgMirror:
    """ The GUI's view of the config. Reading methods as POPT_CFG; writing only with set() (cfg.set). """

    def __init__(self, client=None, cfg=None, cache=True):
        self._client = client       # UiClient of DEV-Core: call(name, **args) -> job id
        self._cfg = cfg
        # cache=False: every read is a fresh copy (the local mirror of a window without the main window, R58:
        # its config may change without a new area version, e.g. a test that patches a getter)
        self._use_cache = cache
        self._lock = threading.Lock()
        self._cache = {}            # (name, args, kwargs) -> (area, version, value, digest)
        self._seen = {}             # area -> version of the last copy handed out (base_version of set)
        self._tx = None             # open CfgTransaction (transaction())
        self.hits = 0
        self.fills = 0
        # PRIO 172 (S1): a network client of a station far away reads the core's config, never this computer's
        self._remote = None
        self.remote = False
        if cfg is None and client is not None:
            from cfg.cfg_remote_copy import RemoteCopy, is_remote_client
            if is_remote_client(client):
                local = _main_cfg()
                self._remote = RemoteCopy(client, local, local.cfg_areas(), GUI_AREAS, _tx_class, from_wire,
                                          to_wire)
                self._remote.on_loaded = self.drop
                self._cfg = self._remote.cfg
                self.remote = True
                self._remote.prefetch()

    # -- source
    @property
    def cfg(self):
        if self._cfg is None:
            self._cfg = _main_cfg()
        return self._cfg

    def _local_cfg(self):
        """ the config of this computer: the GUI's own areas live there (also in a remote GUI) """
        return _main_cfg() if self._remote is not None else self.cfg

    def _src(self, area):
        """ the config an area is read from: in a remote GUI the core's copy (loaded once if not there yet), the
        GUI's own areas from this computer """
        remote = self._remote
        if remote is None or not isinstance(area, str):
            return self.cfg
        if area in GUI_AREAS:
            return _main_cfg()
        for seen in getattr(self, '_watch', ()):
            if threading.current_thread() is threading.main_thread():
                seen.add(area)          # GCV-20: a window being built reads it (reads())
        remote.ensure(area)
        return self.cfg

    @contextlib.contextmanager
    def reads(self):
        """ GCV-20: the core's areas the GUI thread read meanwhile (a window being built), a set filled while the
        block runs; locally always empty """
        seen = set()
        if self._remote is None:
            yield seen
            return
        watch = self.__dict__.setdefault('_watch', [])
        watch.append(seen)
        try:
            yield seen
        finally:
            watch.remove(seen)

    def unread(self, areas) -> list:
        """ KOORDINATION>GUI-323: of areas (a settings page's) those the remote copy has not read from the core
            yet - a reader got the factory value (stand-in, or a data area not asked yet). [] locally """
        remote = self._remote
        if remote is None:
            return []
        return sorted(a for a in areas if isinstance(a, str) and a not in GUI_AREAS and not remote.holds(a))

    def settle(self, areas):
        """ GCV-23 (KOORDINATION>GUI-327): a settings page that got its values by a query of its own (settings.rx_echo,
        mcast ...) never read its areas over the mirror - unread() named them for good. The page check reads them
        here once (as a reader of the page would have); a refused one stays unread (refused()). Locally nothing """
        remote = self._remote
        if remote is None:
            return
        failed = getattr(remote, 'failed', {}) or {}
        for area in areas:
            if isinstance(area, str) and area not in GUI_AREAS and not remote.holds(area) \
                    and 'needs role' not in str(failed.get(area, '')):      # refused: asked once is enough
                remote.ensure(area)

    def read_again(self, areas):
        """ GCV-13: after a Conflict of cfg.patch - the areas are read from the core again (remote GUI) """
        remote = self._remote
        if remote is None:
            return
        for area in areas:
            remote.read_again(area)
            self.drop(area)

    def refused(self, areas) -> list:
        """ GCV-20: of areas those the core refused to give this login (cfg.get 'needs role ...'); [] locally """
        remote = self._remote
        if remote is None:
            return []
        failed = getattr(remote, 'failed', {}) or {}
        return sorted(a for a in self.unread(areas) if 'needs role' in str(failed.get(a, '')))

    @property
    def epoch(self):
        """ the core's epoch of the copy (remote GUI; cfg.set / cfg.patch send it), None locally """
        return self._remote.epoch if self._remote is not None else None

    def close(self):
        if self._remote is not None:
            self._remote.close()

    def version(self, area: str) -> int:
        return self.cfg.versions.get(area)

    # -- reading
    def _read(self, name: str, area, getter, args=(), kwargs=None):
        kwargs = kwargs or {}
        if area == ARG0:
            area = args[0] if args else kwargs.get('cfg_key')
        src = self._src(area)
        if getter is None:
            getter = getattr(src, name)
        try:
            key = (name, args, tuple(sorted(kwargs.items()))) if self._use_cache else None
            hash(key)
        except TypeError:
            key = None
        versions = self.cfg.versions
        if key is not None:
            entry = self._cache.get(key)
            if entry is not None and (area is CONST or entry[1] == versions.get(area)):
                self.hits += 1
                return entry[2]
        with src._cfg_lock:
            version = versions.get(area) if area is not CONST else 0
            value = copy.deepcopy(getter(*args, **kwargs))
        self.fills += 1
        if key is not None:
            with self._lock:
                self._cache[key] = (area, version, value, _digest(value))
        if area is not CONST:
            self._seen[area] = version
        return value

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        if name in PROPERTY_AREAS:
            area = PROPERTY_AREAS[name]
            return self._read(name, area, lambda: getattr(self._src(area), name))
        if name in READER_AREAS:
            getattr(self.cfg, name)     # AttributeError now for a reader the config does not have
            getter = None               # resolved per read (_src: a remote GUI's copy or this computer)
            area = READER_AREAS[name]

            def read(*args, **kwargs):
                return self._read(name, area, getter, args, kwargs)
            read.__name__ = name
            return read
        from cfg.cfg_versions import WRITER_AREAS
        if name in WRITER_AREAS or name.startswith(('set_', 'save_', 'del_', 'add_')):
            raise MirrorWriteError(f"CfgMirror.{name}: the GUI writes the config with CfgMirror.set(area, value) "
                                   f"(command cfg.set), never directly")
        raise AttributeError(f"CfgMirror has no reading method {name!r}")

    # -- writing
    def set(self, area: str, value):
        """ Command cfg.set(area, value, base_version) to the core. base_version is the version of the copy this
        mirror handed out last for the area (the current one if none was read). Returns the job id; the
        answer comes as job_done. GUI areas are written locally (set_gui). """
        if area in GUI_AREAS:
            return self.set_gui(area, value)
        if self._client is None:
            raise MirrorWriteError("CfgMirror.set needs a client (DEV-Core UiClient) for the command cfg.set")
        base = self._seen.get(area, self.version(area))
        if self._remote is not None:
            try:
                name, args = self.remote_job(area, to_wire(value), base)
            except ValueError as ex:        # NotRead (SECURITY>GUI-40): nothing is sent
                raise MirrorWriteError(str(ex)) from None
            return self._client.call(name, **args) if name else 0
        return self._client.call('cfg.set', area=area, value=to_wire(value), base_version=base)

    # ---- GUI-281: the factory mark per window (remote GUI; [] / nothing locally)
    def factory_reloaded(self) -> list:
        return self._remote.factory_reloaded() if self._remote is not None else []

    def release_factory(self, area: str, holders) -> None:
        if self._remote is not None:
            self._remote.release_factory(area, holders)

    def window_closed(self, token) -> None:
        if self._remote is not None:
            self._remote.window_closed(token)

    def read_back(self, areas):
        """ F4 (KOORDINATION>GUI-2-173): the remote GUI reads the areas it wrote again from the core -> a token for
            read_since; None locally (the copy is the config itself, written already) """
        if self._remote is None:
            return None
        return self._remote.read_back(tuple(areas))

    def read_since(self, areas, token) -> bool:
        return token is None or self._remote is None or self._remote.read_since(tuple(areas), token)

    def remote_job(self, area: str, value_wire, base_version: int) -> tuple:
        """ remote GUI (PRIO 172 S2): (command, args) for one changed core area - cfg.patch of the changed paths
        with version and epoch, cfg.set of the area where no paths can say it; (None, None) when nothing changed """
        return self._remote.jobs_for(area, value_wire, base_version)

    def set_gui(self, area: str, value):
        """ GUI's own config (GUI_AREAS): written locally, never sent to the core. """
        if area not in GUI_AREAS:
            raise MirrorWriteError(f"CfgMirror.set_gui: {area!r} is no GUI area")
        self._local_cfg().set_CFG_by_key(area, copy.deepcopy(value))
        return None

    def transaction(self):
        """ context manager -> CfgTransaction; nested blocks share the open one, the outermost commits """
        return _TxBlock(self)

    # -- events / housekeeping
    def on_cfg_changed(self, area: str, version: int = None):
        """ Event cfg_changed: drop the copies of the area (locally the version check does it already); a remote
        GUI reads the area again from the core (in its loader thread) """
        if self._remote is not None:
            self._remote.on_changed(area, version)
            return
        self.drop(area)

    def logged_in_again(self):
        """ GUI-2-176: a remote GUI's new login (a restarted core counts its versions from 0 again, its cfg_changed
            would be taken for old ones): every area of the station again from the core """
        if self._remote is not None:
            self._remote.prefetch()

    def drop(self, area: str = None):
        with self._lock:
            if area is None:
                self._cache.clear()
                self._seen.clear()
                return
            for key in [k for k, e in self._cache.items() if e[0] == area]:
                del self._cache[key]

    def tampered(self) -> list:
        """ Reading calls whose shared copy was changed in place by a caller: [(name, args)].
        For the watch test; empty when every caller treats the copies as read only. """
        with self._lock:
            entries = list(self._cache.items())
        return [(key[0], key[1]) for key, entry in entries if _digest(entry[2]) != entry[3]]

    def stats(self) -> dict:
        return {'hits': self.hits, 'fills': self.fills, 'cached': len(self._cache)}


# --------------------------------------------------------------------------------------------- transactions
# module functions of cfg/popt_config.py a writer may call that touch files or the process: no-ops on the copy
# (apply_logging_cfg: its pure part, normalize_logging_cfg)
TX_NOOP_FUNCS = frozenset(('apply_logging_cfg', 'del_user_data', 'save_station_CFG_to_file',
                           'save_all_port_cfg_to_file', 'write_file_atomic', 'del_port_data',
                           'log_throttled',      # R77 set_ext_process_cfg: the core logs it when it applies
                           '_audit_station_info',    # P159: the core audits when it applies, not the GUI's copy
                           'dir_note_set'))          # R83 cfg/dir_rule: log + audit of a folder outside, the core's
# Main_CFG methods that save or reach the runtime files: no-ops on the copy
TX_NOOP_METHODS = frozenset(('request_save', 'save_MAIN_CFG_to_file', 'save_PORT_CFG_to_file',
                             '_request_runtime_saves', '_request_port_saves', '_save_runtime_now'))


def _noop(*_args, **_kwargs):
    return True


def _rebuild(fnc, glb):
    """ the same function with other module globals (closures, defaults and name kept) """
    new = types.FunctionType(fnc.__code__, glb, fnc.__name__, fnc.__defaults__, fnc.__closure__)
    new.__kwdefaults__ = fnc.__kwdefaults__
    new.__qualname__ = fnc.__qualname__
    return new


@functools.lru_cache(maxsize=None)
def _tx_class(main_cls):
    """ Main_CFG with the side effects of TX_NOOP_* switched off and without its lock wrapper (one thread) """
    import sys
    glb = dict(vars(sys.modules[main_cls.__module__]))
    glb.update({name: _noop for name in TX_NOOP_FUNCS})
    from cfg.logger_config import normalize_logging_cfg
    glb['apply_logging_cfg'] = normalize_logging_cfg    # the normalized cfg, without touching the log handler
    ns = {}
    for klass in reversed(main_cls.__mro__[:-1]):
        for name, attr in vars(klass).items():
            if name in ('__dict__', '__weakref__'):
                continue
            if isinstance(attr, types.FunctionType):
                ns[name] = _rebuild(getattr(attr, '__wrapped__', attr), glb)
            elif isinstance(attr, staticmethod):
                ns[name] = staticmethod(_rebuild(attr.__func__, glb))
            elif isinstance(attr, property):
                ns[name] = property(*(_rebuild(f, glb) if isinstance(f, types.FunctionType) else f
                                      for f in (attr.fget, attr.fset, attr.fdel)))
            else:
                ns[name] = attr
    ns.update({name: _noop for name in TX_NOOP_METHODS})
    return type('TxMain_CFG', (object,), ns)


class CfgTransaction:
    """ The writes of one OK/Apply on a copy of the config (CfgMirror.transaction()). Attribute access gives the
    Main_CFG methods of the copy. commit() sends one cfg.set per changed area. """

    def __init__(self, mirror):
        self._mirror = mirror
        cfg = mirror.cfg
        with cfg._cfg_lock:
            self._base = cfg.versions.snapshot()
            data = copy.deepcopy(cfg._config)
        if mirror.remote:       # PRIO 172: the GUI's own areas are this computer's, never the copy's
            local = mirror._local_cfg()
            with local._cfg_lock:
                data.update({a: copy.deepcopy(local._config[a]) for a in GUI_AREAS if a in local._config})
        self._before = {area: _digest(value) for area, value in data.items()}
        work = object.__new__(_tx_class(type(cfg)))
        work.__dict__.update({k: v for k, v in vars(cfg).items() if k not in ('_config', '_runtime')})
        work._config = data
        work._runtime = {}
        work._cfg_lock = threading.RLock()
        from cfg.cfg_versions import AreaVersions
        work.versions = AreaVersions()      # no listeners: nothing is announced from the copy
        self._work = work
        self.depth = 0
        self.jobs = {}                      # job id -> area (sent with cfg.set)
        self.applied = {}                   # area -> (ok, error) when applied here (no client)
        self.calls = []                     # (name, args): commands sent after the cfg.set of the commit
        self.callbacks = []                 # fn(failed): run by the user interface once the core answered
        self.done = False

    def on_done(self, fn):
        """ fn(failed) after the core answered every job of this transaction (the GUI's CfgJobWatch runs it):
        what a window redraws or starts with the new config """
        self.callbacks.append(fn)

    def call(self, name: str, /, **args):
        """ a command (beacon.reinit, port.apply_cfg ...) that needs the new config: sent after the cfg.set of
        this transaction (the core runs jobs in order) """
        self.calls.append((name, args))

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return getattr(self._work, name)

    def changed(self) -> dict:
        """ {area: new value} of the areas this transaction changed so far """
        data = self._work._config
        gone = [a for a in self._before if a not in data]
        if gone:
            raise MirrorWriteError(f"config transaction: areas removed {gone!r} (not possible with cfg.set)")
        return {area: value for area, value in data.items() if _digest(value) != self._before.get(area)}

    def commit(self) -> dict:
        """ cfg.set per changed area -> {area: job id} (0 for GUI areas and areas applied here). Raises
        MirrorWriteError (nothing sent) if an area cannot be sent at all. """
        if self.done:
            return {}
        self.done = True
        changed = self.changed()
        bad = [a for a in changed if a in META_AREAS]
        if bad:
            raise MirrorWriteError(f"config transaction: {bad!r} cannot be set")
        mirror, out, items = self._mirror, {}, []
        for area in sorted(changed):
            value = changed[area]
            if area in GUI_AREAS:
                mirror.set_gui(area, value)
                self.applied[area] = (True, '')    # the GUI's own file: saved here (S2: still the main file)
                out[area] = 0
            else:
                items.append({'area': area, 'value': to_wire(value),       # plain data for the facade
                              'base_version': int(self._base.get(area, 0))})
        if items and mirror._client is None:
            ok, error, _versions = apply_set_many(items, cfg=mirror.cfg, save=False)   # here: same as the core
            for item in items:
                self.applied[item['area']] = (ok, error)
                out[item['area']] = 0
            if not ok:
                logger.warning(f"Config mirror: not written ({error})")
        elif items:
            out.update(self._send(items))
        if self.applied and any(ok for ok, _e in self.applied.values()):
            mirror._local_cfg().request_save()
        for name, args in self.calls:
            if mirror._client is None:
                logger.warning(f"Config mirror: command {name!r} not sent, no connection to the core")
                self.applied[name] = (False, 'no client')
                continue
            try:
                job = mirror._client.call(name, **args)
            except Exception as ex:         # CommandRefused: unknown or not allowed (the core says why)
                logger.warning(f"Config mirror: command {name!r} refused: {ex}")
                self.applied[name] = (False, str(ex))
                continue
            self.jobs[job] = name
        return out

    def _send(self, items: list) -> dict:
        """ the changed core areas: one cfg.set_many (all or nothing) if there is more than one and the core
        offers it, else one cfg.set per area -> {area: job id} """
        client = self._mirror._client
        if self._mirror.remote:
            return self._send_remote(client, items)
        if len(items) > 1:
            try:
                job = client.call('cfg.set_many', items=items)
            except Exception as ex:         # CommandRefused: a core without cfg.set_many
                logger.debug(f"Config mirror: cfg.set_many not taken ({ex}), one cfg.set per area")
            else:
                self.jobs[job] = '+'.join(item['area'] for item in items)
                return {item['area']: job for item in items}
        out = {}
        for item in items:
            try:
                job = client.call('cfg.set', **item)
            except Exception as ex:
                logger.warning(f"Config mirror: cfg.set {item['area']} refused: {ex}")
                self.applied[item['area']] = (False, str(ex))
                out[item['area']] = 0
                continue
            self.jobs[job] = item['area']
            out[item['area']] = job
        return out

    def _send_remote(self, client, items: list) -> dict:
        """ PRIO 172 S2: per changed area cfg.patch of its changed paths (cfg.set where paths cannot say it), with
        the version and epoch of the copy read - one job per area (cfg.patch has no set_many) """
        out = {}
        for item in items:
            area = item['area']
            try:
                name, args = self._mirror.remote_job(area, item['value'], item['base_version'])
            except ValueError as ex:        # NotRead: never read from the core - nothing sent (SECURITY>GUI-40)
                logger.warning(f"Config mirror: {ex}")
                self.applied[area] = (False, str(ex))
                out[area] = 0
                continue
            if name is None:
                out[area] = 0
                continue
            try:
                job = client.call(name, **args)
            except Exception as ex:
                logger.warning(f"Config mirror: {name} {area} refused: {ex}")
                self.applied[area] = (False, str(ex))
                out[area] = 0
                continue
            self.jobs[job] = area
            out[area] = job
        return out

    def failed(self) -> list:
        """ areas applied here that were refused (no client); with a client the answer is job_done """
        return [area for area, (ok, _e) in self.applied.items() if not ok]


class _TxBlock:
    def __init__(self, mirror):
        self._mirror = mirror
        self.tx = None

    def __enter__(self):
        mirror = self._mirror
        tx = mirror.__dict__.get('_tx')
        if tx is None or tx.done:
            tx = mirror.__dict__['_tx'] = CfgTransaction(mirror)
        tx.depth += 1
        self.tx = tx
        return tx

    def __exit__(self, exc_type, exc, tb):
        tx = self.tx
        tx.depth -= 1
        if tx.depth > 0:
            return False
        self._mirror.__dict__['_tx'] = None
        if exc_type is None:
            tx.commit()
        else:
            tx.done = True          # discarded
        return False
