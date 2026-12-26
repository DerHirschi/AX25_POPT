"""
S3.3 (Fern-GUI, KOORDINATION R65): latency probe - where would the Tk thread wait for the core over a network?

The GUI talks to the core only over a UiClient (S2). In the same process every call answers at once; over a
network (S3) each synchronous call is a round trip. This probe wraps the UiClient methods of every client class
(LocalClient, the fakes of the tests) and, when a method is called in the main thread (the Tk thread) from code
under gui/, records the caller (gui/<file>:<line>), the method, the name and its kind, then sleeps DELAY_MS - the
round trip the call would cost:

    query      'job'       a short job query: the caller waits for the answer (QueryTimeout after JOB_WAIT_S)
               'snapshot'  read locally in S2; over the network a round trip unless the snapshot is pushed
               'slow'      returns the job id at once; over the network the id is a round trip unless issued locally
               'unknown'   a name the core does not register (a fake's own)
    snapshot_version       read locally in S2; a round trip unless the versions come with the event stream
    snapshot_versions      R68: the versions of many names, one round trip
    call                   returns the job id; a round trip unless issued locally
    call_async             R68: the client's ticket, no round trip (counted, not delayed)

Test tool only, never active in the GUI: install() runs when the environment variable POPT_FUNK_LATENCY_MS is set
(tests/__init__.py for the test processes, AGENTS/tools/gui_smoke.py for the smoke test). pi_suite.sh hands
POPT_FUNK_* variables to the test computer:

    POPT_FUNK_LATENCY_MS=200 SUITE_NO_LOCAL=1 AGENTS/tools/suite.sh tests.test_gui_x
    POPT_FUNK_LATENCY_MS=200 SUITE_NO_LOCAL=1 AGENTS/tools/suite.sh __smoke__

At the end of the process report() prints one line per site to stdout (atexit):
    LATENCY <count> <total_ms> <method> <kind> <name> <gui/file.py:line> <via helper line or '-'> <test or '-'>
and the header line LATENCY_PROBE <delay_ms> <sites> <calls>. AGENTS/tools/latency_report.py (DEV-GUI) sums
the lines of several runs. Python >= 3.8, standard library only.
"""
import atexit
import os
import sys
import threading
import time

ENV = 'POPT_FUNK_LATENCY_MS'
# S3.4b point 6: with POPT_FUNK_LATENCY_RAISE=1 every call from gui/ in the Tk thread raises ConnectionError after it
# was counted, as a network client whose connection is gone - the smoke test then shows every way that breaks
ENV_RAISE = 'POPT_FUNK_LATENCY_RAISE'
METHODS = ('query', 'snapshot_version', 'snapshot_versions', 'call', 'query_async')    # versions: R68, one
#                                                                 round trip for many names (CORE>GUI-41 (B))
NO_WAIT = ('query_async',)  # S3.4c: counted, never delayed (it returns at once; its done follows in poll)
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GUI = os.path.join(_ROOT, 'gui') + os.sep
# R68 (fern_gui.md 5.2b): call_async returns the client's ticket at once - counted, never delayed
METHODS += ('call_async',)
NO_WAIT += ('call_async',)

_state = {'delay': 0.0, 'installed': False, 'raise': False}
_sites = {}             # (method, kind, name, site, via, test) -> [count, total_s]
_lock = threading.Lock()
_patched = set()
_inside = threading.local()      # a wrapped method calling another (super().query): counted once


def delay_ms() -> float:
    return _state['delay'] * 1000.0


def _kind(method: str, name: str) -> str:
    if method != 'query':
        return '-'
    try:
        from core.ui_port.queries import QUERIES
    except ImportError:
        return 'unknown'
    q = QUERIES.get(name)
    if q is None:
        return 'unknown'
    if getattr(q, 'kind', '') == 'snapshot':
        return 'snapshot'
    return 'slow' if getattr(q, 'slow', False) else 'job'


HELPERS = ('gui/guiMain/ui_access.py',)     # the GUI's ways to the client: the site is their caller


def _gui_site():
    """ (site, via): the innermost frame of gui/ outside HELPERS that called the client, and the helper line it
        went through ('-' if none). site is the helper line if only a helper of gui/ is on the stack; None: test
        code or the core called the client """
    f = sys._getframe(2)
    via = None
    while f is not None:
        path = f.f_code.co_filename
        if path.startswith(_GUI):
            here = os.path.relpath(path, _ROOT).replace(os.sep, '/')
            if here not in HELPERS:
                return here + ':' + str(f.f_lineno), via or '-'
            via = via or here + ':' + str(f.f_lineno)
        f = f.f_back
    return (via, '-') if via else None


def _current_test() -> str:
    """ the running test (unittest's TestCase.run frame), '-' outside one """
    f = sys._getframe(3)
    while f is not None:
        case = f.f_locals.get('self')
        if f.f_code.co_name == 'run' and case is not None and hasattr(case, '_testMethodName'):
            return case.id()
        f = f.f_back
    return '-'


def _wrap(cls, method):
    orig = cls.__dict__[method]

    def probed(self, *args, **kwargs):
        if getattr(_inside, 'depth', 0):
            return orig(self, *args, **kwargs)
        if threading.current_thread() is threading.main_thread():
            found = _gui_site()
            if found is not None:
                name = str(args[0]) if args else str(kwargs.get('name', ''))
                key = (method, _kind(method, name), name, found[0], found[1], _current_test())
                start = time.monotonic()
                if _state['delay'] and method not in NO_WAIT:
                    time.sleep(_state['delay'])
                with _lock:
                    rec = _sites.setdefault(key, [0, 0.0])
                    rec[0] += 1
                    rec[1] += time.monotonic() - start
                if _state['raise']:
                    raise ConnectionError('latency probe: the connection to the core is gone')
        _inside.depth = 1
        try:
            return orig(self, *args, **kwargs)
        finally:
            _inside.depth = 0
    probed.__name__ = method
    probed.__wrapped__ = orig
    return probed


def _patch(cls):
    if cls in _patched:
        return
    for method in METHODS:
        if method in cls.__dict__ and callable(cls.__dict__[method]):
            setattr(cls, method, _wrap(cls, method))
    _patched.add(cls)


def _patch_tree(cls):
    _patch(cls)
    for sub in cls.__subclasses__():
        _patch_tree(sub)


def install(delay=None):
    """ wraps every UiClient class (now and defined later) and the plain fake of tests/fake_ui_client """
    if _state['installed']:
        return
    if delay is None:
        delay = float(os.environ.get(ENV, '0') or 0)
    _state['delay'] = max(0.0, float(delay)) / 1000.0
    _state['raise'] = os.environ.get(ENV_RAISE, '') not in ('', '0')
    from core.ui_port.client import UiClient
    _patch_tree(UiClient)
    old = UiClient.__dict__.get('__init_subclass__')

    def init_subclass(sub, **kw):
        if old is not None:
            old.__func__(sub, **kw)
        else:
            super(UiClient, sub).__init_subclass__(**kw)
        _patch(sub)
    UiClient.__init_subclass__ = classmethod(init_subclass)
    try:
        from tests import fake_ui_client
        _patch(fake_ui_client.FakeUiClient)         # not a UiClient subclass
    except ImportError:
        pass
    _state['installed'] = True
    atexit.register(report)
    _report_on_term()


def _report_on_term():
    """ a run cut off by 'timeout' (SIGTERM, the smoke test at 200/500 ms) reports too, then ends as it would """
    import signal
    if threading.current_thread() is not threading.main_thread():
        return
    old = signal.getsignal(signal.SIGTERM)

    def on_term(signum, frame):
        report()
        if callable(old):
            old(signum, frame)
        else:
            os._exit(128 + signum)
    signal.signal(signal.SIGTERM, on_term)


def sites() -> dict:
    with _lock:
        return {k: tuple(v) for k, v in _sites.items()}


def report(out=None):
    if _state.get('reported'):
        return                          # once: SIGTERM, then atexit
    _state['reported'] = True
    out = out or sys.stdout
    got = sites()
    calls = sum(c for c, _t in got.values())
    out.write(f'LATENCY_PROBE {delay_ms():.0f} {len(got)} {calls}\n')
    for (method, kind, name, site, via, test), (count, total) in sorted(got.items(), key=lambda kv: -kv[1][1]):
        out.write(f'LATENCY {count} {total * 1000:.0f} {method} {kind} {name or "-"} {site} {via} {test}\n')
    out.flush()


def raising() -> bool:
    return bool(_state['raise'])


def active() -> bool:
    return bool(os.environ.get(ENV))
