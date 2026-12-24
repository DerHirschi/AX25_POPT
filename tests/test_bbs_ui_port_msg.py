"""Fern-GUI S2 order 6: the compose window's part of the BBS facade (bbs/bbs_ui_port_msg.py).

Checks: the area contract; bbs.compose_cfg; bbs.msg_save encodes, saves new or the own draft again (never a mid
that is no own draft of the outbox), queues with send, answers bbs_msg_saved right before job_done, fails
'not saved' / 'not queued'; limits; bbs.template_save through BbsCenterWrite; operator, local only, slow.
Fake core, no Tk, no DB. Inventions only (MD<n>xxx).
"""
import unittest
from unittest import mock

from bbs import bbs_ui_port_msg as port
from core.ui_port import COMMANDS, QUERIES, CommandRefused, NetSession, QueryRefused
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

    def update_msg(self, struc):
        self.calls.append(('update', dict(struc)))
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


class TestBbsUiPortMsgContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port_msg'
    AREA = 'bbs'
    SAMPLE_ARGS = {'msg': MSG, 'mid': 0, 'send': False, 'home_bbs': '',
                   'row': {'from_call': 'MD1USR', 'to_call': 'MD2ABC', 'typ': 'P', 'subject': 's', 'msg': 't'}}

    def make_core(self):
        return World(self).core


class TestRegistered(unittest.TestCase):
    def test_roles_local_only_slow(self):
        for name in NAMES:
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertEqual((entry.role, entry.local_only), ('operator', True), name)
        self.assertTrue(COMMANDS['bbs.msg_save'].slow)
        self.assertTrue(COMMANDS['bbs.template_save'].slow)

    def test_in_the_area_list(self):
        from core.ui_port import areas
        self.assertIn('bbs.bbs_ui_port_msg', areas.AREA_MODULES)

    def test_not_from_the_network(self):
        net = NetSession(World(self).core, 'admin')
        with self.assertRaises(QueryRefused):
            net.query('bbs.compose_cfg')
        for name in NAMES[1:]:
            with self.subTest(name), self.assertRaises(CommandRefused):
                net.call(name, msg=MSG, row={})


class TestComposeCfg(unittest.TestCase):
    def test_cfg_only_the_three_fields(self):
        world = World(self)
        self.assertEqual(thaw(world.client.query('bbs.compose_cfg')),
                         {'user': 'MD1BBS', 'regio': '#HH.DEU.EU', 'home_bbs': ['MD3BBS.#NI.DEU.EU']})

    def test_off(self):
        world = World(self)
        world.bbs = None
        self.assertEqual(thaw(world.client.query('bbs.compose_cfg')), {'user': '', 'regio': '', 'home_bbs': []})


class TestMsgSave(unittest.TestCase):
    def setUp(self):
        self.world = World(self)
        self.bbs = self.world.bbs

    def done(self, job):
        return [f for k, f in self.world.seen if k == 'job_done' and f['id'] == job][-1]

    def test_new_message_encoded_and_answered_before_job_done(self):
        job = self.world.call('bbs.msg_save', msg=MSG)
        [(what, struc)] = self.bbs.calls
        self.assertEqual(what, 'new')
        self.assertEqual(struc['msg'], 'Grüße\r73'.encode('cp437'))
        self.assertEqual((struc['receiver'], struc['recipient_bbs'], struc['message_type'], struc['subject']),
                         ('MD2ABC', 'MD2BBS.#BY.DEU.EU', 'P', 'Wochenrunde'))
        self.assertNotIn('text', struc)
        self.assertEqual([k for k, _f in self.world.seen], ['bbs_msg_saved', 'job_done'])
        self.assertEqual(self.world.seen[0][1], {'mid': 41, 'sent': False})
        self.assertTrue(self.done(job)['ok'])

    def test_own_draft_saved_again_any_other_mid_new(self):
        self.world.call('bbs.msg_save', msg=MSG, mid=7)
        self.world.call('bbs.msg_save', msg=MSG, mid=8)        # in the forward already (flag F)
        self.world.call('bbs.msg_save', msg=MSG, mid=99)       # a received mail's mid (answer): not in the outbox
        self.assertEqual([(c[0], c[1].get('mid')) for c in self.bbs.calls],
                         [('update', 7), ('new', ''), ('new', '')])
        self.assertEqual([f['mid'] for k, f in self.world.seen if k == 'bbs_msg_saved'], [7, 41, 42])

    def test_send_queues_auto_and_home_bbs(self):
        self.world.call('bbs.msg_save', msg=MSG, send=True)
        self.world.call('bbs.msg_save', msg=MSG, mid=7, send=True, home_bbs='MD3BBS.#NI.DEU.EU')
        self.assertEqual([c for c in self.bbs.calls if c[0] == 'queue'], [('queue', 41, ''), ('queue', 7, 'MD3BBS')])
        self.assertEqual([(f['mid'], f['sent']) for k, f in self.world.seen if k == 'bbs_msg_saved'],
                         [(41, False), (41, True), (7, False), (7, True)])

    def test_not_queued_keeps_the_draft(self):
        self.bbs.queued = False
        job = self.world.call('bbs.msg_save', msg=MSG, send=True)
        self.assertEqual((self.done(job)['ok'], self.done(job)['error']), (False, 'not queued'))
        self.assertEqual([k for k, _f in self.world.seen], ['bbs_msg_saved', 'job_done'])
        self.assertEqual(self.world.seen[0][1], {'mid': 41, 'sent': False})

    def test_not_saved(self):
        self.bbs.new_msg = lambda struc: 0
        job = self.world.call('bbs.msg_save', msg=MSG, send=True)
        self.assertEqual(self.done(job)['error'], 'not saved')
        self.assertEqual([k for k, _f in self.world.seen], ['job_done'])

    def test_limits(self):
        fnc = COMMANDS['bbs.msg_save'].fnc
        core = self.world.core
        for msg, args in (({'password': 'x'}, {}), ({'subject': 7}, {}), ({'subject': 'x' * 201}, {}),
                          ({'text': 'x' * (port.TEXT_MAX + 1)}, {}), ({'message_type': 'X'}, {}),
                          ({'encoding': 'nonsense-8'}, {}), ({}, {'mid': -1}), ({}, {'home_bbs': 'x' * 61})):
            with self.subTest(msg=msg, args=args), self.assertRaises(ValueError):
                fnc(core, **dict({'msg': dict(MSG, **msg), 'mid': 0, 'send': False, 'home_bbs': ''}, **args))
        with self.assertRaisesRegex(JobFailed, 'unknown home BBS'):
            fnc(core, msg=MSG, mid=0, send=True, home_bbs='MD9BBS.#XX.DEU.EU')
        self.assertEqual(self.bbs.calls, [])

    def test_off(self):
        self.world.bbs = None
        with self.assertRaisesRegex(JobFailed, port.OFF):
            COMMANDS['bbs.msg_save'].fnc(self.world.core, msg=MSG, mid=0, send=False, home_bbs='')


class TestTemplateSave(unittest.TestCase):
    ROW = {'from_call': 'MD1USR', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS', 'typ': 'P', 'subject': 's', 'msg': 't'}

    def test_through_the_writer(self):
        world = World(self)
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer) as cls:
            world.call('bbs.template_save', row=self.ROW, mid=9)
        self.assertIs(cls.call_args[0][0](), world.bbs)
        self.assertEqual(writer.save_template.call_args[0][0], dict(self.ROW, mid=9))
        self.assertEqual([(k, f.get('mid')) for k, f in world.seen], [('bbs_msg_saved', 9), ('job_done', None)])

    def test_reason_of_the_writer(self):
        world = World(self)
        writer = mock.Mock()
        writer.save_template.return_value = (False, 'no receiver')
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer):
            job = world.call('bbs.template_save', row=self.ROW)
        self.assertEqual([(f['id'], f['error']) for k, f in world.seen], [(job, 'no receiver')])
        self.assertNotIn('mid', writer.save_template.call_args[0][0])

    def test_limits(self):
        fnc = COMMANDS['bbs.template_save'].fnc
        for row in ({'mid': 3}, {'msg': b'x'}, {'subject': 'x' * 201}):
            with self.subTest(row), self.assertRaises(ValueError):
                fnc(World(self).core, row=row, mid=0)


if __name__ == '__main__':
    unittest.main()
