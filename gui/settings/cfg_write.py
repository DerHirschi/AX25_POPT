"""Fern-GUI S2 Auftrag 4 (SKIZZE_FERN_GUI §3.3): how the settings windows write the config.

    with cfg_tx(self) as tx:                      # self: the window or tab; nested blocks share one transaction
        tx.set_digi_CFG(new)                      # the Main_CFG writer, on a copy (cfg/cfg_mirror.CfgTransaction)
        tx.call('beacon.reinit')                  # a command, sent after the cfg.set of this transaction
    # the outermost block sends one cfg.set per changed area over the main window's UiClient

    CfgJobWatch(widget, tx, on_done)              # on_done(failed: list) once the core answered every job

The window finds the config mirror of the main window (cfg_mirror) through its usual references (root_win,
settings window, main window ...). Without one (tests, a window without the main window) a local mirror without
client applies the areas here, synchronously, with the same checks as cfg.set - on the POPT_CFG of the window's
module (tests put their own Main_CFG there).
R67 (KOORDINATION): in PoPT - a main window with a UiClient registered (register_main) - that local way is
refused for the core's areas: a window that lost its references would write the GUI computer's file (with a
remote GUI not the core's config). Nothing of them is written, a throttled WARNING and a line in the main
window's monitor say so, the areas come back as failed (tx.on_done). The GUI's own areas (GUI_AREAS) are still
written: they live on the GUI's computer.
Tk-free except CfgJobWatch, which polls with widget.after().
"""
import logging
import time
import weakref

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.call_book import RESULT_UNKNOWN, is_unknown      # Tk-free, no core objects

# attributes a window or tab uses for the window above it (settings window, main window ...)
UP_ATTRS = ('cfg_mirror', '_settings_win', '_root_win', 'root_win', '_main_win', 'main_win', '_main_cl',
            '_main_class', '_gui_root', '_root_class', '_root_cl', '_gui', '_gui_main', '_tab', '_main_stt_win',
            '_port_sett_root', 'setting_win_root')
# setting_win_root: PortSettingsWin (and its port tabs over _main_cl) - missing here, port settings were not saved
# since R67 (live log 2.127.90, "without a way to the core"); tests/test_gui_settings_core_way_r73 checks every page
_LOCAL = weakref.WeakKeyDictionary()     # config -> CfgMirror without client (no main window)
_CORE_MAINS = weakref.WeakSet()          # main windows with a UiClient (register_main): PoPT, not a test
NOT_SAVED = 'not saved: settings window without a way to the core'
# PRIO 98 (fern_gui.md 5.2a): the core's text of a command whose end got lost on the net; no job_done in WAIT_S
# counts the same - the core may still have taken it. Not "failed": the window says so and reads the state again


def unknown_of(failed) -> list:
    """ the areas / commands of failed (CfgJobWatch) whose result is unknown, in order, each once """
    out = []
    for what, error in failed or ():
        if str(error or '').startswith(RESULT_UNKNOWN) and what not in out:
            out.append(what)
    return out


def register_main(main):
    """ the main window has a UiClient: from now on a window without a way to it writes no core area locally """
    if getattr(main, 'ui_client', None) is not None:
        _CORE_MAINS.add(main)


def _core_main():
    """ a registered main window whose UiClient is still there, None without (tests, quit) """
    for main in list(_CORE_MAINS):
        if getattr(main, 'ui_client', None) is not None:
            return main
    return None
POLL_MS = 40
WAIT_S = 15.0
# KOORDINATION>GUI-2-173 (TESTBBS F4): the remote GUI waits this long after the core's answer for the areas it wrote
# to come back from the core before on_done - a window redrawn from the old copy showed the old values, and its next
# save sent them again (the change before was undone). Over: on_done all the same, the log says so
READ_BACK_S = 10.0


MASKED = '***'          # core/ui_port/leaks.REDACTED: a value the core did not send (secret / address)


def masked_fields(owner, area: str, keys) -> list:
    """ GCV-6/7 (R83): the keys of area (top level) among keys whose value came masked from the core ('***') - a
    page that shows them cannot show or save their value: it stays locked (its normalizer would put the factory
    value in). [] locally, for a test double without get_CFG_by_key and when the area cannot be read """
    try:
        raw = mirror_of(owner).get_CFG_by_key(area)
    except Exception:       # noqa: BLE001 - a stand-in config without the reader, an unknown area: nothing masked
        return []
    if not isinstance(raw, dict) and not hasattr(raw, 'items'):
        return []
    return sorted(k for k in keys if raw.get(k) == MASKED)


def mirror_of(owner, depth: int = 6, module_globals=None):
    """ the CfgMirror of the main window reachable from owner; a local one (no client) on the POPT_CFG of
    module_globals (the calling window module) or of the owner's module if there is none. A test double there
    (no Main_CFG) is returned itself: cfg_tx then writes into it directly. """
    found = _chain_mirror(owner, depth)
    if found is not None:
        return found
    return _local_mirror(owner, module_globals)


def _chain_mirror(owner, depth: int = 6):
    """ the CfgMirror reachable over UP_ATTRS, None without """
    from cfg.cfg_mirror import CfgMirror
    seen, level = set(), [owner]
    for _ in range(depth):
        nxt = []
        for obj in level:
            if obj is None or id(obj) in seen:
                continue
            seen.add(id(obj))
            if isinstance(obj, CfgMirror):
                return obj
            for name in UP_ATTRS:
                try:
                    up = vars(obj).get(name)
                except TypeError:
                    up = None
                if up is not None:
                    nxt.append(up)
        level = nxt
    return None


def _local_mirror(owner, module_globals=None):
    """ the local mirror without client on the module's config (a test double is returned itself) """
    from cfg.cfg_mirror import CfgMirror
    cfg = _module_cfg(owner, module_globals)
    from cfg.popt_config import Main_CFG
    if not isinstance(cfg, Main_CFG):
        return cfg                  # a test double: _GuiTx writes into it directly (_DirectTx)
    try:
        mirror = _LOCAL.get(cfg)
        if mirror is None:
            mirror = _LOCAL[cfg] = CfgMirror(cfg=cfg, cache=False)     # reads always fresh (no client, R58)
    except TypeError:               # not weakly referable: a mirror for this call only
        mirror = CfgMirror(cfg=cfg, cache=False)
    return mirror


def _module_cfg(owner, module_globals=None):
    """ the POPT_CFG the calling module uses (tests put their own Main_CFG or a double there), else the one of the
    owner's module, else the real one """
    import sys
    found = (module_globals or {}).get('POPT_CFG')
    if found is None:
        found = getattr(sys.modules.get(type(owner).__module__), 'POPT_CFG', None)
    if found is None:
        import cfg.popt_config
        return cfg.popt_config.POPT_CFG
    return found


class _DirectTx:
    """ a test double as POPT_CFG (no Main_CFG: no lock, no versions): its methods are called directly, as before
    the transaction; callbacks run at the end of the outermost block. Never the case in PoPT. """

    _mirror = None

    def __init__(self, cfg):
        self._cfg = cfg
        self.depth = 0
        self.jobs = {}
        self.callbacks = []
        self.done = False

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return getattr(self._cfg, name)

    def call(self, name: str, /, **args):
        logger.warning(f"Settings: command {name!r} not sent, no connection to the core")

    def on_done(self, fn):
        self.callbacks.append(fn)

    def failed(self) -> list:
        return []


class _DirectBlock:
    _open = {}                      # id(double) -> open _DirectTx

    def __init__(self, cfg):
        self._cfg = cfg
        self.tx = None

    def __enter__(self):
        tx = self._open.get(id(self._cfg))
        if tx is None:
            tx = self._open[id(self._cfg)] = _DirectTx(self._cfg)
        tx.depth += 1
        self.tx = tx
        return tx

    def __exit__(self, exc_type, exc, tb):
        self.tx.depth -= 1
        if self.tx.depth == 0:
            self._open.pop(id(self._cfg), None)
            self.tx.done = True
        return False


def cfg_tx(owner):
    """ context manager -> CfgTransaction of the main window's mirror (see the module text). The outermost block
    commits and starts a CfgJobWatch: the callbacks of tx.on_done(fn) run once the core answered """
    import sys
    return _GuiTx(owner, sys._getframe(1).f_globals)


def _tk_root(owner):
    try:
        import tkinter
        root = getattr(tkinter, '_default_root', None)
    except ImportError:
        root = None
    return root if root is not None else owner


class _RefusedTx:
    """ the transaction of a window without a way to the core, in PoPT (see the module text): built on the
    local mirror's copy as usual, but commit() writes only the GUI's own areas; the core's areas and the commands
    come back as failed """

    def __init__(self, mirror, main, owner):
        from cfg.cfg_mirror import CfgTransaction
        import copy
        self._real = CfgTransaction(mirror)
        self._orig = copy.deepcopy(self._real._work._config)
        self._main = main
        self._owner = owner
        self.refused = []

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return getattr(self._real, name)

    def __setattr__(self, name, value):
        if name in ('_real', '_orig', '_main', '_owner', 'refused'):
            object.__setattr__(self, name, value)
        else:
            setattr(self._real, name, value)

    def commit(self) -> dict:
        from cfg.cfg_mirror import GUI_AREAS
        real = self._real
        if real.done:
            return {}
        refused = sorted(area for area in real.changed() if area not in GUI_AREAS)
        for area in refused:
            real._work._config[area] = self._orig[area]         # nothing of it reaches the file
        calls, real.calls = list(real.calls), []
        out = real.commit()                                     # the GUI's own areas only
        self.refused = refused + [name for name, _args in calls]
        for what in self.refused:
            real.applied[what] = (False, NOT_SAVED)
        if self.refused:
            names = ', '.join(self.refused)
            log_throttled(logger, logging.WARNING, ('cfg_write_no_core_way', type(self._owner).__name__),
                          f"Settings: window {type(self._owner).__name__} without a way to the core, not saved: "
                          f"{names}")
            self._tell_user(names)
        return out

    def _tell_user(self, names: str):
        say = getattr(self._main, 'sysMsg_to_monitor', None)
        if not callable(say):
            return
        try:
            import cfg.popt_config
            from fnc.str_fnc import get_strTab
            say(get_strTab('cfg_settings_no_core', cfg.popt_config.POPT_CFG.get_guiCFG_language()).format(names))
        except Exception as ex:         # noqa: BLE001 - the log line above says it already
            logger.error(f"Settings: 'not saved' not shown: {ex!r}")


class _RefusedBlock:
    _open = {}                      # id(owner's local mirror) -> open _RefusedTx (nested blocks share it)

    def __init__(self, mirror, main, owner):
        self._mirror, self._main, self._owner = mirror, main, owner
        self.tx = None

    def __enter__(self):
        tx = self._open.get(id(self._mirror))
        if tx is None:
            tx = self._open[id(self._mirror)] = _RefusedTx(self._mirror, self._main, self._owner)
        tx.depth += 1
        self.tx = tx
        return tx

    def __exit__(self, exc_type, exc, tb):
        tx = self.tx
        tx.depth -= 1
        if tx.depth > 0:
            return False
        self._open.pop(id(self._mirror), None)
        if exc_type is None:
            tx.commit()
        else:
            tx.done = True          # discarded
        return False


class _GuiTx:
    def __init__(self, owner, module_globals=None):
        self._owner = owner
        from cfg.cfg_mirror import CfgMirror
        from cfg.popt_config import Main_CFG
        mirror = _chain_mirror(owner)
        main = _core_main() if mirror is None else None
        if mirror is None:
            mirror = _local_mirror(owner, module_globals)
        if main is not None and isinstance(mirror, CfgMirror) and isinstance(mirror.cfg, Main_CFG):
            self._block = _RefusedBlock(mirror, main, owner)        # PoPT: no local write of the core's areas
        else:
            self._block = mirror.transaction() if isinstance(mirror, CfgMirror) else _DirectBlock(mirror)
        self._tx = None

    def __enter__(self):
        self._tx = self._block.__enter__()
        return self._tx

    def __exit__(self, exc_type, exc, tb):
        outer = self._tx.depth == 1
        self._block.__exit__(exc_type, exc, tb)
        if outer and exc_type is None:
            CfgJobWatch(_tk_root(self._owner), self._tx)
        return False


def _refusal(tx, what) -> str:
    """ the text a part of tx was refused with at once: 'refused', or the core's own for StepUpRequired """
    from gui.guiMain.ui_access import needs_step_up
    applied = getattr(tx, 'applied', None)
    error = applied.get(what, (False, ''))[1] if isinstance(applied, dict) else ''
    return str(error) if needs_step_up(error) else 'refused'


class _Resend:
    """ core_only (KOORDINATION>GUI-215): the parts of a saved transaction the core refused with StepUpRequired,
    sent again once the password was accepted: the same values with the base_version of the first send - an area
    changed meanwhile is refused as stale (nothing written twice); the commands of the transaction go after them
    again (they need the new config), else only the refused ones. jobs / applied / failed() as a transaction;
    no changed(): its own CfgJobWatch asks for no second step-up (one dialog per save). sent: what it sent again """

    def __init__(self, tx, refused: list):
        from cfg.cfg_mirror import to_wire
        self._mirror = tx._mirror
        self.jobs, self.applied, self.callbacks = {}, {}, []
        areas = [a for what in refused for a in str(what).split('+')]
        changed = tx.changed()
        items = [{'area': a, 'value': to_wire(changed[a]), 'base_version': int(tx._base.get(a, 0))}
                 for a in sorted(set(areas)) if a in changed]
        calls = [(n, args) for n, args in getattr(tx, 'calls', ()) if items or n in refused]
        self.sent = {'+'.join(i['area'] for i in items)} if len(items) > 1 else {i['area'] for i in items}
        self.sent.update(set(refused) | {n for n, _a in calls})
        client = self._mirror._client
        if getattr(self._mirror, 'remote', False) is True:     # PRIO 172 S2: patch + version + epoch per area
            for item in items:
                try:
                    name, args = self._mirror.remote_job(item['area'], item['value'], item['base_version'])
                except ValueError as ex:    # NotRead (SECURITY>GUI-40): never read from the core, not sent
                    logger.warning(f"Settings: {ex}")
                    self.applied[item['area']] = (False, str(ex))
                    continue
                if name is not None:
                    self._send(client, name, item['area'], **args)
        elif len(items) > 1:
            self._send(client, 'cfg.set_many', '+'.join(i['area'] for i in items), items=items)
        else:
            for item in items:
                self._send(client, 'cfg.set', item['area'], **item)
        for name, args in calls:
            self._send(client, name, name, **args)

    def _send(self, client, name: str, what: str, **args):
        from gui.guiMain import ui_access
        try:
            self.jobs[ui_access.transport(client.call, name, name, **args)] = what     # S3.4b point 6
        except Exception as ex:     # noqa: BLE001 - CommandRefused (stale, no connection): the window says so
            logger.warning(f"Settings: {what} refused again: {ex}")
            self.applied[what] = (False, str(ex))

    def failed(self) -> list:
        return [what for what, (ok, _e) in self.applied.items() if not ok]


class CfgJobWatch:
    """ Waits (Tk after(), never blocking) until the core answered the jobs of a committed transaction, then
    calls on_done(failed) with [(area or command, error)]. Without jobs on_done runs at once.
    core_only: parts refused with StepUpRequired - one step-up dialog per save; accepted: those parts go again
    (_Resend) and on_done gets the failures of both rounds once; closed without: the refusals as they are """

    def __init__(self, widget, tx, on_done=None):
        self._widget = widget
        self._tx = tx
        self._on_done = on_done
        self._pending = dict(getattr(tx, 'jobs', {}) or {})
        self.failed = [(area, _refusal(tx, area)) for area in tx.failed()]
        self._sub = None
        self._t0 = time.monotonic()
        client = getattr(getattr(tx, '_mirror', None), '_client', None)
        if self._pending and client is not None:
            try:
                self._sub = client.subscribe(self._event, kinds=('job_done',), name=f'{client.client_id}:cfg')
            except RuntimeError as ex:      # no event bus: nobody can answer
                log_throttled(logger, logging.WARNING, 'cfg_write_no_bus',
                              f"Settings: config written, no answer possible ({ex})")
                self._pending.clear()
        self._client = client
        self._read_token = None             # F4: the mirror's read_back of the written areas, once answered
        self._read_t0 = 0.0
        self._poll()

    def _event(self, kind, fields):
        if kind != 'job_done':
            return
        what = self._pending.pop(fields.get('id'), None)
        if what is not None and is_unknown(fields):
            self.failed.append((what, RESULT_UNKNOWN))
        elif what is not None and not fields.get('ok', True):
            self.failed.append((what, str(fields.get('error', ''))))

    def _poll(self):
        if self._sub is not None and self._pending:
            try:
                self._sub.drain()
            except Exception as ex:
                logger.error(f"Settings: answers of the core not read: {ex!r}")
                self._pending.clear()
        if self._pending and time.monotonic() - self._t0 < WAIT_S:
            try:
                self._widget.after(POLL_MS, self._poll)
                return
            except Exception:           # window gone (TclError): finish here
                pass
        if self._pending:
            log_throttled(logger, logging.WARNING, 'cfg_write_timeout',
                          f"Settings: no answer of the core for {sorted(set(self._pending.values()))}")
            self.failed.extend((what, RESULT_UNKNOWN) for what in self._pending.values())     # PRIO 98: not failed
            self._pending.clear()
        self._drop_unknown()
        if self._read_back():
            return
        if not self._ask_step_up():
            self._finish()

    def _written(self) -> list:
        """ the config areas this transaction wrote and the core took (job ids of cfg.set / cfg.patch / set_many;
            commands and refused or unknown parts left out) """
        mirror = getattr(self._tx, '_mirror', None)
        known = set(getattr(getattr(mirror, '_remote', None), '_areas', ()) or ())
        bad = {str(what) for what, _error in self.failed}
        areas = []
        for what in (getattr(self._tx, 'jobs', {}) or {}).values():
            if str(what) in bad:
                continue
            areas += [a for a in str(what).split('+') if a in known and a not in areas]
        return areas

    def _read_back(self) -> bool:
        """ F4: True while the remote GUI waits for the written areas from the core (polled with after()) """
        mirror = getattr(self._tx, '_mirror', None)
        if not callable(getattr(mirror, 'read_back', None)):
            return False
        areas = self._written()
        if not areas:
            return False
        if self._read_token is None:
            self._read_token = mirror.read_back(areas)
            self._read_t0 = time.monotonic()
            if self._read_token is None:
                return False            # local: the copy is written already
        if mirror.read_since(areas, self._read_token):
            return False
        if time.monotonic() - self._read_t0 >= READ_BACK_S:
            log_throttled(logger, logging.WARNING, 'settings_read_back',
                          f"Settings: {', '.join(areas)} not read back from the core in {READ_BACK_S:g} s - the "
                          f"window shows the copy it has")
            return False
        try:
            self._widget.after(POLL_MS, self._poll)
        except Exception:               # window gone (TclError): finish here
            return False
        return True

    def _ask_step_up(self) -> bool:
        """ True: the step-up dialog took the refused parts over (_finish follows after it) """
        from gui.guiMain import ui_access
        refused = [what for what, error in self.failed if ui_access.needs_step_up(error)]
        if not refused or not hasattr(self._tx, 'changed') \
                or getattr(getattr(self._tx, '_mirror', None), '_client', None) is None:
            return False
        if self._sub is not None:
            self._client.unsubscribe(self._sub)
            self._sub = None
        def again():
            resend = _Resend(self._tx, refused)
            kept = [(what, error) for what, error in self.failed if what not in resend.sent]

            def answered(failed):
                self.failed = kept + list(failed)       # the first round's other failures, then the second's
                self._finish()
            CfgJobWatch(self._widget, resend, answered)
        return ui_access.ask_step_up(self._widget, again, self._finish)

    def _drop_unknown(self):
        """ PRIO 98: the mirror forgets the areas of unknown result - the next read asks the core """
        mirror = getattr(self._tx, '_mirror', None)
        drop = getattr(mirror, 'drop', None)
        if not callable(drop):
            return
        for what in unknown_of(self.failed):
            for area in str(what).split('+'):       # cfg.set_many: 'stat_cfgs+web'
                drop(area)

    def _finish(self):
        if self._sub is not None:
            self._client.unsubscribe(self._sub)
            self._sub = None
        for what, error in self.failed:
            logger.warning(f"Settings: {what} not taken over: {error}")
        callbacks = list(getattr(self._tx, 'callbacks', ()))
        if self._on_done is not None:
            callbacks.append(self._on_done)
        self._on_done = None
        for fn in callbacks:
            try:
                fn(list(self.failed))
            except Exception as ex:
                logger.error(f"Settings: after saving: {ex!r}", exc_info=True)
