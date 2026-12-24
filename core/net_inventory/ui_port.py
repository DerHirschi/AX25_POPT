"""
S2 facade of the net inventory (core/ui_port/REGISTRIEREN.md; Fern-GUI S2, CONFIG>KOORDINATION-140 E 11/12).

    query   netinv.running()  -> bool: the inventory runs
    command netinv.reload()   start, stop or restart it after its config was saved (PoPTCore.reload_net_inventory,
                              in its own thread). job_done ok means started (CORE>GUI-2-6: no slow job waits for
                              it - they all share one worker); the page reads netinv.running in its own beat.
                              A reload that still runs: JobFailed 'already running'

The area is 'netinv': names are <area>.<name> with a-z only in the area. Local only until DEV-Security (S3).
Tk-free (Python >= 3.8).
"""
import threading

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

_reloads = {}           # id(core) -> the reload thread of the last netinv.reload
_lock = threading.Lock()


@query('netinv.running', role='viewer', local_only=True)
def _running(core):
    """ True while the net inventory runs """
    fnc = getattr(core, 'net_inventory_running', None)
    return bool(fnc()) if callable(fnc) else False


@command('netinv.reload', role='admin', local_only=True, key='')
def _reload(core):
    """ the net inventory takes over its saved config: started, stopped or restarted in its own thread; ok means
    started, JobFailed while the last reload still runs """
    fnc = getattr(core, 'reload_net_inventory', None)
    if not callable(fnc):
        raise JobFailed('no net inventory in this core')
    with _lock:
        last = _reloads.get(id(core))
        if last is not None and last.is_alive():
            raise JobFailed('net inventory reload already running')
        thread = fnc()
        if thread is not None:
            _reloads[id(core)] = thread
        else:
            _reloads.pop(id(core), None)
