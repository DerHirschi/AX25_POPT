"""
cfg/cfg_remote_copy.py: the core's config in a remote GUI (PRIO 172 S1/S2, KOORDINATION>GUI-263..267).

A remote GUI (a network client, origin != 'local') runs no core: POPT_CFG of its process is the config of the
computer it runs on. Its CfgMirror (cfg/cfg_mirror.py) therefore reads a RemoteCopy instead:

- a Main_CFG of the same class without file and logging side effects (cfg_mirror._tx_class), its _config filled
  per area from the core's cfg.get (wire form -> config value), its versions the core's (CoreVersions, with the
  core's epoch). The GUI's own areas (GUI_AREAS) stay those of this computer: read and written locally.
- loading: every config area right after the login in a daemon thread (prefetch, the ports and stations first),
  an area a window reads before the loader got to it from the GUI thread (load_now, one request); a cfg_changed
  of the core reads the area again in the loader (on_changed) ahead of the login's reads, a data area
  (DATA_AREAS) is read there only. A new epoch (the core started again): every area read so far again.
- cfg.get over the net gives secrets and addresses as '***' (secret_result='redact'): the copy shows them so.
- under load (GUI-2-289, KOORDINATION>GUI-279 decided): the GUI thread's cfg.get waits up to LOAD_WAIT_S for the
  control line (the net client refuses after TK_LOCK_WAIT_S: CtlBusy - asked again until then); an area still not
  read gives its reader a COPY of the factory value (never the factory object, never 'loaded') and the loader
  reads it next. Writing it stays refused (NotRead) until the station's value came. SECURITY>GUI-42 MUSS: a window
  may have opened on the factory copy and save after the station's value came - for such an area (tainted) a write
  that would set a station value back to the factory value, delete a station key, or send the whole area, is refused
  (FactoryBased): close the window and open it again (then unchanged fields equal the station's). GUI-281 (R80):
  the mark goes with the windows - the GUI names the windows open when the value came that did not draw again
  (gui/guiMain/cfg_factory_tk.py), the mark ends when the last of them closed; without the GUI it stays.
  At the login every config area is read in the loader in the background (FIRST first), so that the case stays
  rare.

Writing (S2, F1 decided by the coordination): per changed area only the changed paths (patch_changes: a diff
of the wire forms of the copy read and of the new value), sent as cfg.patch with the copy's version and epoch.
A path never carries '***' (an unchanged secret is never sent). A value read as '***' that comes back empty
('' / None / 0 / [] - a writer normalized the mark away, e.g. set_mqtt_cfg makes a host '***' '') is unchanged
too: only a real new value replaces a secret or an address of the core. Where a diff has no paths (a key removed, a list
of another length, more than PATCH_MAX paths ...) the smallest subtree around it is sent whole; a subtree that
still holds '***' cannot go as a path: then the area goes whole as cfg.set with version and epoch - the core
takes '***' there as "unchanged" (core/ui_port/cfg_port._keep_redacted, SECURITY>CORE-68).

Tk-free, standard library only (Python >= 3.8).
"""
import contextlib
import copy
import itertools
import logging
import queue
import threading
import time

from cfg.cfg_versions import AreaVersions

logger = logging.getLogger(__name__)

REDACTED = '***'           # the mark of core/ui_port/leaks.REDACTED (a GUI module never imports core)
PATCH_MAX = 64             # limits of cfg.patch (core/ui_port/cfg_port.py)
PATH_PARTS = 8
PATH_LEN = 200
# the loader shares the one control connection with the GUI thread's queries (WEB-56): first what the settings show,
# a pause between two requests, and never the data areas (large, read by their own windows): those only on demand,
# in the loader too - a read meanwhile gets what the copy holds (empty at first)
FIRST = ('port_cfgs', 'stat_cfgs')
# GCV-9 (Testwache 30.12.): 'guestbook' is the node CLI guestbook's four settings (its entries are in the database),
# a config area like the others: read at the login, a window before that gets the factory copy (tainted, GUI-42)
DATA_AREAS = frozenset(('conn_history', 'net_live_edges', 'bbs_fwd_statistics'))
PAUSE_S = 0.25            # >= the GUI thread's wait for the line (net client TK_LOCK_WAIT_S)
LOAD_WAIT_S = 1.0          # GUI-279 (b): the GUI thread's cfg.get asks again while the line is busy, this long
GUI_QUIET_S = 0.5          # the login's reads wait while the GUI thread read the config this recently (it goes first)
BUSY = 'CtlBusy'           # the net client's refusal 'control connection busy' (a cfg module imports no core)


NOT_READ = 'not read from the station - read the config again'
FACTORY_BASED = 'cfg_factory_based'     # the string key of the hint (cfg/string_tab_config.py, 11 languages)


class NotRead(ValueError):
    """ a write of an area the copy never read from the core (its load failed, a data area not there yet): what the
    page shows is a factory value or empty - never sent (SECURITY>GUI-40) """


class FactoryBased(NotRead):
    """ SECURITY>GUI-42: a write of an area that was shown with factory values would set station values back """


class NoPatch(ValueError):
    """ the change of an area cannot go as cfg.patch paths (see patch_changes) """


# --------------------------------------------------------------------------------------------- diff
def has_mark(value) -> bool:
    if isinstance(value, str):
        return value == REDACTED
    if isinstance(value, dict):
        return any(has_mark(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(has_mark(v) for v in value)
    return False


def _part(key, node: dict):
    """ the path part of a dict key, None if a path cannot name it unambiguously (core: cfg_port._dict_key) """
    if isinstance(key, bool):
        return None
    if isinstance(key, int):
        # an int key is named by its digits only where the dict has int keys (else the core makes a str key)
        return str(key) if key >= 0 and any(type(k) is int for k in node) else None
    if not isinstance(key, str) or not key or '.' in key:
        return None
    if key.isascii() and key.isdigit() and any(type(k) is int for k in node):
        return None             # '5' beside int keys: the core would take the int key 5
    return key


def _diff(old, new, path: tuple, out: dict):
    """ the changes from old to new below path into out {path tuple: new value}; NoPatch where only the whole
    value at path can go (the caller sends the subtree) """
    if type(old) is type(new) and old == new:
        return
    if isinstance(old, dict) and isinstance(new, dict):
        if any(k not in new for k in old):
            raise NoPatch('key removed')
        for key, value in new.items():
            part = _part(key, old)      # the core names the key in its stored dict (old)
            if part is None:
                raise NoPatch('key a path cannot name')
            if key not in old:
                out[path + (part,)] = value
            else:
                _sub(old[key], value, path + (part,), out)
        return
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for i, (a, b) in enumerate(zip(old, new)):
            _sub(a, b, path + (str(i),), out)
        return
    raise NoPatch('value changed')


def _sub(old, new, path: tuple, out: dict):
    """ a child: its own diff, or (NoPatch below) the child whole at its path """
    if len(path) > PATH_PARTS:
        raise NoPatch('path too deep')
    if type(old) is type(new) and old == new:
        return
    if isinstance(old, str) and old == REDACTED and not new and new is not False:
        return      # read as '***', emptied by a writer's normalizing (a host '***' -> ''): unchanged, never sent
    if isinstance(old, (dict, list)) and isinstance(new, (dict, list)):
        part = {}
        try:
            _diff(old, new, path, part)
        except NoPatch:
            part = {path: new}
        out.update(part)
        return
    out[path] = new


def keep_marks(old, new):
    """ new for a whole cfg.set: where old was '***' and new is empty (normalized away) the mark again - the core
    takes it as "unchanged" (dict by key, a list by position at the same length) """
    if isinstance(old, str) and old == REDACTED and not new and new is not False:
        return REDACTED
    if isinstance(old, dict) and isinstance(new, dict):
        return {k: keep_marks(old[k], v) if k in old else v for k, v in new.items()}
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [keep_marks(a, b) for a, b in zip(old, new)]
    return new


_NONE = object()


def value_at(wire, path: str):
    """ the value at a patch path ('a.0.b') in a wire form, _NONE if there is none (a new key) """
    node = wire
    for part in path.split('.'):
        if isinstance(node, dict):
            if part in node:
                node = node[part]
            elif part.lstrip('-').isdigit() and int(part) in node:
                node = node[int(part)]
            else:
                return _NONE
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return _NONE
    return node


def expect_of(old_wire, changes: dict) -> dict:
    """ GCV-13: cfg.patch expect - {path: the value read there} for every path that had one """
    out = {}
    for path in changes:
        value = value_at(old_wire, path)
        if value is not _NONE:
            out[path] = copy.deepcopy(value)
    return out


CONFLICT_MARK = 'read the area again'     # the core's Conflict text (core/ui_port/cfg_port.CONFLICT_TEXT)


def patch_changes(old_wire, new_wire) -> dict:
    """ {'a.b.0': value} - the paths that change old_wire into new_wire (both wire form); {} when equal.
    NoPatch when the area cannot go as paths: the root itself changed, too many paths, a path too long, or a
    value to send still holds '***' (an unchanged secret below a changed subtree) """
    out = {}
    try:
        _diff(old_wire, new_wire, (), out)
    except NoPatch:
        raise NoPatch('the area itself changed') from None
    changes = {}
    for parts, value in out.items():
        text = '.'.join(parts)
        if not parts or len(parts) > PATH_PARTS or len(text) > PATH_LEN:
            raise NoPatch('path out of the limits')
        if has_mark(value):
            raise NoPatch('a subtree with a redacted value')
        changes[text] = value
    if len(changes) > PATCH_MAX:
        raise NoPatch(f'more than {PATCH_MAX} paths')
    return changes


# --------------------------------------------------------------------------------------------- the copy
class CoreVersions(AreaVersions):
    """ the core's versions of the areas this copy holds (set by the loader); the GUI areas count locally """

    def __init__(self, local_versions, gui_areas):
        super().__init__()
        self.epoch = None           # the core's (cfg.get answer); None until the first answer
        self._local_versions = local_versions
        self._gui_areas = gui_areas

    def get(self, area: str) -> int:
        if area in self._gui_areas:
            return self._local_versions.get(area)
        return super().get(area)

    def snapshot(self) -> dict:
        out = super().snapshot()
        out.update({a: self._local_versions.get(a) for a in self._gui_areas})
        return out

    def put(self, area: str, version: int):
        with self._lock:
            self._versions[area] = int(version)

    def bump(self, *areas) -> dict:
        return {}                   # the copy never counts itself: its versions are the core's


class RemoteCopy:
    """ The config a remote GUI's CfgMirror reads (see the module doc). cfg: the Main_CFG-like copy. """

    def __init__(self, client, local_cfg, areas, gui_areas, tx_class, from_wire, to_wire=None):
        self._client = client
        self._local = local_cfg
        self._gui_areas = frozenset(gui_areas)
        self._areas = tuple(a for a in areas if a not in self._gui_areas)
        # GUI-279: every config area at the login, the ports and stations first (PAUSE_S between: the GUI thread's
        # queries get the line; a busy line makes it wait up to LOAD_WAIT_S). One query for many areas in parts
        # would be quicker (cfg.get_many, DEV-Core)
        self._prefetch = tuple(a for a in FIRST if a in self._areas) + tuple(
            a for a in self._areas if a not in FIRST and a not in DATA_AREAS)
        self.stand_in = set()       # GUI-279: areas the readers got a copy of the factory value of (not read yet)
        self._asked = set()         # data areas the loader was asked for (once until it arrived)
        self._from_wire = from_wire
        self._to_wire = to_wire or (lambda value: value)
        self.tainted = {}           # GUI-42: area -> wire form of the factory copy its readers got
        # GUI-281 (R80): the mark goes with the windows - when a tainted area came, the GUI names the windows open
        # then that did not draw again (release_factory); it ends when the last of them closed (window_closed).
        # Until the GUI named them (or without a GUI): the area stays marked (fail-closed, as R79)
        self.factory_holders = {}   # area -> set of window tokens
        self._factory_came = []     # tainted areas loaded since the GUI's last factory_reloaded()
        self._factory_lock = threading.Lock()
        cfg = object.__new__(tx_class(type(local_cfg)))
        cfg.__dict__.update({k: v for k, v in vars(local_cfg).items() if k not in ('_config', '_runtime', 'versions')})
        cfg._config = {}
        cfg._runtime = {}
        cfg._cfg_lock = threading.RLock()
        cfg.versions = CoreVersions(local_cfg.versions, self._gui_areas)
        self.cfg = cfg
        self.loaded = set()         # areas the copy holds
        self.wire = {}              # area -> the wire form read (the base of a patch)
        self.failed = {}            # area -> error of its last load
        self._loaded_at = {}        # area -> monotonic time of its last load (a queued request older: skipped)
        self._queue = queue.PriorityQueue()   # (rank, n, area, asked): a read a window waits for before the login's
        self._n = itertools.count()
        self._gui_at = 0.0          # monotonic time of the GUI thread's last read of the copy (ensure; its
        #                             requests on the line: the net client orders them, yielding, CORE-229)
        self._thread = None
        self._closed = False
        self.on_loaded = None       # fn(area) after a load (the mirror drops its copies), any thread

    @property
    def epoch(self):
        return self.cfg.versions.epoch

    def holds(self, area) -> bool:
        return area in self.loaded

    def read_again(self, area: str):
        """ GCV-13: the core refused a patch (Conflict: the station holds other values) - the copy forgets the
            area (a window built now waits for it, GUI-323) and reads it again """
        if area in self._gui_areas or area not in self._areas:
            return
        with self.cfg._cfg_lock:
            self.loaded.discard(area)
        self.prefetch((area,))

    def ensure(self, area: str):
        """ a read of an area the copy does not hold yet: a config area now (one request), a data area in the
        loader (the read meanwhile gets what the copy holds) """
        if threading.current_thread() is threading.main_thread():
            self._gui_at = time.monotonic()     # the login's reads wait for a quiet GUI thread
        if area in self.loaded or area in self._gui_areas:
            return
        if area in DATA_AREAS:
            if area not in self._asked:
                self._asked.add(area)
                self.prefetch((area,))
            return
        if area in self.stand_in or self.load_now(area, wait=LOAD_WAIT_S):
            return
        self._stand_in(area)

    def _stand_in(self, area: str):
        """ GUI-279 (a): the area could not be read now - its readers get a copy of the factory value (a Main_CFG
        getter never finds the key missing: KeyError, the window did not open), the loader reads it next; it is not
        'loaded': writing it stays refused (jobs_for: NotRead) """
        with self.cfg._cfg_lock:
            if area in self.loaded or area in self.cfg._config:
                return
            default = self.cfg.get_default_CFG_by_key(area)
            if default is None:
                return
            self.cfg._config[area] = copy.deepcopy(default)
            self.stand_in.add(area)
            self.tainted[area] = self._to_wire(copy.deepcopy(default))
        logger.warning(f'Remote config: {area} not read from the station yet ({self.failed.get(area, "?")}) - '
                       f'shown with the factory values until it came, not saved before')
        self.prefetch((area,))

    # -- loading
    def load_now(self, area: str, wait: float = 0.0) -> bool:
        """ the area from the core, now (blocking one request); True when it arrived. wait: a busy control line
        (CtlBusy) is asked again until this long is over (GUI-279 b) """
        if area in self._gui_areas or self._closed:
            return False
        end = time.monotonic() + wait
        while True:
            sent = time.monotonic()     # CORE>GUI-2-18: the stamp is when it was asked, not when the answer came
            try:
                answer = self._client.query('cfg.get', area=area)
                break
            except Exception as ex:     # noqa: BLE001 - QueryRefused / no connection: the area stays as it was
                self.failed[area] = str(ex) or type(ex).__name__
                if type(ex).__name__ == BUSY and time.monotonic() < end and not self._closed:
                    time.sleep(0.02)    # the net client waited TK_LOCK_WAIT_S already
                    continue
                logger.debug(f'Remote config: {area} not read ({self.failed[area]})')
                return False
        return self._take(area, answer, sent)

    def _take(self, area, answer, sent: float = None) -> bool:
        """ sent: monotonic time the cfg.get went out (None: now). An answer counts as read at sent - one asked
            before a write and come after it is no read back (F4, CORE>GUI-2-18); the stamp only goes up, and in the
            same epoch an older version than the one held does not replace it (a late answer of an earlier get) """
        if not isinstance(answer, dict) or 'value' not in answer:
            self.failed[area] = 'no answer'
            return False
        epoch = answer.get('epoch')
        versions = self.cfg.versions
        renew = isinstance(epoch, str) and versions.epoch is not None and epoch != versions.epoch
        value = self._from_wire(copy.deepcopy(answer['value']))
        version = int(answer.get('version') or 0)
        sent = time.monotonic() if sent is None else sent
        with self.cfg._cfg_lock:
            if not renew and area in self.loaded and version < versions.get(area):
                self._loaded_at[area] = max(self._loaded_at.get(area, -1.0), sent)
                self.failed.pop(area, None)
                return True             # a newer version is held already: this late answer changes nothing
            if isinstance(epoch, str):
                versions.epoch = epoch
            self.cfg._config[area] = value
            self.wire[area] = answer['value']
            versions.put(area, version)
            self.loaded.add(area)
            self.stand_in.discard(area)
            self._loaded_at[area] = max(self._loaded_at.get(area, -1.0), sent)
        self.failed.pop(area, None)
        if renew:
            logger.info('Remote config: the station started again, every area is read again')
            self.prefetch(tuple(a for a in self.loaded if a != area))
        if area in self.tainted:
            with self._factory_lock:
                if area not in self._factory_came:
                    self._factory_came.append(area)
        if callable(self.on_loaded):
            self.on_loaded(area)
        return True

    # ---- GUI-281: the factory mark per window
    def factory_reloaded(self) -> list:
        """ the tainted areas whose station value came since the last call (the GUI thread asks in its round) """
        with self._factory_lock:
            came, self._factory_came = self._factory_came, []
        return came

    def release_factory(self, area: str, holders) -> None:
        """ the GUI after the station value of a tainted area came: holders are the windows open then that did not
        draw again (they may hold factory values); none: the mark ends, a window opened now saves as any other """
        holders = set(holders)
        with self._factory_lock:
            if area not in self.tainted or area in self.stand_in:
                return                  # shown with factory values again meanwhile: the mark stays as it is
            if holders:
                self.factory_holders[area] = holders | self.factory_holders.get(area, set())
            else:
                self.factory_holders.pop(area, None)
                self.tainted.pop(area, None)

    def window_closed(self, token) -> None:
        """ a window of factory_holders closed (or drew again): an area none holds any more is no longer marked """
        with self._factory_lock:
            for area, holders in list(self.factory_holders.items()):
                holders.discard(token)
                if not holders:
                    del self.factory_holders[area]
                    if area not in self.stand_in:
                        self.tainted.pop(area, None)

    def prefetch(self, areas=None):
        """ every area (or areas) again from the core, in the loader thread; the login's (areas None) after
        every other one (a cfg_changed, an area shown with factory values, a data area a window waits for) """
        for area in (self._prefetch if areas is None else areas):
            # GUI-281: the ports and stations of the login go at once too - behind the GUI's quiet they came too late
            # for windows opened at the start (the routing window showed 'No ports configured' from the factory copy)
            rank = 1 if areas is None and area not in FIRST else 0
            if area not in self._gui_areas:
                self._queue.put((rank, next(self._n), area, time.monotonic()))
        self._ensure_thread()

    def read_back(self, areas) -> float:
        """ KOORDINATION>GUI-2-173 (TESTBBS F4): areas this GUI wrote, again from the core at once (rank 0, before
            the login's reads) -> the time asked; read_since() says when all of them came """
        asked = time.monotonic()
        for area in areas:
            if area in self._areas:
                self._queue.put((0, next(self._n), area, asked))
        self._ensure_thread()
        return asked

    def read_since(self, areas, asked: float) -> bool:
        """ every area of areas (of this copy) read from the core at asked or later """
        return all(self._loaded_at.get(area, -1.0) >= asked for area in areas if area in self._areas)

    def on_changed(self, area: str, version=None):
        """ cfg_changed of the core: the area again (in the loader thread); the copy read stays meanwhile """
        if area in self._gui_areas or area not in self._areas:
            return
        if version is not None and area in self.loaded and self.cfg.versions.get(area) >= int(version):
            return                      # this copy is that version already (an own write read back)
        self.prefetch((area,))

    def _ensure_thread(self):
        if self._closed or (self._thread is not None and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name='remote-cfg', daemon=True)
        self._thread.start()

    def _run(self):
        while not self._closed:
            try:
                rank, n, area, asked = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue                # idle until close (a daemon thread)
            quiet = self._gui_at + GUI_QUIET_S - time.monotonic()
            if rank and quiet > 0 and not self._closed:
                self._queue.put((rank, n, area, asked))     # back in its place: a window is being built
                time.sleep(min(quiet, GUI_QUIET_S))
                continue
            if not self._closed and self._loaded_at.get(area, -1.0) < asked:     # not read since it was asked
                # KOORDINATION>CORE-229: the login's reads (rank 1) yield to the GUI thread in the net client itself;
                # rank 0 (a change, an area a window waits for, GUI>CORE-32: the ports and stations first) never
                # waits for its quiet
                yielding = getattr(self._client, 'yielding', None) if rank else None
                with (yielding or contextlib.nullcontext)():
                    self.load_now(area)
                time.sleep(PAUSE_S)     # the GUI thread's queries get the connection in between

    def close(self):
        self._closed = True

    # -- writing (S2)
    def _hint(self) -> str:
        """ the factory based refusal in the GUI's language (that of this computer) """
        from fnc.str_fnc import get_strTab
        try:
            lang = self._local.get_guiCFG_language()
        except Exception:       # noqa: BLE001 - the hint in the first language rather than none
            lang = 0
        return get_strTab(FACTORY_BASED, lang)

    def jobs_for(self, area: str, value_wire, base_version: int) -> tuple:
        """ (command, args) for one changed area: cfg.patch of the changed paths, else cfg.set of the area.
        NotRead for an area the copy never read from the core: nothing is sent (SECURITY>GUI-40) """
        old = self.wire.get(area)
        epoch = self.epoch
        if old is None or area not in self.loaded or not isinstance(epoch, str):
            raise NotRead(f'{area}: {NOT_READ}')
        if area in self.tainted and resets_to_factory(old, value_wire, self.tainted[area]):
            raise FactoryBased(f'{area}: {self._hint()}')
        try:
            changes = patch_changes(old, value_wire)
        except NoPatch as ex:
            if area in self.tainted:        # the whole area cannot be told from a factory based one
                raise FactoryBased(f'{area}: {self._hint()}') from ex
            logger.debug(f'Remote config: {area} goes whole ({ex})')
        else:
            if not changes:
                return None, None
            # GCV-13 (core 406beffc3): per path the value this copy read - the core refuses the patch (Conflict)
            # where the station holds another one now, instead of writing over it
            args = {'area': area, 'changes': changes, 'base_version': int(base_version), 'epoch': epoch}
            expect = expect_of(old, changes)
            if expect:
                args['expect'] = expect
            return 'cfg.patch', args
        return 'cfg.set', {'area': area, 'value': keep_marks(old, value_wire), 'base_version': int(base_version),
                           'epoch': epoch}


def resets_to_factory(station, new, factory) -> bool:
    """ GUI-42: a value of new that differs from the station's and equals the factory value at the same place - a
    window built on the factory copy would send it, or a station key missing in new and in the factory copy (it
    would be deleted). Dicts by their common keys, anything else as a whole """
    if isinstance(new, dict) and isinstance(station, dict):
        fac = factory if isinstance(factory, dict) else {}
        if any(k not in new and k not in fac for k in station):
            return True                 # SECURITY>GUI-43: a station key the factory copy lacks - it would go
        return any(resets_to_factory(station[k], new[k], fac.get(k, _NONE)) for k in new if k in station)
    if station == REDACTED and not new and new is not False:
        return False                    # a mark a writer normalized away: unchanged (as patch_changes reads it)
    return new != station and factory is not _NONE and new == factory


_NONE = object()


def is_remote_client(client) -> bool:
    """ a network client of a station far away (its origin is a text other than 'local') """
    origin = getattr(client, 'origin', 'local') if client is not None else 'local'
    return isinstance(origin, str) and origin != 'local'
