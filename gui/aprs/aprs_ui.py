"""
Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6): how the APRS windows reach the core - only over the facade
(core/ui_port, area module ax25aprs/aprs_ui_port.py) and the config mirror, through gui/guiMain/ui_access.

    query(win, 'aprs.tracer_rows')          a copy of plain data, None without client or answer (waits)
    all_pages(win, 'aprs.rx_buffer')        a paged table (aprs_pages.PAGED, R75) page by page, merged (waits)
    kept(win, 'aprs.msg_pool', None, redraw) the last answer at once, asked again without waiting; redraw()
                                            when a new one differs (R68, aprs_kept.py; the old way without
                                            query_async)
    ask(win, 'aprs.srv_status', show)       show(value) once: later without waiting, at once the old way
    query_async(win, name, done)            done(ok, error, value) later; the ticket, 0 if not sent
    call(win, 'aprs.tracer_send')           a command (job id, 0 if refused or no client)
    call_then(win, 'aprs.msg_send', done)   the same, done(ok, error) when the core has run it
    unpacked(query(win, 'aprs.msg_pool'))   times and bytes back from the packed answer
    snapshot(win, 'ports')                  a snapshot, read again only after a new version
    cfg(win)                                the CfgMirror (reading as POPT_CFG; writing cfg_set)
    cfg_set(win, 'aprs_ais', value)         the command cfg.set for a core area (never POPT_CFG.set_*)
    radio_port_ids(win)                     the running radio ports (no Telnet/TNC2 emulation/internal)

win is any APRS window or frame: the main window is found over the usual attributes (_root_cl, _root_win,
root_win ...). Tk-free.
"""
import inspect

from gui.guiMain import ui_access

_PARENTS = ('_root_cl', '_root_win', '_root_class', '_gui_root', '_root', 'root_win', '_aprs_root', '_main_win',
            '_gui')


def main_gui(win, depth: int = 6):
    """ the object with the UiClient (main window); without one the last parent reached (the main window
    without a core connection), win itself if it has none """
    obj = last = win
    for _ in range(depth):
        if obj is None:
            break
        last = obj
        main = ui_access.main_of(obj)
        if main is not None:
            return main             # the holder of the client itself, not the window in between (R67)
        nxt = None
        for name in _PARENTS:
            cand = getattr(obj, name, None)
            if inspect.ismethod(cand) or inspect.isfunction(cand):
                continue            # Tk's Misc._root() is a method, not the main window
            if cand is not None and cand is not obj:
                nxt = cand
                break
        obj = nxt
    return last


def query(win, name: str, /, **args):
    return ui_access.core_query(main_gui(win), name, **args)


def all_pages(win, name: str, /, **args):
    """ R75: every page of a paged APRS table, merged in the form of one answer; None without client or answer """
    from gui.aprs.aprs_pages import collect
    owner = main_gui(win)
    return collect(lambda n, **a: ui_access.core_query(owner, n, **a), name, **args)


_KEPT_ATTR = '_aprs_kept_answers'


def _polls(owner) -> bool:
    """ a collector that polls the client: only then does a query_async ticket get its done (review N1, as R68
    6f4761cae for call_async) - a stand-in without poll_client goes the old way """
    return hasattr(ui_access._collector_of(owner), 'poll_client')


def _kept_of(owner):
    """ the KeptAnswers of the main window for its current client """
    from gui.aprs.aprs_kept import KeptAnswers
    client = ui_access.client_of(owner)
    held = getattr(owner, '__dict__', {}).get(_KEPT_ATTR)    # only what was set here (fakes answer any name)
    if not (isinstance(held, tuple) and len(held) == 2 and isinstance(held[1], KeptAnswers)):
        held = None
    if held is not None and held[0] is client:
        return held[1]
    if held is not None:
        held[1].close()
    kept_answers = KeptAnswers(
        lambda name, **args: ui_access.core_query(owner, name, **args),
        (lambda name, args, done: ui_access.core_query_async(owner, name, done, **args))
        if client is not None and _polls(owner) else None,
        lambda ticket: ui_access.core_query_cancel(owner, ticket))
    try:
        setattr(owner, _KEPT_ATTR, (client, kept_answers))
    except (AttributeError, TypeError):
        pass                        # an owner without attributes: a new one each time (always the old way)
    return kept_answers


def kept(win, name: str, default=None, on_new=None, /, **args):
    """ R68: the last answer of name at once (default before the first), asked again without waiting; on_new()
    when the new answer differs. The old way (waits) without query_async. Plain data: unpack or copy it """
    owner = main_gui(win)
    return _kept_of(owner).get(name, default, on_new, **args)


def not_offered(win, name: str) -> bool:
    """ GCV-30: True when the remote login does not offer the query name (its role may not read it) - the element
        says 'not released for this role' instead of staying empty; locally and with an unknown list False """
    return ui_access.login_offers(name) is False


def query_async(win, name: str, done, /, **args) -> int:
    """ done(ok, error, value) in a later collector round; the ticket, 0 if not sent (then ask with query) """
    owner = main_gui(win)
    if ui_access.client_of(owner) is None or not _polls(owner):
        return 0
    return int(ui_access.core_query_async(owner, name, done, **args) or 0)


def ask(win, name: str, show, /, failed=None, **args) -> bool:
    """ show(value) once - value None without an answer: later without waiting over query_async, or at once (and
    waiting) the old way. True if it was shown at once. failed(): called instead of show(None) when no answer came
    (timeout, refusal - A15 R83: the caller asks again, gui/guiMain/ask_again), an answer None is still shown """
    def done(ok, _error='', value=None):
        if not ok and failed is not None:
            failed()
            return
        show(value if ok else None)
    if query_async(win, name, done, **args):
        return False
    show(query(win, name, **args))
    return True


def call(win, name: str, /, **args) -> int:
    return ui_access.core_call(main_gui(win), name, **args)


def call_then(win, name: str, done, /, **args) -> int:
    """ a command; done(ok, error) in the Tk thread when its job_done arrives (not called if refused at once) """
    return ui_access.core_call_then(main_gui(win), name, done, **args)


def call_then_try(win, name: str, done, /, **args) -> tuple:
    """ call_then, and why it was not sent: (job, '') or (0, reason) - the core's refusal or no connection """
    return ui_access.core_call_then_try(main_gui(win), name, done, **args)


def query_then(win, name: str, done, /, **args) -> int:
    """ a slow query, asynchronously: done(ok, error, result) in the Tk thread when its job_done arrives;
    the job id, -1 if it answered at once, 0 if refused (done is not called then) """
    return ui_access.core_query_then(main_gui(win), name, done, **args)


def query_try(win, name: str, done, /, **args) -> tuple:
    """ a slow query: done(ok, error, result) in the Tk thread; (job, '') or (0, why it was refused) """
    return ui_access.core_query_try(main_gui(win), name, done, **args)


def unpacked(value):
    """ the answer of a query with packets (aprs.msg_pool, aprs.spooler ...): times and bytes back, the
    recipient keys back to the core's names (ax25aprs/aprs_wire.py) """
    from ax25aprs.aprs_wire import from_wire
    from core.ui_port.streams import unpack
    return from_wire(unpack(value)) if value is not None else None


def packed(value):
    """ a packet for a command (aprs.msg_send): the way of unpacked() backwards """
    from ax25aprs.aprs_wire import to_wire
    from core.ui_port.streams import pack
    return pack(to_wire(value))


def snapshot(win, name: str):
    return ui_access.snapshot(main_gui(win), name)


def cfg(win):
    return ui_access.mirror_of(main_gui(win))


def cfg_set(win, area: str, value) -> int:
    """ a core config area over the command cfg.set; 0 when there is no client (logged by the mirror's caller) """
    try:
        return int(cfg(win).set(area, value) or 0)
    except Exception as ex:      # noqa: BLE001 - MirrorWriteError without client, refused command
        from cfg.logger_config import logger
        logger.warning(f"APRS: config area {area!r} not written: {ex}")
        return 0


def cfg_set_then(win, area: str, value, done) -> int:
    """ cfg_set, and done(ok, error) in the Tk thread when its job_done arrives (a stale copy - the core changed
    the area meanwhile - answers ok False); the job id, 0 if not sent (done is not called then) """
    job = cfg_set(win, area, value)
    waiters = getattr(getattr(main_gui(win), 'ui_collector', None), 'job_waiters', None)
    if job and isinstance(waiters, dict):
        while len(waiters) >= ui_access.JOB_WAITERS_MAX:
            waiters.pop(next(iter(waiters)))
        waiters[job] = done
    return job


def radio_port_ids(win) -> list:
    """ ids of the running radio ports (snapshot 'ports', order kept); [] without answer """
    rows = snapshot(win, 'ports') or {}
    return [int(port_id) for port_id, row in rows.items() if not (row or {}).get('virtual')]
