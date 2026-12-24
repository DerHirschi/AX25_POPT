"""KOORDINATION>BBS-104: the message center's part of the BBS facade (bbs/bbs_ui_port_center.py).

Checks: the area contract; the read side (READS: a stand-in until the facade has slow queries with a result)
hands its arguments to BbsCenterRead and answers plain wire data (bytes packed as streams.pack does); the write
side hands them to BbsCenterWrite (admin, slow), fails with the writer's text and publishes bbs_changed('mail');
limits; bbs.center_status. Fake core, readers and writers mocked, no DB, no Tk. Inventions only (MD<n>xxx).
"""
import datetime
import unittest
from unittest import mock

from bbs import bbs_ui_port_center as port
from core.ui_port import COMMANDS, QUERIES, CommandRefused, NetSession, wire
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from core.ui_port.streams import unpack
from bbs_facade_world import FacadeWorld
from ui_port_area_check import AreaContract

READ_NAMES = ('bbs.folders', 'bbs.msg_list', 'bbs.msg_read', 'bbs.rubrics', 'bbs.queue_partners', 'bbs.route_why')
WRITE_NAMES = ('bbs.msg_flag', 'bbs.msg_set_new', 'bbs.msg_delete', 'bbs.msg_restore', 'bbs.msg_release',
               'bbs.msg_dequeue', 'bbs.msg_reroute')
MAIL = {'mid': 12, 'bid': '12_MD2BBS', 'from_call': 'MD2ABC', 'subject': b'Gr\x81\xe1e', 'header': b'R:261224',
        'msg': b'Hallo\r73', 'time': datetime.datetime(2026, 12, 24, 17, 30), 'path': ('MD2BBS', 'MD1BBS')}


def bbs_mock():
    bbs = mock.MagicMock()
    bbs.get_status_snapshot.return_value = {'new': 2, 'queue': 5, 'active': 1, 'hold': 0, 'fwd_on': 1,
                                            'error': 'MD9BBS 192.0.2.7: refused'}
    return bbs


class TestBbsUiPortCenterContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port_center'
    AREA = 'bbs'
    SAMPLE_ARGS = {'bid': '12_MD2BBS', 'mark': 'I', 'on': True, 'folder': 'pms_in', 'keys': [12], 'bids': ['x'],
                   'fwd_ids': ['x'], 'fwd_id': 'x', 'partner': 'MD3BBS', 'key': 12}

    def make_core(self):
        core = FacadeWorld(self, bbs_mock(), role='admin').core
        del core.ui_jobs._ensure_worker         # the real worker: slow queries (R54) end instead of piling up
        return core


class TestRegistered(unittest.TestCase):
    def test_reads_kept_and_registered_only_as_slow_queries(self):
        self.assertEqual(sorted(port.READS), sorted(READ_NAMES))
        for name, (fnc, args) in port.READS.items():
            self.assertTrue(fnc.__doc__, name)
            if port.SLOW_QUERIES:
                self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True), name)
            else:
                self.assertNotIn(name, QUERIES)         # never as a short job in the core round (BBS>CORE-14)

    def test_writes_admin_slow_local(self):
        for name in WRITE_NAMES:
            c = COMMANDS[name]
            self.assertEqual((c.role, c.slow, c.local_only), ('admin', True, True), name)
        q = QUERIES['bbs.center_status']
        self.assertEqual((q.role, q.local_only, q.dirty_on), ('operator', True, ('bbs_changed',)))

    def test_in_the_area_list(self):
        from core.ui_port import areas
        self.assertIn('bbs.bbs_ui_port_center', areas.AREA_MODULES)

    def test_not_from_the_network(self):
        net = NetSession(FacadeWorld(self, bbs_mock()).core, 'admin')
        for name in WRITE_NAMES:
            with self.subTest(name), self.assertRaises(CommandRefused):
                net.call(name, **TestBbsUiPortCenterContract.SAMPLE_ARGS)


class TestRead(unittest.TestCase):
    def setUp(self):
        self.world = FacadeWorld(self, bbs_mock(), role='operator')
        self.reader = mock.Mock()
        patch = mock.patch('bbs.bbs_center_facade.BbsCenterRead', return_value=self.reader)
        self.cls = patch.start()
        self.addCleanup(patch.stop)

    def read(self, name, **args):
        fnc, spec = port.READS[name]
        full = {a: (s[1] if isinstance(s, tuple) else None) for a, s in spec.items()}
        full.update(args)
        return fnc(self.world.core, **full)

    def test_reader_of_the_running_bbs(self):
        self.reader.folders.return_value = [{'folder': 'pms_in', 'new': 1, 'total': 3}]
        self.assertEqual(self.read('bbs.folders'), [{'folder': 'pms_in', 'new': 1, 'total': 3}])
        self.assertIs(self.cls.call_args[0][0](), self.world.bbs)

    def test_list_arguments(self):
        self.reader.list.return_value = {'items': [MAIL], 'next': 12, 'total': 40}
        got = self.read('bbs.msg_list', folder='fwd_q', before_id=30, limit=20, partner='md3bbs',
                        query={'text': 'rundspruch', 'fields': ['subject']})
        self.reader.list.assert_called_once_with('fwd_q', before_id=30, limit=20, rubric=None, partner='MD3BBS',
                                                 query={'text': 'rundspruch', 'fields': ['subject']})
        self.assertEqual((got['next'], got['total']), (12, 40))
        self.read('bbs.msg_list', folder='pms_in')
        self.assertEqual(self.reader.list.call_args, mock.call('pms_in', before_id=None, limit=50, rubric=None,
                                                               partner=None, query=None))

    def test_mail_plain_and_unpacked_as_before(self):
        self.reader.read.return_value = MAIL
        got = self.read('bbs.msg_read', folder='pms_in', key=12)
        self.assertEqual(wire.loads(wire.dumps(got)), got)              # survives the JSON wire
        back = unpack(got)
        self.assertEqual((back['msg'], back['header'], back['subject']), (MAIL['msg'], MAIL['header'],
                                                                          MAIL['subject']))
        self.assertEqual(back['time'], MAIL['time'])
        self.assertEqual(back['path'], ['MD2BBS', 'MD1BBS'])

    def test_list_rows_packed_with_times(self):
        """ KOORDINATION>BBS-107 (DEV-GUI): search as dict, the whole answer packed, times as __time__ """
        rows = [dict(MAIL, time='2026-12-24 17:30:00', rx_time='2026-12-24 17:31:02.250000', tx_time=''),
                dict(MAIL, mid=11, time=datetime.datetime(2026, 12, 24, 17, 0), rx_time='261224/1700z',
                     tx_time=None)]
        self.reader.list.return_value = {'items': rows, 'next': 11, 'total': None}
        got = self.read('bbs.msg_list', folder='bbs_bl', query={'subject': 'gr', 'from': 'md2', 'to': 'ALLE'})
        self.assertEqual(self.reader.list.call_args[1]['query'], {'subject': 'gr', 'from': 'md2', 'to': 'ALLE'})
        self.assertEqual(wire.loads(wire.dumps(got)), got)
        first, second = got['items']
        self.assertEqual(first['subject'], {'__bytes__': MAIL['subject'].hex()})
        self.assertEqual(first['time'], {'__time__': datetime.datetime(2026, 12, 24, 17, 30).timestamp()})
        self.assertIsNone(first['tx_time'])
        self.assertIsNone(second['rx_time'])                                   # unreadable: None, never text
        back = unpack(got)['items']
        self.assertEqual(back[0]['rx_time'], datetime.datetime(2026, 12, 24, 17, 31, 2, 250000))
        self.assertEqual(back[1]['time'], datetime.datetime(2026, 12, 24, 17, 0))
        self.assertEqual(back[0]['subject'], MAIL['subject'])

    def test_sql_time_forms(self):
        from bbs.bbs_ui_port_center import sql_time
        for bad in ('', None, '2026-12-24', '2026-12-24 25:00:00', '2026-12-24 17:30:00x', b'261224/1700z',
                    '2026-12-24 17:30:00.1234567'):
            with self.subTest(bad):
                self.assertIsNone(sql_time(bad))
        self.assertEqual(sql_time(b'2026-12-24 17:30:00'), sql_time(datetime.datetime(2026, 12, 24, 17, 30)))
        self.assertEqual(sql_time(' 2026-12-24 17:30:00.5 '),
                         {'__time__': datetime.datetime(2026, 12, 24, 17, 30, 0, 500000).timestamp()})

    def test_read_keys(self):
        self.reader.read.return_value = None
        self.assertIsNone(self.read('bbs.msg_read', folder='trash', key=[12, 'IN']))
        self.read('bbs.msg_read', folder='hold', key='12_MD2BBS')
        self.assertEqual([c[0] for c in self.reader.read.call_args_list], [('trash', (12, 'IN')),
                                                                          ('hold', '12_MD2BBS')])
        for key in (0, True, [12, 'XX'], [12], {'mid': 12}, 'x' * 65):
            with self.subTest(key), self.assertRaises(ValueError):
                self.read('bbs.msg_read', folder='pms_in', key=key)

    def test_limits(self):
        for args in ({'folder': 'secret'}, {'folder': 'pms_in', 'limit': 101}, {'folder': 'pms_in', 'limit': 0},
                     {'folder': 'pms_in', 'before_id': -1}, {'folder': 'pms_in', 'query': {'sql': 'x'}},
                     {'folder': 'pms_in', 'query': {'text': 'x' * 201}},
                     {'folder': 'pms_in', 'query': {'fields': ['subject'] * 11}},
                     {'folder': 'pms_in', 'partner': 'x' * 65}):
            with self.subTest(args), self.assertRaises(ValueError):
                self.read('bbs.msg_list', **args)
        self.reader.list.assert_not_called()

    def test_not_available_and_off(self):
        self.reader.rubrics.return_value = None
        with self.assertRaisesRegex(JobFailed, port.NOT_AVAILABLE):
            self.read('bbs.rubrics')
        self.world.bbs = None
        with self.assertRaisesRegex(JobFailed, port.OFF):
            self.read('bbs.queue_partners')

    def test_route_why(self):
        self.reader.route_why.return_value = {'rule': 'bbs_rw_hroute', 'candidates': ()}
        self.assertEqual(self.read('bbs.route_why', bid='12_MD2BBS', partner='md3bbs'),
                         {'rule': 'bbs_rw_hroute', 'candidates': []})
        self.reader.route_why.assert_called_once_with('12_MD2BBS', 'MD3BBS')


class TestStatus(unittest.TestCase):
    def test_counters_only(self):
        world = FacadeWorld(self, bbs_mock(), role='operator')
        world.pump()
        self.assertEqual(thaw(world.client.query('bbs.center_status')),
                         {'new': 2, 'queue': 5, 'active': 1, 'hold': 0, 'fwd_on': True})   # no error reasons
        world.bbs = None
        world.core.ui_events.publish('bbs_changed', what='status')
        world.pump()
        self.assertEqual(thaw(world.client.query('bbs.center_status')), {})


class TestWrite(unittest.TestCase):
    def setUp(self):
        self.world = FacadeWorld(self, bbs_mock(), role='admin')
        self.writer = mock.Mock()
        for name in ('set_flag', 'set_new', 'delete', 'restore', 'release', 'dequeue'):
            getattr(self.writer, name).return_value = (True, '')
        self.writer.reroute.return_value = (False, 'bbs_rw_no_route')
        patch = mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=self.writer)
        patch.start()
        self.addCleanup(patch.stop)
        self.seen = []
        sub = self.world.client.subscribe(lambda kind, fields: self.seen.append((kind, dict(fields))),
                                          kinds={'job_done', 'bbs_changed'})
        self.drain = sub.drain

    def call(self, name, **args):
        job = self.world.client.call(name, **args)
        self.assertTrue(job, name)
        self.world.pump()
        self.drain()
        return [f for k, f in self.seen if k == 'job_done' and f['id'] == job][-1]

    def test_each_to_the_writer(self):
        self.assertTrue(self.call('bbs.msg_flag', bid='12_MD2BBS', mark='I', on=True)['ok'])
        self.call('bbs.msg_set_new', bid='12_MD2BBS', on=False)
        self.call('bbs.msg_delete', folder='trash', keys=[[12, 'IN'], 13, '14_MD2BBS'])
        self.call('bbs.msg_restore', keys=[[12, 'IN']])
        self.call('bbs.msg_release', bids=['12_MD2BBS'])
        self.call('bbs.msg_dequeue', fwd_ids=['7-MD3BBS'])
        w = self.writer
        w.set_flag.assert_called_once_with('12_MD2BBS', 'I', True)
        w.set_new.assert_called_once_with('12_MD2BBS', False)
        w.delete.assert_called_once_with('trash', [(12, 'IN'), 13, '14_MD2BBS'])
        w.restore.assert_called_once_with([(12, 'IN')])
        w.release.assert_called_once_with(['12_MD2BBS'])
        w.dequeue.assert_called_once_with(['7-MD3BBS'])
        self.assertEqual(sum(1 for k, f in self.seen if k == 'bbs_changed' and f == {'what': 'mail'}), 6)

    def test_reroute_fails_with_the_text_key(self):
        done = self.call('bbs.msg_reroute', fwd_id='7-MD3BBS', partner='md4bbs')
        self.assertEqual((done['ok'], done['error']), (False, 'bbs_rw_no_route'))
        self.writer.reroute.assert_called_once_with('7-MD3BBS', 'MD4BBS')

    def test_writer_text_as_error(self):
        self.writer.delete.return_value = (False, 'not an own mail')
        self.assertEqual(self.call('bbs.msg_delete', folder='outbox', keys=[3])['error'], 'not an own mail')

    def test_limits(self):
        for name, args in (('bbs.msg_flag', {'bid': 'x', 'mark': 'X', 'on': True}),
                           ('bbs.msg_delete', {'folder': 'pms_in', 'keys': []}),
                           ('bbs.msg_delete', {'folder': 'pms_in', 'keys': list(range(1, 52))}),
                           ('bbs.msg_delete', {'folder': 'nowhere', 'keys': [1]}),
                           ('bbs.msg_restore', {'keys': [[1, 'XX']]}),
                           ('bbs.msg_release', {'bids': [7]}),
                           ('bbs.msg_dequeue', {'fwd_ids': ['x' * 65]})):
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                COMMANDS[name].fnc(self.world.core, **args)
        for name in ('set_flag', 'delete', 'restore', 'release', 'dequeue'):
            getattr(self.writer, name).assert_not_called()

    def test_operator_may_not_write(self):
        world = FacadeWorld(self, bbs_mock(), role='operator')
        with self.assertRaises(CommandRefused):
            world.client.call('bbs.msg_delete', folder='pms_in', keys=[1])


if __name__ == '__main__':
    unittest.main()
