"""PRIO 88, KOORDINATION>BBS-159 (R69): 7PLUS attachments also as bulletins.

Spec: doc/protokolle/bbs_forward.md 3.9 / 3.10 / 3.11. Checks: a bulletin with a file goes out as one bulletin per
part (own BID each, by its distributor, no home BBS); its limits (size, parts) are smaller than for a PN and set
by the sysop (pms_cfg, kept in range); a day limit per sender (over a restart; 0 = none); the facade command takes
typ; incoming parts of a bulletin are collected like a PN (receiver = topic), the limits per sender hold.
Calls invented (MD<n>xxx).
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_7plus_rx as rx
from bbs import bbs_attach as attach
from bbs.bbs_center_write import BbsCenterWrite
from fnc import sevenplus

SMALL = bytes((i * 11 + 1) % 256 for i in range(12000))     # 2 parts, 12 kB
ROW = dict(from_call='MD1ABC', to_call='HAMNET', to_bbs='DEU', typ='B', zip=False)


def fake_bbs(cfg=None):
    bbs = mock.MagicMock()
    # R69 BBS-168: bulletin files are off from the factory - the tests of the limits switch them on
    bbs.get_pms_cfg.return_value = dict({'user': 'MD1BBS', 'regio': '#BLN.DEU.EU', 'attach_bl': True}, **(cfg or {}))
    mids = iter(range(100, 300))
    bbs.new_msg.side_effect = lambda struc: next(mids)
    bbs.add_local_msg_to_fwd_by_id.side_effect = lambda *a: True
    return bbs


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch('cfg.constant.CFG_bbs_data_path', self.tmp + '/')
        p.start()
        self.addCleanup(p.stop)

    def send(self, bbs, **row):
        return BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC']).send_7plus(dict(ROW, **row))


class Send(Base):
    def test_bulletin_parts_go_by_the_distributor(self):
        bbs = fake_bbs()
        key, mids = self.send(bbs, name='a.bin', data=SMALL, home_bbs='MD5BBS')
        self.assertEqual((key, mids), (attach.OK, [100, 101]))
        strucs = [c.args[0] for c in bbs.new_msg.call_args_list]
        self.assertEqual({(s['message_type'], s['receiver'], s['recipient_bbs']) for s in strucs},
                         {('B', 'HAMNET', 'DEU')})
        for call in bbs.add_local_msg_to_fwd_by_id.call_args_list:
            self.assertEqual(call.args, (call.args[0],))         # no home BBS for a bulletin
        self.assertEqual(sevenplus.decode_mails([s['msg'] for s in strucs])[0].data, SMALL)

    def test_limits_smaller_than_pn_and_set_by_the_sysop(self):
        big = bytes((i * 7) % 251 for i in range(100 * 1024))
        self.assertEqual(self.send(fake_bbs(), name='a.bin', data=big), (attach.BL_TOO_BIG, []))
        self.assertEqual(self.send(fake_bbs({'attach_bl_max_kb': 200, 'attach_bl_max_parts': 20}),
                                   name='a.bin', data=big)[0], attach.OK)
        self.assertEqual(self.send(fake_bbs({'attach_bl_max_parts': 1}), name='a.bin', data=SMALL),
                         (attach.BL_TOO_BIG, []))
        self.assertEqual(self.send(fake_bbs({'attach_bl_max_kb': 'x', 'attach_bl_max_parts': True}),
                                   name='a.bin', data=SMALL)[0], attach.OK)                  # bad value: default
        bbs = fake_bbs()
        self.assertEqual(BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC']).send_7plus(
            dict(ROW, typ='P', to_call='MD2XYZ', name='a.bin', data=big))[0], attach.OK)   # a PN: 512 kB

    def test_range_of_the_settings(self):
        self.assertEqual(attach.bl_limit({'attach_bl_max_kb': 10 ** 6}, 'attach_bl_max_kb'), 512)
        self.assertEqual(attach.bl_limit({'attach_bl_max_parts': -3}, 'attach_bl_max_parts'), 1)
        self.assertEqual(attach.bl_limit({'attach_bl': True}, 'attach_bl_day_max'), 3)
        self.assertEqual(attach.bl_limit({}, 'attach_bl_day_max'), 0)          # R69 BBS-168: off from the factory

    def test_day_limit_per_sender_over_a_restart(self):
        bbs = fake_bbs()
        for _ in range(3):
            self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.OK)
        self.assertEqual(self.send(bbs, name='a.bin', data=SMALL), (attach.BL_DAY, []))
        self.assertEqual(self.send(fake_bbs(), name='a.bin', data=SMALL), (attach.BL_DAY, []))   # new BBS object
        self.assertEqual(BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC', 'MD1SYS']).send_7plus(
            dict(ROW, from_call='MD1SYS', name='a.bin', data=SMALL))[0], attach.OK)           # another sender
        self.assertEqual(BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC']).send_7plus(
            dict(ROW, typ='P', to_call='MD2XYZ', name='a.bin', data=SMALL))[0], attach.OK)    # PN not counted

    def test_day_limit_zero_no_bulletin_files(self):
        self.assertEqual(self.send(fake_bbs({'attach_bl_day_max': 0}), name='a.bin', data=SMALL),
                         (attach.BL_DAY, []))

    def test_refused_request_does_not_count(self):
        bbs = fake_bbs({'attach_bl_max_parts': 1})
        for _ in range(5):
            self.send(bbs, name='a.bin', data=SMALL)
        self.assertEqual(attach.bl_day_count(bbs).used('MD1ABC'), 0)


class Facade(Base):
    def test_command_takes_typ(self):
        from bbs import bbs_ui_port as port
        from core.ui_port.commands import COMMANDS
        self.assertEqual(COMMANDS['bbs.attach_send'].args['typ'], (str, 'P'))
        path = os.path.join(self.tmp, 'a.bin')
        with open(path, 'wb') as f:
            f.write(SMALL)
        bbs = fake_bbs()
        core = mock.Mock(get_bbs=lambda: bbs)
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite._calls', return_value=['MD1ABC']):
            self.assertIsNone(port._attach_send(core, 'MD1ABC', 'HAMNET', [path], 'DEU', False, '', '', 'B'))
        self.assertEqual(bbs.new_msg.call_args.args[0]['message_type'], 'B')
        with self.assertRaises(ValueError):
            port._attach_send(core, 'MD1ABC', 'HAMNET', [path], 'DEU', False, '', '', 'T')


class Receive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, 'files')
        self.box = rx.SevenPlusInbox(self.root, lambda: ['MD1ABC'], unzip_on=lambda: False,
                                     clock=lambda: 1_800_000_000.0, worker=False)

    def mail(self, body, bid, sender='MD2XYZ', topic='HAMNET', **kw):
        return dict(message_type='B', sender=sender, receiver=topic, bid_mid=bid, msg=body, **kw)

    def test_bulletin_parts_collected_receiver_is_the_topic(self):
        for n, body in enumerate(sevenplus.encode(SMALL, 'map.bin'), 1):
            self.assertTrue(self.box.offer(self.mail(body, f'{n}_B')))
        self.box.process()
        [entry] = self.box.files()
        self.assertEqual((entry['name'], entry['sender'], entry['receiver']), ('map.bin', 'MD2XYZ', 'HAMNET'))
        with open(os.path.join(self.root, 'map.bin'), 'rb') as f:
            self.assertEqual(f.read(), SMALL)

    def test_held_or_without_topic_not_taken(self):
        body = sevenplus.encode(SMALL, 'map.bin')[0]
        self.assertFalse(self.box.offer(self.mail(body, '1_B', hold=True)))
        self.assertFalse(self.box.offer(self.mail(body, '1_B', topic='  ')))

    def test_limits_per_sender_hold_for_bulletins(self):
        with mock.patch.object(rx, 'MAX_GROUPS_PER_SENDER', 1):
            self.box.offer(self.mail(sevenplus.encode(SMALL, 'a.bin')[0], '1_B'))
            self.box.offer(self.mail(sevenplus.encode(SMALL[::-1], 'b.bin')[0], '2_B'))
            with self.assertLogs('BBS', 'INFO'):
                self.box.process()
        self.assertEqual(len(self.box.pending()), 1)



def one_part(n, name=None):
    """ a small file of one part (each its own name and content) """
    return sevenplus.encode(bytes((n * 31 + i) % 256 for i in range(600)), name or f'f{n}.bin')[0]


class Share(unittest.TestCase):
    """ SECURITY>KOORDINATION-417 (R69): bulletin files from the whole network have a share of their own - spool,
        folder, files a day, repairs - so a flood of them never stops the PN files to this station """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, 'files')
        self.box = rx.SevenPlusInbox(self.root, lambda: ['MD1ABC'], unzip_on=lambda: False,
                                     clock=lambda: 1_800_000_000.0, worker=False)
        p = mock.patch.object(rx, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def bulletin(self, n):
        self.box.offer(dict(message_type='B', sender=f'MD{n % 9}X{n:02d}', receiver='HAMNET', bid_mid=f'{n}_B',
                            msg=one_part(n)))

    def pn(self, n):
        self.box.offer(dict(message_type='P', sender='MD2XYZ', receiver='MD1ABC', bid_mid=f'{n}_P',
                            msg=one_part(n, f'pn{n}.bin')))

    def names(self):
        return sorted(e['name'] for e in self.box.files())

    def test_flood_of_bulletin_files_leaves_room_for_pn(self):
        with mock.patch.object(rx, 'INDEX_MAX', 4), mock.patch.object(rx, 'BL_INDEX_MAX', 2, create=True):
            for n in range(4):                          # senders change: the limits per sender do not help
                self.bulletin(n)
            self.box.process()
            self.pn(50)
            self.box.process()
        self.assertEqual(self.names(), ['f0.bin', 'f1.bin', 'pn50.bin'])

    def test_bytes_share_of_the_folder(self):
        with mock.patch.object(rx, 'BL_MAX_STORED', 1000, create=True):
            self.bulletin(1)
            self.bulletin(2)
            self.pn(51)
            self.box.process()
        self.assertEqual(self.names(), ['f1.bin', 'pn51.bin'])

    def test_a_file_the_sysop_removed_frees_the_share(self):
        with mock.patch.object(rx, 'BL_INDEX_MAX', 1, create=True):
            self.bulletin(1)
            self.box.process()
            os.remove(os.path.join(self.root, 'f1.bin'))
            self.bulletin(2)
            self.box.process()
        self.assertIn('f2.bin', self.names())

    def test_files_a_day_share(self):
        with mock.patch.object(rx, 'FILES_PER_DAY', 4), mock.patch.object(rx, 'BL_FILES_PER_DAY', 2, create=True):
            for n in range(4):
                self.bulletin(n)
            self.pn(52)
            self.box.process()
        self.assertEqual(self.names(), ['f0.bin', 'f1.bin', 'pn52.bin'])

    def test_spool_of_their_own_and_its_share(self):
        two = sevenplus.encode(bytes(range(256)) * 60, 'big.bin')        # 2 parts: waits in the spool
        self.box.offer(dict(message_type='B', sender='MD3XYZ', receiver='HAMNET', bid_mid='1_B', msg=two[0]))
        self.box.process()
        self.assertTrue(os.path.isdir(os.path.join(self.root, rx.SPOOL_BL_DIR, 'MD3XYZ')))
        self.assertFalse(os.path.isdir(os.path.join(self.root, rx.SPOOL_DIR, 'MD3XYZ')))
        with mock.patch.object(rx, 'BL_MAX_SPOOL', 1, create=True):
            self.box.offer(dict(message_type='B', sender='MD4XYZ', receiver='HAMNET', bid_mid='2_B', msg=two[0]))
            self.box.offer(dict(message_type='P', sender='MD4XYZ', receiver='MD1ABC', bid_mid='3_P', msg=two[0]))
            self.box.process()
        got = sorted((p['sender'], p['receiver']) for p in self.box.pending())
        self.assertEqual(got, [('MD3XYZ', 'HAMNET'), ('MD4XYZ', 'MD1ABC')])

    def test_repairs_of_bulletins_from_their_own_global_budget(self):
        self.assertIsNot(self.box._budget('MD3XYZ', True)._shared, self.box._budget('MD3XYZ')._shared)


if __name__ == '__main__':
    unittest.main()
