"""NETX S1 (doc/protokolle/bbs_netx.md 3.9.1): service intake. A PN to NETX@ / WP@ the own box comes in only by the
regular forward of a partner and is kept in the service folder (files, 7 days, bounded), never in the mail tables;
local hand-in is answered like an unknown user, the passive forward never stores it; the SID of each partner is
kept for NETX / WP out. Invented calls (MD<n>xxx), the data folder is a temporary one."""
import json
import logging
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_passive_fwd as pft
from bbs import bbs_passive_fwd as pf
from bbs import bbs_service_mail as sm
from bbs import bbs_submit as submit
from bbs.bbs_partner_sid import PartnerSid, version_tuple
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg
from db_fixtures import make_memory_db
from test_bbs_fwd_w0rli_flow import link

OWN = pft.OWN           # MD1OWN
T0 = 1798416000.0


def pn(to='NETX', at=OWN, typ='P', bid='N01K21MD2BBS'):
    return {'message_type': typ, 'receiver': to, 'recipient_bbs': at, 'recipient_bbs_call': at.split('.')[0],
            'bid_mid': bid, 'sender': 'NETX', 'sender_bbs': 'MD2BBS.#AB.DEU.EU', 'subject': 'NETX links 1',
            'path': ['R:261228/0310Z @:MD2BBS.#AB.DEU.EU'], 'header': b'R:261228/0310Z @:MD2BBS.#AB.DEU.EU\r',
            'msg': b'-----BEGIN POPT-NETX-----\rfmt=POPT-NETX/1\r'}


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_s1_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = [T0]
        self.svc = sm.ServiceMail(self.dir, clock=lambda: self.now[0])


class Kind(unittest.TestCase):
    def test_service_kind(self):
        self.assertEqual(sm.service_kind(pn(), OWN), 'NETX')
        self.assertEqual(sm.service_kind(pn('WP', OWN + '.#AB.DEU.EU'), OWN + '-1'), 'WP')
        self.assertEqual(sm.service_kind(pn('wp', 'md1own'), OWN), 'WP')
        self.assertEqual(sm.service_kind(pn('NETX', 'MD2BBS'), OWN), '')        # another box: a normal PN
        self.assertEqual(sm.service_kind(pn('WP', typ='B'), OWN), '')           # a bulletin: T1, not here
        self.assertEqual(sm.service_kind(pn('MD6USR'), OWN), '')
        self.assertEqual(sm.service_kind(pn(), ''), '')
        self.assertEqual(sm.service_kind(None, OWN), '')


class Keep(Folder):
    def test_take_read_mode_and_reader(self):
        got = []
        self.svc.register('NETX', got.append)
        self.assertTrue(self.svc.take(pn(), 'NETX', 'md2bbs-2'))
        path = os.path.join(self.svc.root, 'NETX', 'N01K21MD2BBS.msg')
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(self.svc.pending(), 1)
        self.assertEqual(self.svc.run(), 1)
        rec = got[0]
        self.assertEqual((rec['bid'], rec['kind'], rec['partner'], rec['ts']), ('N01K21MD2BBS', 'NETX', 'MD2BBS', T0))
        self.assertTrue(rec['msg'].startswith(b'-----BEGIN POPT-NETX-----'))
        self.assertEqual(self.svc.entries('NETX')[0]['name'], 'N01K21MD2BBS')
        self.assertEqual(self.svc.entries('WP'), [])

    def test_bad_bid_or_kind_kept_nothing(self):
        with self.assertLogs('BBS', logging.WARNING):
            for bid in ('', '   ', 'A' * (sm.BID_MAX + 1)):
                self.assertFalse(self.svc.take(pn(bid=bid), 'NETX', 'MD2BBS'))
            self.assertFalse(self.svc.take(pn(), 'FOO', 'MD2BBS'))
            self.assertFalse(self.svc.take(pn(), '../NETX', 'MD2BBS'))
        self.assertEqual(self.svc.entries(), [])

    def test_file_name_never_a_path(self):
        """ SECURITY>BBS-94 MUSS 3: a BID that is no plain name becomes a hash; nothing leaves the kind folder """
        for bid in ('../x', 'a/b', '..\\y', 'ABCDEFGHIJKLM', 'a b', '.'):
            with self.subTest(bid=bid):
                name = sm.file_name(bid)
                self.assertRegex(name, r'^h[0-9a-f]{16}\Z')
                self.assertTrue(self.svc.take(pn(bid=bid), 'WP', 'MD2BBS'))
                self.assertEqual(self.svc.read('WP', bid)['bid'], bid)
        self.assertEqual(sm.file_name('N01K21MD2BBS'), 'N01K21MD2BBS')
        self.assertEqual(sorted(os.listdir(self.dir)), ['bbs_service'])
        self.assertEqual(sorted(os.listdir(self.svc.root)), ['WP'])
        self.assertEqual(len(os.listdir(os.path.join(self.svc.root, 'WP'))), 6)
        self.assertIsNone(self.svc.read('WP', 'a/c'))       # another BID never reads a file of this one

    def test_one_check(self):
        """ SOLL 1: is_service_address is the one rule; service_kind and check_address go by it """
        own = OWN + '-1'
        for user, bbs in (('netx', ''), ('NETX-1', OWN), ('WP', OWN + '.#XX.DEU.EU'), ('wp-15', OWN.lower()),
                          ('NETX', OWN + '-3.#XX')):
            with self.subTest(user=user, bbs=bbs):
                self.assertEqual(sm.is_service_address(user, bbs, own), user.upper().split('-')[0])
        for user, bbs in (('NETX', 'MD2BBS'), ('NETXX', OWN), ('MD6USR', OWN), ('', OWN), ('WP', 'MD1OWNX')):
            with self.subTest(user=user, bbs=bbs):
                self.assertEqual(sm.is_service_address(user, bbs, own), '')

    def test_reader_error_keeps_the_mail(self):
        def bad(_rec):
            raise ValueError('boom')
        self.svc.register('WP', bad)
        self.svc.take(pn('WP', bid='W1_MD2BBS'), 'WP', 'MD2BBS')
        with self.assertLogs('BBS', logging.ERROR):
            self.assertEqual(self.svc.run(), 1)
        self.assertIsNotNone(self.svc.read('WP', 'W1_MD2BBS'))

    def test_without_reader_only_kept(self):
        self.svc.take(pn(), 'NETX', 'MD2BBS')
        self.assertEqual(self.svc.run(), 0)
        self.assertIsNotNone(self.svc.read('NETX', 'N01K21MD2BBS'))

    def test_mail_cut_to_64_kib_and_1000_lines(self):
        """ SOLL 4: cut when kept, before any reader """
        big = dict(pn(), msg=b'x' * (sm.MAIL_MAX + 500))
        self.svc.take(big, 'NETX', 'MD2BBS')
        self.assertEqual(len(self.svc.read('NETX', 'N01K21MD2BBS')['msg']), sm.MAIL_MAX)
        many = dict(pn(bid='L1_MD2BBS'), msg=b'line\r' * (sm.LINES_MAX + 50))
        self.svc.take(many, 'NETX', 'MD2BBS')
        self.assertEqual(self.svc.read('NETX', 'L1_MD2BBS')['msg'].count(b'\r'), sm.LINES_MAX - 1)


class Purge(Folder):
    def test_seven_days(self):
        self.svc.take(pn(bid='OLD_MD2BBS'), 'NETX', 'MD2BBS')
        self.now[0] = T0 + 86400
        self.svc.take(pn(bid='NEW_MD2BBS'), 'NETX', 'MD2BBS')
        self.assertEqual(self.svc.cron(T0 + sm.KEEP_S - 1), 0)
        self.assertEqual(self.svc.cron(T0 + sm.KEEP_S + 10), 0)          # once an hour only
        self.assertEqual(self.svc.cron(T0 + sm.KEEP_S + sm.PURGE_EVERY_S), 1)
        self.assertEqual([e['name'] for e in self.svc.entries()], ['NEW_MD2BBS'])

    def test_bounds_oldest_first(self):
        with mock.patch.object(sm, 'FILES_MAX', 3):
            for n in range(5):
                self.now[0] = T0 + n
                self.svc.take(pn(bid=f'B{n}_MD2BBS'), 'WP' if n % 2 else 'NETX', 'MD2BBS')
            self.assertEqual(self.svc.cron(T0 + 10), 2)
        self.assertEqual(sorted(e['name'] for e in self.svc.entries()), ['B2_MD2BBS', 'B3_MD2BBS', 'B4_MD2BBS'])

    def test_bytes_bound(self):
        with mock.patch.object(sm, 'BYTES_MAX', 600):
            for n in range(3):
                self.now[0] = T0 + n
                self.svc.take(dict(pn(bid=f'C{n}_MD2BBS'), msg=b'y' * 200), 'NETX', 'MD2BBS')
            self.svc.cron(T0 + 10)
        self.assertLessEqual(sum(e['size'] for e in self.svc.entries()), 600)
        self.assertIn('C2_MD2BBS', [e['name'] for e in self.svc.entries()])


class LocalHandIn(unittest.TestCase):
    class Udb:
        @staticmethod
        def get_PRmail(_call):
            return ''

    def test_refused_like_an_unknown_user(self):
        for to, at in (('NETX', ''), ('WP', ''), ('NETX', OWN), ('wp', OWN.lower()), ('NETX', OWN + '.#AB.DEU.EU'),
                       ('WP', OWN + '-2'), ('NETX-1', ''), ('netx-1', OWN + '.#XX')):
            with self.subTest(to=to, at=at):
                res = submit.check_address('P', to, at, OWN, self.Udb())
                self.assertEqual((res['ok'], res['text_key'], res['args']), (False, 'bbs_err_unknown_user',
                                                                             (to.upper(),)))

    def test_other_box_and_bulletins_pass(self):
        self.assertTrue(submit.check_address('P', 'WP', 'MD2BBS.#AB.DEU.EU', OWN, self.Udb())['ok'])
        self.assertTrue(submit.check_address('B', 'WP', 'WW', OWN, self.Udb())['ok'])
        self.assertTrue(submit.check_address('P', 'MD6USR', '', OWN, self.Udb())['ok'])

    def test_every_local_way_uses_check_address(self):
        """ BBS.check_address is the one check of BOX S, SMTP / NNTP POST, webmail and the message center """
        box = object.__new__(BBS)
        box._pms_cfg = {'user': OWN}
        box.get_userDB = lambda: self.Udb()
        self.assertEqual(box.check_address('P', 'NETX')['text_key'], 'bbs_err_unknown_user')


class LocalStore(unittest.TestCase):
    """ every local way (import, message center, attachments, BOX) ends in add_local / add_cli_msg_to_fwd_by_id:
        a PN for a service user that would stay here is refused there too, not only by check_address """
    MSG = dict(mid=11, bid_mid='', subject='S', sender='MD5USR', sender_bbs=OWN, receiver='WP',
               recipient_bbs=OWN, message_type='P', msg=b'x', header=b'', path='[]', flag='E')

    def setUp(self):
        from bbs import bbs_main, bbs_fnc
        for p in (mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_fnc, 'BBS_LOG')):
            p.start()
            self.addCleanup(p.stop)

    def box(self, **msg):
        box = BBS.__new__(BBS)
        box._logTag = 't: '
        box._own_bbs_address = OWN + '.#AB.DEU.EU'
        box._new_own_bid = lambda _mid: '11_' + OWN
        box._db = mock.Mock()
        box._db.bbs_get_msg_fm_outTab_by_mid.return_value = dict(self.MSG, **msg)
        box._db.bbs_insert_msg_fm_fwd.return_value = True
        box._check_cc_tab = mock.Mock()
        box._is_fwd_local = mock.Mock(return_value=True)
        box._check_redir_hbbs = lambda msg: msg
        box.note_rx_mail = mock.Mock()
        return box

    def test_refused(self):
        for receiver in ('WP', 'NETX', 'netx-1'):
            for name in ('add_local_msg_to_fwd_by_id', 'add_cli_msg_to_fwd_by_id'):
                with self.subTest(receiver=receiver, way=name):
                    box = self.box(receiver=receiver)
                    self.assertFalse(getattr(box, name)(11))
                    box._db.bbs_insert_msg_fm_fwd.assert_not_called()

    def test_normal_local_pn_and_bulletin_to_wp_stored(self):
        self.assertTrue(self.box(receiver='MD6USR').add_local_msg_to_fwd_by_id(11))
        box = self.box(message_type='B', recipient_bbs='WW')
        self.assertTrue(box.add_local_msg_to_fwd_by_id(11))
        box._db.bbs_insert_msg_fm_fwd.assert_called_once()

    def test_system_pn(self):
        with self.assertRaises(ValueError):
            BBS.__new__(BBS)._deliver_local_pn('NETX', 'T', 'x')


class ForwardSession(unittest.TestCase):
    """ the regular forward: a NETX PN of a partner goes to the folder, not into pms_in_msg; a second offer '-' """

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = mock.patch('bbs.bbs_fwd_connection.POPT_CFG.get_BBS_cfg', return_value={'enable_fwd': True})
        p.start()
        self.addCleanup(p.stop)
        self.dir = tempfile.mkdtemp(prefix='popt_s1_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = make_memory_db(with_data=False)
        self.box = object.__new__(BBS)
        self.box._db = self.db
        self.box._logTag = 'T '
        self.box._pms_cfg = dict(getNew_BBS_cfg(), user=OWN)
        self.svc = sm.ServiceMail(self.dir)

    def conn(self, service=True):
        bbs = mock.MagicMock()
        bbs.is_bid_in_db = self.box.is_bid_in_db
        bbs.note_rx_bid = self.box.note_rx_bid
        bbs.passive_held_copy = lambda bid: 0
        bbs.check_reject_tab.return_value = ''
        bbs.insert_incoming_fwd_bid.return_value = True
        bbs.get_db.return_value = self.db
        bbs.get_fwdCfg = lambda call: {'dest_call': call, 'port_id': 0}
        bbs.get_pms_cfg.return_value = {'bin_mode': False, 'user': OWN}
        bbs.get_service_mail = (lambda: self.svc) if service else (lambda: None)
        bbs.features_flag = ['F', 'M', 'H']
        return BBSConnection(bbs, link(pft.A), tx=False)

    def offer(self, to, bid, service=True):
        c = self.conn(service)
        answer, _ = c._parse_header([f'FB P MD5USR {OWN} {to} {bid} 300'.encode()])
        if answer == '+':
            c._parse_msg_safe(pft.mail_text(bid.encode(), b'-----BEGIN POPT-NETX-----\rfmt=POPT-NETX/1\r')
                              .replace(b'To: MD6USR@', b'To: ' + to.encode() + b'@'))
        return answer

    def rows(self, bid):
        return self.db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", (bid,))

    def test_service_pn_into_the_folder_only(self):
        self.assertEqual(self.offer('NETX', 'N01K21MD2AAA'), '+')
        self.assertEqual(list(self.rows('N01K21MD2AAA')), [])
        rec = self.svc.read('NETX', 'N01K21MD2AAA')
        self.assertEqual(rec['partner'], pft.A.split('-')[0])
        self.assertIn(b'POPT-NETX', rec['msg'])
        self.assertEqual(self.offer('NETX', 'N01K21MD2AAA'), '-')            # known like any received mail

    def test_wp_pn_too(self):
        self.offer('WP', 'W77_MD2AAA')
        self.assertIsNotNone(self.svc.read('WP', 'W77_MD2AAA'))
        self.assertEqual(list(self.rows('W77_MD2AAA')), [])

    def test_normal_pn_stored_as_before(self):
        self.offer('MD6USR', '502_MD2AAA')
        self.assertEqual(len(list(self.rows('502_MD2AAA'))), 1)
        self.assertEqual(self.svc.entries(), [])

    def test_without_intake_stored_as_before(self):
        self.offer('NETX', 'N01K31MD2AAA', service=False)
        self.assertEqual(len(list(self.rows('N01K31MD2AAA'))), 1)

    def test_never_in_the_mail_ways(self):
        """ the folder is no table: every reader of mails (L/R/LM, POP3, NNTP, webmail, search, bulletin list,
            message center) reads pms_in_msg / pms_out_msg - the service mail is in neither """
        self.offer('NETX', 'N01K41MD2AAA')
        for table in ('pms_in_msg', 'pms_out_msg'):
            n = self.db._send_query_bin(f"SELECT COUNT(*) FROM {table} WHERE BID = %s;", ('N01K41MD2AAA',))
            self.assertEqual(list(n)[0][0], 0, table)


    def test_session_notes_the_partner_sid(self):
        c = self.conn()
        c._dest_stat_id = mock.Mock(software='PoPTBOX', version='2.127.90')
        c._note_partner_sid()
        c._bbs.note_partner_sid.assert_called_once_with(c._dest_bbs_call, 'PoPTBOX', '2.127.90')
        c._bbs.note_partner_sid.side_effect = OSError('disk')
        with self.assertLogs('PoPT', logging.ERROR):
            logging.disable(logging.NOTSET)
            c._note_partner_sid()                       # never stops the session

    def test_cron_step_reads_and_purges(self):
        box = object.__new__(BBS)
        box._service_mail = mock.Mock()
        box._service_mail_task()
        box._service_mail.run.assert_called_once_with()
        box._service_mail.cron.assert_called_once_with()
        self.assertIn('service_mail', [name for name, _fnc in box._main_cron_steps()])
        bare = object.__new__(BBS)
        self.assertIsNone(bare.get_service_mail())      # a BBS built without __init__: stored as before
        bare._service_mail_task()


class Passive(pft.Base):
    def test_heard_service_pn_not_stored(self):
        fake = pft.FakeBBS()
        before = pf._STATS.get().get('drop_service', 0)
        prop = f'FA P MD5USR {OWN} NETX N01K51MD2AAA 300'.encode()
        text = pft.mail_text(b'N01K51MD2AAA').replace(b'To: MD6USR@', b'To: NETX@')
        air = self.session([prop], b'+', [pft.bin_mail(text)])
        self.run_air(air, fake)
        self.assertEqual(pf._STATS.get().get('drop_service', 0), before + 1)
        self.assertEqual(fake.inserted, [])

    def test_heard_normal_pn_still_stored(self):
        fake = pft.FakeBBS()
        air = self.session([f'FA P MD5USR {OWN} MD6USR 503_MD2AAA 300'.encode()], b'+',
                           [pft.bin_mail(pft.mail_text(b'503_MD2AAA'))])
        self.run_air(air, fake)
        self.assertEqual([m['bid_mid'] for m in fake.inserted], ['503_MD2AAA'])


class PartnerSids(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_s1_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_note_popt_and_version(self):
        sid = PartnerSid(self.dir, clock=lambda: T0)
        self.assertTrue(sid.note('md2bbs-1', 'PoPTBOX', '2.127.90'))
        self.assertTrue(sid.note('MD4FBB', 'FBB', '7.0.10'))
        self.assertTrue(sid.is_popt('MD2BBS'))
        self.assertFalse(sid.is_popt('MD4FBB'))
        self.assertFalse(sid.is_popt('MD9XXX'))
        self.assertEqual(sid.popt_version('MD2BBS'), (2, 127, 90))
        self.assertEqual(sid.popt_version('MD4FBB'), ())
        path = os.path.join(self.dir, 'bbs_partner_sid.json')
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        again = PartnerSid(self.dir)
        self.assertTrue(again.is_popt('MD2BBS'))
        sid.note('MD2BBS', 'FBB', '7.0.11')                       # the box changed its software
        self.assertFalse(PartnerSid(self.dir).is_popt('MD2BBS'))

    def test_bad_values_and_bound(self):
        """ SECURITY>BBS-94 SOLL 2: printable only, cut, the version read leniently """
        sid = PartnerSid(self.dir)
        self.assertFalse(sid.note('', 'PoPTBOX', '1'))
        self.assertFalse(sid.note('MD2BBS', '\x00\x1b ', '1'))
        self.assertTrue(sid.note('MD2BBS', 'PoPTBOX\x1b[2J' + 'X' * 30, '2.1;x\r\n' + '9' * 40))
        entry = sid.get('MD2BBS')
        self.assertEqual(entry['software'], 'PoPTBOX[2J' + 'X' * 6)
        self.assertEqual(len(entry['version']), 24)
        self.assertFalse(sid.is_popt('MD2BBS'))
        sid.note('MD2BBS', 'PoPTBOX', '2.1;x')
        self.assertEqual(sid.popt_version('MD2BBS'), (2, 1))        # leading digits of each part
        with mock.patch('bbs.bbs_partner_sid.PARTNERS_MAX', 2):
            sid.note('MD3BBS', 'FBB', '7')
            self.assertFalse(sid.note('MD4BBS', 'FBB', '7'))
        with open(os.path.join(self.dir, 'bbs_partner_sid.json'), 'w', encoding='utf-8') as f:
            json.dump({'MD5BBS': {'software': 'PoPTBOX', 'version': '2', 'ts': 'x'}, 'bad call': {}}, f)
        self.assertEqual(PartnerSid(self.dir).get('MD5BBS'), {})

    def test_version_tuple(self):
        self.assertEqual(version_tuple('2.127.90'), (2, 127, 90))
        self.assertEqual(version_tuple('2.127b'), (2, 127))
        self.assertEqual(version_tuple(''), (0,))

    def test_only_configured_partners(self):
        box = object.__new__(BBS)
        box._fwd_cfg = {'MD2BBS': {}}
        box._partner_sid = PartnerSid(self.dir, persist=False)
        self.assertTrue(box.note_partner_sid('MD2BBS-3', 'PoPTBOX', '2.127.90'))
        self.assertFalse(box.note_partner_sid('MD9XXX', 'PoPTBOX', '2.127.90'))
        self.assertTrue(box.get_partner_sid().is_popt('MD2BBS'))


if __name__ == '__main__':
    unittest.main()
