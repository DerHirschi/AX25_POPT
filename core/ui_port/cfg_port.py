"""
S2 (Fern-GUI, order 1e): the configuration through the facade. The mirror on the GUI side (cfg/cfg_mirror.py,
DEV-Config) reads and writes only through these:

    client.query('cfg.get', area='port_cfgs')       -> {'area', 'version', 'value', 'epoch'}   (deep copy, plain data)
    client.call('cfg.set', area=..., value=..., base_version=n, epoch=e)   -> job id; job_done ok=False on a stale or
                                                                     refused value ('StaleVersion: ...')
    client.call('cfg.set_many', items=[{'area', 'value', 'base_version'}, ...], epoch=e)   several areas, all or
                                                                     nothing (an OK of a settings window)
    client.call('cfg.save')                                       -> the config is written soon (writer thread)
    client.call('cfg.patch', area=..., changes={'gui.max_gui': 2}, base_version=n)   only the paths given change
                                                                     (WEB>CORE-21: a form sends what it changed)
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

From the net (N172, before cfg.* opens there; KOORDINATION>CORE-135): a remote cfg.get gives '***' (leaks.REDACTED)
for secrets and addresses (WEB>CORE-20: secret_result 'redact' - not refused; an admin on a safe transport sees the
addresses, the secrets only with reveal).
cfg.patch (WEB>CORE-21): changes {path: value}, a path 'key.key' (an int part indexes a list), at most
PATCH_MAX paths of at most PATH_PARTS parts; the parent of each path must exist (a dict may get a new key, a list
only an existing index); a value never carries the mark '***'. The core sets them into its stored area and writes
it like cfg.set (same checks, CORE_FIELDS, audit); net_admin rules on the real old and new area.
GCV-13: cfg.patch(expect={path: value as read}) - a path whose value at the core is another one refuses the whole
patch (Conflict: read the area again; audit 'cfg_conflict' with the paths). Without expect as before.
cfg.set / cfg.set_many with origin net take that mark as "unchanged": the core's value at
the same place (dict by key; in a list a dict by its identity - ID_KEYS -, anything else by position at the same
length; SECURITY>CORE-68). A mark that has no place: refused
(RedactedLeft), nothing written. Local clients are unchanged.

Epoch (PRIO 172, SECURITY>KOORDINATION-738 MUSS 2): the versions count from 0 in every process, so a version a
remote GUI took from its own process (its local file) could equal the core's - both 0 after a start - and cfg.set
replaced the core's area with the GUI computer's values. cfg.get gives the epoch of the core's versions
(AreaVersions.epoch, new each start); cfg.set and cfg.set_many from the net need it ('epoch'), missing or another
one is StaleVersion (EPOCH_TEXT: read the station's config again). A local client may leave it out (one process,
one epoch); given, it is checked too. cfg.patch the same (System-Web sends the epoch of its read). No new lock
for a remote admin: an area read from the core is always taken.
Read before write (SECURITY-769): the epoch is one for all areas, and a version alone proves nothing (0 = 0
after a start). From the net cfg.set, cfg.patch and cfg.set_many take only areas this client read with cfg.get
in this core process (READ_TEXT, StaleVersion otherwise); the core keeps the areas per client id.

cfg.get and cfg.set need the role admin for now: an area may hold passwords (web listeners, links). A finer split
per area is for S3 (DEV-Security).

Tk-free, standard library only (Python >= 3.8).
"""
import contextlib
import copy
import json
import logging
import threading

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from core.ui_port import leaks as _leaks


CORE_FIELDS = {'glb_rights': ('block_list',)}     # area -> keys that cfg.set never takes from the caller
EPOCH_TEXT = ("the config was not read from this station (epoch missing or of another run of PoPT) - "
              "read the station's config again")


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _lock(cfg):
    """ the config's RLock: reading the core's fields and writing the area happen in one step """
    lock = getattr(cfg, '_cfg_lock', None)
    return lock if lock is not None else contextlib.nullcontext()


REDACTED = getattr(_leaks, 'REDACTED', '***')     # the mark leaks.redact puts for a secret / address (DEV-Web)


class RedactedLeft(ValueError):
    """ a redact mark from the net that has no value of the core at its place: refused, never written """


ID_KEYS = ('call', 'name', 'id', 'port_id', 'peer', 'key')    # the identity of a dict in a list (SECURITY>CORE-68)


def _keep_redacted(new, current, path=''):
    """ KOORDINATION>CORE-135: a value from the net may carry the mark REDACTED where cfg.get gave the client
        '***' (a secret, an address). The mark means: unchanged - the core's value at the same place. A dict by
        key. In a list (SECURITY>CORE-68 SOLL 1): a dict element by its identity (_list_item: the first of ID_KEYS
        it has, the same in the stored element) - the client may reorder, delete and append; other elements by
        position and only at the same length (a reorder there only swaps values within one list, it gives
        nothing away). A mark without a value of the core at its place: RedactedLeft, nothing is written """
    if isinstance(new, str) and new == REDACTED:
        if current is _NONE:
            raise RedactedLeft(f"'{REDACTED}' at {path or 'the area'} has no stored value: send the real value")
        return copy.deepcopy(current)
    if isinstance(new, dict):
        cur = current if isinstance(current, dict) else {}
        return {k: _keep_redacted(v, cur.get(k, _NONE), f'{path}.{k}' if path else str(k)) for k, v in new.items()}
    if isinstance(new, (list, tuple)):
        stored = current if isinstance(current, (list, tuple)) else None
        idents = [_identity(v) for v in new]
        twice = {ident for ident in idents if ident is not None and idents.count(ident) > 1}
        out = [_keep_redacted(v, _NONE if idents[i] in twice else _list_item(v, i, stored, len(new)), f'{path}[{i}]')
               for i, v in enumerate(new)]     # an identity twice in the new list: its marks have no place
        return out if isinstance(new, list) else tuple(out)
    return new


def _identity(item):
    """ (key, value) of the first ID_KEYS field of a dict with a plain value, None without one """
    if not isinstance(item, dict):
        return None
    for key in ID_KEYS:
        value = item.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool) and value != '' and value != REDACTED:
            return key, value
    return None


def _list_item(new_item, i, stored, new_len):
    """ the stored counterpart of a list element: a dict by its identity (exactly one stored dict with the same
    value of the same ID_KEYS field; none, several or no identity: _NONE - a mark in it is refused); anything
    else by position at the same length """
    if stored is None:
        return _NONE
    if isinstance(new_item, dict):
        ident = _identity(new_item)
        if ident is None:
            return _NONE
        found = [old for old in stored if _identity(old) == ident]
        return found[0] if len(found) == 1 else _NONE
    return stored[i] if len(stored) == new_len else _NONE


_NONE = object()


def _from_net(cfg, area, value):
    """ cfg.set / cfg.set_many from the net: the redact marks become the core's values (under _lock(cfg)) """
    from core.ui_port.commands import current_origin
    if current_origin() != 'net':
        return value
    try:
        current = cfg.get_area(area)[1]
    except ValueError:
        return value                    # unknown area: set_area refuses it with its own reason
    return _keep_redacted(value, current)


def _epoch_now(cfg):
    """ the epoch of the core's area versions, None when the config keeps none (then nothing is checked) """
    epoch = getattr(getattr(cfg, 'versions', None), 'epoch', None)
    return epoch if isinstance(epoch, str) and epoch else None


READ_TEXT = 'not read by this client - read the station\'s config again'
_READ_MAX = 256         # client ids kept; above it the ids the registry no longer knows go
_read_lock = threading.Lock()
_read_by = {}           # net client id -> the areas it read with cfg.get in this core process


def _note_read(core, client, area):
    """ SECURITY-769 (KOORDINATION): a network client that read area may write it """
    try:
        from core.ui_port.clients import registry
        reg = registry(core)
        rec = reg.get(client)
        if rec is None or rec.origin == 'local':
            return
        with _read_lock:
            if client not in _read_by and len(_read_by) >= _READ_MAX:
                for old in [c for c in _read_by if reg.get(c) is None]:
                    del _read_by[old]
            _read_by.setdefault(client, set()).add(area)
    except Exception as ex:     # noqa: BLE001  not noted: the client's write is refused (fail-closed), logged
        log_throttled(logger, logging.WARNING, ('cfg_read_note', type(ex).__name__),
                      f'UI cfg: read of {area!r} not noted ({ex!r})')


def forget_reads(client):
    """ SECURITY-769 KANN 1: the client's reads go with its record (registry.drop) """
    with _read_lock:
        _read_by.pop(client, None)


def _check_read(client, areas):
    """ SECURITY-769: from the net only an area this client read (cfg.get) in this core process - else
    StaleVersion. A version alone (0 = 0 after a start, with the epoch of another area) proves no read """
    from cfg.cfg_mirror import StaleVersion
    from core.ui_port.commands import current_origin
    if current_origin() != 'net':
        return
    with _read_lock:
        known = set(_read_by.get(client, ()))
    missing = sorted(set(areas) - known)
    if missing:
        raise StaleVersion(f"{', '.join(missing)}: {READ_TEXT}")


def _check_epoch(cfg, epoch, required=None):
    """ PRIO 172: StaleVersion unless epoch is the core's; required (default: from the net) - missing is stale """
    from cfg.cfg_mirror import StaleVersion
    from core.ui_port.commands import current_origin
    now = _epoch_now(cfg)
    if now is None:
        return
    if required is None:
        required = current_origin() == 'net'
    if epoch is None and not required:
        return
    if epoch != now:
        raise StaleVersion(EPOCH_TEXT)


def _with_core_fields(cfg, area, value):
    """ value with the CORE_FIELDS of area as the core has them now (call it under _lock(cfg)); from the net
    the redact marks first (_from_net) """
    value = _from_net(cfg, area, value)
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


@query('cfg.get', role='admin', args={'area': str}, with_client=True,
       secret_result='redact')   # WEB>CORE-20: from the net '***' for secrets (and addresses), a reveal shows them
def _cfg_get(core, area, client=''):
    """ one area of the main config: {'area', 'version', 'value'} (deep copy). The GUI's own areas (Art H,
    cfg_mirror.GUI_AREAS) never cross the facade: they live on the GUI's computer """
    from cfg.cfg_mirror import GUI_AREAS
    if area in GUI_AREAS:
        raise JobFailed(f"ValueError: config area {area!r} belongs to the user interface, not to the core")
    try:
        cfg = _cfg()
        version, value = cfg.get_area(area)
    except ValueError as ex:
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    answer = {'area': area, 'version': int(version), 'value': value}
    _note_read(core, client, area)      # SECURITY-769: the area this client may write
    epoch = _epoch_now(cfg)
    if epoch is not None:
        answer['epoch'] = epoch         # PRIO 172: cfg.set from the net sends it back
    return answer


@command('cfg.set', role='admin', args={'area': str, 'value': object, 'base_version': int, 'epoch': (str, None)},
         with_client=True)
def _cfg_set(core, area, value, base_version, epoch=None, client=''):
    """ replaces one area of the main config if base_version is still the current one (and, from the net, epoch
    the core's - PRIO 172); saved soon """
    cfg = _cfg()
    try:
        _check_epoch(cfg, epoch)
        _check_read(client, [area])
        with _lock(cfg):
            before = _area_now(cfg, area)
            cfg.set_area(area, _with_core_fields(cfg, area, value), base_version)
            after = _area_now(cfg, area)
            if area == 'routing' and isinstance(value, dict):
                _note_routing_writer(core, value)       # only once written (Security KANN, CORE-60)
    except ValueError as ex:            # StaleVersion is a ValueError too: an expected answer, not an error
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    _audit_area(area, before, after)    # outside the config lock: the audit has its own
    cfg.request_save()


def _note_routing_writer(core, routing: dict):
    """ PRIO 96 9.4: the user of this command for the audit entry of a routing.stability change """
    try:
        from core.routing.admin import _note_stability_writer
        engine = core.get_routing_engine() if hasattr(core, 'get_routing_engine') else None
        if engine is not None:
            _note_stability_writer(engine, routing)
    except Exception as ex:     # noqa: BLE001  the setting is written; its audit entry then says 'system'
        logger.debug(f'routing writer not noted: {ex!r}')


AUDIT_KEYS_MAX = 20             # changed top-level keys named in one audit line (then '+N')


def _area_now(cfg, area):
    """ the area as the config holds it now (a copy), None if it cannot be read """
    try:
        return copy.deepcopy(cfg.get_area(area)[1])
    except Exception as ex:     # noqa: BLE001  no audit base: the line then names the area without keys
        logger.debug(f'UI cfg audit: {area} not read: {ex!r}')
        return None


def _changed_keys(before, after) -> list:
    if not isinstance(before, dict) or not isinstance(after, dict):
        return [] if before == after else ['*']
    return sorted((str(k) for k in set(before) | set(after) if before.get(k, _MISSING) != after.get(k, _MISSING)),
                  key=str)


_MISSING = object()


def _audit_area(area: str, before, after, paths=None, way: str = 'cfg.set'):
    """ R68 L2 (KOORDINATION>CORE-131, AUDIT_EINSTELLUNGSSEITEN_RECHTE L2): one audit line per changed area -
    service cfg, action area_set, the area and its changed top-level keys, by = who ran the command
    (core/ui_port/actor, 'system' outside a UI or CLI command); cfg.patch also names its paths (PRIO 172). Never a
    value. Never raises. bbs_main: the sharing switches besides, one line each (bbs/bbs_share_audit, KOORDINATION>
    BBS-266, with way). """
    if area == 'bbs_main':
        try:
            from bbs import bbs_share_audit
            bbs_share_audit.audit(before, after, way)       # never raises itself
        except Exception as ex:     # noqa: BLE001 - an import failure: logged like a lost line below
            log_throttled(logger, logging.WARNING, ('cfg_audit_share',), f'UI cfg audit: sharing: {ex!r}')
    try:
        keys = _changed_keys(before, after) if before is not None else ['?']
        if not keys:
            return                                      # the same value again: nothing changed
        from core.security import get_security
        from core.ui_port.actor import current
        shown = [safe_text(k, 40) for k in keys[:AUDIT_KEYS_MAX]]     # free keys: no control characters
        if len(keys) > AUDIT_KEYS_MAX:
            shown.append(f'+{len(keys) - AUDIT_KEYS_MAX}')
        extra = {}
        if paths:
            extra['paths'] = [_audit_path(p) for p in list(paths)[:AUDIT_KEYS_MAX]]
            if len(paths) > AUDIT_KEYS_MAX:
                extra['paths'].append(f'+{len(paths) - AUDIT_KEYS_MAX}')
        get_security().audit('cfg', 'area_set', by=current() or 'system', area=safe_text(area, 40), keys=shown,
                             **extra)
    # a lost line is only logged today; once a remote admin may write over cfg.set (N172) it must refuse that way
    # or raise a notice (SECURITY>CORE-64 KANN 2)
    except Exception as ex:     # noqa: BLE001  the area is written; a lost audit line is logged, never raised
        log_throttled(logger, logging.WARNING, ('cfg_audit', str(area)), f'UI cfg audit: {area}: {ex!r}')


def _audit_path(path) -> str:
    """ a cfg.patch path for the audit: a part that is an address or host name (a key of a table of addresses,
    e.g. an IPv6 address or localhost) becomes '***' (SECURITY>CORE-148). A key with dots (203.0.113.5,
    host.example.net) cannot be one part of a path: apply_patch finds no parent for it and writes nothing, so it
    never comes to the audit """
    parts = [_leaks.REDACTED if _leaks._scan_str('', part) else part for part in str(path).split('.')]
    return safe_text('.'.join(parts), 80)


MAX_ITEMS = 32
PATCH_MAX = 64          # paths in one cfg.patch
PATH_PARTS = 8          # parts of one path
PATH_LEN = 200          # characters of one path


class PatchError(ValueError):
    """ a cfg.patch that cannot be applied: nothing is written """


def _has_mark(value) -> bool:
    if isinstance(value, str):
        return value == REDACTED
    if isinstance(value, dict):
        return any(_has_mark(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_mark(v) for v in value)
    return False


def _parts(path):
    if not isinstance(path, str) or not path or len(path) > PATH_LEN:
        raise PatchError(f'a path is a str of 1-{PATH_LEN} characters')
    parts = path.split('.')
    if len(parts) > PATH_PARTS or any(not p for p in parts):
        raise PatchError(f'path {safe_text(path, 60)!r}: 1-{PATH_PARTS} parts, none empty')
    return parts


def _digits(part: str) -> bool:
    """ ASCII digits only (str.isdigit is true for '²' or '٣' too, int() refuses some of them) - SECURITY-143 """
    return part.isascii() and part.isdigit()


def _dict_key(node: dict, part: str):
    """ CORE-181: the key of node that a path part names. A path is text; a dict with int keys (port_cfgs: port
        ids) is named by the digits of the key - '0' is 0 there, never a new str key '0' beside the int keys """
    if part in node or not _digits(part):
        return part
    if any(type(k) is int for k in node):     # type: a bool key (True == 1) is no int key
        return int(part)
    return part


def apply_patch(current, changes):
    """ a copy of current with changes {path: value} set; PatchError when one cannot be applied (nothing set).
    Used by cfg.patch and by net_admin (the rules see the real new area) """
    if not isinstance(changes, dict) or not 1 <= len(changes) <= PATCH_MAX:
        raise PatchError(f'changes: a dict of 1-{PATCH_MAX} paths')
    out = copy.deepcopy(current)
    for path in sorted(changes, key=lambda p: str(p)):
        value = changes[path]
        parts = _parts(path)
        if _has_mark(value):
            raise PatchError(f"path {safe_text(path, 60)!r}: the mark '{REDACTED}' is no value "
                             "(send only what changed)")
        node = out
        for depth, part in enumerate(parts):
            last = depth == len(parts) - 1
            if isinstance(node, dict):
                key = _dict_key(node, part)
                if last:
                    node[key] = copy.deepcopy(value)
                    break
                if key not in node:
                    raise PatchError(f'path {safe_text(path, 60)!r}: {safe_text(part, 30)!r} is not there')
                node = node[key]
            elif isinstance(node, list):
                if not _digits(part) or int(part) >= len(node):
                    raise PatchError(f'path {safe_text(path, 60)!r}: {safe_text(part, 30)!r} is no index of the list')
                if last:
                    node[int(part)] = copy.deepcopy(value)
                    break
                node = node[int(part)]
            else:
                raise PatchError(f'path {safe_text(path, 60)!r}: {safe_text(part, 30)!r} is below a value')
    return out


class Conflict(ValueError):
    """ GCV-13: a value of cfg.patch's expect is not the core's value any more (or never was): nothing written """


CONFLICT_TEXT = 'the station holds another value than this window read - read the area again'


def _path_value(current, path):
    """ the value at path in current (as apply_patch walks it), _MISSING if there is none """
    node = current
    for part in _parts(path):
        if isinstance(node, dict):
            key = _dict_key(node, part)
            if key not in node:
                return _MISSING
            node = node[key]
        elif isinstance(node, list) and _digits(part) and int(part) < len(node):
            node = node[int(part)]
        else:
            return _MISSING
    return node


def check_expect(current, changes, expect):
    """ GCV-13 (KOORDINATION>CORE-272): base_version and epoch prove that the client read the area, not that the
    values it sends came from that read (a form that filled a field it never showed with its default). expect
    {path: the value the client read there} - each path of changes in it must still hold that value at the core,
    else Conflict. A path of changes not in expect is not checked (old clients send no expect); a value the client
    got as '***' (masked) is not compared. PatchError for a malformed expect """
    if expect is None:
        return
    if not isinstance(expect, dict) or len(expect) > PATCH_MAX or any(p not in changes for p in expect):
        raise PatchError(f'expect: a dict of at most {PATCH_MAX} paths, each one of changes')
    for path in sorted(expect, key=str):
        want = expect[path]
        if _has_mark(want):
            continue                    # read masked: the client never saw it, nothing to compare
        have = _path_value(current, path)
        if have is _MISSING or _wire(have) != _wire(want):
            raise Conflict(f'path {safe_text(path, 60)!r}: {CONFLICT_TEXT}')


def _wire(value) -> str:
    """ a value as the client got it over the wire (JSON: tuples are lists, dict keys text) - True, 1 and 1.0 stay
    three values; something JSON cannot hold compares by its repr. The config's wire tags (cfg_mirror: bytes,
    tuple, datetime ...) count as their value: the core's datetime and the client's {'__datetime__': iso} match """
    from cfg.cfg_mirror import WIRE_TUPLE, from_wire, to_wire
    try:
        value = to_wire(from_wire(value))
    except (ValueError, TypeError):
        pass                            # a malformed tag: compared as it is (then no match)

    def norm(v):
        if isinstance(v, dict) and len(v) == 1 and isinstance(v.get(WIRE_TUPLE), list):
            return [norm(x) for x in v[WIRE_TUPLE]]     # a tuple and a list are one value over JSON
        if isinstance(v, dict):
            return {str(k): norm(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [norm(x) for x in v]
        return v
    try:
        return json.dumps(norm(value), sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


def _audit_conflict(area: str, changes, client: str):
    """ GCV-13: a refused patch (Conflict) in the security audit - the area and the paths, never a value """
    try:
        from core.security import get_security
        get_security().audit('gui', 'cfg_conflict', area=safe_text(area, 40), client=safe_text(str(client), 20),
                             paths=[safe_text(str(p), 80) for p in sorted(changes, key=str)[:AUDIT_KEYS_MAX]])
    except Exception as ex:     # noqa: BLE001  the refusal stands without its line
        logger.warning(f'UI cfg: conflict audit not written: {ex!r}')


@command('cfg.patch', role='admin', args={'area': str, 'changes': dict, 'base_version': int, 'epoch': (str, None),
                                          'expect': (dict, None)},
         with_client=True)
def _cfg_patch(core, area, changes, base_version, epoch=None, client='', expect=None):
    """ WEB>CORE-21: only the paths of changes are set into the stored area (base_version still the current one),
    then written as cfg.set writes it; saved soon. GCV-13: expect {path: value as read} - a path whose value at
    the core is another one refuses the whole patch (Conflict), nothing written """
    from cfg.cfg_mirror import GUI_AREAS
    if area in GUI_AREAS:
        raise JobFailed(f"ValueError: config area {area!r} belongs to the user interface, not to the core")
    cfg = _cfg()
    try:
        _check_epoch(cfg, epoch)        # PRIO 172: the same rule on every way (KOORDINATION, SECURITY-745)
        _check_read(client, [area])
        with _lock(cfg):
            current = cfg.get_area(area)[1]     # an old base_version: set_area refuses it (StaleVersion)
            check_expect(current, changes, expect)
            value = apply_patch(current, changes)
            before = _area_now(cfg, area)
            cfg.set_area(area, _with_core_fields(cfg, area, value), base_version)
            after = _area_now(cfg, area)
            if area == 'routing' and isinstance(value, dict):
                _note_routing_writer(core, value)
    except ValueError as ex:            # PatchError, StaleVersion, a value the schema refuses: nothing written
        if isinstance(ex, Conflict):
            _audit_conflict(area, changes, client)
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    _audit_area(area, before, after, paths=sorted(changes), way='cfg.patch')    # the paths, never their values
    cfg.request_save()



@command('cfg.set_many', role='admin', args={'items': list, 'epoch': (str, None)}, key='', with_client=True)
def _cfg_set_many(core, items, epoch=None, client=''):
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
    try:
        _check_epoch(cfg, epoch)        # PRIO 172: one epoch for all areas of the job
        _check_read(client, seen)       # SECURITY-769: every area read by this client
    except ValueError as ex:
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    set_areas = getattr(cfg, 'set_areas', None)
    if callable(set_areas):             # DEV-Config (CONFIG>CORE-32): checks every area first, then writes
        try:
            with _lock(cfg):
                before = [(item['area'], _area_now(cfg, item['area'])) for item in items]
                set_areas([dict(item, value=_with_core_fields(cfg, item['area'], item['value'])) for item in items])
                changes = [(area, old, _area_now(cfg, area)) for area, old in before]
        except ValueError as ex:        # StaleVersion: 'area1, area2' (every stale one)
            raise JobFailed(f'{type(ex).__name__}: {ex}') from None
        for change in changes:          # all written: one line per changed area, outside the config lock
            _audit_area(*change, way='cfg.set_many')
        cfg.request_save()
        return
    with cfg._cfg_lock:                 # RLock: set_area takes it again; nobody else writes in between
        try:
            items = [dict(item, value=_with_core_fields(cfg, item['area'], item['value'])) for item in items]
        except RedactedLeft as ex:
            raise JobFailed(f'{type(ex).__name__}: {ex}') from None
        stale = []
        old = []
        for item in items:
            try:
                version, value = cfg.get_area(item['area'])
            except ValueError as ex:
                raise JobFailed(f'{type(ex).__name__}: {ex}') from None
            if version != item['base_version']:
                stale.append(item['area'])
            old.append(copy.deepcopy(value))      # the audit compares with it: never the live area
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
        changes = [(area, before, _area_now(cfg, area)) for area, _version, before in done]
    for change in changes:              # all written: one line per changed area, outside the config lock
        _audit_area(*change, way='cfg.set_many')
    cfg.request_save()


@command('cfg.save', role='admin')
def _cfg_save(core):
    """ writes the main config soon (the writer thread; never blocks the core tasker) """
    if not _cfg().request_save():
        raise JobFailed('the config could not be saved (see the log)')
