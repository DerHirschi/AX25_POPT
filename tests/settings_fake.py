"""R56 (KOORDINATION>CONFIG-76): test doubles for settings windows that reach the core over the facade
(gui/settings/core_link.py).

* settings_owner(**core_attrs)   the settings window double: its client (gui_fake_client.CoreRowsClient) runs the
                                 core's own query and command handlers on a stub core with core_attrs at once, its
                                 collector keeps the waiting answers (job_waiters, result_waiters; a slow query's
                                 answer waits like a command result)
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


    def query(self, name, /, **args):
        """ a slow query answers with its job id; its answer waits like a command result """
        from core.ui_port.queries import QUERIES
        q = QUERIES.get(name)
        if q is None or not getattr(q, 'slow', False):
            return super().query(name, **args)
        self.queries.append((name, args))
        self.calls.append((name, args))
        self.results[len(self.calls)] = q.fnc(self._core(), **args)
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


def gpio_settings_win(gpio, errors=None, cfg=None):
    """ the settings window double for the GPIO tab: gpio.state / gpio.* run on gpio (None: no device), errors the
    rule core's alarm pin errors, cfg the Main_CFG the core reads gpio_cfg from (default: the real one) """
    from unittest.mock import patch
    import poptGPIO.gpio_ui_port  # noqa: F401  (registers gpio.*)
    from gui.settings.guiSettingsMain import SettingsMain
    man = SimpleNamespace(gpio_errors=lambda: dict(errors or {}))
    win = settings_owner(get_GPIO=lambda: gpio, get_automation=lambda: man)

    def gpio_state():
        if cfg is None:
            return SettingsMain.gpio_state(win)
        with patch('cfg.popt_config.POPT_CFG', cfg):
            return SettingsMain.gpio_state(win)
    win.gpio_state = gpio_state
    return win
