"""
GUI-2-124 (GUI-2>WEB-11/-12): the remote GUI knows which of the login's queries are slow.

The remote process does not load the area modules: by its own table it cannot tell a slow query, and asked the plain
way the core answers it with a job id (ui_access.core_query gave that number as the value). The core lists them in
the login and resume answer ('slow_queries', the slow ones of 'queries'); NetClient keeps them as slow_names.
- an older core without the field: slow_names None; a query the core answers with a job id is learnt - only a name
  of the login's list.
- query_async of a name the process does not know: the long deadline, unless the core's list leaves it out (learnt
  names alone never shorten it).
Over the real listener of this tree (no field: an older core) and with the field patched into its answer.
"""
import contextlib
import unittest
from unittest import mock

from core.ui_port import queries
from core.ui_port.net import api
from core.ui_port.net.client import NetClient
from core.ui_port.queries import QUERIES
from test_gui_listener_loopback_r66 import LOCAL
from test_gui_net_client_r71 import Base


def stub(job_names=(), names=('zz.slow', 'zz.fast')):
    """ a client without a line: query answers a job for job_names, a value else """
    c = NetClient(LOCAL, 10093, tls=False)
    c.query_names = frozenset(names)
    c._ctl_request = lambda gen, way, body, sent_matters=False: (
        (200, {'ok': True, 'job_id': 7}) if body['name'] in job_names else (200, {'ok': True, 'value': 1}))
    return c


class TestLearn(unittest.TestCase):
    def test_job_answer_is_learnt(self):
        c = stub(job_names=('zz.slow',))
        self.addCleanup(c.close)
        self.assertEqual(c.query('zz.slow'), 7)
        self.assertEqual(c.query('zz.fast'), 1)
        self.assertEqual(c.slow_names, frozenset({'zz.slow'}))
        self.assertEqual(c.query_marked('zz.slow'), (7, True))
        self.assertEqual(c.slow_names, frozenset({'zz.slow'}))

    def test_only_names_of_the_login(self):
        c = stub(job_names=('zz.other',))
        self.addCleanup(c.close)
        c.query('zz.other')
        self.assertIsNone(c.slow_names)
        c.query_names = None                    # no list at all: nothing is learnt either
        c.query('zz.other')
        self.assertIsNone(c.slow_names)

    def deadline(self, c, name):
        seen = []
        c._tickets.new = lambda n, done, owner, deadline, **_kw: seen.append(deadline) or 0   # PRIO 200 reserve
        c.query_async(name, {}, lambda *a: None)
        return seen[0]

    def test_query_async_deadline(self):
        c = stub(names=('zz.slow', 'zz.fast'))
        self.addCleanup(c.close)
        long_s = queries.SLOW_DEADLINE_S
        self.assertEqual(self.deadline(c, 'zz.fast'), long_s)          # no list: unknown may be slow
        c.slow_names = frozenset({'zz.fast'})                          # learnt only (an older core): still long
        self.assertEqual(self.deadline(c, 'zz.slow'), long_s)
        c.slow_names, c._slow_listed = frozenset({'zz.slow'}), True     # the core's list
        self.assertEqual(self.deadline(c, 'zz.slow'), long_s)
        self.assertLess(self.deadline(c, 'zz.fast'), long_s)


class TestOverTheListener(Base):
    def setUp(self):
        super().setUp()
        queries.query('zzslow.q', role='operator', local_only=False, slow=True)(lambda core: 'late')
        self.addCleanup(QUERIES.pop, 'zzslow.q', None)
        queries.query('zzfast.q', role='operator', local_only=False)(lambda core: 'now')
        self.addCleanup(QUERIES.pop, 'zzfast.q', None)

    def older_core(self):
        """ the api without the field (a core before dd69a62ed): its name lists without 'slow_queries' """
        names_of = getattr(api, '_names_of', None)
        if names_of is None:
            return contextlib.nullcontext()                                # this tree's api has no field yet
        return mock.patch.object(api, '_names_of', lambda role: {
            k: v for k, v in names_of(role).items() if k != 'slow_queries'})

    def test_older_core_learns(self):
        with self.older_core():
            c, _events, _ = self.logged_in()
        self.assertIsNone(c.slow_names)
        self.assertFalse(c._slow_listed)
        self.assertIsInstance(c.query('zzslow.q'), int)                 # a job id ...
        self.assertEqual(c.query('zzfast.q'), 'now')
        self.assertEqual(c.slow_names, frozenset({'zzslow.q'}))         # ... and from now on known as slow

    def test_listed_by_the_real_core(self):
        if not hasattr(api, '_names_of'):
            self.skipTest('the api of this tree sends no slow_queries yet (DEV-Core a39c69524)')
        c, _events, _ = self.logged_in()
        self.assertTrue(c._slow_listed)
        self.assertIn('zzslow.q', c.slow_names)
        self.assertNotIn('zzfast.q', c.slow_names)

    def test_listed_by_the_core(self):
        orig = api.GuiApi._caps_of
        # PRIO 168 core (29ea5fe3b): _caps_of is a method of the listener with the login's owner
        with mock.patch.object(api.GuiApi, '_caps_of',
                               lambda self, owner=None: dict(orig(self, owner), slow_queries=['zzslow.q', 7])):
            c, _events, _ = self.logged_in()
        self.assertTrue(c._slow_listed)
        self.assertEqual(c.slow_names, frozenset({'zzslow.q'}))         # only names (7 dropped)


if __name__ == '__main__':
    unittest.main()
