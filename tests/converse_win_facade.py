"""
R64: the converse window's facade for window tests - core_query_then / core_call_result / core_call of
gui.converse_win.window go to the real converse.* handlers (converse/converse_ui_port.py) with a stand-in core
(get_loConverse), answer at once (done in the caller's thread) and through plain() like the wire.

    conv = use_facade(testcase, lambda: lc)     patches for the test; returns the list of asked names
"""
import importlib
from types import SimpleNamespace
from unittest import mock

import converse.converse_ui_port  # noqa: F401  (registers converse.*)
from core.ui_port.commands import COMMANDS
from core.ui_port.plain import plain
from core.ui_port.queries import QUERIES


def use_facade(case, get_conv, core=None):
    core = core or SimpleNamespace(get_loConverse=lambda: get_conv())
    asked = []

    def run(table, what, args):
        asked.append(what)
        return plain(table[what].fnc(core, **args))

    def then(owner, what, done, /, **args):
        try:
            result = run(QUERIES, what, args)
        except Exception as ex:     # noqa: BLE001 - the job's ok=False
            done(False, str(ex), None)
        else:
            done(True, '', result)
        return -1

    def call_result(owner, what, done, /, **args):
        try:
            result = run(COMMANDS, what, args)
        except Exception as ex:     # noqa: BLE001
            done(False, str(ex), None)
        else:
            done(True, '', result)
        return 1

    def call(owner, what, /, **args):
        try:
            run(COMMANDS, what, args)
        except Exception:           # noqa: BLE001 - core_call does not wait for the answer either
            pass
        return 1

    for name, fnc in (('core_query_then', then), ('core_call_result', call_result), ('core_call', call)):
        # patch.object on the module in sys.modules, not a text path (Python 3.8 mock, R64 block 28)
        patcher = mock.patch.object(importlib.import_module('gui.converse_win.window'), name, side_effect=fnc)
        patcher.start()
        case.addCleanup(patcher.stop)
    case.facade_core = core
    case.addCleanup(_trace_gone, core)
    return asked


def _trace_gone(core):
    """ the trace of this stand-in core unsubscribed and its idle watch ended: no thread of one test lives on into
        the next ones of a big block (the watch stops once the core no longer holds its trace) """
    tr = getattr(core, '_converse_win_trace', None)
    if tr is not None:
        tr.off()
        core._converse_win_trace = None
