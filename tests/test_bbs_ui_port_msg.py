"""Fern-GUI S2 order 6: the compose window's part of the BBS facade (bbs/bbs_ui_port_msg.py).

Checks: the area contract; bbs.compose_cfg; bbs.msg_save encodes, saves new or the own draft again (never a mid
that is no own draft of the outbox, the DB asked for flag E only), queues with send; since R55 (KOORDINATION>BBS-114)
a slow query: the answer is job_done.result {mid, sent, error}, 'not queued' with the draft's mid, failures without
result; limits; bbs.template_save through BbsCenterWrite, the same way since BBS-115; operator, local only, slow.
Fake core, no Tk, no DB. Inventions only (MD<n>xxx).
"""
import unittest
from unittest import mock

from bbs import bbs_ui_port_msg as port
from core.ui_port import COMMANDS, QUERIES, NetSession, QueryRefused
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from bbs_facade_world import FacadeWorld
from ui_port_area_check import AreaContract

NAMES = ('bbs.compose_cfg', 'bbs.msg_save', 'bbs.template_save')
MSG = {'sender': 'MD1USR', 'sender_bbs': 'MD1BBS.#HH.DEU.EU', 'receiver': 'MD2ABC',
       'recipient_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': 'Wochenrunde', 'cc_add': '', 'message_type': 'P',
       'encoding': 'CP437', 'text': 'Grüße\r73'}


class FakeBbs:
    def __init__(self):
        self.calls = []
        self.drafts = {7: 'E', 8: 'F'}          # mid -> flag in the outbox
        self.queued = True
        self.next_mid = 40

    # the other bbs snapshots of the facade, built in the same tasker round: empty
    def sevenplus_inbox(self):
        from types import SimpleNamespace
        return SimpleNamespace(files=lambda: [], pending=lambda: [])

    def get_status_snapshot(self):
        return {}

    def get_fwd_partner_calls(self):
        return []

    def get_fwdPort_vars(self):
        return {}

    def get_bbsQ_vars(self):
        return {}

    def get_pms_cfg(self):
        return {'user': 'MD1BBS', 'regio': '#HH.DEU.EU', 'home_bbs': ['MD3BBS.#NI.DEU.EU'], 'pn_pw': 'x'}

    def get_sv_msg_fm_BID(self, mid):
        return {'mid': mid, 'flag': self.drafts[mid]} if mid in self.drafts else {}

    def new_msg(self, struc):
        self.calls.append(('new', dict(struc)))
        self.next_mid += 1
        return self.next_mid

    def update_msg(self, struc, flags=None):
        self.calls.append(('update', dict(struc, flags=flags)))
        return True

    def add_local_msg_to_fwd_by_id(self, mid, fwd_bbs_call=''):
        self.calls.append(('queue', mid, fwd_bbs_call))
        return self.queued


class World(FacadeWorld):
    def __init__(self, test, bbs=None):
        super().__init__(test, bbs or FakeBbs(), role='operator')
        self.seen = []
        sub = self.client.subscribe(lambda kind, fields: self.seen.append((kind, dict(fields))),
                                    kinds={'job_done', 'bbs_msg_saved'})
        self.drain = sub.drain

    def call(self, name, **args):
        job = self.client.call(name, **args)
        assert job, name
        self.pump()
        self.drain()
        return job

    def save(self, name='bbs.msg_save', **args):
        """ bbs.msg_save / bbs.template_save, slow queries: the job id (the answer in self.seen) """
        job = self.client.query(name, **args)
        assert isinstance(job, int) and job > 0, job
        self.pump()
        self.drain()
        return job


class TestBbsUiPortMsgContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port_msg'
    AREA = 'bbs'
    # mid 7: an own draft saved again - bbs.msg_save writes, the round trip contract asks twice (same answer)
    SAMPLE_ARGS = {'msg': MSG, 'mid': 7, 'send': False, 'home_bbs': '', 'call': 'MD1ABC',
                   'row': {'from_call': 'MD1USR', 'to_call': 'MD2ABC', 'typ': 'P', 'subject': 's', 'msg': 't'}}

    def make_core(self):
        core = World(self).core
        del core.ui_jobs._ensure_worker         # the real worker: the slow saves end with their job_done
        writer = mock.Mock()                    # template 7 saved again: the same answer each time (round trip)
        writer.save_template.return_value = (True, 7)
        patch = mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer)
        patch.start()
        self.addCleanup(patch.stop)
        return core


class TestRegistered(unittest.TestCase):
    def test_roles_local_only_slow(self):
        for name in NAMES:
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertEqual((entry.role, entry.local_only), ('operator', True), name)
        self.assertTrue(QUERIES['bbs.msg_save'].slow)
        self.assertTrue(QUERIES['bbs.template_save'].slow)
        self.assertNotIn('bbs.msg_save', COMMANDS)
        self.assertNotIn('bbs.template_save', COMMANDS)

    def test_in_the_area_list(self):
        from core.ui_port import areas
        self.assertIn('bbs.bbs_ui_port_msg', areas.AREA_MODULES)

    def test_not_from_the_network(self):
        net = NetSession(World(self).core, 'admin')
        for name in NAMES:
            with self.subTest(name), self.assertRaises(QueryRefused):
                net.query(name, msg=MSG, row={})


class TestComposeCfg(unittest.TestCase):
    def test_cfg_only_these_fields(self):
        world = World(self)
        self.assertEqual(thaw(world.client.query('bbs.compose_cfg')),
                         {'user': 'MD1BBS', 'regio': '#HH.DEU.EU', 'home_bbs': ['MD3BBS.#NI.DEU.EU'],
                          'attach_on': True, 'attach_types': ['P']})             # R69: bulletin files off

    def test_off(self):
        world = World(self)
        world.bbs = None
        self.assertEqual(thaw(world.client.query('bbs.compose_cfg')),
                         {'user': '', 'regio': '', 'home_bbs': [], 'attach_on': False, 'attach_types': []})


class TestMsgSave(unittest.TestCase):
    def setUp(self):
        self.world = World(self)
        self.bbs = self.world.bbs

    def done(self, job):
        [got] = [f for k, f in self.world.seen if k == 'job_done' and f['id'] == job]
        return got

    def test_new_message_encoded_and_the_mid_in_the_result(self):
        job = self.world.save(msg=MSG)
        [(what, struc)] = self.bbs.calls
        self.assertEqual(what, 'new')
        self.assertEqual(struc['msg'], 'Grüße\r73'.encode('cp437'))
        self.assertEqual((struc['receiver'], struc['recipient_bbs'], struc['message_type'], struc['subject']),
                         ('MD2ABC', 'MD2BBS.#BY.DEU.EU', 'P', 'Wochenrunde'))
        self.assertNotIn('text', struc)
        got = self.done(job)
        self.assertEqual((got['ok'], got['error'], thaw(got['result'])), (True, '', {'mid': 41, 'sent': False,
                                                                                      'error': ''}))
        self.assertIn(('bbs_msg_saved', {'mid': 41, 'sent': False}), self.world.seen)   # for other windows

    def test_own_draft_saved_again_flag_e_only_any_other_mid_new(self):
        jobs = [self.world.save(msg=MSG, mid=7), self.world.save(msg=MSG, mid=8),  # 8: in the forward (flag F)
                self.world.save(msg=MSG, mid=99)]           # a received mail's mid (answer): not in the outbox
        self.assertEqual([(c[0], c[1].get('mid'), c[1].get('flags')) for c in self.bbs.calls],
                         [('update', 7, ('E',)), ('new', '', None), ('new', '', None)])
        self.assertEqual([thaw(self.done(j)['result'])['mid'] for j in jobs], [7, 41, 42])

    def test_send_queues_auto_and_home_bbs(self):
        one = self.world.save(msg=MSG, send=True)
        two = self.world.save(msg=MSG, mid=7, send=True, home_bbs='MD3BBS.#NI.DEU.EU')
        self.assertEqual([c for c in self.bbs.calls if c[0] == 'queue'], [('queue', 41, ''), ('queue', 7, 'MD3BBS')])
        self.assertEqual([thaw(self.done(j)['result']) for j in (one, two)],
                         [{'mid': 41, 'sent': True, 'error': ''}, {'mid': 7, 'sent': True, 'error': ''}])
        self.assertEqual([(f['mid'], f['sent']) for k, f in self.world.seen if k == 'bbs_msg_saved'],
                         [(41, False), (41, True), (7, False), (7, True)])

    def test_not_queued_keeps_the_draft_mid(self):
        self.bbs.queued = False
        got = self.done(self.world.save(msg=MSG, send=True))
        self.assertEqual((got['ok'], thaw(got['result'])), (True, {'mid': 41, 'sent': False, 'error': 'not queued'}))
        self.assertEqual([f for k, f in self.world.seen if k == 'bbs_msg_saved'], [{'mid': 41, 'sent': False}])

    def test_failures_without_result(self):
        self.bbs.new_msg = lambda struc: 0
        got = self.done(self.world.save(msg=MSG, send=True))
        self.assertEqual((got['ok'], got['error'], got['result']), (False, 'not saved', None))
        self.bbs.update_msg = lambda struc, flags=None: False      # the draft went to the forward in between
        got = self.done(self.world.save(msg=MSG, mid=7))
        self.assertEqual((got['ok'], got['error'], got['result']), (False, 'not saved', None))
        got = self.done(self.world.save(msg=dict(MSG, subject='x' * 201)))
        self.assertEqual((got['ok'], got['error'], got['result']), (False, 'subject: at most 200 characters', None))
        self.assertEqual([k for k, _f in self.world.seen], ['job_done'] * 3)

    def test_refused_at_once(self):
        with self.assertRaises(QueryRefused):
            self.world.client.query('bbs.msg_save', msg='text')
        self.assertEqual(self.bbs.calls, [])

    def test_limits(self):
        fnc = QUERIES['bbs.msg_save'].fnc
        core = self.world.core
        for msg, args in (({'password': 'x'}, {}), ({'subject': 7}, {}), ({'subject': 'x' * 201}, {}),
                          ({'text': 'x' * (port.TEXT_MAX + 1)}, {}), ({'message_type': 'X'}, {}),
                          ({'encoding': 'nonsense-8'}, {}), ({}, {'mid': -1}), ({}, {'home_bbs': 'x' * 61})):
            with self.subTest(msg=msg, args=args), self.assertRaises(JobFailed):
                fnc(core, **dict({'msg': dict(MSG, **msg), 'mid': 0, 'send': False, 'home_bbs': ''}, **args))
        with self.assertRaisesRegex(JobFailed, 'unknown home BBS'):
            fnc(core, msg=MSG, mid=0, send=True, home_bbs='MD9BBS.#XX.DEU.EU')
        self.assertEqual(self.bbs.calls, [])

    def test_off(self):
        self.world.bbs = None
        with self.assertRaisesRegex(JobFailed, port.OFF):
            QUERIES['bbs.msg_save'].fnc(self.world.core, msg=MSG, mid=0, send=False, home_bbs='')


class TestTemplateSave(unittest.TestCase):
    """ KOORDINATION>BBS-115: a slow query with the result form of msg_save """
    ROW = {'from_call': 'MD1USR', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS', 'typ': 'P', 'subject': 's', 'msg': 't'}

    def setUp(self):
        self.world = World(self)
        self.writer = mock.Mock()
        patch = mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=self.writer)
        self.cls = patch.start()
        self.addCleanup(patch.stop)

    def done(self, job):
        [got] = [f for k, f in self.world.seen if k == 'job_done' and f['id'] == job]
        return got

    def test_through_the_writer_mid_in_the_result(self):
        self.writer.save_template.return_value = (True, 9)
        got = self.done(self.world.save('bbs.template_save', row=self.ROW, mid=9))
        self.assertIs(self.cls.call_args[0][0](), self.world.bbs)
        self.assertEqual(self.writer.save_template.call_args[0][0], dict(self.ROW, mid=9))
        self.assertEqual((got['ok'], got['error'], thaw(got['result'])), (True, '', {'mid': 9, 'sent': False,
                                                                                      'error': ''}))
        self.assertIn(('bbs_msg_saved', {'mid': 9, 'sent': False}), self.world.seen)    # for other windows

    def test_reason_of_the_writer_without_result(self):
        self.writer.save_template.return_value = (False, 'not an own draft or template')
        got = self.done(self.world.save('bbs.template_save', row=self.ROW))
        self.assertEqual((got['ok'], got['error'], got['result']), (False, 'not an own draft or template', None))
        self.assertNotIn('mid', self.writer.save_template.call_args[0][0])
        self.writer.save_template.return_value = (False, '')
        got = self.done(self.world.save('bbs.template_save', row=self.ROW))
        self.assertEqual((got['ok'], got['error']), (False, 'not saved'))
        self.assertEqual([k for k, _f in self.world.seen], ['job_done'] * 2)

    def test_refused_fields_without_result(self):
        got = self.done(self.world.save('bbs.template_save', row=dict(self.ROW, subject='x' * 201)))
        self.assertEqual((got['ok'], got['error'], got['result']), (False, 'subject: at most 200 characters', None))
        self.writer.save_template.assert_not_called()

    def test_limits(self):
        fnc = QUERIES['bbs.template_save'].fnc
        for row, mid in (({'mid': 3}, 0), ({'msg': b'x'}, 0), ({'subject': 'x' * 201}, 0), ({}, -1)):
            with self.subTest(row=row, mid=mid), self.assertRaises(JobFailed):
                fnc(self.world.core, row=dict(self.ROW, **row), mid=mid)
        self.writer.save_template.assert_not_called()

    def test_off(self):
        self.world.bbs = None
        with self.assertRaisesRegex(JobFailed, port.OFF):
            QUERIES['bbs.template_save'].fnc(self.world.core, row=self.ROW, mid=0)


if __name__ == '__main__':
    unittest.main()
