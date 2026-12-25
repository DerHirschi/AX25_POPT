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
Tk-free except CfgJobWatch, which polls with widget.after().
"""
import logging
import time
import weakref

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

# attributes a window or tab uses for the window above it (settings window, main window ...)
UP_ATTRS = ('cfg_mirror', '_settings_win', '_root_win', 'root_win', '_main_win', 'main_win', '_main_cl',
            '_main_class', '_gui_root', '_root_class', '_root_cl', '_gui', '_gui_main', '_tab', '_main_stt_win',
            '_port_sett_root')
_LOCAL = weakref.WeakKeyDictionary()     # config -> CfgMirror without client (no main window)
POLL_MS = 40
WAIT_S = 15.0


def mirror_of(owner, depth: int = 6, module_globals=None):
    """ the CfgMirror of the main window reachable from owner; a local one (no client) on the POPT_CFG of
    module_globals (the calling window module) or of the owner's module if there is none. A test double there
    (no Main_CFG) is returned itself: cfg_tx then writes into it directly. """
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
    cfg = (module_globals or {}).get('POPT_CFG')
    if cfg is None:
        cfg = getattr(sys.modules.get(type(owner).__module__), 'POPT_CFG', None)
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    return cfg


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


class _GuiTx:
    def __init__(self, owner, module_globals=None):
        self._owner = owner
        mirror = mirror_of(owner, module_globals=module_globals)
        from cfg.cfg_mirror import CfgMirror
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


class CfgJobWatch:
    """ Waits (Tk after(), never blocking) until the core answered the jobs of a committed transaction, then
    calls on_done(failed) with [(area or command, error)]. Without jobs on_done runs at once. """

    def __init__(self, widget, tx, on_done=None):
        self._widget = widget
        self._tx = tx
        self._on_done = on_done
        self._pending = dict(getattr(tx, 'jobs', {}) or {})
        self.failed = [(area, 'refused') for area in tx.failed()]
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
        self._poll()

    def _event(self, kind, fields):
        if kind != 'job_done':
            return
        what = self._pending.pop(fields.get('id'), None)
        if what is not None and not fields.get('ok', True):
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
            self.failed.extend((what, 'timeout') for what in self._pending.values())
            self._pending.clear()
        self._finish()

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
