"""PRIO 90 mail footer, the paths (doc/protokolle/bbs_mail_fusszeile.md 3.1-3.5, test order T1, T2, T9, T12, T14,
T17): every place a mail is made here stores exactly one footer at its end (a=1 for automatic mails); copies,
drafts, templates and 7PLUS parts stay as they were; a footer the store refuses never loses the mail; a received
bulletin or PN to this box gives the unconfirmed hint of its sender BBS, a PN in transit never; bbs.footer_preview.
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import ast
import inspect
import logging
import textwrap
import time
import unittest
from unittest import mock

from bbs import bbs_mail_footer as mf
from bbs.bbs_main import BBS
from log_assert import assert_no_logs
from test_bbs_ui_port_msg import MSG, World
from test_bbs_system_pn import make_bbs

DEFAULTS = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}


def footer_cfg(**over):
    return mock.patch('bbs.bbs_footer_out.config', return_value=dict(DEFAULTS, **over))


def hint_of(body):
    text = body.decode('latin-1') if isinstance(body, bytes) else body
    return mf.parse_footer(text)


def one_block(test, body, text: bytes, auto: bool):
    test.assertTrue(body.startswith(text), body)
    test.assertEqual(body.decode('latin-1').count(mf.SEP), 1, body)
    hint = hint_of(body)
    test.assertIsNotNone(hint, body)
    test.assertEqual(hint.get('a'), 1 if auto else None)
    return hint


class TestOwnPaths(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = footer_cfg()
        p.start()
        self.addCleanup(p.stop)
        self.bbs = make_bbs()
        self.bbs._port_handler = mock.MagicMock()
        self.bbs._sysop_copy = mock.MagicMock()
        self.bbs._pms_cfg.update(sysop='MD1ABC', regio='#TEST.DEU.EU')

    def stored(self):
        return [c[0][0]['msg'] for c in self.bbs.new_msg.call_args_list]

    def test_sysop_note_and_its_copy(self):
        self.bbs.send_sysop_msg('Forward error', 'Forward to MD2BBS failed 3 times.')
        [body] = self.stored()
        one_block(self, body, b'Forward to MD2BBS failed 3 times.', auto=True)
        self.assertEqual(self.bbs._sysop_copy.call_args[0][1], body)    # the copy: the same, never a second block

    def test_system_pn_local_pn_and_bulletin(self):
        BBS.send_user_pn(self.bbs, 'MD3ABC', 'Hi', 'a\nb')     # make_bbs mocks it
        with mock.patch('bbs.bbs_main.build_msg_header', return_value={'bid_mid': '1_MD1BBS'}):
            self.bbs._deliver_local_pn('MD3ABC', 'Hi', 'c')
            self.bbs.is_bid_in_db = mock.Mock(return_value=0)
            with mock.patch('bbs.bbs_main.FWD_RESP_OK', 0):
                self.bbs.note_rx_bid = mock.Mock()
                self.bbs._deliver_local_bulletin('INFO', 'Monthly', 'd', 'MONTH1')
        for body, text in zip(self.stored(), (b'a\rb', b'c', b'd')):
            one_block(self, body, text, auto=True)

    def test_scheduled_mail(self):
        conf = {'msg_conf': {'message_type': 'B', 'receiver': 'ALLE', 'recipient_bbs': 'DL', 'subject': 'Net',
                             'raw_msg': 'Tonight'}, 'encoding': 'CP437'}
        self.bbs.send_scheduled_mail(conf)
        [body] = self.stored()
        self.assertEqual(one_block(self, body, b'\r*** This message was generated', auto=True)['cs'], 0)

    def test_web_user_and_program_report(self):
        b = BBS.__new__(BBS)
        b._logTag, b._pms_cfg, b._own_bbs_address = 'T: ', {'user': 'MD1BBS'}, 'MD1BBS.#TEST.DEU.EU'
        b.check_address = mock.Mock(return_value={'ok': True, 'receiver': 'MD4FAR', 'recipient_bbs': 'MD5BBS.#X.EU'})
        b.new_msg = mock.Mock(return_value=42)
        b._user_msg_q, b._user_msg_lock = [], mock.MagicMock()
        for origin, auto in (('', False), ('route_audit', True)):
            with self.subTest(origin=origin):
                b.new_msg.reset_mock()
                self.assertTrue(b.submit_user_msg('MD2USR', 'P', 'MD4FAR', '', 'S', b'x' * 10, origin=origin)['ok'])
                one_block(self, b.new_msg.call_args[0][0]['msg'], b'x' * 10, auto=auto)

    def test_t9_limit_is_without_the_block(self):
        b = BBS.__new__(BBS)
        b._logTag = 'T: '
        b.new_msg = mock.Mock(return_value=42)
        b._user_msg_q, b._user_msg_lock = [], mock.MagicMock()
        out = dict(message_type='P', sender='MD2USR', receiver='MD4FAR', subject='S', msg=b'y' * 100)
        self.assertTrue(b.submit_prepared(dict(out), max_bytes=100, sync=False)['ok'])
        body = b.new_msg.call_args[0][0]['msg']
        self.assertGreater(len(body), 100)
        self.assertLessEqual(len(body) - 100, 300)
        self.assertEqual(b.submit_prepared(dict(out, msg=b'y' * 101), max_bytes=100, sync=False)['text_key'],
                         'bbs_err_text_long')                                   # counter: one over, as before

    def test_import_file_block_replaced(self):
        old = mf.add_footer('Imported', cfg=DEFAULTS, ver='2.126.1', cs=4, feats='7N', kind='user', typ='P')
        from bbs import bbs_mail_import as imp
        mail = {'message_type': 'P', 'msg': old.encode('ascii')}
        with mock.patch('bbs.bbs_main.take_mail_import',
                        side_effect=lambda store: imp.Taken([dict(mail, mid=store(mail))], '', '', '', 0)):
            self.bbs._mail_import_task()
        [body] = self.stored()
        hint = one_block(self, body, b'Imported', auto=False)
        self.assertNotEqual(hint['sw'], '2.126.1')

    def test_store_refused_with_the_block_stored_without(self):
        self.bbs.new_msg = mock.MagicMock(side_effect=[0, 77])
        self.assertEqual(self.bbs.new_own_msg({'message_type': 'P', 'msg': b'keep'}, 'user'), 77)
        self.assertEqual(self.bbs.new_msg.call_args[0][0]['msg'], b'keep')

    def test_t17_switches(self):
        with footer_cfg(on=False):
            BBS.send_user_pn(self.bbs, 'MD3ABC', 'Hi', 'a')
        with footer_cfg(auto=False):
            BBS.send_user_pn(self.bbs, 'MD3ABC', 'Hi', 'a')
        self.assertEqual(self.stored(), [b'a', b'a'])

    def test_7plus_over_the_box_and_the_import_without_block(self):
        body = b'x\r go_7+. 001 of 002 A.ZIP\rdata\r'
        self.assertEqual(self.bbs.new_own_msg({'message_type': 'P', 'msg': body}, 'user'), 41)
        self.assertEqual(self.stored()[-1], body)

    def test_7plus_rule_is_the_line_start(self):
        """ KOORDINATION R64 (spec E11): a line starting with go_7+. or stop_7+. after spaces, any case - one rule,
            in bbs_mail_footer; counter: a marker in the middle of a line gets the block """
        for body in (b'a\r  STOP_7+. (A.7PL/7F)\r', b'a\n go_7+. 001 of 001\nb'):
            with self.subTest(body=body):
                self.assertEqual(self.bbs.new_own_msg({'message_type': 'P', 'msg': body}, 'user') and self.stored()[-1],
                                 body)
        mid_line = b'see the file x go_7+. y and stop_7+. z'
        self.bbs.new_own_msg({'message_type': 'P', 'msg': mid_line}, 'user')
        one_block(self, self.stored()[-1], mid_line, auto=False)

    def test_bytes_kept_whatever_charset(self):
        raw = bytes(range(0x80, 0x100)) + b'\r'
        body = self.bbs.new_own_msg({'message_type': 'P', 'msg': raw}, 'user') and self.stored()[-1]
        self.assertTrue(body.startswith(raw))
        self.assertEqual(hint_of(body)['cs'], 3)


class TestNeverFooter(unittest.TestCase):
    """ counter tests of T1/T2: copies, received mails, drafts, templates, 7PLUS parts keep new_msg """

    def calls_in(self, fnc):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fnc)))
        return {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}

    def test_copies_use_the_plain_store(self):
        for fnc in (BBS._cc_msg, BBS._redir_msg):
            with self.subTest(fnc.__name__):
                calls = self.calls_in(fnc)
                self.assertIn('new_msg', calls)
                self.assertNotIn('new_own_msg', calls)
                self.assertNotIn('with_footer', calls)

    def test_draft_and_template_without(self):
        from bbs.bbs_center_write import BbsCenterWrite
        from bbs import bbs_attach
        for fnc in (BbsCenterWrite._save, bbs_attach.queue):
            with self.subTest(fnc.__name__):
                self.assertNotIn('new_own_msg', self.calls_in(fnc))
                self.assertNotIn('with_footer', self.calls_in(fnc))

    def test_counter_the_check_sees_own_paths(self):
        self.assertIn('new_own_msg', self.calls_in(BBS.send_user_pn))


class TestMessageCenter(unittest.TestCase):
    def setUp(self):
        p = footer_cfg()
        p.start()
        self.addCleanup(p.stop)
        self.world = World(self)

    def test_sent_with_draft_without(self):
        self.world.save(msg=MSG, send=True)
        self.world.save(msg=MSG, send=False)
        (_n1, sent), _q, (_n2, draft) = [c for c in self.world.bbs.calls]
        self.assertEqual(one_block(self, sent['msg'], 'Grüße\r73'.encode('cp437'), auto=False)['cs'], 0)
        self.assertEqual(draft['msg'], 'Grüße\r73'.encode('cp437'))

    def test_7plus_text_without_block(self):
        """ SECURITY>BBS-60 SOLL 1: a sent mail with 7PLUS code in its text stays bit for bit; counter: the same
            mail without go_7+. gets the block """
        part = dict(MSG, text=' go_7+. 001 of 001 FILE.ZIP 0000123 0123 7PLUS v2.2\rabc\r stop_7+. (FILE.7PL/7F)')
        for text in (part['text'], part['text'].replace('go_7+.', 'GO_7+.')):
            self.world.save(msg=dict(part, text=text), send=True)
        self.world.save(msg=dict(part, text='plain cover text'), send=True)
        sent = [c[1]['msg'] for c in self.world.bbs.calls if c[0] == 'new']
        self.assertEqual(sent[0], part['text'].encode('cp437'))
        self.assertNotIn(mf.SEP.encode(), sent[1])
        one_block(self, sent[2], b'plain cover text', auto=False)

    def test_store_refused_with_the_block_stored_without(self):
        """ SECURITY>BBS-60 KANN 1: msg_save falls back like new_own_msg """
        bbs = self.world.bbs
        real, answers = bbs.new_msg, [0]
        bbs.new_msg = lambda struc: answers.pop(0) if answers else real(struc)
        self.world.save(msg=MSG, send=True)
        [(_new, struc)] = [c for c in bbs.calls if c[0] == 'new']
        self.assertEqual(struc['msg'], 'Grüße\r73'.encode('cp437'))

    def test_not_queued_draft_back_without_block(self):
        """ BBS hunt R65: send, the queue refuses ('not queued') - the draft is written again as typed, without
            the block; queued: nothing written back """
        bbs = self.world.bbs
        bbs.queued = False
        self.world.save(msg=MSG, send=True)
        new, queue, update = bbs.calls
        self.assertEqual(new[0], 'new')
        one_block(self, new[1]['msg'], 'Grüße\r73'.encode('cp437'), auto=False)
        self.assertEqual(queue, ('queue', 41, ''))
        self.assertEqual(update[0], 'update')
        self.assertEqual((update[1]['mid'], update[1]['msg'], update[1]['flags']),
                         (41, 'Grüße\r73'.encode('cp437'), ('E',)))
        bbs.calls.clear()
        self.world.save(msg=MSG, mid=7, send=True)                       # an own draft sent again
        self.assertEqual([c[0] for c in bbs.calls], ['update', 'queue', 'update'])
        self.assertEqual(bbs.calls[-1][1]['msg'], 'Grüße\r73'.encode('cp437'))
        bbs.calls.clear()
        bbs.queued = True
        self.world.save(msg=MSG, send=True)
        self.assertEqual([c[0] for c in bbs.calls], ['new', 'queue'])

    def test_preview_bad_typ_refused(self):
        from core.ui_port.queries import QueryRefused
        with self.assertRaises(QueryRefused):
            self.world.client.query('bbs.footer_preview', typ='X')

    def test_preview(self):
        from core.ui_port.plain import thaw
        got = thaw(self.world.client.query('bbs.footer_preview', typ='B', encoding='UTF-8'))
        self.assertTrue(got['on'])
        self.assertTrue(got['text'].startswith(mf.SEP + '\n' + mf.HUMAN))
        self.assertIn(' cs=4', got['text'])
        with footer_cfg(bl=False):
            self.assertEqual(thaw(self.world.client.query('bbs.footer_preview', typ='B')), {'text': '', 'on': False})
            # R65 L7: version, features and charset digit also when off - the settings build their preview from them
            info = thaw(self.world.client.query('bbs.footer_info', encoding='CP437'))
        from bbs import bbs_footer_out
        self.assertEqual(info, {'ver': bbs_footer_out.VER, 'f': bbs_footer_out.features(), 'cs': 0})


class TestReceiver(unittest.TestCase):
    """ T12 at the BBS: what is stored here gives the hint; T14: nothing else changes """

    def setUp(self):
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag, self.bbs._pms_cfg = 'T: ', {'user': 'MD1BBS'}
        self.udb = mock.Mock()
        self.bbs.get_userDB = mock.Mock(return_value=self.udb)
        self.body = mf.add_footer('Hi', cfg=DEFAULTS, ver='2.127.80', cs=4, feats='7N', kind='user', typ='B')
        self.body = self.body.replace('\r', '\n').encode('ascii')       # received mails are stored with LF

    def rx(self, partner='MD2BBS', **over):
        msg = dict(message_type='B', sender_bbs='MD2BBS.#HH.DEU.EU', recipient_bbs='DL', msg=self.body)
        msg.update(over)
        with mock.patch('UserDB.userdb_mail_hint.store_mail_hint', return_value=True) as store:
            ok = self.bbs.note_rx_footer(msg, partner)
        return ok, store

    def test_soll1_only_the_authenticated_partner_that_is_the_sender_bbs(self):
        """ USERDB>KOORDINATION-156 SOLL 1: a mail with a forged @BBS, brought by another partner, never sets the
            hint of that BBS; counter: the same mail from that BBS itself is read, under the partner's call """
        for partner in ('MD3BBS', '', None):
            with self.subTest(partner=partner):
                ok, store = self.rx(partner=partner)
                self.assertFalse(ok)
                store.assert_not_called()
        ok, store = self.rx(partner='md2bbs-1')
        self.assertTrue(ok)
        self.assertEqual(store.call_args[0][1], 'MD2BBS')

    def test_bulletin_and_pn_to_this_box(self):
        for over in ({}, {'message_type': 'P', 'recipient_bbs': 'MD1BBS.#TEST.DEU.EU'}):
            with self.subTest(over):
                ok, store = self.rx(**over)
                self.assertTrue(ok)
                udb, call, hint, now = store.call_args[0]
                self.assertEqual((udb, call, hint['sw']), (self.udb, 'MD2BBS', '2.127.80'))
                self.assertAlmostEqual(now, time.time(), delta=5)

    def test_never_read(self):
        for over in ({'message_type': 'P', 'recipient_bbs': 'MD5BBS.#BY.DEU.EU'},     # a PN in transit
                     {'hold': True}, {'flag': 'H'},                                   # held
                     {'sender_bbs': 'MD1BBS.#TEST.DEU.EU'},                           # own mail
                     {'sender_bbs': '???'}, {'msg': b'Hi\n> ' + mf.SEP.encode()}):    # no call, no block
            with self.subTest(over):
                ok, store = self.rx(**over)
                self.assertFalse(ok)
                store.assert_not_called()

    def test_error_never_raises(self):
        self.bbs.get_userDB = mock.Mock(side_effect=RuntimeError('db gone'))
        with self.assertLogs('BBS', 'WARNING'):
            self.assertFalse(self.bbs.note_rx_footer(dict(message_type='B', sender_bbs='MD2BBS', msg=self.body),
                                                     'MD2BBS'))

    def test_hooked_into_the_forward_receive_with_its_partner(self):
        from bbs.bbs_fwd_connection import BBSConnection
        conn = BBSConnection.__new__(BBSConnection)
        conn._bbs, conn._dest_bbs_call, conn._rx_msg_header = mock.Mock(), 'MD2BBS', {'X1': {'x': 1}}
        conn._after_rx_stored('X1', [], 'T: ')
        conn._bbs.note_rx_footer.assert_called_once_with({'x': 1}, 'MD2BBS')
        b = BBS.__new__(BBS)            # counter: the passive and local note (no partner) never reads it
        b._logTag, b.sevenplus_inbox, b.note_rx_footer = 'T: ', mock.Mock(), mock.Mock()
        b.note_rx_mail({'x': 1})
        b.note_rx_footer.assert_not_called()

    def test_quiet_for_a_mail_without_footer(self):
        with assert_no_logs(self, 'BBS', logging.INFO):
            self.bbs.note_rx_footer(dict(message_type='B', sender_bbs='MD2BBS', msg=b'plain'), 'MD2BBS')


if __name__ == '__main__':
    unittest.main()
