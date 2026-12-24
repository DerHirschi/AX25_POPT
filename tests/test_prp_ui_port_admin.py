"""
R56 step 2a (KOORDINATION>PRP-58): the admin jobs of the PRP admin window in the core - prp/prp_ui_port_admin.py
(prp.admin_request / admin_cancel / cache_put, prp.admin_jobs, prp.admin_result, prp.cache_keys, prp.cache,
prp.log_lines) and the masking of config, user database and system info of the remote (fail closed). Real
PRPremote pairs (tests/test_prp_ui_port._Step1). Calls MD<n>xxx, RFC 5737 addresses.
"""
import threading
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import prp.prp_ui_port_admin as A
from core.ui_port import QUERIES, LocalClient, leaks
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from core.ui_port.streams import unpack
from prp.prp_admin.prpAdmin_client import get_admin_client
from tests.test_prp_admin_station_list import _connect_idents, _setup
from tests.test_prp_ui_port import NODE, SYSOP, _Step1, _core
from ui_port_area_check import AreaContract

UID = 'MD1ABC-uid'


def _finished_ping(prp, token, cache_key=None):
    """ a PING job of the admin client, answered (the pair runs it within a few rounds) """
    client = get_admin_client(prp)
    job = client.request('PING', {'ts': 1.0}, label='ping', cache_key=cache_key)
    job.facade_token = token
    if cache_key:
        A._cache_ops(client)[cache_key] = 'PING'
    return client, job


def _unmasked(value) -> list:
    """ what leaks.find_secrets finds whose value is not masked: a secret or address key keeps its name (the editor
    needs the config path), its value is MASK or empty """
    out = []
    for path, reason in leaks.find_secrets(value):
        node = value
        for part in path.replace('[', '.[').split('.'):
            node = node[int(part[1:-1])] if part.startswith('[') else node[part]
        if node not in (A.MASK, '', None):
            out.append((path, reason))
    return out


class TestPrpUiPortAdminContract(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_ui_port_admin'
    AREA = 'prp'
    SAMPLE_ARGS = {'ch_id': 1, 'uid': UID, 'token': 't1', 'cache_key': ['k1'], 'seq': 0}

    def make_core(self):
        a, b = _setup(SYSOP, NODE)
        _connect_idents(a, b, SYSOP, NODE)
        a.prp._uid = UID
        _client, job = _finished_ping(a.prp, 't1', cache_key=('k1',))
        job.state, job.result = 'done', {'status': 'ok', 'pong': 1}
        _client.store_cache(('k1',), {'status': 'ok'})
        return _core(a, b)


class TestMasking(unittest.TestCase):
    def test_secrets_addresses_and_what_looks_like_one(self):
        value = {'stat_pw': 'geheim', 'axip_host': '192.0.2.7', 'note': 'via 198.51.100.3', 'srv': 'bbs.example.org',
                 'port': 10093, 'name': 'MD3ABC', 'list': ['203.0.113.9', 'x'], 'tls_key': 'k', 'pw_hash': 'h',
                 '192.0.2.1': {'call': 'MD1ABC'}, 'files': ['logbook.adi'], 'empty_pw': ''}
        masked = A.mask_remote(value)
        self.assertEqual(_unmasked(masked), [], masked)
        for text in ('geheim', '192.0.2', '198.51.100', '203.0.113', 'example.org'):
            self.assertNotIn(text, repr(masked))
        self.assertEqual((masked['port'], masked['name'], masked['files'], masked['empty_pw']),
                         (10093, 'MD3ABC', ['logbook.adi'], ''))
        self.assertEqual(masked['list'], [A.MASK, 'x'])

    def test_too_deep_is_masked(self):
        value = leaf = {}
        for _ in range(A.DEPTH_MAX + 3):
            leaf['d'] = {}
            leaf = leaf['d']
        leaf['host'] = '192.0.2.7'
        self.assertNotIn('192.0.2.7', repr(A.mask_remote(value)))

    def test_masked_value_never_written_back(self):
        self.assertTrue(A._has_masked({'op': 'set', 'key': 'x.host', 'value': A.MASK}))
        self.assertTrue(A._has_masked({'data': {A.MASK + '0': {'call': 'MD1ABC'}}}))
        self.assertTrue(A._has_masked({'value': 'a ' + A.MASK}))
        self.assertFalse(A._has_masked({'stat_pw': A.MASK}), 'the remote keeps a secret on the mask')
        self.assertFalse(A._has_masked({'op': 'set', 'key': 'x.port', 'value': 10093}))


class _Admin(_Step1):
    def setUp(self):
        super().setUp()
        snap = QUERIES['prp.admin_jobs']
        self.addCleanup(setattr, snap, 'refresh_s', snap.refresh_s)
        snap.refresh_s = 0.0
        self.uid = str(self.a.prp.uid)

    def login(self):
        self.handshake()
        self.assertTrue(self.run_cmd('prp.login')['ok'])
        self.pump(20)
        self.assertTrue(self.a.prp.get_rem_state_by_key('login_ok'))

    def jobs(self):
        tasker_round = __import__('test_ui_port_s2_facade').tasker_round
        tasker_round(self.core)
        return thaw(self.client('admin').query('prp.admin_jobs')).get(self.uid, {})

    def row_of(self, token):
        return [r for r in self.jobs().get('jobs', []) if r['token'] == token]


class TestAdminRequest(_Admin):
    def test_ping_through_the_facade_polled_by_the_prp_tasker(self):
        self.login()
        done = self.run_cmd('prp.admin_request', token='p1', sub_op='PING', args={'ts': 1.0}, label='ping',
                            cache_key=['ping'])
        self.assertTrue(done['ok'], done)
        self.pump(20)
        client = get_admin_client(self.a.prp)
        self.assertEqual(list(client._finished), [], 'the PRP tasker polls the client, not the window')
        row = self.row_of('p1')[0]
        self.assertEqual((row['sub_op'], row['state'], row['ok'], row['is_final']), ('PING', 'done', True, True))
        result = unpack(thaw(A._admin_result(self.core, 1, self.uid, 'p1')))
        self.assertEqual(result.get('status'), 'ok')
        self.assertIn(['ping'], A._cache_keys(self.core, 1, self.uid))
        self.assertEqual(unpack(A._cache(self.core, 1, self.uid, ['ping'])['value']).get('status'), 'ok')

    def test_refused_requests(self):
        self.login()
        cases = [({'token': 'bad token', 'sub_op': 'PING'}, 'token'),
                 ({'token': 'x1', 'sub_op': 'NO_SUCH_OP'}, 'unknown sub_op'),
                 ({'token': 'x2', 'sub_op': 'PING', 'cache_key': ['a'] * 5}, 'cache_key'),
                 ({'token': 'x3', 'sub_op': 'SET_CONFIG', 'args': {'op': 'set', 'key': 'p.host', 'value': A.MASK}},
                  'masked'),
                 ({'token': 'x4', 'sub_op': 'PING', 'uid': 'MD9XXX-other'}, 'station changed')]
        for args, text in cases:
            with self.subTest(text):
                done = self.run_cmd('prp.admin_request', **args)
                self.assertFalse(done['ok'])
        sent = [j for j in get_admin_client(self.a.prp).get_jobs() if j.sub_op == 'SET_CONFIG']
        self.assertEqual(sent, [], 'nothing masked went out')

    def test_token_in_use_and_cancel(self):
        self.login()
        self.assertTrue(self.run_cmd('prp.admin_request', token='c1', sub_op='PING', args={})['ok'])
        self.assertFalse(self.run_cmd('prp.admin_request', token='c1', sub_op='PING', args={})['ok'])
        self.assertTrue(self.run_cmd('prp.admin_cancel', token='c1')['ok'] or self.row_of('c1')[0]['is_final'])
        self.assertTrue(self.row_of('c1')[0]['is_final'])
        self.assertFalse(self.run_cmd('prp.admin_cancel', token='c1')['ok'], 'no open job any more')

    def test_config_result_and_cache_are_masked(self):
        self.login()
        client, job = _finished_ping(self.a.prp, 'g1', cache_key=('cfg', 'x'))
        self.pump(20)
        job.sub_op = 'GET_CONFIG'
        secret = {'status': 'ok', 'value': {'axip_host': '192.0.2.7', 'stat_pw': 'geheim', 'port': 10093}}
        job.result = secret
        A._cache_ops(client)[('cfg', 'x')] = 'GET_CONFIG'
        client.store_cache(('cfg', 'x'), secret)
        for value in (A._admin_result(self.core, 1, self.uid, 'g1'), A._cache(self.core, 1, self.uid, ['cfg', 'x'])):
            self.assertNotIn('192.0.2.7', repr(value))
            self.assertNotIn('geheim', repr(value))
            self.assertIn('10093', repr(value))

    def test_cache_put_of_masked_data_drops_the_entry(self):
        self.login()
        client, _job = _finished_ping(self.a.prp, 'k1', cache_key=('cfg', 'y'))
        A._cache_ops(client)[('cfg', 'y')] = 'GET_CONFIG'
        client.store_cache(('cfg', 'y'), {'value': 1})
        self.assertTrue(self.run_cmd('prp.cache_put', cache_key=['cfg', 'y'], value={'value': A.MASK})['ok'])
        self.assertIsNone(client.cached(('cfg', 'y')), 'a masked value never replaces the real one')
        A._cache_ops(client)[('logs', 'a')] = 'GET_LOGS'
        self.assertTrue(self.run_cmd('prp.cache_put', cache_key=['logs', 'a'], value={'text': 'x'}, wire_bytes=9)['ok'])
        self.assertEqual(client.cached(('logs', 'a'))['value'], {'text': 'x'})

    def test_result_of_open_or_unknown_job(self):
        self.login()
        with self.assertRaises(JobFailed):
            A._admin_result(self.core, 1, self.uid, 'nope')

    def test_jobs_snapshot_only_with_a_client(self):
        self.assertEqual(self.jobs(), {}, 'no window asked yet: no client, no row')

    def test_roles(self):
        for name in ('prp.admin_request', 'prp.admin_cancel', 'prp.cache_put'):
            from core.ui_port import COMMANDS
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)
        for name in ('prp.admin_jobs', 'prp.admin_result', 'prp.cache', 'prp.cache_keys', 'prp.log_lines'):
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('admin', True), name)


class TestLogLines(_Admin):
    def test_records_after_seq_in_parts(self):
        stream = self.a.prp.prp_log_stream
        import datetime
        with stream._rx_lock:
            for i in range(A.LOG_LINES_MAX + 5):
                stream._rx_seq += 1
                stream._rx.append((stream._rx_seq, {'time': datetime.datetime(2026, 12, 24, 12, 0, i % 60),
                                                    'level': 20, 'src': 1, 'text': f'line {i}'}))
        first = thaw(A._log_lines(self.core, 1, self.uid, 0))
        self.assertTrue(first['more'])
        self.assertEqual(len(first['records']), A.LOG_LINES_MAX)
        rest = thaw(A._log_lines(self.core, 1, self.uid, first['seq']))
        self.assertFalse(rest['more'])
        recs = unpack(rest['records'])
        self.assertEqual([r['text'] for r in recs], [f'line {i}' for i in range(A.LOG_LINES_MAX, A.LOG_LINES_MAX + 5)])
        self.assertIsInstance(recs[0]['time'], datetime.datetime)


class TestClientProxy(_Admin):
    """ gui/prp/admin/client_proxy.py: the PRPAdminClient interface of the tabs, from the facade """

    def proxy(self):
        from gui.prp.admin.client_proxy import ClientProxy
        from gui.prp.admin.station_proxy import StationProxy
        results = {}
        col = _Collector(self.client('admin'), results)
        owner = SimpleOwner(self.client('admin'), col)
        station = StationProxy(owner, self.rows()[self.uid])
        return ClientProxy(owner, station), col

    def test_request_poll_on_done(self):
        self.login()
        proxy, col = self.proxy()
        got = []
        job = proxy.request('PING', {'ts': 1.0}, label='ping', cache_key=('ping',), on_done=got.append)
        self.assertFalse(job.is_final)
        for _ in range(40):
            __import__('test_ui_port_s2_facade').tasker_round(self.core)
            self.pump(2)
            col.drain()
            proxy.poll()
            if got:
                break
        self.assertEqual(got, [job])
        self.assertTrue(job.ok)
        self.assertEqual(proxy.cached(('ping',))['value'].get('status'), 'ok')
        self.assertIn(job, proxy.get_jobs())
        self.assertEqual(proxy.get_jobs(include_final=False), [])

    def test_link_closed_ends_open_jobs(self):
        self.login()
        proxy, _col = self.proxy()
        got = []
        job = proxy.request('PING', {}, on_done=got.append)
        self.assertEqual(proxy.link_closed(), [job])
        self.assertEqual((job.state, job.error, got), ('error', 'link closed', [job]))

    def test_without_handshake_fails_at_once(self):
        proxy, _col = self.proxy()
        job = proxy.request('PING', {})
        self.assertEqual((job.state, job.error), ('error', 'no PRP handshake'))


class SimpleOwner:
    def __init__(self, client, collector):
        self.ui_client = client
        self.ui_collector = collector


class _Collector:
    """ the part of TkUiCollector the proxy uses: job_waiters, result_waiters, results_of, drain """
    def __init__(self, client, _results):
        self.job_waiters, self.result_waiters = {}, {}
        self._sub = client.subscribe(self._got, kinds={'job_done'})
        self._lock = threading.Lock()

    def results_of(self, _client):
        return True

    def _got(self, kind, f):
        done = self.result_waiters.pop(f.get('id'), None)
        if done is not None:
            done(bool(f.get('ok')), str(f.get('error') or ''), f.get('result'))
            return
        done = self.job_waiters.pop(f.get('id'), None)
        if done is not None:
            done(bool(f.get('ok')), str(f.get('error') or ''))

    def drain(self):
        self._sub.drain()


if __name__ == '__main__':
    unittest.main()
