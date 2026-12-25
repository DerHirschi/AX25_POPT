"""
Import one module in this (fresh) process and report as JSON on stdout what the import did - the probe behind
tests/test_import_allowed_pure.py (APRS-56, KOORDINATION>TESTWACHE, R58).

    python3 tests/import_pure_probe.py <module> <repo root>

Run it with an empty temporary directory as cwd: a file the import writes relative to cwd shows up there.
Reported: the modules the import loaded (new in sys.modules), threads started, logging handlers added, atexit
callbacks registered, environment variables changed, files created in cwd, and per loaded module of the
repository the module globals that look like held state (open files, sockets, locks, threads, database
connections, loggers' handlers, Tk objects). No PoPT import happens before the probe's own import. Python >= 3.8.
"""
import atexit
import json
import logging
import os
import sys
import threading


def _atexit_count() -> int:
    n = getattr(atexit, '_ncallbacks', None)
    return n() if callable(n) else -1


def _handlers() -> int:
    out = len(logging.getLogger().handlers)
    for lg in list(logging.Logger.manager.loggerDict.values()):
        out += len(getattr(lg, 'handlers', ()) or ())
    return out


STATE_TYPES = ('_io.TextIOWrapper', '_io.BufferedReader', '_io.BufferedWriter', '_io.FileIO', 'socket.socket',
               '_thread.lock', '_thread.RLock', 'threading.Thread', 'threading.Timer', 'threading.Event',
               'threading.Condition', 'sqlite3.Connection', 'sqlite3.Cursor', 'logging.FileHandler',
               'logging.StreamHandler', 'queue.Queue', 'concurrent.futures.thread.ThreadPoolExecutor')


def _type_name(value) -> str:
    t = type(value)
    return f'{t.__module__}.{t.__qualname__}'


def main(module: str, root: str) -> dict:
    sys.path.insert(0, root)
    before_mods = set(sys.modules)
    before_threads = {t.ident for t in threading.enumerate()}
    before_handlers = _handlers()
    before_atexit = _atexit_count()
    before_env = dict(os.environ)
    before_files = set(os.listdir('.'))
    error = None
    try:
        __import__(module)
    except BaseException as ex:          # noqa: BLE001 - reported, the test fails on it
        error = f'{type(ex).__name__}: {ex}'
    new_mods = sorted(set(sys.modules) - before_mods)
    held = {}
    for name in new_mods:
        mod = sys.modules.get(name)
        path = os.path.abspath(getattr(mod, '__file__', None) or '')
        if not path.startswith(os.path.abspath(root) + os.sep):
            continue
        for key, value in list(vars(mod).items()):
            tn = _type_name(value)
            if tn in STATE_TYPES or tn.startswith('tkinter.'):
                held.setdefault(name, []).append(f'{key}: {tn}')
    return {
        'error': error,
        'modules': new_mods,
        'threads': [t.name for t in threading.enumerate() if t.ident not in before_threads],
        'handlers': _handlers() - before_handlers,
        'atexit': _atexit_count() - before_atexit if before_atexit >= 0 else 0,
        'env': sorted(k for k in set(os.environ) | set(before_env) if os.environ.get(k) != before_env.get(k)),
        'files': sorted(set(os.listdir('.')) - before_files),
        'held': held,
    }


if __name__ == '__main__':
    print(json.dumps(main(sys.argv[1], sys.argv[2])))
