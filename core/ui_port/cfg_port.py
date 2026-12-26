"""
S2 (Fern-GUI, order 1e): the configuration through the facade. The mirror on the GUI side (cfg/cfg_mirror.py,
DEV-Config) reads and writes only through these:

    client.query('cfg.get', area='port_cfgs')       -> {'area', 'version', 'value'}   (deep copy, plain data)
    client.call('cfg.set', area=..., value=..., base_version=n)   -> job id; job_done ok=False on a stale or
                                                                     refused value ('StaleVersion: ...')
    client.call('cfg.set_many', items=[{'area', 'value', 'base_version'}, ...])   several areas in one job, all or
                                                                     nothing (an OK of a settings window)
    client.call('cfg.save')                                       -> the config is written soon (writer thread)
cfg.set jobs carry the area in their name: two areas do not wait for each other (CONFIG>KOORDINATION-141, 24).
    event cfg_changed(area, version)    after every change of an area, whoever changed it (GUI, web, console, core)

An area is a top-level key of the main config (POPT_CFG.cfg_areas(); the version per area is kept by DEV-Config).
The GUI's own areas (cfg_mirror.GUI_AREAS: gui_main_parm, gui_channel_vars, gui_pacman, netplan) are refused by
cfg.get and cfg.set: they live on the GUI's computer (sketch §3.3, Art H).
cfg_changed is coalesced per area: while one waits for its collector, a newer change of the same area adds nothing -
the version in it is the one of the first change; the collector reads the area again (cfg.get) and gets the newest.

Fields the core keeps (CORE_FIELDS): cfg.set / cfg.set_many on glb_rights always take block_list from the core and
ignore the one sent - the block list changes only through rights.block_list_set (checked, saved, audited); a window
that sent its old copy with another glb key would else free a call blocked just before (R62b, KOORDINATION>
CONFIG-104 SOLL, RECHTE>KOORDINATION-81). Other ways (file import over cfg_transfer, console) are unchanged.

cfg.get and cfg.set need the role admin for now: an area may hold passwords (web listeners, links). A finer split
per area is for S3 (DEV-Security).

Tk-free, standard library only (Python >= 3.8).
"""
import contextlib
import copy
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


CORE_FIELDS = {'glb_rights': ('block_list',)}     # area -> keys that cfg.set never takes from the caller


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _lock(cfg):
    """ the config's RLock: reading the core's fields and writing the area happen in one step """
    lock = getattr(cfg, '_cfg_lock', None)
    return lock if lock is not None else contextlib.nullcontext()


def _with_core_fields(cfg, area, value):
    """ value with the CORE_FIELDS of area as the core has them now (call it under _lock(cfg)) """
    keys = CORE_FIELDS.get(area)
    if not keys or not isinstance(value, dict):
        return value                    # not a dict: set_area refuses it with its own reason
    _version, current = cfg.get_area(area)
    current = current if isinstance(current, dict) else {}
    value = dict(value)
    for key in keys:
        if value.get(key) != current.get(key):
            log_throttled(logger, logging.DEBUG, ('ui_cfg_core_field', area, key),
                          f"UI cfg.set: {area}.{key} differs from the core's, the core's stays "
                          f"(changed only by its own command)")
        if key in current:
            value[key] = copy.deepcopy(current[key])
        else:
            value.pop(key, None)
    return value


def attach(events, cfg=None):
    """ cfg_changed(area, version) on the bus for every change of an area. Returns the detach function (no-op
    when the config offers no change listener) """
    cfg = _cfg() if cfg is None else cfg
    add = getattr(cfg, 'add_change_listener', None)
    if events is None or not callable(add):
        return lambda: None

    def listener(area, version):
        events.publish('cfg_changed', area=str(area), version=int(version))
    add(listener)

    def detach():
        remove = getattr(cfg, 'remove_change_listener', None)
        if callable(remove):
            remove(listener)
    return detach


@query('cfg.get', role='admin', args={'area': str})
def _cfg_get(core, area):
    """ one area of the main config: {'area', 'version', 'value'} (deep copy). The GUI's own areas (Art H,
    cfg_mirror.GUI_AREAS) never cross the facade: they live on the GUI's computer """
    from cfg.cfg_mirror import GUI_AREAS
    if area in GUI_AREAS:
        raise JobFailed(f"ValueError: config area {area!r} belongs to the user interface, not to the core")
    try:
        version, value = _cfg().get_area(area)
    except ValueError as ex:
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    return {'area': area, 'version': int(version), 'value': value}


@command('cfg.set', role='admin', args={'area': str, 'value': object, 'base_version': int})
def _cfg_set(core, area, value, base_version):
    """ replaces one area of the main config if base_version is still the current one; saved soon """
    cfg = _cfg()
    try:
        with _lock(cfg):
            cfg.set_area(area, _with_core_fields(cfg, area, value), base_version)
            if area == 'routing' and isinstance(value, dict):
                _note_routing_writer(core, value)       # only once written (Security KANN, CORE-60)
    except ValueError as ex:            # StaleVersion is a ValueError too: an expected answer, not an error
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    cfg.request_save()


def _note_routing_writer(core, routing: dict):
    """ PRIO 96 9.4: the user of this command for the audit entry of a routing.stability change """
    try:
        from core.routing.admin import _note_stability_writer
        engine = core.get_routing_engine() if hasattr(core, 'get_routing_engine') else None
        if engine is not None:
            _note_stability_writer(engine, routing)
    except Exception as ex:     # noqa: BLE001  the setting is written; its audit entry then says 'console'
        logger.debug(f'routing writer not noted: {ex!r}')


MAX_ITEMS = 32


@command('cfg.set_many', role='admin', args={'items': list}, key='')
def _cfg_set_many(core, items):
    """ several areas in one job, all or nothing: one stale area -> nothing is written, the error names every
    stale area ('StaleVersion: area1, area2'); a refused value -> the areas set before it get their old values
    back (their versions go up once more: the mirrors read them again) """
    from cfg.cfg_mirror import GUI_AREAS
    if not items or len(items) > MAX_ITEMS:
        raise JobFailed(f'ValueError: 1-{MAX_ITEMS} items')
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {'area', 'value', 'base_version'} \
                or type(item['area']) is not str or type(item['base_version']) is not int:
            raise JobFailed("ValueError: every item is {'area': str, 'value': ..., 'base_version': int}")
        if item['area'] in seen:
            raise JobFailed(f"ValueError: area {item['area']!r} twice")
        if item['area'] in GUI_AREAS:
            raise JobFailed(f"ValueError: config area {item['area']!r} belongs to the user interface")
        seen.add(item['area'])
    cfg = _cfg()
    set_areas = getattr(cfg, 'set_areas', None)
    if callable(set_areas):             # DEV-Config (CONFIG>CORE-32): checks every area first, then writes
        try:
            with _lock(cfg):
                set_areas([dict(item, value=_with_core_fields(cfg, item['area'], item['value'])) for item in items])
        except ValueError as ex:        # StaleVersion: 'area1, area2' (every stale one)
            raise JobFailed(f'{type(ex).__name__}: {ex}') from None
        cfg.request_save()
        return
    with cfg._cfg_lock:                 # RLock: set_area takes it again; nobody else writes in between
        items = [dict(item, value=_with_core_fields(cfg, item['area'], item['value'])) for item in items]
        stale = []
        old = []
        for item in items:
            try:
                version, value = cfg.get_area(item['area'])
            except ValueError as ex:
                raise JobFailed(f'{type(ex).__name__}: {ex}') from None
            if version != item['base_version']:
                stale.append(item['area'])
            old.append(value)
        if stale:
            raise JobFailed(f"StaleVersion: {', '.join(stale)}")
        done = []
        for item, before in zip(items, old):
            try:
                new_version = cfg.set_area(item['area'], item['value'], item['base_version'])
            except ValueError as ex:
                for area, version, value in reversed(done):
                    try:
                        cfg.set_area(area, value, version)
                    except ValueError as back:
                        logger.error(f'UI cfg.set_many: {area} not set back: {back!r}')
                raise JobFailed(f'{type(ex).__name__}: {ex}') from None
            done.append((item['area'], new_version, before))
    cfg.request_save()


@command('cfg.save', role='admin')
def _cfg_save(core):
    """ writes the main config soon (the writer thread; never blocks the core tasker) """
    if not _cfg().request_save():
        raise JobFailed('the config could not be saved (see the log)')
