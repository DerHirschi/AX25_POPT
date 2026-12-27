"""
Fake facade for GUI window tests (Fern-GUI S2, sketch §7): the interface of core.ui_port.client.UiClient with fixed
sample data, no core. Calls MD<n>xxx, addresses from RFC 5737, ports from 10093.

    client = FakeUiClient(queries={'ports': {...}, 'free_ssids': lambda call: [0, 1]})
    root.get_ui_client = lambda: client
    ... window does client.call('chan.connect', ...)
    client.finish(ok=True)          # publishes job_done of the oldest open call to the subscribers
    client.calls                    # [(name, args, job_id)]

Query values are either the answer or a callable taking the query's arguments as keywords. A missing query raises
QueryRefused like the real facade for an unknown name. Tk-free.
"""
import itertools

from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryRefused


class _Sub:
    def __init__(self, client, handler, kinds, name):
        self.client = client
        self.handler = handler
        self.kinds = set(kinds) if kinds else None
        self.name = name
        self.queue = []

    def drain(self, budget_s=None, max_n=None) -> int:
        n = 0
        while self.queue:
            kind, fields = self.queue.pop(0)
            self.handler(kind, fields)
            n += 1
        return n

    def has_work(self) -> bool:
        return bool(self.queue)


class FakeUiClient:
    origin = 'local'
    role = 'admin'

    def __init__(self, queries=None, refuse=(), client_id='local1'):
        self.queries = dict(queries or {})
        self.refuse = set(refuse)           # command names that raise CommandRefused
        self.client_id = client_id
        self.calls = []                     # (name, args, job_id)
        self.asked = []                     # (name, args) of the queries
        self.subs = []
        self.open_jobs = []                 # job ids without job_done yet
        self._ids = itertools.count(1)
        self.closed = False

    # -------------------------------------------------- UiClient
    def query(self, name, /, **args):
        self.asked.append((name, dict(args)))
        if name not in self.queries:
            raise QueryRefused(f'{name}: unknown query')
        value = self.queries[name]
        return value(**args) if callable(value) else value

    def call(self, name, /, **args) -> int:
        if name in self.refuse:
            raise CommandRefused(f'{name}: refused')
        job_id = next(self._ids)
        self.calls.append((name, dict(args), job_id))
        self.open_jobs.append((job_id, name))
        return job_id

    def subscribe(self, handler, kinds=None, name=None):
        sub = _Sub(self, handler, kinds, name)
        self.subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        if sub in self.subs:
            self.subs.remove(sub)

    def close(self):
        self.closed = True
        self.subs = []

    # -------------------------------------------------- test side
    def publish(self, kind, **fields):
        for sub in list(self.subs):
            if sub.kinds is None or kind in sub.kinds:
                sub.queue.append((kind, dict(fields)))

    def finish(self, ok=True, error='', job_id=None):
        """ job_done of the oldest open job (or job_id), delivered at the subscriber's next drain """
        if job_id is None:
            job_id, name = self.open_jobs.pop(0)
        else:
            name = dict(self.open_jobs).get(job_id, '')
            self.open_jobs = [j for j in self.open_jobs if j[0] != job_id]
        self.publish('job_done', name=name, ok=bool(ok), error=str(error or ''), id=job_id, tag=self.client_id)

    def calls_named(self, name) -> list:
        return [args for n, args, _ in self.calls if n == name]


def patch_client_of(test):
    """ gui.guiMain.ui_access.client_of answers with the owner's get_ui_client() (a FakeUiClient is no UiClient, so
    main_of finds none): windows that go over core_query / core_call reach the fake like the direct ones.
    None without get_ui_client or when it gives None (a core without UI port). Stopped at the test's cleanup. """
    from unittest import mock

    def client_of(owner):
        get = getattr(owner, 'get_ui_client', None)
        return get() if callable(get) else None
    patcher = mock.patch('gui.guiMain.ui_access.client_of', side_effect=client_of)
    patcher.start()
    test.addCleanup(patcher.stop)
