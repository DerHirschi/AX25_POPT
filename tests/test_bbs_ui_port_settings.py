"""KOORDINATION>BBS-116: the BBS settings window's part of the facade (bbs/bbs_ui_port_settings.py).

Checks: the area contract; roles, slow, result and local only of every name; each name hands its arguments to the
one BBS method and answers plain data (tuples as lists, datetimes packed); limits (ValueError); BBS off fails with
OFF without a trace - except bbs.partner_states ({}) and bbs.cfg_apply (apply_offline); bbs.cfg_apply errors in the
wire form. Over the real facade too (LocalClient, job_done). Fake core, BBS mocked, no DB, no Tk. MD<n>xxx only.
"""
import datetime
import logging
import unittest
from unittest import mock

from bbs import bbs_ui_port_settings as port
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from bbs_facade_world import FacadeWorld
from bbs_settings_link import DirectLink
from ui_port_area_check import AreaContract

STATES = {'MD2BBS': {'state': 'waiting', 'mode': 'AUTO', 'next_try': 1798129800.0, 'last_ok': None,
                     'last_err': 'timeout', 'queued_pn': 2, 'queued_bl': 0}}
SUGS = [{'kind': 'direct', 'subject': 'MD3BBS', 'n': 4, 'days': 3, 'share': 0.5, 'hops': 2, 'via': ('MD2BBS',),
         'med_s': None, 'how': 'mh', 'since': datetime.datetime(2026, 12, 24, 17, 30)}]
DRAFTS = [{'call': 'MD4BBS', 'side': 'A', 'time': 1798129800.0, 'pn': True, 'bl': False, 'bin': ('B1',)}]


def bbs_mock():
    bbs = mock.MagicMock()
    bbs.get_bid.return_value = 4711
    bbs.get_partner_states.return_value = STATES
    bbs.get_partner_suggestions.return_value = SUGS
    bbs.get_fwdneg_drafts.return_value = DRAFTS
    bbs.apply_cfg.return_value = (True, [], False)
    bbs.man_routes.return_value = [{'kind': 'call', 'value': 'MD5XYZ', 'partner': 'MD2BBS', 'alt_path': False}]
    bbs.man_route_set.return_value = (True, [], ('MD3BBS',))           # B39
    bbs.man_route_del.return_value = (True, [], ['MD2BBS'])
    bbs.set_suggestion_state.return_value = True
    bbs.drop_fwdneg_draft.return_value = True
    bbs.fwdneg_start.return_value = (False, 'no S&F password for this BBS')
    bbs.fwdneg_issue_code.return_value = 'K7Q2'
    bbs.themes_preview.return_value = {'ok': True, 'on': False, 'default': '', 'rubrics': 0, 'bulletins': 0,
                                       'themes': [], 'free': []}     # PRIO 163
    return bbs


class TestBbsUiPortSettingsContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port_settings'
    AREA = 'bbs'
    SAMPLE_ARGS = {'cfg': {'user': 'MD1BBS'}, 'mid': 7, 'kind': 'direct', 'subject': 'MD3BBS', 'state': 'declined',
                   'call': 'MD4BBS', 'code': '', 'port_id': -1,
                   'text': 'DIVERS\nSAT AMSAT SAT*\n'}

    def make_core(self):
        core = FacadeWorld(self, bbs_mock(), role='admin').core
        del core.ui_jobs._ensure_worker         # the real worker: slow queries end with their job_done
        return core


class TestRegistered(unittest.TestCase):
    def test_roles_and_ways(self):
        want = {'bbs.mid': (True, False), 'bbs.partner_states': (False, False), 'bbs.suggestions': (True, False),
                'bbs.fwdneg_drafts': (False, False)}
        for name, (slow, _r) in want.items():
            q = QUERIES[name]
            self.assertEqual((q.role, q.slow, q.local_only), ('admin', slow, True), name)
        want = {'bbs.cfg_apply': (True, True), 'bbs.mid_set': (True, False), 'bbs.suggestion_state': (True, True),
                'bbs.fwdneg_drop': (False, True), 'bbs.fwdneg_start': (True, True), 'bbs.fwdneg_code': (False, True)}
        for name, (slow, result) in want.items():
            c = COMMANDS[name]
            self.assertEqual((c.role, c.slow, c.result, c.local_only), ('admin', slow, result, True), name)


class TestCalls(unittest.TestCase):
    def setUp(self):
        self.bbs = bbs_mock()
        self.link = DirectLink(self.bbs)

    def ask(self, name, **args):
        """ queries over query_then (slow ones only there, KOORDINATION>BBS-124), commands over request """
        from core.ui_port.queries import QUERIES
        way = self.link.query_then if name in QUERIES else self.link.request
        return way(name, **args).poll()

    def test_reads(self):
        self.assertEqual(self.ask('bbs.mid'), ('ok', 4711))
        self.assertEqual(self.ask('bbs.partner_states'), ('ok', STATES))
        kind, sugs = self.ask('bbs.suggestions')
        self.assertEqual(sugs[0]['via'], ['MD2BBS'])                      # plain: a tuple as list
        self.assertEqual(sugs[0]['since'], {'__time__': datetime.datetime(2026, 12, 24, 17, 30).timestamp()})
        self.assertEqual(self.ask('bbs.fwdneg_drafts')[1][0]['bin'], ['B1'])
        self.assertEqual(self.link.partner_states(), STATES)

    def test_writes_reach_the_one_method(self):
        self.assertEqual(self.ask('bbs.mid_set', mid=12), ('ok', None))
        self.bbs.set_bid.assert_called_once_with(12)
        self.assertEqual(self.ask('bbs.suggestion_state', kind='direct', subject='MD3BBS', state='declined'),
                         ('ok', True))
        self.bbs.set_suggestion_state.assert_called_once_with('direct', 'MD3BBS', 'declined')
        self.assertEqual(self.ask('bbs.fwdneg_drop', call='md4bbs'), ('ok', True))
        self.bbs.drop_fwdneg_draft.assert_called_once_with('MD4BBS')
        self.assertEqual(self.ask('bbs.fwdneg_start', call='MD4BBS', kind='CODE', code='K7Q2', port_id=1),
                         ('ok', [False, 'no S&F password for this BBS']))
        self.bbs.fwdneg_start.assert_called_once_with('MD4BBS', 'CODE', 'K7Q2', 1)
        self.assertEqual(self.ask('bbs.fwdneg_code', call='MD4BBS'), ('ok', 'K7Q2'))
        self.bbs.fwdneg_issue_code.assert_called_once_with('MD4BBS')

    def test_cfg_apply(self):
        self.assertEqual(self.ask('bbs.cfg_apply', cfg={'user': 'MD1BBS'}),
                         ('ok', {'ok': True, 'errors': [], 'note': ''}))
        self.bbs.apply_cfg.assert_called_once_with({'user': 'MD1BBS'})
        self.bbs.apply_cfg.return_value = (True, [], True)
        self.assertEqual(self.ask('bbs.cfg_apply', cfg={})[1]['note'], 'bbs_apply_pending')
        self.bbs.apply_cfg.return_value = (False, [('1.conn_limit', 'bbs_err_range', (11, 1, 10))], True)
        self.assertEqual(self.ask('bbs.cfg_apply', cfg={})[1],
                         {'ok': False, 'errors': [['1.conn_limit', 'bbs_err_range', [11, 1, 10]]], 'note': ''})

    def test_cfg_apply_offline(self):
        with mock.patch('bbs.bbs_cfg_check.apply_offline', return_value=(True, [], False)) as off:
            self.assertEqual(DirectLink(None).request('bbs.cfg_apply', cfg={'user': 'MD1BBS'}).poll(),
                             ('ok', {'ok': True, 'errors': [], 'note': 'bbs_apply_offline'}))
        off.assert_called_once_with({'user': 'MD1BBS'})

    def test_limits(self):
        for name, args in (('bbs.mid_set', {'mid': -1}), ('bbs.suggestion_state', {'kind': 'x', 'subject': 'MD3BBS',
                                                                                    'state': 'declined'}),
                           ('bbs.suggestion_state', {'kind': 'direct', 'subject': 'MD3BBS', 'state': 'new'}),
                           ('bbs.suggestion_state', {'kind': 'direct', 'subject': 'M' * 65, 'state': 'declined'}),
                           ('bbs.fwdneg_drop', {'call': 'MD1TOOLONGCALL'}), ('bbs.fwdneg_drop', {'call': 'MD1 X'}),
                           ('bbs.fwdneg_start', {'call': 'MD4BBS', 'kind': 'PLAIN'}),
                           ('bbs.fwdneg_start', {'call': 'MD4BBS', 'port_id': 256}),
                           ('bbs.fwdneg_start', {'call': 'MD4BBS', 'kind': 'CODE', 'code': 'x' * 65}),
                           ('bbs.cfg_apply', {'cfg': {str(n): n for n in range(port.CFG_MAX_KEYS + 1)}})):
            self.assertEqual(self.ask(name, **args)[0], 'err', (name, args))
        self.bbs.set_bid.assert_not_called()
        self.bbs.apply_cfg.assert_not_called()
        self.bbs.fwdneg_start.assert_not_called()

    def test_bbs_off(self):
        link = DirectLink(None)
        for name, args in (('bbs.mid', {}), ('bbs.suggestions', {}), ('bbs.fwdneg_drafts', {}),
                           ('bbs.mid_set', {'mid': 1}), ('bbs.fwdneg_drop', {'call': 'MD4BBS'}),
                           ('bbs.fwdneg_code', {'call': 'MD4BBS'})):
            way = link.query_then if name in QUERIES else link.request
            self.assertEqual(way(name, **args).poll(), ('err', port.OFF), name)
        self.assertEqual(link.partner_states(), {})


class TestOverTheFacade(unittest.TestCase):
    """ the same through LocalClient: a slow query and a command with result answer in job_done """
    def setUp(self):
        self.world = FacadeWorld(self, bbs_mock(), role='admin')
        self.seen = []
        self.sub = self.world.client.subscribe(lambda kind, f: self.seen.append(dict(f)), kinds={'job_done'})

    def done(self, job):
        self.world.pump()
        self.sub.drain()
        [got] = [f for f in self.seen if f['id'] == job]
        return got

    def test_slow_query_and_result_command(self):
        got = self.done(self.world.client.query('bbs.mid'))
        self.assertEqual((got['ok'], got['result']), (True, 4711))
        got = self.done(self.world.client.call('bbs.fwdneg_code', call='MD4BBS'))
        self.assertEqual((got['ok'], got['result']), (True, 'K7Q2'))
        got = self.done(self.world.client.call('bbs.cfg_apply', cfg={'user': 'MD1BBS'}))
        self.assertEqual(thaw(got['result']), {'ok': True, 'errors': [], 'note': ''})

    def test_off_without_trace(self):
        self.world.bbs = None
        with self.assertRaises(JobFailed):
            port._mid(self.world.core)
        got = self.done(self.world.client.query('bbs.suggestions'))
        self.assertEqual((got['ok'], got['error']), (False, port.OFF))

    def test_operator_refused(self):
        world = FacadeWorld(self, bbs_mock(), role='operator')
        with self.assertRaises(Exception):
            world.client.query('bbs.partner_states')
        with self.assertRaises(Exception):
            world.client.call('bbs.cfg_apply', cfg={})



class _Records(logging.Handler):
    """ every record of every logger (also those that do not propagate), at DEBUG """
    def __init__(self, test):
        logging.Handler.__init__(self, logging.DEBUG)
        self.records = []
        loggers = [logging.getLogger()] + [x for x in logging.Logger.manager.loggerDict.values()
                                           if isinstance(x, logging.Logger)]
        for log in loggers:
            old = log.level
            log.addHandler(self)
            log.setLevel(logging.DEBUG)
            test.addCleanup(log.setLevel, old)
            test.addCleanup(log.removeHandler, self)

    def emit(self, record):
        self.records.append(record.getMessage() + ' ' + repr(record.args))


class TestCodeNeverLogged(unittest.TestCase):
    """ SOLL of DEV-Security (review of 162d95426, KOORDINATION>BBS-123): the one-time FWDNEG code goes only into
        the answer to the asking window - never into a log, also not at DEBUG (facade, jobs, BBS) """

    def test_code_only_in_the_answer(self):
        from bbs.bbs_main import BBS
        real = BBS.__new__(BBS)
        real._logTag = 't: '
        box = bbs_mock()                                    # the other BBS snapshots read a mock
        box.fwdneg_issue_code = real.fwdneg_issue_code      # the real code path
        world = FacadeWorld(self, box, role='admin')
        seen = []
        sub = world.client.subscribe(lambda kind, f: seen.append(dict(f)), kinds={'job_done'})
        records = _Records(self)
        job = world.client.call('bbs.fwdneg_code', call='MD4BBS')
        world.pump()
        sub.drain()
        [got] = [f for f in seen if f['id'] == job]
        code = got['result']
        self.assertTrue(got['ok'] and isinstance(code, str) and len(code) == 8, got)
        self.assertTrue(any('MD4BBS' in r for r in records.records), records.records)    # the release is logged
        self.assertEqual([r for r in records.records if code in r], [])

if __name__ == '__main__':
    unittest.main()
