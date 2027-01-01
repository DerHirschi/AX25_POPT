"""Fern-GUI S2 Auftrag 3 (Pilot main window, SKIZZE_FERN_GUI §3): how the main window and its frames reach the core.

    core_call(owner, 'alarm.reset', name='dx')     command over the window's UiClient (job_done answers)
    core_query(owner, 'channel', ch_id=3)          query (a copy of plain data), None if refused or no answer
    gui_cfg_set(owner, 'gui_main_parm', value)     the GUI's own config (GUI_AREAS): written by the CfgMirror
    gui_cfg_merge(owner, 'gui_main_parm', {...})   the same, only the given keys of the area

owner is the main window or anything that has it as ui_client / cfg_mirror (frames get it from their root).
Never raises: a refused command or query is logged (throttled) and answered with 0 / None, like a core that does
not take it. Tk-free.
"""
import logging
import threading
import time
import weakref

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

_LOCAL_MIRROR = []          # CfgMirror without client: GUI areas only (windows built without the main window)
# S3.4b point 6 (GUI-2>KOORDINATION-162 find 3): what a client raises when its connection to the core is gone (a
# network client: ConnectionError, TimeoutError, a closed socket) - handled like "no client", never into a window
TRANSPORT_ERRORS = (OSError, EOFError)
NO_CONNECTION = 'no connection to the core'


def transport(fnc, name: str, /, *args, **kwargs):
    """ fnc(*args, **kwargs) of a client; a transport error becomes the client's refusal CommandRefused(no
    connection), which every caller of a client already handles (None / 0, logged throttled). A local client has
    no connection to lose: its OSError (a file of a query handler) keeps its own text (GUI-2 NIT 1) """
    if getattr(fnc, '__name__', '') in COMMAND_WAYS:
        _forget_queries(getattr(fnc, '__self__', None))     # TB-FG: a command may change what a query answers
    try:
        return fnc(*args, **kwargs)
    except TRANSPORT_ERRORS as ex:
        from core.ui_port.commands import CommandRefused
        local = getattr(getattr(fnc, '__self__', None), 'origin', '') == 'local'
        why = 'error in the core' if local else NO_CONNECTION
        raise CommandRefused(f'{name}: {why} ({type(ex).__name__}: {ex})') from None


# the attributes under which a window, frame or helper keeps the main window (PoPT_GUI_Main). One list for client,
# collector, waiters and mirror (R67, GUI-2): before, each lookup had its own and only the collector knew
# '_root_win' (gui.guiToplevelBase.PoPTToplevel) - a PoPTToplevel passing itself as owner found the collector but
# no client, its queries were refused with 'no connection to the core' (converse window, converse.win_state)
ROOT_ATTRS = ('_gui_root', '_root_class', '_root_cl', '_gui', '_root_win')


def owner_roots(owner) -> tuple:
    """ the owner itself, then the main window under each of ROOT_ATTRS (None where it has none) """
    return (owner,) + tuple(getattr(owner, a, None) for a in ROOT_ATTRS)


def main_of(owner):
    """ the object that holds the UiClient itself (the main window): owner or its root under ROOT_ATTRS; None
    without. A walk up the windows (aprs_ui.main_gui, settings core_link.owner_of) returns this one, not the
    window in between that only reaches it - that one has no collector, toplevel_manager or mirror of its own """
    from core.ui_port.client import UiClient
    for obj in owner_roots(owner):
        if obj is not None and isinstance(getattr(obj, 'ui_client', None), UiClient):
            return obj
    return None


def client_of(owner):
    """ the UiClient of the main window (owner itself or its root), None without """
    main = main_of(owner)
    return main.ui_client if main is not None else None


def mirror_of(owner):
    """ the CfgMirror of the main window; a local one for GUI areas if the owner has none """
    from cfg.cfg_mirror import CfgMirror
    for obj in owner_roots(owner):
        mirror = getattr(obj, 'cfg_mirror', None) if obj is not None else None
        if isinstance(mirror, CfgMirror):
            return mirror
    if not _LOCAL_MIRROR:
        # no cache (as CfgMirror documents for a window without the main window): its config may change without a
        # new area version - a test patching a getter got the copy of an earlier test (R65)
        _LOCAL_MIRROR.append(CfgMirror(cache=False))
    return _LOCAL_MIRROR[0]


# core_only (KOORDINATION>GUI-215, fern_gui.md 4.5): a network admin's command or query the core refuses with
# StepUpRequired (passwords, accounts, rights openings, security lists, cfg.set of an endpoint or a secret, while
# gui.step_up is on). With a done (core_call_then, core_call_result, core_query_async) the GUI asks for the password
# (gui/gui_classes/step_up_dialog.ask: one dialog for all refused meanwhile) and sends the same request again once
# it is accepted (O9); closed without, done gets the refusal - done stays exactly once. The ticket meanwhile is
# STEP_UP_PENDING (true: "sent, the answer follows"). Without a done (core_call: the caller waits for the job id
# itself) the dialog comes, nothing is sent again - the caller reports the refusal as before.
STEP_UP = 'StepUpRequired'
STEP_UP_PENDING = -1


def needs_step_up(error) -> bool:
    """ the refusal is StepUpRequired (the class leads the text, as error_to_wire gives it) """
    return str(error or '').startswith(STEP_UP)


def ask_step_up(owner, retry=None, cancel=None) -> bool:
    """ the step-up dialog for a refused request (gui.gui_classes.step_up_dialog.ask); False without a window """
    try:
        from gui.gui_classes.step_up_dialog import ask
        return bool(ask(owner, retry, cancel))
    except Exception as ex:     # noqa: BLE001 - no Tk (tests, tools): the refusal stays as it was
        log_throttled(logger, logging.WARNING, 'ui_step_up_ask', f'GUI: step-up dialog not shown: {type(ex).__name__}')
        return False


def guard_step_up(owner, done, retry):
    """ done of a command whose refusal may come later (over the net the 403 is an answer): StepUpRequired there
        opens the dialog too - accepted: retry() (the request again, with the original done), else done(refusal) """
    def guarded(ok, error='', *rest):
        if not ok and needs_step_up(error) and ask_step_up(owner, retry, lambda: done(ok, error, *rest)):
            return
        done(ok, error, *rest)
    return guarded


def _step_up_or(owner, ex, retry, cancel) -> bool:
    """ True when ex is StepUpRequired and the dialog took the request over (retry / cancel follow) """
    return needs_step_up(ex) and ask_step_up(owner, retry, cancel)


# R68 (WARTESTELLEN_R67 #11, fern_gui.md 5.2b): commands whose failure the user need not see go out over
# call_async without done (Security: never cfg.set, userdb.* or security.* - those need JobFailed / RESULT_UNKNOWN).
# PRIO 98 R71 (BBS>KOORDINATION-405): only idempotent commands - a second one while the first still waits is
# dropped, never sent the old, waiting way (it would change nothing):
#   alarm.reset    switches an alarm off (name=...): twice off = off
#   chan.bell_ack  takes the bell of a channel back (ch_id=...): twice taken back = taken back
#   text.sysop_active  the sysop is at a PoPT window (PRIO 184 b2): twice active = active, the AFK clock starts again
# A15 (N165, R83): ft.ask_available - the lease of the FT ask bar (flag, front), said again every HEARTBEAT_S; its
# waiting call froze the Tk thread ~0.5 s at 200 ms when a window with the bar opened or closed
FIRE_AND_FORGET = frozenset(('alarm.reset', 'chan.bell_ack', 'text.sysop_active', 'ft.ask_available'))
FAF_PENDING_MAX_S = 30.0     # a fire-and-forget still without its end this long: its done got lost, send again
_faf_pending = weakref.WeakKeyDictionary()      # client -> {(name, args): sent at}; a closed client goes with it


def _faf_key(name: str, args: dict):
    return name, repr(sorted((str(k), repr(v)) for k, v in args.items()))


def _fire_and_forget(owner, client, name: str, args: dict) -> int:
    """ PRIO 98 R71: an idempotent command of FIRE_AND_FORGET. The same one (name and args) still on its way:
    dropped (0, nothing sent). Else over call_async; refused there at once
    (the core still runs the same, the limit, no connection): dropped as well - never the old, waiting call().
    None: this client has no call_async (or no collector polls it) - the caller goes the old way """
    try:
        book = _faf_pending.setdefault(client, {})
    except TypeError:
        book = {}                   # a client without weak references (a stand-in): no hold-back
    key, now = _faf_key(name, args), time.monotonic()
    sent = book.get(key)
    if sent is not None and now - sent < FAF_PENDING_MAX_S:
        logger.debug(f'GUI: {name!r} dropped, the same is still on its way')
        return 0

    def done(_ok, _error='', _result=None):
        if book.get(key) == now:
            book.pop(key, None)
    ticket = _call_async(owner, client, name, args, done)
    if ticket is None:
        return None
    if ticket:
        book[key] = now
    else:
        log_throttled(logger, logging.INFO, ('ui_faf_dropped', name),
                      f'GUI: {name!r} not sent (refused at once), dropped - it changes nothing twice')
    return ticket


def call_async_try(owner, client, name: str, args: dict, done, retry=None, cancel=None) -> int:
    """ R68 (fern_gui.md 5.2b): the command over the client's call_async - the ticket comes from the client, the Tk
    thread waits for no job id (over a network a round trip). done(ok, error, result) follows once in the
    collector's poll (None: fire and forget). 0: no call_async, or refused at once (a command of the same name and
    key still waiting, the limit), or no collector that polls the client (a stand-in without poll_client: the done
    of a ticket would never come) - the caller then goes the old way """
    return _call_async(owner, client, name, args, done, retry, cancel) or 0


def _call_async(owner, client, name: str, args: dict, done, retry=None, cancel=None):
    """ call_async_try; None instead of 0 when call_async was not tried (none, NotImplementedError, no collector) """
    fnc = getattr(client, 'call_async', None)
    col = _collector_of(owner)
    if not callable(fnc) or col is None or not hasattr(col, 'poll_client'):
        return None
    try:
        ticket = int(transport(fnc, name, name, dict(args), done, owner=owner_key(owner)) or 0)
    except NotImplementedError:
        return None             # the UiClient base: this client has no call_async - the old way, nothing to log
    except Exception as ex:     # noqa: BLE001 - CommandRefused (no connection) or a client refusing the owner
        if retry is not None and _step_up_or(owner, ex, retry, cancel):
            return STEP_UP_PENDING      # core_only: the password again, then retry() (or cancel())
        log_throttled(logger, logging.WARNING, ('ui_call_async', name), f'GUI: call_async {name!r}: {ex}')
        return 0
    if ticket:
        col.poll_client = client        # the collector's drain delivers the done calls (client.poll)
    return ticket


def core_call(owner, name: str, /, **args) -> int:
    """ command name(**args) to the core; the job id, 0 if there is no client or the core refused it. A name of
    FIRE_AND_FORGET goes over call_async when the client has it (R68): then a ticket of the client. StepUpRequired:
    the dialog, nothing sent again (the caller waits for its own job id). The reason of a 0: core_call_try """
    return _core_call_try(owner, name, args)[0]


# R71 (KOORDINATION, live log): a refusal of the core is not "no connection" - the *_try functions hand its reason
FAF_DROPPED = 'not sent: the same is still on its way'


def no_connection(why: str) -> bool:
    """ the reason of a *_try is no connection to the core (none, or lost: transport's text), not a refusal """
    return not why or NO_CONNECTION in str(why)


def core_call_try(owner, name: str, /, **args) -> tuple:
    """ core_call, and why it was not sent: (job, '') or (0, reason) - NO_CONNECTION only without a client or when
    the connection is lost, else the core's refusal (CommandRefused, e.g. its argument check), as core_query_try """
    return _core_call_try(owner, name, args)


def _core_call(owner, name: str, args: dict, retry=None, cancel=None) -> int:
    return _core_call_try(owner, name, args, retry, cancel)[0]


def _core_call_try(owner, name: str, args: dict, retry=None, cancel=None) -> tuple:
    client = client_of(owner)
    if client is None:
        log_throttled(logger, logging.WARNING, ('ui_access_no_client', name),
                      f"GUI: command {name!r} not sent, no connection to the core (UiClient)")
        return 0, NO_CONNECTION
    refused = command_refused_before(client, name)
    if refused:
        return 0, refused               # PRIO 137: not offered to this login - not sent (no round trip, no audit)
    if name in FIRE_AND_FORGET:
        ticket = _fire_and_forget(owner, client, name, args)
        if ticket is not None:
            return ticket, '' if ticket else FAF_DROPPED   # sent, or dropped (still on its way / refused): no wait
    from core.ui_port.commands import CommandRefused
    try:
        job = int(transport(client.call, name, name, **args) or 0)
    except CommandRefused as ex:
        if needs_step_up(ex):
            if retry is not None and ask_step_up(owner, retry, cancel):
                return STEP_UP_PENDING, ''
            if retry is None:
                ask_step_up(owner)      # the password again; the caller says the command was refused
        note_command_refused(client, name, ex)
        log_throttled(logger, logging.WARNING, ('ui_access_refused', name), f"GUI: command {name!r} refused: {ex}")
        return 0, str(ex) or NO_CONNECTION
    return job, '' if job else NO_CONNECTION


_MAIN_CLIENT = []            # the UiClient of the GUI's main window (note_main_client), for has_query


def note_main_client(client):
    """ guiMain: the one client of this GUI - has_query asks the queries it may use (a NetClient knows them from its
    login); None forgets it """
    _MAIN_CLIENT[:] = [client] if client is not None else []


def has_query(name: str) -> bool:
    """ the core offers the query / snapshot to this GUI (an area module of a specialist, e.g. aprs.state): a window
    greys a menu entry or keeps an older path without it. Remote GUI: the list of the login (NetClient.query_names,
    the core's queries.names_for) - this process loaded no area module, its own table has the base queries only.
    Local (or a core without that list): the table of this process, filled by the core at its start """
    client = _MAIN_CLIENT[0] if _MAIN_CLIENT else None
    names = getattr(client, 'query_names', None)
    if isinstance(names, (frozenset, set)):     # only a real list of the login (not a stub's catch-all attribute)
        return name in names
    from core.ui_port.queries import QUERIES
    return name in QUERIES


def login_offers(name: str):
    """ GUI-297: True/False when this GUI has the query list of a remote login (NetClient.query_names), None
    without one (local: the window decides as before - the area modules of a local core may load later) """
    client = _MAIN_CLIENT[0] if _MAIN_CLIENT else None
    names = getattr(client, 'query_names', None)
    if isinstance(names, (frozenset, set)):
        return name in names
    return None


def login_reads_snapshot(name: str):
    """ GCV-27 (CORE-GCV26): False when the remote login may not read the snapshot name - its role below the
    snapshot's, or a local_only one below admin (R66; the admin reads them through the core's net_admin table: left
    to the core). None locally / without a login list. The snapshots are not in query_names: the same rule as the
    core's queries.may_read_snapshot without the net_admin table """
    client = _MAIN_CLIENT[0] if _MAIN_CLIENT else None
    if not isinstance(getattr(client, 'query_names', None), (frozenset, set)):
        return None                 # local, or a core without the login list: as before
    role = getattr(client, 'role', None)
    from core.ui_port.queries import SNAPSHOTS, role_rank
    q = SNAPSHOTS.get(name)
    if q is None or not isinstance(role, str):
        return None
    try:
        if role_rank(role) < role_rank(q.role):
            return False
        if q.local_only and role_rank(role) < role_rank('admin'):
            return False
    except Exception as ex:          # an unknown role name: the core decides
        logger.debug(f'login_reads_snapshot {name}: {ex!r}')
        return None
    return True


JOB_WAITERS_MAX = 64          # results waited for at once; an older one is dropped (its job_done got lost)


def core_call_then(owner, name: str, done, /, **args) -> int:
    """ core_call, and done(ok, error) in the Tk thread when its job_done arrives (the command runs in the next
    core round); the job id, 0 if refused at once (done is not called then); STEP_UP_PENDING: refused with
    StepUpRequired, the dialog is open - sent again once accepted, else done(False, refusal). The reason of a 0:
    core_call_then_try """
    return core_call_then_try(owner, name, done, **args)[0]


def core_call_then_try(owner, name: str, done, /, **args) -> tuple:
    """ core_call_then, and why it was not sent: (job, '') or (0, reason) as core_call_try (done is not called) """
    def retry():
        core_call_then(owner, name, done, **args)

    def cancel():
        done(False, f'{STEP_UP}: {name}: no password given')
    job, why = _core_call_try(owner, name, args, retry=retry, cancel=cancel)
    if job == STEP_UP_PENDING or not job:
        return job, why
    waiters = None
    for obj in owner_roots(owner):
        waiters = getattr(getattr(obj, 'ui_collector', None), 'job_waiters', None) if obj is not None else None
        if isinstance(waiters, dict):
            break
    if isinstance(waiters, dict):
        while len(waiters) >= JOB_WAITERS_MAX:
            waiters.pop(next(iter(waiters)))
        waiters[job] = guard_step_up(owner, done, retry)
    return job, ''


def core_call_result(owner, name: str, done, /, **args) -> int:
    """ Tk thread: a command with a result (command(result=True)) - done(ok, error, result) in the Tk thread when
    its job_done arrives, as core_query_then (the result reaches only the asking client's subscription). The job
    id, 0 if refused or without client / collector (done is not called then); STEP_UP_PENDING as core_call_then.
    The reason of a 0: core_call_result_try """
    return core_call_result_try(owner, name, done, **args)[0]


def core_call_result_try(owner, name: str, done, /, **args) -> tuple:
    """ core_call_result, and why it was not sent: (job, '') or (0, reason) as core_call_try (done is not called) """
    client, col = client_of(owner), _collector_of(owner)
    if not _results_ready(client, col):
        log_throttled(logger, logging.WARNING, ('ui_access_no_client', name),
                      f"GUI: command {name!r} not sent, no result subscription of the core (UiClient)")
        return 0, NO_CONNECTION

    def retry():
        core_call_result(owner, name, done, **args)

    def cancel():
        done(False, f'{STEP_UP}: {name}: no password given', None)
    guarded = guard_step_up(owner, done, retry)
    ticket = call_async_try(owner, client, name, args, guarded, retry, cancel)   # R68: no wait for the job id (5.2b)
    if ticket:
        return ticket, ''
    job, why = _core_call_try(owner, name, args, retry=retry, cancel=cancel)
    if job == STEP_UP_PENDING or not job:
        return job, why
    waiters = col.result_waiters
    while len(waiters) >= JOB_WAITERS_MAX:
        waiters.pop(next(iter(waiters)))        # the oldest: its job_done got lost
    waiters[job] = guarded
    return job, ''


def _results_ready(client, col) -> bool:
    return client is not None and col is not None and hasattr(col, 'result_waiters') and bool(col.results_of(client))


def results_ready(owner) -> bool:
    """ a command with a result (core_call_result) can be sent now: the window's client has its result
        subscription (not yet at start-up, R65 F2) """
    return _results_ready(client_of(owner), _collector_of(owner))


def _collector_of(owner):
    for obj in owner_roots(owner):
        col = getattr(obj, 'ui_collector', None) if obj is not None else None
        if col is not None:
            return col
    return None


def core_query_then(owner, name: str, done, /, **args) -> int:
    """ Tk thread: a slow query (query(..., slow=True), KOORDINATION>CORE-94) - done(ok, error, result) in the Tk
    thread when its job_done arrives; the result reaches only a subscription of the asking client, the collector
    keeps one (TkUiCollector.results_of). A query that is not slow answers at once: done(True, '', answer) now.
    The job id; -1 for a query that answered at once; 0 if refused or without client / collector (done is not
    called then) """
    return core_query_try(owner, name, done, **args)[0]


QUERY_BUSY = 'too many open queries'    # the core's M3 refusal (core/ui_port/clients.py): try again a bit later


def core_query_try(owner, name: str, done, /, **args) -> tuple:
    """ core_query_then, and why it was refused: (job, '') or (0, reason). With the main window's collector a slow
    query goes through its beat (slow_takt, GUI-192): the client's limit of open slow queries (shared by all windows
    of the process) makes it wait, not refuse - job is then a ticket of the beat, done comes later, with the reason
    if the core kept refusing. Without the beat (stand-ins) a reason ending in QUERY_BUSY is that limit: the caller
    may ask again soon, that refusal is not logged """
    client, col = client_of(owner), _collector_of(owner)
    if client is None or col is None or not hasattr(col, 'result_waiters'):
        log_throttled(logger, logging.WARNING, ('ui_access_no_client', name),
                      f"GUI: query {name!r} not sent, no connection to the core (UiClient)")
        return 0, 'no connection to the core'
    from core.ui_port.queries import QUERIES
    if QUERIES.get(name) is None and can_query_async(owner):
        # GUI-2-118 (user, remote GUI): the remote GUI does not load the area modules (S2) - a slow query of an
        # area (converse.win_state) was asked the plain way, the core answered with its job id and done got that
        # number as the result (converse window empty). A query this process does not know goes over query_async:
        # its answer comes as value or after the job, done gets the value in both cases
        job = core_query_async(owner, name, done, **args)
        return (job, '') if job else (0, f'{name}: not sent ({NO_CONNECTION} or too many open queries)')
    slow = query_slow(client, name)
    if slow and not col.results_of(client):
        return 0, 'no result subscription'
    takt = getattr(col, 'slow_takt', None) if slow else None
    if takt is not None:
        # GUI-192: one beat for the slow queries of all windows (gui/guiMain/slow_takt.py) - busy and lost results
        # wait and go out again, done gets the reason at the end
        job, why = takt.ask(owner, name, lambda: transport(client.query, name, name, **args), done)
        if not job:
            log_throttled(logger, logging.WARNING, ('ui_access_query', name), f"GUI: query {name!r} failed: {why}")
        return job, why
    from core.ui_port.commands import CommandRefused
    from core.ui_port.jobs import JobFailed
    from core.ui_port.queries import QueryTimeout
    try:
        answer = transport(client.query, name, name, **args)
    except (CommandRefused, QueryTimeout, JobFailed) as ex:
        if not str(ex).endswith(QUERY_BUSY):
            log_throttled(logger, logging.WARNING, ('ui_access_query', name), f"GUI: query {name!r} failed: {ex}")
        return 0, str(ex)
    if not slow:
        done(True, '', answer)
        return -1, ''
    job = int(answer or 0)
    if job:
        waiters = col.result_waiters
        while len(waiters) >= JOB_WAITERS_MAX:
            waiters.pop(next(iter(waiters)))        # the oldest: its job_done got lost
        waiters[job] = done
    return job, ''


def owner_key(owner) -> str:
    """ the key of an owner for query_async (S3.4c: a str or int, never the window itself) """
    return f'{type(owner).__name__}:{id(owner)}'


def can_query_async(owner) -> bool:
    """ the main window's client can query_async (the remote GUI and the local one) - a window choosing its way
    asks here, never the client itself (test_ui_async_no_sync_fallback) """
    return callable(getattr(client_of(owner), 'query_async', None))


def core_query_async(owner, name: str, done, /, **args) -> int:
    """ Tk thread, S3.4c (fern_gui.md 5.1a): the query without waiting - done(ok, error, value) follows exactly
    once in a later round of the collector (TkUiCollector.drain polls the client); a refusal, a timeout or a lost
    connection come as done(False, text, None). The ticket.
    R69 (KOORDINATION, Rueckfall-Auftrag): with the main window's collector the query goes through its gate
    (async_gate): staggered below the client's bound and sent again after a refusal; the ticket is then always
    > 0 and done always follows, a refusal for good as done(False, ...). 0 only without a client, a client without
    query_async, or without a collector (stand-ins) - done is not called then and the caller shows a hint or
    nothing: it never asks the old way in the Tk thread (test_ui_async_no_sync_fallback) """
    client = client_of(owner)
    fnc = getattr(client, 'query_async', None)
    if not callable(fnc):
        return 0
    col = _collector_of(owner)
    gate = getattr(col, 'async_gate', None) if col is not None else None
    if gate is not None:
        col.poll_client = client        # the collector's drain delivers the done calls (client.poll)
        return gate.ask(client, owner, owner_key(owner), name, dict(args), done)
    try:
        ticket = int(transport(fnc, name, name, dict(args), done, owner=owner_key(owner)) or 0)
    except Exception as ex:     # noqa: BLE001 - CommandRefused (no connection) or a client refusing the owner
        log_throttled(logger, logging.WARNING, ('ui_query_async', name), f'GUI: query_async {name!r}: {ex}')
        return 0
    col = _collector_of(owner)
    if ticket and col is not None and hasattr(col, 'poll_client'):
        col.poll_client = client        # the collector's drain delivers the done calls (client.poll)
    return ticket


def core_query_cancel(owner, ticket: int):
    """ Tk thread: a query_async ticket that is no longer wanted - no done after that, its place is free (S3.4c) """
    col = _collector_of(owner)
    gate = getattr(col, 'async_gate', None) if col is not None else None
    if ticket and gate is not None and gate.owns(ticket):
        gate.cancel(int(ticket))        # waiting: out of the queue; open: the client's ticket is cancelled too
        return
    cancel = getattr(client_of(owner), 'cancel', None)
    if not ticket or not callable(cancel):
        return
    try:
        transport(cancel, 'cancel', int(ticket))
    except Exception as ex:     # noqa: BLE001 - the client is gone: its tickets with it
        log_throttled(logger, logging.WARNING, 'ui_query_async_cancel', f'GUI: cancel: {ex}')


# ------------------------------------------------------------------ S4 secret_read (fern_gui.md 4.5, 5.1, 5.2, 8)
# Over the network the core answers secrets and addresses as '***'. The user chose "show": the question again with
# reveal (DEV-Web's client: query_async / call_async with reveal=True, GUI>WEB-10). Such an answer is the secret
# itself: it goes to done only - never into snapshot() / QueryCache, never into a log line (only names and error
# classes are logged). StepUpRequired comes as done(False, 'StepUpRequired: ...', None): the window asks for the
# password (gui/gui_classes/step_up_dialog.py, core_step_up) and asks again (O9). Locally nothing is masked: these
# helpers ask without reveal there.
def remote(owner) -> bool:
    """ the window's client is not the local one: secrets come masked ('***') """
    client = client_of(owner)
    return client is not None and getattr(client, 'origin', 'local') != 'local'


def may_reveal(owner) -> bool:
    """ "show" of a masked secret is offered: locally always (nothing is masked), over the network only to the role
        admin - the core refuses reveal below it (QueryRefused '... reveal needs role admin', WEB>GUI-8 a) """
    if not remote(owner):
        return True
    return getattr(client_of(owner), 'role', '') == 'admin'


def _reveal_async(owner, attr: str, name: str, done, args: dict) -> int:
    client = client_of(owner)
    fnc = getattr(client, attr, None)
    if not callable(fnc):
        return 0
    if not remote(owner):
        if attr == 'query_async':
            return core_query_async(owner, name, done, **args)     # local: the values are plain anyway
        return call_async_try(owner, client, name, args, done)
    try:
        ticket = int(transport(fnc, name, name, dict(args), done, owner=owner_key(owner), reveal=True) or 0)
    except TypeError:           # a client without reveal (before DEV-Web's S4 client): nothing to show
        log_throttled(logger, logging.WARNING, ('ui_reveal_unsupported', attr),
                      f'GUI: {attr} {name!r}: this client cannot reveal')
        return 0
    except Exception as ex:     # noqa: BLE001 - refused at once or no connection: the class only, never a value
        log_throttled(logger, logging.WARNING, ('ui_reveal', name), f'GUI: reveal {name!r}: {type(ex).__name__}')
        return 0
    col = _collector_of(owner)
    if ticket and col is not None and hasattr(col, 'poll_client'):
        col.poll_client = client
    return ticket


def core_query_reveal(owner, name: str, done, /, **args) -> int:
    """ Tk thread: the query again with reveal (no cache, no log of the value); done(ok, error, value) later. The
        ticket, 0 if nothing was sent (done not called then) """
    return _reveal_async(owner, 'query_async', name, done, args)


def core_call_reveal(owner, name: str, done, /, **args) -> int:
    """ Tk thread: a command with result again with reveal (fern_gui.md 5.2); done(ok, error, result) later """
    return _reveal_async(owner, 'call_async', name, done, args)


def core_step_up(owner, password: str, done) -> int:
    """ Tk thread: the GUI password again (fern_gui.md 4.5) - sent at once, kept nowhere, never logged;
        done(ok, error, valid_s) later. 0 if the client cannot (done not called then) """
    client = client_of(owner)
    fnc = getattr(client, 'step_up_async', None)
    if not callable(fnc) or not remote(owner):
        return 0
    try:
        ticket = int(fnc(password, done) or 0)
    except Exception as ex:     # noqa: BLE001 - the class only: the text of a transport error is not shown
        log_throttled(logger, logging.WARNING, 'ui_step_up', f'GUI: step-up not sent: {type(ex).__name__}')
        return 0
    col = _collector_of(owner)
    if ticket and col is not None and hasattr(col, 'poll_client'):
        col.poll_client = client
    return ticket


def core_queries_forget(owner):
    """ Tk thread: owner (a window) closes - its slow queries still waiting leave the beat, an answer on its way is
    dropped (no done on a destroyed widget). Windows that are widgets are dropped by the beat anyway when it sees
    them gone; this is for an owner that is not a widget, or to free the queue at once. Its query_async tickets
    are cancelled too (S3.4c: no done after that) """
    takt = getattr(_collector_of(owner), 'slow_takt', None)
    if takt is not None:
        takt.forget(owner)
    gate = getattr(_collector_of(owner), 'async_gate', None)
    if gate is not None:
        gate.forget(owner_key(owner))
    cancel = getattr(client_of(owner), 'cancel_owner', None)
    if callable(cancel):
        try:
            transport(cancel, 'cancel_owner', owner_key(owner))
        except Exception as ex:     # noqa: BLE001 - the client is gone: its tickets with it
            log_throttled(logger, logging.WARNING, 'ui_query_async_cancel', f'GUI: cancel_owner: {ex}')


def core_query(owner, name: str, /, **args):
    """ query name(**args): a copy of plain data, None if there is no client, it was refused or not answered.
    A slow query (its answer would be only the job id) is not sent: None and an ERROR - core_query_then is its
    way (KOORDINATION>TESTWACHE-56) """
    return core_query_why(owner, name, **args)[0]


# ------------------------------------------------------------------ R75 TB-FG-1 (DEV-TestBBS, remote GUI, slow link)
# A window read the same query again and again in the Tk thread (its tasker, a second open): each one a round trip.
# In the remote GUI's Tk thread a query read before answers at once from what came last: younger than QUERY_FRESH_S
# as it is, older with ONE query_async per (name, args) behind it - the next read has the new one. The FIRST read of
# a query still waits as before (a window that reads once at its start would stay empty); only the window itself
# can open with 'loading ...' there (per window, the owners). Every command the GUI sends forgets the kept answers:
# a read after a write never shows the value from before it. Locally and in other threads: as before.
QUERY_FRESH_S = 2.0
QUERY_PENDING_MAX_S = 15.0      # a fetch without its answer - or a failed one (no hammering) - waits this long
REFRESH_MAX = 2                 # WEB>GUI-2-16: refreshes in flight at once - below async_gate.KEEP_FREE (the places
                                # the gate leaves to direct query_async callers); the rest waits for a later read
QUERIES_KEPT_MAX = 256          # (name, args) kept per login; beyond it the oldest go (paging, filters, calls)
COMMAND_WAYS = ('call', 'call_async')


def _forget_queries(client):
    if client is not None:
        client.__dict__.pop('_gui_queries', None)


def _marked(client) -> bool:
    """ SECURITY>GUI-2-23/24, WEB>GUI-2-14: only an answer the client marked as no secret is kept - the mark comes
        WITH the answer (query_marked -> (value, secret), query_async(marked=True) -> done(ok, error, (value,
        secret))), never as a field of the client (a query and a query_async's done could cross). A client without
        query_marked keeps nothing (fail-closed): a kept plain answer would pass the core's P137 check (step-up,
        transport, role) on its next read """
    return callable(getattr(client, 'query_marked', None))


def _plain(result):
    """ (value, True) when the marked result says no secret; otherwise (value or None, False) """
    if isinstance(result, tuple) and len(result) == 2:
        return result[0], result[1] is False
    return result, False


def _queries_of(client) -> dict:
    """ the kept answers of THIS login of the client: a new generation (lost, reconnect, resume) forgets them """
    gen = getattr(client, '_gen', None)
    if client.__dict__.get('_gui_queries_gen', gen) != gen:
        client.__dict__.pop('_gui_queries', None)
    client.__dict__['_gui_queries_gen'] = gen
    return client.__dict__.setdefault('_gui_queries', {})


def _query_kept(owner, client, name: str, args: dict):
    """ the kept answer of a query in the remote GUI's Tk thread ((True, value)), a fetch behind an old one; (False,
        None): read it the old way (first read, locally, another thread) """
    if not remote(owner) or threading.current_thread() is not threading.main_thread():
        return False, None
    from gui.guiMain.ui_query_cache import args_key
    kept = _queries_of(client)
    key = (name, args_key(args))
    hit = kept.get(key)
    if hit is None:
        return False, None
    now = time.monotonic()
    stamp, value, sent = hit
    if now - stamp < QUERY_FRESH_S or (sent and now - sent < QUERY_PENDING_MAX_S):
        return True, value

    def done(ok, _error, result):
        mine = client.__dict__.get('_gui_queries')
        entry = mine.get(key) if mine is not None else None
        if entry is None:
            return              # forgotten meanwhile (a command, a new login): the next read asks again
        if not ok:
            # WEB>GUI-2-12 SOLL 1: a failed fetch keeps its 'sent' - asked again only after QUERY_PENDING_MAX_S, not
            # in every tasker round of a core that refuses (429, QueryRefused)
            mine[key] = (entry[0], entry[1], time.monotonic())
            return
        answer, plain = _plain(result)
        if not plain:
            mine.pop(key, None)     # SECURITY>GUI-2-23: a secret (or unmarked) answer is never kept
            return
        mine[key] = (time.monotonic(), answer, 0.0)
    flying = client.__dict__.setdefault('_gui_refreshing', {})
    for k in [k for k, t in flying.items() if now - t >= QUERY_PENDING_MAX_S]:
        del flying[k]           # a done that never came (lost): no longer counted
    if len(flying) >= REFRESH_MAX:
        return True, value      # the old answer; this one is refreshed at a later read
    kept[key] = (stamp, value, now)
    flying[key] = now
    done = _counted(client, key, done)
    if _refresh_marked(owner, client, name, args, done) <= 0:
        flying.pop(key, None)
        kept[key] = (stamp, value, 0.0)
        return False, None      # no asynchronous path: the old way
    return True, value


def _counted(client, key, done):
    def counted(ok, error, result):
        mine = client.__dict__.get('_gui_refreshing')
        if mine is not None:
            mine.pop(key, None)
        done(ok, error, result)
    return counted


def _refresh_marked(owner, client, name: str, args: dict, done) -> int:
    """ the refresh of a kept answer: query_async(marked=True) straight to the client (the gate of core_query_async
        knows no mark); one per key, a refusal waits QUERY_PENDING_MAX_S (done(False)) - the ticket, 0: not sent """
    fnc = getattr(client, 'query_async', None)
    if not callable(fnc):
        return 0
    try:
        ticket = int(transport(fnc, name, name, dict(args), done, owner=owner_key(owner), marked=True) or 0)
    except Exception as ex:     # noqa: BLE001 - CommandRefused (no connection), the client's limit, an old client
        log_throttled(logger, logging.WARNING, ('ui_query_refresh', name), f'GUI: query refresh {name!r}: {ex}')
        return 0
    col = _collector_of(owner)
    if ticket and col is not None and hasattr(col, 'poll_client'):
        col.poll_client = client        # the collector's drain delivers the done calls (client.poll)
    return ticket


def _keeps(owner, client) -> bool:
    """ answers are kept here: the remote GUI's Tk thread, a client that marks its answers """
    return remote(owner) and threading.current_thread() is threading.main_thread() and _marked(client)


def _query_keep(owner, client, name: str, args: dict, value):
    if _keeps(owner, client):
        from gui.guiMain.ui_query_cache import args_key
        kept = _queries_of(client)
        key = (name, args_key(args))
        kept.pop(key, None)
        kept[key] = (time.monotonic(), value, 0.0)
        while len(kept) > QUERIES_KEPT_MAX:     # WEB>GUI-2-12 SOLL 2: the oldest first (dict keeps the order)
            kept.pop(next(iter(kept)))


def query_slow(client, name: str) -> bool:
    """ KOORDINATION>GUI-2-124: name is a slow query (its plain answer would be the job id) - by the table of this
    process, and for a name it does not know (the remote GUI loads no area module) by the login's list of the slow
    ones (NetClient.slow_names) """
    from core.ui_port.queries import QUERIES
    q = QUERIES.get(name)
    if q is not None:
        return bool(getattr(q, 'slow', False))
    names = getattr(client, 'slow_names', None)
    return isinstance(names, frozenset) and name in names


def core_query_why(owner, name: str, /, **args) -> tuple:
    """ core_query and why there is no answer: (value, '') or (None, reason) - NO_CONNECTION without a client,
    else the core's text (PRIO 108: a refused channel 'channel not readable' is not asked again each round) """
    client = client_of(owner)
    if client is None:
        return None, NO_CONNECTION
    if name in local_only_refused(client):
        return None, LOCAL_ONLY         # S3.4b: refused as local only before - not asked again in this session
    why = refused_before(client, name)
    if why:
        return None, why                # Audit 122 D: refused for the role / step-up before - not asked again
    if query_slow(client, name):
        log_throttled(logger, logging.ERROR, ('ui_access_slow_sync', name),
                      f"GUI: query {name!r} is slow - asked with core_query, not sent (core_query_then)")
        return None, 'slow query'
    took, value = _query_kept(owner, client, name, args)
    if took:
        return value, ''
    from core.ui_port.commands import CommandRefused
    from core.ui_port.jobs import JobFailed
    from core.ui_port.queries import QueryTimeout
    try:
        if not _keeps(owner, client):
            value = transport(client.query, name, name, **args)
            return (None, 'slow query') if query_slow(client, name) else (value, '')
        value, plain = _plain(transport(client.query_marked, name, name, **args))
        if query_slow(client, name):
            return None, 'slow query'       # GUI-2-124: an older core answered with a job - learned, never the value
        if plain:               # SECURITY>GUI-2-23: a secret (or unmarked) answer is never kept
            _query_keep(owner, client, name, args, value)
        return value, ''
    except (CommandRefused, QueryTimeout, JobFailed) as ex:
        if isinstance(ex, CommandRefused):
            remember_refusal(client, name, ex)
        log_throttled(logger, logging.WARNING, ('ui_access_query', name), f"GUI: query {name!r} failed: {ex}")
        return None, str(ex) or type(ex).__name__


def client_query_why(client, name: str, /, **args) -> tuple:
    """ Audit 122 B3/B4: a query over a window's own client (get_ui_client: portgroup.state, station.snapshot in a
    tick): (value, '') or (None, why). A refusal as local only, for the role or for step-up is kept per login as with
    core_query_why - a remote GUI asks such a name once, not in every tick (each a round trip and an audit line) """
    if client is None:
        return None, NO_CONNECTION
    if name in local_only_refused(client):
        return None, LOCAL_ONLY
    why = refused_before(client, name)
    if why:
        return None, why
    if query_slow(client, name):        # GUI-2-124: never the job id as the value
        log_throttled(logger, logging.ERROR, ('ui_access_slow_client', name),
                      f"GUI: query {name!r} is slow - asked with client_query_why, not sent (core_query_then)")
        return None, 'slow query'
    from core.ui_port.commands import CommandRefused
    try:
        value = client.query(name, **args)
        return (None, 'slow query') if query_slow(client, name) else (value, '')     # GUI-2-124: older core
    except CommandRefused as ex:
        remember_refusal(client, name, ex)
        return None, str(ex) or type(ex).__name__


class KeptRefusals:
    """ a window's own client with the kept refusals of client_query_why: query_why(name, **args) """

    def __init__(self, client):
        self.client = client

    def query_why(self, name: str, /, **args) -> tuple:
        return client_query_why(self.client, name, **args)


ROLE_REFUSED = 'needs role'     # QueryRefused / CommandRefused of the core: '<name>: needs role ...'


def remember_refusal(client, name: str, ex) -> None:
    """ Audit 122 D: keep a refusal that stays until the login changes (local only, the role) or a step-up is
    accepted (StepUpRequired) - per client and login (PER_LOGIN); a limit, a timeout or another error is not kept """
    text = str(ex or '')
    if LOCAL_ONLY in text:
        local_only_refused(client).add(name)
    elif ROLE_REFUSED in text or needs_step_up(text) or needs_step_up(f'{type(ex).__name__}: {text}'):
        try:
            client.__dict__.setdefault('_gui_refused', {})[name] = text or type(ex).__name__
        except AttributeError:
            pass                        # a client without __dict__ keeps nothing


def refused_before(client, name: str) -> str:
    """ the kept refusal of name for the role or for step-up in this login, '' if none """
    return str(getattr(client, '__dict__', {}).get('_gui_refused', {}).get(name, ''))


def forget_step_up_refusals(client) -> None:
    """ a step-up was accepted: the names refused for it may be asked again (the role ones stay until the login) """
    kept = getattr(client, '__dict__', {}).get('_gui_refused')
    if kept:
        for name in [n for n, text in kept.items() if ROLE_REFUSED not in text]:
            del kept[name]


def cfg_area_version(owner, area: str) -> int:
    """ the version of a core config area now: a settings window keeps it when it reads, as base for saving """
    return int(mirror_of(owner).version(area) or 0)


def cfg_areas_set(owner, values: dict, done, bases: dict = None) -> int:
    """ Tk thread: core config areas {area: value} of one settings window, all or nothing - the command
    cfg.set_many with bases {area: version the window read} (cfg_area_version; missing: the current one),
    done(ok, error) when its job_done arrives; the job id. The core
    normalizes each area (cfg_mirror.set_area) and saves soon; a stale area gives ok=False 'StaleVersion: ...'.
    Refused or without client: done(False, '') at once and 0 - the GUI never writes the core config itself """
    if not values:
        return 0
    bases = dict(bases or {})
    items = [{'area': area, 'value': value, 'base_version': int(bases.get(area, cfg_area_version(owner, area)))}
             for area, value in values.items()]
    epoch = getattr(mirror_of(owner), 'epoch', None)    # PRIO 172: a remote GUI's copy is of this core run
    extra = {'epoch': epoch} if isinstance(epoch, str) else {}
    job = core_call_then(owner, 'cfg.set_many', done, items=items, **extra)
    if not job:
        done(False, '')
    return job


def gui_cfg_set(owner, area: str, value):
    """ the GUI's own config area (gui_main_parm, gui_channel_vars ...): never sent to the core """
    mirror_of(owner).set_gui(area, value)


def gui_cfg_merge(owner, area: str, values: dict) -> bool:
    """ only the keys the area already has (as set_guiPARM_main did); False if nothing to change """
    if not values:
        return False
    mirror = mirror_of(owner)
    current = dict(mirror.get_CFG_by_key(area) or {})        # a copy of the mirror
    current.update({k: v for k, v in values.items() if k in current})
    mirror.set_gui(area, current)
    return True


# ------------------------------------------------------------------------------------------------- channels
def snapshot_version(owner, name: str) -> int:
    """ the version of a snapshot (0 before its first build, without client or versions). S3.4a: from the event
    stream (snapshot_changed, ui_snap_versions) when the window has its collector - over a network every
    snapshot_version is a round trip; else asked of the client as before """
    client = client_of(owner)
    return _version(owner, client, name) if client is not None else 0


def _version(owner, client, name: str) -> int:
    get = getattr(client, 'snapshot_version', None)
    if not callable(get):
        return 0

    def get_version(snap_name):
        try:
            return get(snap_name)
        except TRANSPORT_ERRORS as ex:  # S3.4b point 6: as no answer - the snapshot query says so (throttled)
            log_throttled(logger, logging.WARNING, ('ui_access_transport', snap_name),
                          f"GUI: snapshot {snap_name!r}: {NO_CONNECTION} ({type(ex).__name__})")
            return 0
    from gui.guiMain.ui_snap_versions import SnapVersions
    versions = getattr(_collector_of(owner), 'snap_versions', None)
    if not isinstance(versions, SnapVersions):
        # R68 (#6): the main window's build reads snapshots before its collector exists - its early versions
        versions = getattr(main_of(owner), 'snap_versions_early', None)
    if not isinstance(versions, SnapVersions):
        return get_version(name)        # no collector (or a test's stand-in): asked of the client as before
    get_many = getattr(client, 'snapshot_versions', None)

    def get_versions(names):
        # R68 (WARTESTELLEN_R67 #6): every name in one round trip; {} on a lost connection (as get_version's 0)
        try:
            return get_many(list(names))
        except TRANSPORT_ERRORS as ex:
            log_throttled(logger, logging.WARNING, ('ui_access_transport', 'snapshot_versions'),
                          f"GUI: snapshot versions: {NO_CONNECTION} ({type(ex).__name__})")
            return {}
    return versions.version(client, name, get_version, get_versions if callable(get_many) else None)


LOCAL_ONLY = 'only from the local user interface'    # the core's refusal of a local_only name (queries/commands)


def local_only_refused(client) -> set:
    """ S3.4b (GUI-2 SOLL): the names this client was refused as local only - a remote GUI asks them once per
    login, not in every tasker round (a new client or a new login on it, forget_login: a new set) """
    return client.__dict__.setdefault('_gui_local_only', set())


CORE_ONLY = "only at the core's computer"     # net_admin.CORE_ONLY_TEXT: refused to every network client


def command_refused_before(client, name: str) -> str:
    """ PRIO 137: '' when the command name may go to the core, else why not - a remote GUI does not send a command
    its login does not offer (NetClient.command_names, the core's commands.names_for; this process has only the base
    commands in its own table) or one refused as local / core only before in this login. A clock-driven caller
    (notify.popup_take each second) then costs neither a round trip nor an audit line at the core """
    if name in getattr(client, '__dict__', {}).get('_gui_cmd_refused', ()):
        return LOCAL_ONLY
    names = getattr(client, 'command_names', None)
    if isinstance(names, frozenset) and name not in names:
        return LOCAL_ONLY
    return ''


def note_command_refused(client, name: str, why) -> None:
    """ PRIO 137: a refusal as local / core only is kept for the login (not asked again, forget_login drops it) """
    text = str(why)
    if (LOCAL_ONLY in text or CORE_ONLY in text) and hasattr(client, '__dict__'):
        client.__dict__.setdefault('_gui_cmd_refused', set()).add(name)


PER_LOGIN = ('_gui_local_only', '_gui_refused', '_gui_snapshots', '_gui_cmd_refused', '_gui_snap_pending',
             '_gui_queries', '_gui_queries_gen', '_gui_refreshing')


def forget_login(client):
    """ R72 hunt: a new login on the same client (relogin after a lost one) - what this module kept of the login
    before is dropped: the names refused as local only (the role may be another now, an operator that became admin
    got them never asked again) and the snapshots with their versions (after a restart of the core its versions
    start again at 1: an old snapshot with the same number was taken as the new one) """
    for attr in PER_LOGIN:
        try:
            client.__dict__.pop(attr, None)
        except AttributeError:
            pass                        # a client without __dict__ keeps nothing here


def snapshot(owner, name: str):
    """ a snapshot query, read again only when its version changed (snapshot_version costs no rate token:
    the window reads channels in every tasker round; S3.4a: the version comes with the events); None without
    client or answer, or when the core refused it as local only before (S3.4b) """
    client = client_of(owner)
    if client is None or name in local_only_refused(client):
        return None
    version = _version(owner, client, name)
    cache = client.__dict__.setdefault('_gui_snapshots', {})
    hit = cache.get(name)
    if hit is not None and version and hit[0] == version:
        return hit[1]
    if _snapshot_later(owner, client, name, version, cache, hit):
        return hit[1] if hit is not None else None
    value = core_query(owner, name)
    if value is None and hit is not None:
        return hit[1]                   # refused (rate) or no answer: the last one is better than nothing
    cache[name] = (version, value)
    return value


SNAP_PENDING_MAX_S = 15.0     # TB-FG: a snapshot fetch without its answer this long: its done got lost, ask again


def _snapshot_later(owner, client, name: str, version: int, cache: dict, hit) -> bool:
    """ R75 TB-FG-2/4 (DEV-TestBBS, remote GUI behind a slow link): in the remote GUI's Tk thread a snapshot never
        waits for the network - the held value stays (None the first time) and ONE query_async per name fetches
        the new one, its answer is taken with the version asked for. Snapshots are read in every tasker round, so
        the window shows it in the next round. Before, every changed or unknown version (core_state has none, a
        new login has none yet, aprs.state changes every round) was a round trip in the Tk thread: the whole GUI
        stood 10.6 s while the link stalled, 1-3.6 s after each new login. False: the old way (locally, another
        thread, or no asynchronous path - stand-ins of tests) """
    if not remote(owner) or threading.current_thread() is not threading.main_thread():
        return False
    pending = client.__dict__.setdefault('_gui_snap_pending', {})
    now = time.monotonic()
    sent = pending.get(name)
    if sent is not None and now - sent < SNAP_PENDING_MAX_S:
        return True                 # its answer is on the way
    asked = version

    def done(ok, _error, value):
        pending.pop(name, None)
        if ok:
            old = cache.get(name)
            cache[name] = (asked, value)
            if old is None or old[1] != value:
                _snapshot_came(owner, name)
    pending[name] = now
    if core_query_async(owner, name, done) > 0:
        return True
    pending.pop(name, None)
    return False


def _snapshot_came(owner, name: str):
    """ GCV-27: a snapshot fetched without waiting came with a new value - the main window draws what it drew from
        the held one at an event (the channel buttons at a status change: the operator's button stayed '1' and red
        after a connect, one change behind) """
    fnc = getattr(main_of(owner), 'snapshot_came', None)
    if callable(fnc):
        try:
            fnc(name)
        except Exception as ex:     # noqa: BLE001  a drawing error must not lose the answer
            log_throttled(logger, logging.WARNING, ('ui_access_snapshot_came', name),
                          f"GUI: snapshot {name!r} came, not drawn: {ex!r}")


def snapshot_pending(owner, name: str) -> bool:
    """ GCV-33: the remote GUI holds the last value of the snapshot while ONE fetch of its newer version is out
    (_snapshot_later) - True then, so a window can count as busy instead of showing the held one as current.
    Locally (no asynchronous fetch) always False """
    client = client_of(owner)
    if client is None:
        return False
    sent = client.__dict__.get('_gui_snap_pending', {}).get(name)
    return sent is not None and time.monotonic() - sent < SNAP_PENDING_MAX_S


def held_snapshot(owner, name: str):
    """ the snapshot as the window read it last (snapshot()), without asking the core - None if it was never read
    (R68: the quit question counts the connections from it, no wait in the Tk thread) """
    client = client_of(owner)
    hit = client.__dict__.get('_gui_snapshots', {}).get(name) if client is not None else None
    return hit[1] if hit is not None else None


def busy_channels(owner) -> frozenset:
    """ the channel ids with a connection (snapshot 'channels': for reads in every round and the free-channel
    search; it follows a new connection within one core round) """
    rows = snapshot(owner, 'channels') or {}
    return frozenset(int(ch_id) for ch_id in rows)


def channel_row(owner, ch_id: int):
    """ the channel as it is now (query 'channel', a copy): for reads after an event (bell, buttons, switch);
    None without connection """
    if not ch_id:
        return None
    return core_query(owner, 'channel', ch_id=int(ch_id))


def conn_ref(owner, ch_id: int) -> dict:
    """ P151: uid / gen of the connection on ch_id as the snapshot 'channels' has it, the arguments of
    chan.send / chan.disconnect; {} without connection (the core then takes the one on the channel) """
    row = channel_snap(owner, ch_id) or {}
    out = {}
    uid = str(row.get('uid') or '')
    if uid:
        out['uid'] = uid
    try:
        gen = int(row.get('gen') or 0)
    except (TypeError, ValueError):
        gen = 0
    if gen > 0:
        out['gen'] = gen
    return out


def _row_of(rows, ch_id):
    rows = rows or {}
    return rows.get(int(ch_id), rows.get(str(int(ch_id))))      # int keys here, str keys after JSON


def channel_state(owner, ch_id: int):
    """ the state row of a channel (snapshot 'channel_states': L3 state, PacLen, MaxFrame, T2, RTT, buffers, RNR,
    link holder ...) for reads in every round; None without connection or for channel 0 """
    if not ch_id:
        return None
    return _row_of(snapshot(owner, 'channel_states'), ch_id)


def channel_snap(owner, ch_id: int):
    """ the row of the snapshot 'channels' (calls, port, start time, link, pipe) for reads in every round; None
    without connection or for channel 0 """
    if not ch_id:
        return None
    return _row_of(snapshot(owner, 'channels'), ch_id)
