"""
After a save of the section web (settings pages "Web" and "Remote GUI"): the core restarts the changed web areas.
SECURITY>GUI-32: no web.service import for the apply in the GUI - the core command web.apply
(core/ui_port/settings_port.py, slow: its worker, never the Tk thread), sent with the save in the same
transaction (tx.call: after the cfg.set of the section). Two pages in one save send it once.

The state line still reads web.service status() of this process (read only); a remote GUI needs a query of the
core for it (finding to DEV-Core, with the area gui in status()). Tk-free.
"""
APPLY = 'web.apply'


def queue_apply(tx):
    """ web.apply in this transaction, once """
    calls = getattr(tx, 'calls', None)
    if calls is not None and any(name == APPLY for name, _args in calls):
        return
    tx.call(APPLY)


def read_status():
    """ status() of the web service in this process, None without one """
    try:
        from web.service import get_web_service
    except ImportError:
        return None
    service = get_web_service()
    if service is None:
        return None
    try:
        return service.status()
    except Exception:           # noqa: BLE001 - a state line only (as before on the web page)
        return None
