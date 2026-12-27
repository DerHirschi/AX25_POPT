"""
PRIO 98 (R71): snapshots and fire-and-forget commands of the BBS windows without waiting in the Tk thread.

AsyncSnap(owner, name).get() gives the last answer at once and, when the snapshot's version changed (it comes with
the event stream, S3.4a), asks it again over query_async - one ticket at a time; the new answer is there at the next
get() (the windows read every second). Before the first answer: the snapshot as the window read it last
(held_snapshot), else None. A stand-in without a polling collector (bbs_link.async_ok false: tests, a client
without query_async) reads the old way (ui_access.snapshot).

ask_soon(owner, name, done, **args) asks a query once over query_async, done(ok, error, value) in a later round of
the collector; a stand-in without one answers at once the old way (ui_access.core_query, done(True, '', value)).

call_soon(owner, name, **args) sends a command whose result nobody waits for over call_async (no round trip for
the job id); without call_async the old way (core_call). Never for cfg.set, userdb.* or security.* (Security,
ui_access.call_async_try).
"""
from gui.guiMain import ui_access
from gui.guiMain.ui_access import snapshot_version   # S3.4a: the version from the event stream

COMPOSE_CFG_KEPT = '_bbs_compose_cfg_kept'  # the last bbs.compose_cfg on the main window: start value of the windows


def _async_ok(owner) -> bool:
    from gui.bbs_gui.bbs_settings.bbs_link import async_ok
    return async_ok(owner)


class AsyncSnap:
    def __init__(self, owner, name: str):
        self._owner = owner
        self._name = name
        self._value = None
        self._version = None        # the version of _value
        self._asked = None          # the version the open ticket asks for
        self._ticket = 0
        self._closed = False

    def get(self):
        if self._closed:
            return self._value
        if not _async_ok(self._owner):
            return ui_access.snapshot(self._owner, self._name)
        version = snapshot_version(self._owner, self._name)
        if not self._ticket and (self._version is None or not version or version != self._version):
            self._ask(version)
        if self._value is None:
            return ui_access.held_snapshot(self._owner, self._name)
        return self._value

    def _ask(self, version):
        self._asked = version
        self._ticket = int(ui_access.core_query_async(self._owner, self._name, self._done) or 0)

    def _done(self, ok, _error, value=None):
        self._ticket = 0
        if self._closed or not ok:
            return
        self._value, self._version = value, self._asked

    def close(self):
        """ the window goes: an open ticket is cancelled, no answer after that """
        self._closed = True
        if self._ticket:
            ui_access.core_query_cancel(self._owner, self._ticket)
            self._ticket = 0


def ask_soon(owner, name: str, done, /, **args) -> int:
    """ one query without waiting: the ticket (> 0), or -1 when it was answered at once the old way """
    if _async_ok(owner):
        ticket = int(ui_access.core_query_async(owner, name, done, **args) or 0)
        if ticket:
            return ticket
    done(True, '', ui_access.core_query(owner, name, **args))
    return -1


def call_soon(owner, name: str, /, **args) -> int:
    """ a command without waiting for its job id (call_async); the old way without call_async """
    client = ui_access.client_of(owner)
    if client is not None:
        ticket = ui_access.call_async_try(owner, client, name, dict(args), None)
        if ticket:
            return ticket
    return ui_access.core_call(owner, name, **args)
