"""
Security hunt R54 (DEV-Security, jagd_r53/test_sec_hunt_slow_query_r54.py; SECURITY>KOORDINATION-261), taken over
by DEV-Core (KOORDINATION>CORE-95): slow queries (query(..., slow=True), job_done.result) - the area contract scans
the result (M1), a network client's slow query does not hold up the local slow jobs (S1).
"""
import contextlib
import threading
import time
import unittest

from core.ui_port import QUERIES, LocalClient
from core.ui_port.client import NetSession
from core.ui_port.queries import query
from test_ui_port_s2_facade import Rec, fake_core
import ui_port_area_check

LEAK = 'test.hunt_slow_leak'
SLEEP = 'test.hunt_slow_sleep'


def _leak(core):
    """ test only """
    return {'host': '192.0.2.7', 'peer': 'mail.example.org'}


def _sleep(core, s=1.0):
    """ test only """
    time.sleep(s)
    return 1


def setUpModule():
    query(LEAK, role='operator', local_only=False, slow=True)(_leak)
    query(SLEEP, role='operator', local_only=False, slow=True, args={'s': (float, 1.0)})(_sleep)


def tearDownModule():
    QUERIES.pop(LEAK, None)
    QUERIES.pop(SLEEP, None)


class ContractSeesSlowResult(ui_port_area_check.AreaContract, unittest.TestCase):
    MODULE = __name__
    SAMPLE_ARGS = {}

    def _names(self, table):
        return {n: q for n, q in table.items() if n == LEAK}

    def subTest(self, *args, **kwargs):
        """ taken over: the contract's assertion must reach the test below (a subTest would record it as a
            failure of its own) """
        return contextlib.nullcontext()

    def test_module_registers_something(self):
        pass

    def test_names_roles_docs_local_only(self):
        pass

    def test_queries_answer_plain_and_wire_data(self):
        """ the area contract scans what client.query returns; for a slow query that is the job id """
        try:
            ui_port_area_check.AreaContract.test_queries_answer_plain_and_wire_data(self)
        except AssertionError:
            return
        self.fail('area contract passed a slow query whose result carries an address below admin')


class WorkerBlock(unittest.TestCase):
    def test_net_slow_query_delays_local_slow_job(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 3.0)
        core.ui_tasker_thread = threading.current_thread()
        net = NetSession(core, 'operator')
        self.addCleanup(net.close)
        net.query(SLEEP, s=1.5)
        time.sleep(0.1)
        ran = threading.Event()
        core.ui_jobs.submit('local_port_reinit', lambda: ran.set(), slow=True, notify=False)
        self.assertTrue(ran.wait(0.5), 'a local slow job waited behind a net client\'s slow query')
