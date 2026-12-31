"""R56 (KOORDINATION>CONFIG-76): test doubles for settings windows that reach the core over the facade
(gui/settings/core_link.py).

* settings_owner(**core_attrs)   the settings window double: its client (gui_fake_client.CoreRowsClient) runs the
                                 core's own query and command handlers on a stub core with core_attrs at once, its
                                 collector keeps the waiting answers (job_waiters, result_waiters; a slow query's
                                 answer waits like a command result)
* station_texts_over_core(test, data_dir, calls)   the station page's text files (stat.texts / stat.texts_save)
                                 handled at once by the core's own functions on data_dir/u/<CALL>/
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

    def gpio_state(fresh=False):
        if cfg is None:
            return SettingsMain.gpio_state(win, fresh)
        with patch('cfg.popt_config.POPT_CFG', cfg):
            return SettingsMain.gpio_state(win, fresh)
    win.gpio_state = gpio_state
    return win


def station_texts_over_core(test, data_dir: str, calls):
    """ R58 (CONFIG-87 C3): the station tab reads its texts with stat.texts and sends them with stat.texts_save
    after the config - here both run at once in the core's own functions, on data_dir + '/u/<CALL>/' """
    from unittest.mock import patch
    import core.station_text_ui_port as st
    from core.ui_port.queries import QUERIES
    from gui.settings import core_link
    from gui.settings.guiStationSettings import StatSetTab

    def query(win, name, /, **args):
        return QUERIES[name].fnc(None, **args) if name == 'stat.texts' else orig_query(win, name, **args)

    def send(tab, _tx, call):
        if tab._writes or tab._deletes:
            st.save_texts(call, dict(tab._writes), list(tab._deletes))
            # as StatSetTab._send_texts: the tab knows what the core has now (GCV-14: a delete needs a known file)
            tab._texts.update(tab._writes)
            for name in tab._deletes:
                tab._texts.pop(name, None)
            tab._writes, tab._deletes = {}, []

    orig_query = core_link.query
    for p in (patch('cfg.constant.CFG_data_path', data_dir.rstrip('/') + '/'),
              patch('cfg.constant.CFG_usertxt_path', 'u/'),
              patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=list(calls)),
              patch.object(core_link, 'query', query),
              patch.object(StatSetTab, '_send_texts', send)):
        p.start()
        test.addCleanup(p.stop)
