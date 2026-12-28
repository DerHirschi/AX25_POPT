"""
Fern-GUI S2 (R56): how a settings tab reads the running core - queries and commands of the facade over the main
window's client (gui/guiMain/ui_access.py), never the core handler itself.

    core_link.query(win, 'converse.state')          a copy of plain data, None without client or answer
    core_link.renew(win, 'notify.status')           a KEPT answer is asked again now (query_async, no wait)
    core_link.fresh(win, 'mcast.state')             a KEPT answer is forgotten: the next read asks and waits
    core_link.snapshot(win, 'ports')                a snapshot, read again only when its version changed
    core_link.call(win, 'beacon.reinit')            a command; the job id, 0 if not sent
    core_link.call_then(win, 'port.delete', done, port_id=3)    done(ok, error) when the core answered
    core_link.call_result(win, 'port.apply_cfg', done, port_id=3)   a command with a result: done(ok, error, result)

win is the settings window or a tab's window (anything with get_root_gui(), or the main window itself). Commands
that need the new config of a save go with the save instead: tx.call(...) in the cfg_tx block (cfg_write.py).
Tk-free.
"""
import copy
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain import ui_access

NO_CORE = 'no connection to the core'
WAITERS_MAX = 64            # the same bound as ui_access.JOB_WAITERS_MAX
# PRIO 98 (200 ms bar): state queries the settings pages read in every refresh round and at every open - kept per
# main window (gui/guiMain/ui_query_cache.QueryCache): the first read waits, later ones get the kept answer and
# renew it over query_async after MAX_AGE_S (smoke at 200 ms: notify.status, mcast.state waited 25/21 times, ~5 s
# each). converse.state is no KEPT one: its page shows it every 2 s and asks it over query_async (query_async())
# R68 (WARTESTELLEN_R67 #3): gpio.state and onewire.available decide at every open of the settings window whether
# its GPIO and 1-Wire tabs are there (12 waits each in the smoke), netinv.running and settings.rx_echo at every
# open of their page (12 each) - kept too. After an own change the page reads them fresh (fresh()): the GPIO tab's
# update button, the net inventory's state after its reload, the RX echo rules after their apply
# R72 review (Fern-GPIO): prp.ui_keys decides at every right click in MH / UserDB whether the line "Fern-GPIO ..."
# is there - kept too; gui/prp/ui_key_proxy.py forgets it (fresh()) once prp.ui_key_set / _remove answered
KEPT = ('notify.status', 'mcast.state', 'gpio.state', 'onewire.available', 'netinv.running', 'settings.rx_echo',
        'prp.ui_keys')
_KEPT_ATTR = '_core_link_kept'      # on the main window: (client, QueryCache) - a new client starts empty


# attributes a page or window uses for the window above it (port window -> settings window -> main window ...)
UP_ATTRS = ('setting_win_root', '_settings_win', '_root_win', 'root_win', '_main_cl', '_main_win', 'main_win',
            '_tab', '_root_win_ref')
DEPTH = 5


def _ups(obj) -> list:
    out = []
    get_root = getattr(obj, 'get_root_gui', None)
    if callable(get_root):
        try:
            out.append(get_root())
        except Exception:       # noqa: a half built window - its other references may still lead up
            pass
    try:
        attrs = vars(obj)
    except TypeError:
        attrs = {}
    out += [attrs[name] for name in UP_ATTRS if attrs.get(name) is not None]
    return [o for o in out if o is not None]


def owner_of(win):
    """ the object whose client carries the facade: win itself if it has one, else the first window above it that
    has one (get_root_gui() or the usual references, a few levels); win itself if none has """
    if win is None:
        return None
    seen, level = set(), [win]
    for _ in range(DEPTH):
        nxt = []
        for obj in level:
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            main = ui_access.main_of(obj)
            if main is not None:
                return main         # the holder of the client itself (R67): one main window, its collector
            nxt += _ups(obj)
        level = nxt
    return win


def remote(win) -> bool:
    """ PRIO 98: the window's client is not the local one - files, devices and programs of its settings are those of
    the core's computer, not of this one """
    client = ui_access.client_of(owner_of(win))
    return client is not None and getattr(client, 'origin', 'local') != 'local'


def connected(win) -> bool:
    """ a client to the core is there (False: tests and windows without the main window) """
    owner = owner_of(win)
    return owner is not None and ui_access.client_of(owner) is not None


def query(win, name: str, /, **args):
    owner = owner_of(win)
    if owner is None:
        return None
    cache = _kept(owner) if name in KEPT else None
    if cache is None:
        return ui_access.core_query(owner, name, **args)
    return _copy(cache.get(name, None, **args))             # the reader may change its copy


def _copy(value):
    """ a copy the reader may change; a frozen answer (MappingProxyType, tuples: no deepcopy) as plain data """
    try:
        return copy.deepcopy(value)
    except TypeError:
        from core.ui_port.plain import plain
        return plain(value)


def query_async(win, name: str, done, /, **args) -> int:
    """ the query without waiting: done(ok, error, value) in a later collector round (Tk thread); the ticket, 0 when
    not sent (no client, no query_async, refused) - then ask with query() """
    owner = owner_of(win)
    if owner is None or ui_access.client_of(owner) is None:
        return 0
    return int(ui_access.core_query_async(owner, name, done, **args) or 0)


def renew(win, name: str, /, **match) -> int:
    """ a KEPT answer is asked again now without waiting (the next reads see the new one once it came) """
    owner = owner_of(win)
    cache = _kept(owner, create=False) if owner is not None else None
    return cache.invalidate(name, **match) if cache is not None else 0


def fresh(win, name: str, /, **match) -> int:
    """ a KEPT answer forgotten: the next read asks and waits (after a change the reader must see at once) """
    owner = owner_of(win)
    cache = _kept(owner, create=False) if owner is not None else None
    return cache.drop(name, **match) if cache is not None else 0


def _kept(owner, create: bool = True):
    """ the QueryCache of the main window owner for its client; None without a client """
    client = ui_access.client_of(owner)
    if client is None:
        return None
    got = getattr(owner, _KEPT_ATTR, None)
    if got is not None and got[0] is client:
        return got[1]
    if got is not None:
        got[1].close()              # another client: nothing of the old one is shown
    if not create:
        return None
    from gui.guiMain.ui_query_cache import QueryCache

    def ask(name, default, **args):
        value = ui_access.core_query(owner, name, **args)
        return default if value is None else value

    def ask_async(name, args, done):
        return ui_access.core_query_async(owner, name, done, **args)

    def cancel(ticket):
        ui_access.core_query_cancel(owner, ticket)
    cache = QueryCache(ask, ask_async, cancel)
    try:
        setattr(owner, _KEPT_ATTR, (client, cache))
    except AttributeError:          # an owner that takes no attributes (slots): asked each time as before
        return None
    return cache


def snapshot(win, name: str):
    owner = owner_of(win)
    return ui_access.snapshot(owner, name) if owner is not None else None


def call(win, name: str, /, **args) -> int:
    """ the job id; 0 without a client (a window without the main window: nothing runs that it could act on, so
    only a debug line) or when the core refused it (logged by ui_access) """
    if not connected(win):
        logger.debug(f"Settings: command {name!r} not sent, no connection to the core")
        return 0
    return ui_access.core_call(owner_of(win), name, **args)


def call_then(win, name: str, done, /, **args) -> int:
    """ call, and done(ok, error) in the Tk thread when the core answered (0: not sent, done is not called) """
    if not connected(win):
        logger.debug(f"Settings: command {name!r} not sent, no connection to the core")
        return 0
    return ui_access.core_call_then(owner_of(win), name, done, **args)


def call_then_try(win, name: str, done, /, **args) -> tuple:
    """ call_then, and why it was not sent: (job, '') or (0, reason) - the core's refusal (R71) or NO_CORE """
    if not connected(win):
        logger.debug(f"Settings: command {name!r} not sent, no connection to the core")
        return 0, NO_CORE
    return ui_access.core_call_then_try(owner_of(win), name, done, **args)


def query_then(win, name: str, done, /, **args) -> int:
    """ a query, slow ones too (query(slow=True)): done(ok, error, answer) in the Tk thread - at once for a query that
    is not slow (-1). 0: not sent (no client, refused; done is not called) """
    owner = owner_of(win)
    if owner is None or not connected(win):
        logger.debug(f"Settings: query {name!r} not sent, no connection to the core")
        return 0
    return ui_access.core_query_then(owner, name, done, **args)


def _collector_of(owner):
    """ the main window's TkUiCollector (it hands job_done.result over in the Tk thread) """
    for obj in (owner, getattr(owner, '_gui_root', None), getattr(owner, '_root_class', None),
                getattr(owner, '_root_cl', None), getattr(owner, '_gui', None)):
        col = getattr(obj, 'ui_collector', None) if obj is not None else None
        if col is not None:
            return col
    return None


def call_result(win, name: str, done, /, **args) -> tuple:
    """ a command with a result (command(result=True), e.g. cfg.import, port.apply_cfg): done(ok, error, result) in
    the Tk thread when its job_done arrives - the result reaches only a subscription of the calling client, the main
    window's collector keeps one (TkUiCollector.results_of / result_waiters, like ui_access.core_query_then).
    (job id, '') or (0, reason): no client / collector or refused at once (done is not called then).
    core_only (KOORDINATION>GUI-215): refused with StepUpRequired - the step-up dialog, (STEP_UP_PENDING, ''): sent
    again once the password is accepted, else done(False, refusal, None); also when the 403 comes as the answer """
    owner = owner_of(win)
    client = ui_access.client_of(owner) if owner is not None else None
    col = _collector_of(owner) if owner is not None else None
    if client is None or col is None or not hasattr(col, 'result_waiters') or not col.results_of(client):
        log_throttled(logger, logging.WARNING, ('settings_no_client', name),
                      f"Settings: {name} not sent, no connection to the core (UiClient)")
        return 0, NO_CORE
    def retry():
        call_result(win, name, done, **args)

    def cancel():
        done(False, f'{ui_access.STEP_UP}: {name}: no password given', None)
    refused = ui_access.command_refused_before(client, name)
    if refused:
        return 0, refused       # PRIO 137: not offered to this login (core only) - not sent each tick, no audit flood
    guarded = ui_access.guard_step_up(owner, done, retry)
    ticket = ui_access.call_async_try(owner, client, name, args, guarded, retry, cancel)  # R68 (5.2b): no wait
    if ticket:
        return ticket, ''
    from core.ui_port.commands import CommandRefused
    try:
        job = int(ui_access.transport(client.call, name, name, **args) or 0)     # S3.4b point 6
    except CommandRefused as ex:
        if ui_access.needs_step_up(ex) and ui_access.ask_step_up(win, retry, cancel):     # over the settings window
            return ui_access.STEP_UP_PENDING, ''
        # R65 (GUI-2): throttled - a closed client refuses every tick (notify.popup_take each second, no end)
        ui_access.note_command_refused(client, name, ex)
        log_throttled(logger, logging.WARNING, ('settings_refused', name, str(ex)),
                      f"Settings: {name} refused: {ex}")
        return 0, str(ex)
    if not job:
        return 0, NO_CORE
    waiters = col.result_waiters
    while len(waiters) >= WAITERS_MAX:
        waiters.pop(next(iter(waiters)))        # the oldest: its job_done got lost
    waiters[job] = guarded
    return job, ''
