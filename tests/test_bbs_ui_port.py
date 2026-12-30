"""PRIO 88 stage 4: the 7PLUS attachments in the S2 facade (bbs/bbs_ui_port.py, core/ui_port/REGISTRIEREN.md).

Checks: the area contract; snapshots built again on bbs_attach_changed (published by the inbox's worker);
bbs.attach_get only names of the index, in pieces of at most 32 KiB, no links; bbs.attach_send hands the row to
BbsCenterWrite.send_7plus and fails with the bbs_7p_* key; BBS off. Fake core, temp folders, no Tk.
Inventions only (MD<n>xxx).
"""
import base64
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_7plus_rx as rx
from bbs import bbs_ui_port as port
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, NetSession, QueryRefused
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from fnc import sevenplus
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract

DATA = bytes((i * 7 + 3) % 256 for i in range(70000))           # more than two pieces of 32 KiB
NAMES = ('bbs.attach_files', 'bbs.attach_pending', 'bbs.attach_get', 'bbs.attach_folder', 'bbs.attach_send',
         'bbs.attach_plan')
ADMIN_NAMES = ('bbs.state', 'bbs.action', 'bbs.fwd_partners', 'bbs.fwd_start', 'bbs.fwd_q_state', 'bbs.fwd_queue',
               'bbs.fwd_queue_load', 'bbs.fwd_q_delete', 'bbs.timeout_reset', 'bbs.port_block_reset',
               'bbs.statistic_reset')


def mail(body, n, sender='MD2XYZ'):
    return dict(message_type='P', sender=sender, receiver='MD1ABC', bid_mid=f'{n}_MD2BBS', msg=body)


STATUS = {'ts': 1.5, 'bbs_call': 'MD1BBS', 'h_addr': 'MD1BBS.EU', 'fwd_on': True, 'fwd_paused': False, 'active': 0,
          'new': 2, 'hold': 1, 'queue': 3, 'more': 0,
          'partners': [{'call': 'MD2BBS', 'port_id': 1, 'state': 'idle', 'progress': '', 'q_pn': 1, 'q_bl': 2,
                        'last_ts': 1.0, 'last_ok': True, 'next_ts': None, 'errors': 0, 'reason': '',
                        'speed': {'bps': None, 'measured': 0, 'runs': 0, 'aborts': 0}}],
          'events': [{'ts': 1.0, 'kind': 'error', 'partner': 'MD2BBS', 'text': 'no connect', 'severity': 'warn'}]}


class FakeBbs:
    def __init__(self, inbox):
        self.inbox = inbox
        self.status = dict(STATUS)
        self.done = []

    def sevenplus_inbox(self):
        return self.inbox

    def get_status_snapshot(self):
        return self.status

    def get_events(self, **kw):                         # PRIO 119: bbs.events, the real event log
        from bbs.bbs_events import EventLog
        log = EventLog(clock=lambda: 1.8e9)            # fixed times: the direct and the wire call answer the same
        log.add('hold', 'MD2BBS', 'held: no route', severity='warning', now=1.8e9)
        return log.query(**kw)

    def get_fwdneg_status(self):                        # PRIO 127 a F2: bbs.fwdneg_status
        return dict(running=[dict(call='MD2BBS', side='A', state='OFFER', seconds=3)],
                    results=[dict(call='MD3BBS', side='B', result='NO auth', time=1.8e9)], auth_tries={'MD3BBS': 2})

    def get_hold_log(self, offset=0, limit=100):        # P120: bbs.hold_log (a page of the hold log)
        return {'rows': [{'ts': 1.8e9, 'bid': '1_MD2BBS', 'msgid': 1, 'action': 'hold', 'reason': 'rule',
                          'reason_key': 'rule', 'reason_arg': '', 'reason_text': '', 'by_call': '', 'via': ''}],
                'offset': offset, 'next': None}

    def get_fwdneg_log(self, since_seq=0):              # P120: bbs.fwdneg_log (step lines, never a code)
        return {'steps': [{'seq': 1, 'ts': 1.8e9, 'call': 'MD2BBS', 'side': 'A', 'text': 'OFFER'}], 'last_seq': 1}

    def housekeeping_status(self):                      # A7: bbs.hk_status (numbers and settings only)
        return dict(cfg={'hk_on': False, 'hk_dry_run': True}, rules=0, last_run='', last_result={}, confirmed=0)

    def fwd_start(self, call):
        self.done.append(('now', call))
        return (False, 'bbs_fwd_start_connected') if call == 'MD3BBS' else (True, 'bbs_fwd_start_ok')

    def get_fwdPort_vars(self):
        return {}

    def get_bbsQ_vars(self):
        return {}

    def get_fwd_partner_calls(self):
        return ['MD2BBS', 'MD3BBS', 'MD4BBS']

    def get_fwdCfg(self, call):
        return {'noConnect': call == 'MD4BBS'}

    def fwd_block(self, call):
        self.done.append(('block', call))
        return call == 'MD2BBS'

    def fwd_unblock(self, call):
        self.done.append(('unblock', call))
        return call == 'MD2BBS'


class World:
    """ a fake core with a real inbox (worker off) in a temp folder; publish wires the inbox to the core """

    def __init__(self, test, publish=True):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.core = fake_core()
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        on_change = (lambda: self.core.ui_events.publish('bbs_attach_changed')) if publish else None
        self.inbox = rx.SevenPlusInbox(os.path.join(tmp.name, 'files'), lambda: ['MD1ABC'], worker=False,
                                       on_change=on_change)
        self.bbs = FakeBbs(self.inbox)
        self.core.get_bbs = lambda: self.bbs

    def feed(self, data=DATA, name='logbook.adi', tag='A', count=None):
        texts = sevenplus.encode(data, name)
        for n, text in enumerate(texts[:count] if count else texts, 1):
            assert self.inbox.offer(mail(text, f'{n}{tag}'))
        return self.inbox.process()


class TestBbsUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port'
    AREA = 'bbs'
    # CORE>BBS-17/18: a received name with any extension passes the leak scan (only under file / files)
    SAMPLE_ARGS = {'sizes': [1200], 'name': 'logbook.adi', 'from_call': 'MD1ABC', 'to_call': 'MD2XYZ',
                   'paths': ['/nowhere/x.txt'],
                   'action': 'block', 'call': 'MD2BBS'}

    def make_core(self):
        world = World(self)
        world.feed(name='logbook.adi')
        world.inbox._index[-1]['unpacked'] = ['logbook_zip/a.adi']
        # P120 bbs.rx_error_read: one sample name serves every query - the store answers for it here
        read = mock.patch('bbs.bbs_rx_error_store.read_rx_error',
                          return_value={'name': 'logbook.adi', 'size': 4, 'text': 'text', 'cut': False})
        read.start()
        self.addCleanup(read.stop)
        return world.core

    def test_file_fields(self):
        """ CORE>BBS-17: the names are also under file / files, which the leak scan takes as file names """
        world = World(self)
        world.feed(name='logbook.adi')
        world.inbox._index[-1]['unpacked'] = ['logbook_zip/a.adi']
        tasker_round(world.core)
        client = LocalClient(world.core, role='operator')
        [row] = thaw(client.query('bbs.attach_files'))
        self.assertEqual((row['file'], row['files']), ('logbook.adi', ['logbook_zip/a.adi']))
        self.assertNotIn('name', row)                   # CORE>BBS-18: the scan checks every field
        self.assertNotIn('unpacked', row)
        piece = thaw(client.query('bbs.attach_get', name='logbook.adi', length=4))
        self.assertEqual((piece['file'], 'name' in piece), ('logbook.adi', False))


class TestRegistered(unittest.TestCase):
    def test_roles_local_only_slow_key(self):
        for name in NAMES:
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertIsNotNone(entry, name)
            self.assertEqual((entry.role, entry.local_only), ('operator', True), name)
        for name in ADMIN_NAMES:
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertEqual((entry.role, entry.local_only), ('admin', True), name)
        self.assertEqual(QUERIES['bbs.state'].dirty_on, ('bbs_changed',))
        self.assertTrue(COMMANDS['bbs.attach_send'].slow)
        self.assertEqual(QUERIES['bbs.attach_files'].dirty_on, ('bbs_attach_changed',))
        self.assertEqual(QUERIES['bbs.attach_pending'].dirty_on, ('bbs_attach_changed',))

    def test_in_the_area_list(self):
        from core.ui_port import areas
        self.assertIn('bbs.bbs_ui_port', areas.AREA_MODULES)

    def test_not_from_the_network(self):
        world = World(self)
        net = NetSession(world.core, 'operator')
        for name in NAMES + ADMIN_NAMES:
            with self.subTest(name), self.assertRaises(QueryRefused if name in QUERIES else CommandRefused):
                (net.query(name) if name in QUERIES else net.call(name, from_call='MD1ABC', to_call='MD2XYZ',
                                                                   paths=['x'], action='block', call='MD2BBS'))


class TestSnapshots(unittest.TestCase):
    def setUp(self):
        self.world = World(self)
        self.client = LocalClient(self.world.core, role='operator')

    def q(self, name, client=None):
        return thaw((client or self.client).query(name))

    def test_built_again_on_the_event(self):
        tasker_round(self.world.core)
        self.assertEqual(self.q('bbs.attach_files'), [])
        self.world.feed(count=1)                        # one part of three: pending
        tasker_round(self.world.core)
        [row] = self.q('bbs.attach_pending')
        self.assertEqual((row['sender'], row['total'], row['parts']), ('MD2XYZ', len(sevenplus.encode(DATA, 'x')), [1]))
        self.world.feed(tag='B')
        tasker_round(self.world.core)
        [row] = self.q('bbs.attach_files')
        self.assertEqual((row['file'], row['bytes'], row['sender']), ('logbook.adi', len(DATA), 'MD2XYZ'))
        self.assertEqual(self.q('bbs.attach_pending'), [])

    def test_without_the_event_only_after_refresh_s(self):
        world = World(self, publish=False)
        client = LocalClient(world.core, role='operator')
        tasker_round(world.core)
        world.feed()
        tasker_round(world.core)
        self.assertEqual(self.q('bbs.attach_files', client), [])

    def test_inbox_calls_on_change_only_after_a_change(self):
        seen = []
        inbox = rx.SevenPlusInbox(os.path.join(self.world.tmp, 'other'), lambda: ['MD1ABC'], worker=False,
                                  on_change=lambda: seen.append(1))
        inbox._last_expire = 1e18
        inbox.process()
        self.assertEqual(seen, [])
        inbox.offer(mail(sevenplus.encode(b'abc', 'a.txt')[0], 1))
        inbox.process()
        self.assertEqual(seen, [1])

    def test_listener_error_does_not_stop_the_worker(self):
        inbox = rx.SevenPlusInbox(os.path.join(self.world.tmp, 'other'), lambda: ['MD1ABC'], worker=False,
                                  on_change=mock.Mock(side_effect=RuntimeError))
        inbox.offer(mail(sevenplus.encode(b'abc', 'a.txt')[0], 1))
        with self.assertLogs('BBS', 'ERROR'):
            self.assertEqual(inbox.process(), 1)
        self.assertEqual([e['name'] for e in inbox.files()], ['a.txt'])

    def test_bbs_publishes_the_event(self):
        from bbs.bbs_main import BBS
        events = mock.Mock()
        BBS._attach_changed(SimpleNamespace(_port_handler=SimpleNamespace(ui_events=events)))
        events.publish.assert_called_once_with('bbs_attach_changed')
        BBS._attach_changed(SimpleNamespace(_port_handler=SimpleNamespace()))      # no facade: nothing


class TestGet(unittest.TestCase):
    def setUp(self):
        self.world = World(self)
        self.world.feed()
        self.client = LocalClient(self.world.core, role='operator')

    def get(self, **args):
        return self.client.query('bbs.attach_get', **args)

    def test_pieces(self):
        got, offset = b'', 0
        while True:
            piece = self.get(name='logbook.adi', offset=offset)
            self.assertEqual((piece['size'], piece['offset']), (len(DATA), offset))
            data = base64.b64decode(piece['data'])
            self.assertLessEqual(len(data), port.GET_MAX)
            got += data
            offset += len(data)
            if piece['eof']:
                break
        self.assertEqual(got, DATA)
        self.assertEqual(base64.b64decode(self.get(name='logbook.adi', offset=10, length=5)['data']), DATA[10:15])

    def test_limits(self):
        for args in ({'length': port.GET_MAX + 1}, {'length': 0}, {'offset': -1}):
            with self.subTest(args), self.assertRaises(ValueError):
                self.get(name='logbook.adi', **args)

    def test_only_names_of_the_index(self):
        root = self.world.inbox.root
        with open(os.path.join(root, 'other.txt'), 'wb') as fh:
            fh.write(b'not received')
        for name in ('other.txt', '../files/logbook.adi', os.path.join(root, 'logbook.adi'), '.files.json',
                     rx.SPOOL_DIR):
            with self.subTest(name), self.assertRaisesRegex(JobFailed, 'not in the file index'):
                self.get(name=name)

    def test_no_links(self):
        root = self.world.inbox.root
        outside = os.path.join(self.world.tmp, 'secret.txt')
        with open(outside, 'wb') as fh:
            fh.write(b'secret')
        os.remove(os.path.join(root, 'logbook.adi'))
        os.symlink(outside, os.path.join(root, 'logbook.adi'))
        with self.assertRaises(JobFailed):
            self.get(name='logbook.adi')

    def test_unpacked_names(self):
        self.world.inbox._index[-1]['unpacked'] = ['logbook_zip/a.txt']
        folder = os.path.join(self.world.inbox.root, 'logbook_zip')
        os.makedirs(folder)
        with open(os.path.join(folder, 'a.txt'), 'wb') as fh:
            fh.write(b'inner')
        self.assertEqual(base64.b64decode(self.get(name='logbook_zip/a.txt')['data']), b'inner')

    def test_folder(self):
        self.assertEqual(self.client.query('bbs.attach_folder'), self.world.inbox.root)


class TestSend(unittest.TestCase):
    ARGS = dict(from_call='MD1ABC', to_call='MD2XYZ', paths=['/home/x/a.txt'])

    def setUp(self):
        self.world = World(self)
        self.fnc = COMMANDS['bbs.attach_send'].fnc

    def send(self, result, **args):
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite.send_7plus', return_value=result) as send:
            self.fnc(self.world.core, **dict(dict(self.ARGS, to_bbs='', zip=True, prefix='', home_bbs=''), **args))
        return send

    def test_row(self):
        send = self.send(('bbs_7p_ok', [5, 6]), prefix='QSL', home_bbs='MD3BBS', zip=False)
        self.assertEqual(send.call_args[0][0], dict(from_call='MD1ABC', to_call='MD2XYZ', to_bbs='', typ='P',
                                                    paths=['/home/x/a.txt'], zip=False, prefix='QSL',
                                                    home_bbs='MD3BBS'))

    def test_failure_keys(self):
        with self.assertRaisesRegex(JobFailed, '^bbs_7p_too_big$'):
            self.send(('bbs_7p_too_big', []))
        with self.assertRaisesRegex(JobFailed, '^bbs_7p_partial: 5 6$'):
            self.send(('bbs_7p_partial', [5, 6]))

    def test_limits(self):
        for paths in ([], ['x'] * (port.SEND_PATHS_MAX + 1), [''], ['x' * (port.PATH_MAX + 1)], [3]):
            with self.subTest(len(paths)), self.assertRaises(ValueError):
                self.send(('bbs_7p_ok', []), paths=paths)

    def test_through_the_client(self):
        done = threading.Event()
        got = []
        client = LocalClient(self.world.core, role='operator')
        client.subscribe(lambda kind, fields: (got.append(dict(fields)), done.set()), kinds={'job_done'})
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite.send_7plus', return_value=('bbs_7p_no_file', [])):
            self.assertTrue(client.call('bbs.attach_send', **self.ARGS))
            for _ in range(100):
                tasker_round(self.world.core)
                if done.wait(0.05):
                    break
        self.assertEqual((got[-1]['ok'], got[-1]['error']), (False, 'bbs_7p_no_file'))


class TestState(unittest.TestCase):
    """ GUI-294 Q11: the main window's BBS overview and the right click actions """

    def setUp(self):
        self.world = World(self)
        self.admin = LocalClient(self.world.core)
        self.rec = []
        self.admin.subscribe(lambda kind, fields: self.rec.append((kind, dict(fields))),
                             kinds={'job_done', 'bbs_changed'})

    def state(self):
        return thaw(self.admin.query('bbs.state'))

    def test_state(self):
        tasker_round(self.world.core)
        want = dict(STATUS, on=True)
        del want['ts']
        self.assertEqual(self.state(), want)

    def test_build_time_alone_gives_no_new_version(self):
        snaps = self.world.core.ui_snapshots
        tasker_round(self.world.core)
        version = snaps.get('bbs.state')[0]
        self.world.bbs.status = dict(STATUS, ts=99.0)
        snaps.mark_dirty('bbs.state')
        tasker_round(self.world.core)
        self.assertEqual(snaps.get('bbs.state')[0], version)
        self.world.bbs.status = dict(STATUS, new=5)
        snaps.mark_dirty('bbs.state')
        tasker_round(self.world.core)
        self.assertEqual((snaps.get('bbs.state')[0], self.state()['new']), (version + 1, 5))

    def test_off(self):
        self.world.core.get_bbs = lambda: None
        tasker_round(self.world.core)
        self.assertEqual(self.state(), {'on': False})

    def run_action(self, action, call):
        self.admin.call('bbs.action', action=action, call=call)
        tasker_round(self.world.core)
        tasker_round(self.world.core)
        return [f for k, f in self.rec if k == 'job_done'][-1]

    def test_actions(self):
        self.assertEqual(self.run_action('block', 'md2bbs')['ok'], True)
        self.assertEqual(self.run_action('unblock', 'MD9BBS')['error'], 'refused')
        self.assertEqual(self.world.bbs.done, [('block', 'MD2BBS'), ('unblock', 'MD9BBS')])
        self.assertIn(('bbs_changed', {'what': 'status'}), self.rec)

    def test_action_limits(self):
        fnc = COMMANDS['bbs.action'].fnc
        for args in ({'action': 'delete', 'call': 'MD2BBS'}, {'action': 'now', 'call': 'MD2BBS'},
                     {'action': 'block', 'call': ' '}, {'action': 'block', 'call': 'MD2BBS-1234'}):
            with self.subTest(args), self.assertRaises(ValueError):
                fnc(self.world.core, **args)
        self.assertEqual(self.world.bbs.done, [])

    def test_fwd_partners(self):
        tasker_round(self.world.core)
        self.assertEqual(thaw(self.admin.query('bbs.fwd_partners')),
                         [{'call': 'MD2BBS', 'connect': True}, {'call': 'MD3BBS', 'connect': True},
                          {'call': 'MD4BBS', 'connect': False}])
        self.world.core.get_bbs = lambda: None
        self.world.core.ui_snapshots.mark_dirty('bbs.fwd_partners')
        tasker_round(self.world.core)
        self.assertEqual(thaw(self.admin.query('bbs.fwd_partners')), [])

    def run_start(self, call):
        self.admin.call('bbs.fwd_start', call=call)
        tasker_round(self.world.core)
        tasker_round(self.world.core)
        return [f for k, f in self.rec if k == 'job_done'][-1]

    def test_fwd_start(self):
        self.assertEqual(self.run_start(' md2bbs ')['ok'], True)
        self.assertEqual(self.run_start('MD3BBS')['error'], 'bbs_fwd_start_connected')
        self.assertEqual(self.world.bbs.done, [('now', 'MD2BBS'), ('now', 'MD3BBS')])
        self.assertIn(('bbs_changed', {'what': 'status'}), self.rec)
        for call in ('', 'MD2BBS-12345'):
            with self.subTest(call), self.assertRaises(ValueError):
                COMMANDS['bbs.fwd_start'].fnc(self.world.core, call=call)

    def test_operator_may_not(self):
        operator = LocalClient(self.world.core, role='operator')
        with self.assertRaises(QueryRefused):
            operator.query('bbs.state')
        with self.assertRaises(CommandRefused):
            operator.call('bbs.action', action='now', call='MD2BBS')


class TestQueueWindow(unittest.TestCase):
    """ Fern-GUI S2 order 6: what the forward queue window reads and does """

    def setUp(self):
        self.bbs = mock.MagicMock()
        self.bbs.get_fwdPort_vars.return_value = {1: {'block_timer': 1.5, 'block_byte_c': 2048,
                                                      'block_fwd_tasks': ['x', 'y']}}
        self.bbs.get_bbsQ_vars.return_value = {'MD4BBS': {
            'bbs_fwd_q': {'B1': {'bid': 'B1', 'typ': 'P', 'msg_size': 10, 'bytes_to_send': 5, 'flag': 'F'},
                          'B2': {'bid': 'B2', 'typ': 'B', 'flag': 'S='},
                          'B3': {'bid': 'B3', 'flag': 'S+'}},
            'bbs_fwd_done_c': 3, 'bbs_fwd_next_q': ['B1'], 'bbs_fwd_statistic': {'mail_pn_rx': 4, 'bad': 'x'},
            'bbs_fwd_byte_c': 100, 'bbs_fwd_error_c': 2, 'bbs_fwd_timeout': 9.5}}
        self.bbs.get_fwdCfg.return_value = {'port_id': 1}
        self.bbs.get_status_snapshot.return_value = {}
        self.bbs.get_fwd_partner_calls.return_value = []
        self.bbs.sevenplus_inbox.return_value.files.return_value = []
        self.bbs.sevenplus_inbox.return_value.pending.return_value = []
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.get_bbs = lambda: self.bbs
        tasker_round(self.core)
        self.admin = LocalClient(self.core)

    def cmd(self, name, **args):
        return COMMANDS[name].fnc(self.core, **dict({k: v[1] for k, v in COMMANDS[name].args.items()
                                                      if isinstance(v, tuple)}, **args))

    def test_state(self):
        state = thaw(self.admin.query('bbs.fwd_q_state'))
        self.assertEqual(state['ports'], {1: {'block_timer': 1.5, 'block_byte_c': 2048, 'block_tasks': 2}})
        self.assertEqual(state['partners'], {'MD4BBS': 1})          # TW-P147-3: the port, the rest apart
        got = thaw(self.admin.query('bbs.fwd_q_partner', call='MD4BBS', view='counters'))
        self.assertEqual(got['partner'], {
            'port_id': 1, 'byte_c': 100, 'error_c': 2, 'timeout': 9.5,
            'queue_n': 2, 'queue_bytes': 5, 'done': 4, 'next_n': 1,
            'statistic': {'mail_pn_rx': 4, 'bad': 0}, 'info': {}})       # PRIO 101 c: no values from a fake
        page = thaw(self.admin.query('bbs.fwd_q_partner', call='MD4BBS'))
        self.assertEqual(page['rows'], [['B1', 'P', 10, 5], ['B2', 'B', 0, 0]])

    def test_queue_load_and_table(self):
        self.assertEqual(thaw(self.admin.query('bbs.fwd_queue'))['ts'], 0)        # never loaded
        self.bbs.get_active_fwd_q_tab.return_value = [(7, 'BID7', None, 'MD1BBS', 'MD3ABC', '', 'MD4BBS', 'P',
                                                       'Test', 100, 'F', None)]
        self.cmd('bbs.fwd_queue_load', active_only=False)
        self.bbs.get_active_fwd_q_tab.assert_called_once_with(active_only=False)
        self.assertEqual(thaw(self.admin.query('bbs.fwd_queue'))['ts'], 0)        # taken over in the core round
        tasker_round(self.core)
        tasker_round(self.core)
        table = thaw(self.admin.query('bbs.fwd_queue'))
        self.assertEqual((table['active_only'], bool(table['ts'])), (False, True))
        self.assertEqual(table['rows'], [['7', 'BID7', '', 'MD1BBS', 'MD3ABC', '', 'MD4BBS', 'P', 'Test', '100',
                                          'F', '']])
        with mock.patch.object(port, 'QUEUE_ROWS_MAX', 2):
            self.bbs.get_active_fwd_q_tab.return_value = [(n,) for n in range(5)]
            self.cmd('bbs.fwd_queue_load')
        tasker_round(self.core)
        tasker_round(self.core)
        self.assertEqual(thaw(self.admin.query('bbs.fwd_queue'))['rows'], [['3'], ['4']])     # the newest

    def test_delete(self):
        self.cmd('bbs.fwd_q_delete', fwd_ids=['B1-MD4BBS'], calls=['md4bbs', 'MD4BBS'])
        self.bbs.del_fwd_q_by_FWD_ID.assert_called_once_with(['B1-MD4BBS'])
        self.bbs.del_bbs_fwdQ.assert_not_called()                      # memory: in the core round
        tasker_round(self.core)
        self.bbs.del_bbs_fwdQ.assert_called_once_with('MD4BBS')
        for args in ({'fwd_ids': []}, {'fwd_ids': ['x'] * (port.FWD_IDS_MAX + 1)}, {'fwd_ids': [7]},
                     {'fwd_ids': ['x' * 65]}, {'fwd_ids': ['x'], 'calls': ['']},
                     {'fwd_ids': ['x'], 'calls': ['MD2BBS'] * 51}):
            with self.subTest(args), self.assertRaises(ValueError):
                self.cmd('bbs.fwd_q_delete', **args)
        self.assertEqual(self.bbs.del_fwd_q_by_FWD_ID.call_count, 1)

    def test_delete_memory_only_in_the_tasker_thread(self):
        """ KOORDINATION>BBS-102: the slow job deletes in the DB (worker); the partners' memory queue, which the
            BBS tasker reads in the core round, is cleared only there - never from the worker thread """
        import time
        threads = {}
        self.bbs.del_fwd_q_by_FWD_ID.side_effect = lambda ids: threads.setdefault('db', threading.current_thread())
        self.bbs.del_bbs_fwdQ.side_effect = lambda call: threads.setdefault('mem', threading.current_thread())
        self.core.ui_tasker_thread = threading.current_thread()
        self.assertTrue(self.admin.call('bbs.fwd_q_delete', fwd_ids=['B1-MD4BBS'], calls=['MD4BBS']))
        deadline = time.monotonic() + 5
        while 'db' not in threads and time.monotonic() < deadline:     # the worker runs meanwhile
            tasker_round(self.core)                                      # ... and so does the core round
            time.sleep(0.01)
        for _ in range(3):
            tasker_round(self.core)
        self.assertIsNot(threads['db'], threading.current_thread())
        self.assertIs(threads['mem'], threading.current_thread())

    def test_core_round_refused_is_reported(self):
        """ KOORDINATION>BBS-103: the fast queue full -> the DB part is done, the memory part not: job_done tells
            it (JobFailed) instead of saying nothing """
        fnc = COMMANDS['bbs.fwd_q_delete'].fnc
        with mock.patch.object(self.core.ui_jobs, 'submit', return_value=0):
            with self.assertRaises(JobFailed) as ctx:
                fnc(self.core, fwd_ids=['B1-MD4BBS'], calls=['MD4BBS'])
            self.assertIn('not cleared', str(ctx.exception))
            self.bbs.del_fwd_q_by_FWD_ID.assert_called_once_with(['B1-MD4BBS'])
            with self.assertRaises(JobFailed) as ctx:
                COMMANDS['bbs.fwd_queue_load'].fnc(self.core, active_only=True)
            self.assertIn('load again', str(ctx.exception))
        self.bbs.del_bbs_fwdQ.assert_not_called()

    def test_two_deletes_of_the_same_partner_both_queued(self):
        fnc = COMMANDS['bbs.fwd_q_delete'].fnc
        fnc(self.core, fwd_ids=['B1-MD4BBS'], calls=['MD4BBS'])
        fnc(self.core, fwd_ids=['B2-MD4BBS'], calls=['MD4BBS'])      # same job name would be refused
        tasker_round(self.core)
        self.assertEqual(self.bbs.del_bbs_fwdQ.call_count, 2)

    def test_queue_snapshot_not_rebuilt_by_status_events(self):
        """ SOLL 2: the big table is frozen again only when a load arrived, not on every bbs_changed """
        built = []
        fnc = QUERIES['bbs.fwd_queue'].fnc
        with mock.patch.object(QUERIES['bbs.fwd_queue'], 'fnc', lambda core: built.append(1) or fnc(core)):
            self.core.ui_events.publish('bbs_changed', what='status')
            tasker_round(self.core)
            self.assertEqual(built, [])
            self.cmd('bbs.fwd_queue_load')
            tasker_round(self.core)
            tasker_round(self.core)
            self.assertEqual(built, [1])
        self.assertIsNotNone(getattr(self.core, port.QUEUE_ATTR))

    def test_resets(self):
        self.cmd('bbs.timeout_reset', call='md4bbs')
        self.bbs.reset_bbs_timeout_fnc.assert_called_once_with('MD4BBS')
        with self.assertRaisesRegex(JobFailed, 'unknown partner'):
            self.cmd('bbs.timeout_reset', call='MD9BBS')
        self.cmd('bbs.port_block_reset', port_id=1)
        self.bbs.reset_port_block_fnc.assert_called_once_with(1)
        with self.assertRaisesRegex(JobFailed, 'no forward port'):
            self.cmd('bbs.port_block_reset', port_id=5)
        self.cmd('bbs.statistic_reset')
        self.bbs.reset_bbs_statistic.assert_called_once_with()

    def test_off(self):
        self.core.get_bbs = lambda: None
        self.assertEqual(QUERIES['bbs.fwd_q_state'].fnc(self.core), {'ports': {}, 'partners': {}})
        for name, args in (('bbs.fwd_queue_load', {}), ('bbs.fwd_q_delete', {'fwd_ids': ['x']}),
                           ('bbs.timeout_reset', {'call': 'MD4BBS'}), ('bbs.port_block_reset', {'port_id': 1}),
                           ('bbs.statistic_reset', {})):
            with self.subTest(name), self.assertRaisesRegex(JobFailed, port.OFF):
                self.cmd(name, **args)


class TestBbsOff(unittest.TestCase):
    def test_off(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.get_bbs = lambda: None
        tasker_round(core)
        client = LocalClient(core, role='operator')
        self.assertEqual((thaw(client.query('bbs.attach_files')), thaw(client.query('bbs.attach_pending'))), ([], []))
        for name, args in (('bbs.attach_get', {'name': 'a'}), ('bbs.attach_folder', {})):
            with self.subTest(name), self.assertRaisesRegex(JobFailed, port.OFF):
                client.query(name, **args)
        del core.get_bbs                                    # a core without BBS (fakes of other areas)
        self.assertEqual(QUERIES['bbs.attach_files'].fnc(core), [])
        with self.assertRaisesRegex(JobFailed, port.OFF):
            COMMANDS['bbs.attach_send'].fnc(core, from_call='MD1ABC', to_call='MD2XYZ', paths=['x'], to_bbs='',
                                            zip=True, prefix='', home_bbs='')


if __name__ == '__main__':
    unittest.main()
