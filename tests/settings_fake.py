"""R56 (KOORDINATION>CONFIG-76): test doubles for settings windows that reach the core over the facade
(gui/settings/core_link.py).

* settings_owner(**core_attrs)   the settings window double: its client (gui_fake_client.CoreRowsClient) runs the
                                 core's own query and command handlers on a stub core with core_attrs at once, its
                                 collector keeps the waiting answers (job_waiters, result_waiters)
* answer_jobs(win, ok, error)    the job_done answers of the core: what TkUiCollector.drain does in the Tk thread;
                                 a command with a result (command(result=True)) answers with what its handler gave

The modules that register the queries and commands must be imported by the test.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from gui_fake_client import CoreRowsClient


class _Client(CoreRowsClient):
    """ CoreRowsClient that keeps what a command handler returned (its result) """
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.results = {}

    def call(self, name, /, **args):
        from core.ui_port.commands import COMMANDS, CommandRefused
        self.calls.append((name, args))
        cmd = COMMANDS.get(name)
        if cmd is None:
            raise CommandRefused(f'unknown command {name!r}')
        self.results[len(self.calls)] = cmd.fnc(self._core(), **cmd.check_args(args, 'local'))
        return len(self.calls)


def settings_owner(get_conns=dict, **core_attrs):
    win = MagicMock()
    win.ui_client = client = _Client(get_conns, run_commands=True, **core_attrs)
    win.ui_collector = SimpleNamespace(job_waiters={}, result_waiters={}, results_of=lambda c: c is client)
    return win


def answer_jobs(win, ok=True, error=''):
    col = win.ui_collector
    while col.job_waiters or col.result_waiters:
        if col.job_waiters:
            _job, done = col.job_waiters.popitem()
            done(ok, error)
        else:
            job = next(iter(col.result_waiters))
            done = col.result_waiters.pop(job)
            done(ok, error, win.ui_client.results.get(job) if ok else None)
