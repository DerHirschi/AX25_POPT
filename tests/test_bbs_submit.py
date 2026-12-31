""" One way to send a user mail for the box prompt and the BBS web (webmail N1, WEB>BBS-6):
bbs/bbs_submit.py (address and text rules) and BBS.check_address / submit_user_msg / submit_prepared.
The prompt's behaviour was compared before/after on 36 address and 48 send cases (identical). Invented calls. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import threading
import unittest
from unittest.mock import MagicMock

from bbs import bbs_submit as sub
from bbs.bbs_main import BBS
from cfg.string_tab_bbs import _DE_EN

PR = {'MD3LOC': 'MD3LOC@MD1BBS.#TST.DEU.EU', 'MD4FAR': 'MD4FAR@MD5BBS.#ABC.DEU.EU',
      'MD6BBS': 'MD6BBS@MD6BBS.#XY.NLD.EU'}


def user_db():
    db = MagicMock()
    db.get_PRmail.side_effect = lambda call: PR.get(call, '')
    return db


def chk(typ, to, **kw):
    call, at = sub.split_address(to)
    return sub.check_address(typ, call, at, 'MD1BBS', user_db(), kw.get('dist', ()), kw.get('theme', ()))



def footered(test, stored: bytes, text: bytes, auto=False):
    """ PRIO 90: the stored body is the text with exactly one mail footer at its end (on by default) """
    from bbs.bbs_mail_footer import SEP, parse_footer
    body = stored.decode('latin-1')
    test.assertTrue(stored.startswith(text), stored)
    test.assertEqual(body.count(SEP), 1, body)
    hint = parse_footer(body)
    test.assertIsNotNone(hint, body)
    test.assertEqual(hint.get('a'), 1 if auto else None)

class TestAddress(unittest.TestCase):
    def test_split(self):
        self.assertEqual(sub.split_address('md2xyz @ md2bbs.#saw.deu.eu'), ('MD2XYZ', 'MD2BBS.#SAW.DEU.EU'))
        self.assertEqual(sub.split_address('MD2XYZ'), ('MD2XYZ', ''))

    def test_pn_routes(self):
        r = chk('P', 'MD3LOC')
        self.assertEqual((r['ok'], r['route'], r['text_key'], r['args']),
                         (True, 'local', 'box_cmd_sp_local', ('MD3LOC@MD1BBS.#TST.DEU.EU', 'MD3LOC')))
        r = chk('P', 'MD4FAR@MD9BBS.EU')                  # a typed @BBS wins over the learned one (TESTBBS>BBS-28)
        self.assertEqual((r['recipient_bbs'], r['route']), ('MD9BBS.EU', 'fwd'))
        r = chk('P', 'MD4FAR')                            # without @ the learned home BBS
        self.assertEqual((r['recipient_bbs'], r['route']), ('MD5BBS.#ABC.DEU.EU', 'fwd'))
        r = chk('P', 'MD8USR@MD6BBS')                     # BBS call known in the user DB
        self.assertEqual((r['recipient_bbs'], r['args']), ('MD6BBS.#XY.NLD.EU', ('MD6BBS.#XY.NLD.EU', 'MD8USR')))
        r = chk('P', 'MD8USR')
        self.assertEqual((r['ok'], r['route'], r['recipient_bbs']), (True, 'local', ''))
        r = chk('P', 'MD8USR@MD9BBS.#AB.DEU.EU')
        self.assertEqual((r['ok'], r['route']), (True, 'fwd'))
        r = chk('P', 'MD8USR@MD1BBS.#TST.DEU.EU')
        self.assertEqual(r['route'], 'local')

    def test_typed_bbs_wins_u3(self):
        """ TESTBBS>BBS-28: SP MD3TST@MD3BCM went to MD3BBS once a home BBS was learned for MD3TST """
        PR.update({'MD3TST': 'MD3TST@MD3BBS.#TST.DEU.EU', 'MD3BCM': 'MD3BCM@MD3BCM.#TST.DEU.EU'})
        self.addCleanup(lambda: [PR.pop(k) for k in ('MD3TST', 'MD3BCM')])
        for to, bbs, route, key in (
                ('MD3TST@MD3BCM.#TST.DEU.EU', 'MD3BCM.#TST.DEU.EU', 'fwd', 'box_cmd_sp_routing_to'),
                ('MD3TST@MD3BCM', 'MD3BCM.#TST.DEU.EU', 'fwd', 'box_cmd_sp_routing_to'),   # short, completed
                ('MD3TST@MD3BBS.#TST.DEU.EU', 'MD3BBS.#TST.DEU.EU', 'fwd', 'box_cmd_sp_routing_to'),
                ('MD3TST', 'MD3BBS.#TST.DEU.EU', 'fwd', 'box_cmd_sp_routing_to'),            # no @: learned
                ('MD3TST@MD1BBS.#TST.DEU.EU', 'MD1BBS.#TST.DEU.EU', 'local', 'box_cmd_sp_local'),  # own @
                ('MD3TST@MD1BBS', 'MD1BBS', 'local', 'box_cmd_sp_local'),
                ('MD3LOC@MD6BBS.#XY.NLD.EU', 'MD6BBS.#XY.NLD.EU', 'fwd', 'box_cmd_sp_routing_to'),
                ('MD3LOC', 'MD1BBS.#TST.DEU.EU', 'local', 'box_cmd_sp_local')):            # learned: here
            with self.subTest(to=to):
                r = chk('P', to)
                self.assertEqual((r['ok'], r['recipient_bbs'], r['route'], r['text_key']), (True, bbs, route, key))

    def test_text_follows_the_way(self):
        """ 'Local message' only for a mail that stays here (the U3 log showed it for forwarded ones) """
        for to in ('MD8USR@MD9BBS.#AB.DEU.EU', 'MD4FAR', 'MD8USR@MD6BBS'):
            self.assertEqual(chk('P', to)['text_key'], 'box_cmd_sp_routing_to', to)
        r = chk('P', 'MD8USR@MD9BBS.#AB.DEU.EU')
        self.assertEqual(r['args'], ('MD9BBS.#AB.DEU.EU', 'MD8USR'))

    def test_short_bbs_learned_for_another_box(self):
        PR['MD7XYZ'] = 'MD7XYZ@MD5BBS.#ABC.DEU.EU'        # a user, not a BBS: never completes '@MD7XYZ'
        self.addCleanup(PR.pop, 'MD7XYZ')
        self.assertEqual(chk('P', 'MD8USR@MD7XYZ')['text_key'], 'box_error_invalid_dist')
        PR['MD7XYZ'] = 'MD7XYZ@MD7XYZ.#A!.EU'
        self.assertEqual(chk('P', 'MD8USR@MD7XYZ')['text_key'], 'bbs_err_address')

    def test_errors(self):
        self.assertEqual(chk('P', 'MD!X')['text_key'], 'bbs_err_invalid_call')
        self.assertEqual(chk('P', 'MD8USR@X!')['text_key'], 'bbs_err_address')
        self.assertEqual(chk('P', 'MD8USR@X.#AB.DEU.EU')['text_key'], 'bbs_err_invalid_bbs_call')
        self.assertEqual(chk('P', 'MD8USR@MD9BBS')['text_key'], 'box_error_invalid_dist')
        self.assertEqual(chk('X', 'MD8USR')['text_key'], 'bbs_err_msg_type')
        r = sub.check_address('P', 'MD8USR', '', 'MD1BBS', None)
        self.assertEqual(r['text_key'], 'bbs_err_no_user_db')
        self.assertFalse(any(chk(t, a)['ok'] for t, a in (('P', 'MD!X'), ('B', '!!'))))

    def test_bulletin(self):
        self.assertEqual(chk('B', 'TEST@EU')['route'], 'fwd')
        self.assertEqual(chk('B', 'TEST')['route'], 'local')
        self.assertEqual(chk('B', 'TEST@SAW', dist=('SAW',))['route'], 'local')
        self.assertEqual(chk('B', 'LOCAL@WW', theme=('LOCAL',))['route'], 'local')


class TestText(unittest.TestCase):
    def test_subject(self):
        self.assertEqual(sub.check_text('x' * 100, b'a')[0], 'x' * 79)
        self.assertEqual(sub.check_text('  keep  ', b'a')[0], '  keep  ')          # never stripped (prompt)
        self.assertEqual(sub.check_text('', b'a')[2], 'bbs_err_no_subject')
        self.assertEqual(sub.check_text('a\r\nb', b'a')[2], 'bbs_err_subject_ctrl')    # BBS-282: refused

    def test_end_marks_web_refused(self):
        for body, line in ((b'a\r/EX\rb', 2), (b'a\n /ex \nb', 2), (b'a\r\nb\r\n/Ex', 3), (b'abc\x1adef', 1)):
            _s, out, key, args = sub.check_text('S', body, normalize=True)
            self.assertEqual((key, args, out), ('bbs_err_text_eom', (line,), b''), body)
        for body in (b'text /EX in a line', b'NNNN', b'/EXIT'):
            self.assertEqual(sub.check_text('S', body, normalize=True)[2], '', body)

    def test_end_marks_prompt_end_the_text(self):
        # DEV-Koordination 21.12.: the prompt never loses text; '/EX' (any case) and Ctrl-Z end it like in FBB.
        # KOORDINATION>BBS-311: its line ends are stored as CR (a CRLF terminal's text was stored with LF)
        for body, out in ((b'a\r/EX\rb', b'a\r'), (b'a\n /ex \nb', b'a\r'), (b'a\r\nb\r\n/Ex\r\n', b'a\rb\r'),
                          (b'abc\x1adef', b'abc'), (b'a\r\x1a\r', b'a\r'), (b'text /EX in a line\r', None)):
            _s, got, key, _args = sub.check_text('S', body)
            self.assertEqual((key, got), ('', body if out is None else out), body)

    def test_last_line_ex_without_line_end(self):
        # SECURITY>BBS-11 SOLL-2: a whole text never keeps a last '/EX' (the forward would end early)
        for body, out in ((b'a\r/EX', b'a\r'), (b'a\r /ex ', b'a\r'), (b'/Ex', b''), (b'a\r/EXIT', b'a\r/EXIT')):
            self.assertEqual(sub.cut_at_end(body), out, body)

    def test_end_of_text(self):
        self.assertEqual(sub.end_of_text(b'/eX\r'), (True, b''))
        self.assertEqual(sub.end_of_text(b'  /EX \r\n'), (True, b''))
        self.assertEqual(sub.end_of_text(b'/EX'), (False, b'/EX'))              # line not complete yet
        self.assertEqual(sub.end_of_text(b'ab\x1acd\r'), (True, b'ab'))
        self.assertEqual(sub.end_of_text(b'/EXIT\r'), (False, b'/EXIT\r'))

    def test_length_and_line_ends(self):
        self.assertEqual(sub.check_text('S', b'x' * 11, max_bytes=10)[2:], ('bbs_err_text_long', (11, 10)))
        self.assertEqual(sub.check_text('S', b'x' * 10, max_bytes=10)[2], '')
        self.assertEqual(sub.check_text('S', b'x' * 10 ** 6)[2], '')                 # prompt: no limit
        self.assertEqual(sub.check_text('S', b'a\r\nb\nc', normalize=True)[1], b'a\rb\rc')
        self.assertEqual(sub.check_text('S', b'a\r\nb')[1], b'a\rb')        # prompt: its text, the line ends CR (BBS-311)
        self.assertEqual(sub.check_text('S', 'ä')[1], 'ä'.encode())

    def test_texts(self):
        for key in ('bbs_err_web_bl_dist', 'bbs_lbl_web_bl_dist', 'bbs_tip_web_bl_dist',
                    'bbs_err_address', 'bbs_err_subject_ctrl', 'bbs_err_text_ctrl',
                    'bbs_err_invalid_call', 'bbs_err_invalid_bbs_call', 'bbs_err_msg_type', 'bbs_err_no_user_db',
                    'bbs_err_no_subject', 'bbs_err_text_long', 'bbs_err_text_eom', 'bbs_err_store', 'bbs_err_fwd'):
            self.assertIn(key, _DE_EN)


class TestLearnedAddress(unittest.TestCase):
    """ SECURITY>BBS-11 SOLL-1: PR mail addresses learned from foreign headers are checked like typed ones """
    def check(self, prmail, to='MD8USR'):
        db = MagicMock()
        db.get_PRmail.side_effect = lambda call: prmail.get(call, '')
        call, at = sub.split_address(to)
        return sub.check_address('P', call, at, 'MD1BBS', db)

    def test_bad_learned_refused(self):
        for addr in ('MD8USR@MD9BBS.X;Z', 'MD8USR@MD9BBS.#A\x1a.EU', 'MD8USR@MD9BBS@X.EU', 'MD8USR@' + 'A' * 41):
            r = self.check({'MD8USR': addr})
            self.assertEqual((r['ok'], r['text_key']), (False, 'bbs_err_address'), repr(addr))
        r = self.check({'MD9BBS': 'MD9BBS@MD9BBS.X;Z'}, 'MD8USR@MD9BBS')
        self.assertEqual((r['ok'], r['text_key']), (False, 'bbs_err_address'))

    def test_good_learned_taken(self):
        r = self.check({'MD8USR': 'MD8USR@md9bbs.#ab.deu.eu'})
        self.assertEqual((r['ok'], r['recipient_bbs']), (True, 'MD9BBS.#AB.DEU.EU'))
        r = self.check({'MD9BBS': 'MD9BBS@MD9BBS.#AB.DEU.EU'}, 'MD8USR@MD9BBS')
        self.assertEqual((r['ok'], r['recipient_bbs']), (True, 'MD9BBS.#AB.DEU.EU'))


class TestSecurity(unittest.TestCase):
    """ SECURITY>BBS-10: MUSS-1 subject, MUSS-2 whole address, MUSS-3 full sender call; web text without
        control characters """
    def test_must1_subject_control_chars(self):
        for subj in ('a\x1ab', 'a\x00b', 'a\x1bb', 'a\x7fb'):
            self.assertEqual(sub.check_text(subj, b'x', normalize=True)[2], 'bbs_err_subject_ctrl', repr(subj))
            # KOORDINATION>BBS-282: the prompt refuses them too (before: replaced by a blank)
            self.assertEqual(sub.check_text(subj, b'x')[2], 'bbs_err_subject_ctrl', repr(subj))
        self.assertEqual(sub.check_text('Grüße\tx', b'x')[2], 'bbs_err_subject_ctrl')
        self.assertEqual(sub.check_text('Grüße x', b'x')[:3], ('Grüße x', b'x', ''))

    def test_must2_whole_address(self):
        for to in ('MD8USR@MD9BBS.#AB.DEU.EU@X', 'MD8USR@MD9BBS.#AB\x1a.DEU.EU', 'MD8USR@MD9BBS.#AB;RM.DEU.EU',
                   'MD8USR@MD9BBS.' + 'A' * 40, 'MD8USR@MD9BBS.#ÄB.DEU.EU'):
            r = chk('P', to)
            self.assertEqual((r['ok'], r['text_key']), (False, 'bbs_err_address'), repr(to))
        self.assertTrue(chk('P', 'MD8USR@MD9BBS.#AB.DEU.EU')['ok'])
        self.assertEqual(chk('B', 'TEST@EU;X')['text_key'], 'bbs_err_address')
        for to in ('MD8ÜSR', 'MD8USR-1-2', 'MD8USR-16', 'MD\x1aUSR'):
            self.assertEqual(chk('P', to)['text_key'], 'bbs_err_invalid_call', repr(to))
        self.assertEqual(chk('B', 'T\x00ST@EU')['text_key'], 'bbs_err_invalid_call')

    def test_must3_full_sender(self):
        self.assertTrue(sub.is_call('MD2USR-15'))
        for bad in ('MD2USR-16', 'MD2USR-\x1a', 'MD2USR-1-2', 'MD2ÜSR', 'MD2USR-'):
            self.assertFalse(sub.is_call(bad), repr(bad))

    def test_web_text_control_chars(self):
        self.assertEqual(sub.check_text('S', b'a\tb\r\nc', normalize=True)[2], '')
        self.assertEqual(sub.check_text('S', b'a\r\nb\x07c', normalize=True)[2:], ('bbs_err_text_ctrl', (2,)))
        self.assertEqual(sub.check_text('S', b'a\r\nb\x07c')[2], '')                       # prompt as before


class TestBBS(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        b = self.bbs = object.__new__(BBS)
        b._logTag = 't: '
        b._pms_cfg = {'user': 'MD1BBS', 'local_dist': [], 'local_theme': []}
        b._own_bbs_address = 'MD1BBS.#TST.DEU.EU'
        b._port_handler = MagicMock()
        b._port_handler.get_userDB.return_value = user_db()
        b._user_msg_q = []
        b._user_msg_lock = threading.Lock()
        self.stored = []
        b.new_msg = lambda m: self.stored.append(dict(m)) or 42
        b.add_cli_msg_to_fwd_by_id = MagicMock(return_value=('42_MD1BBS', ['MD5BBS']))

    def test_web_stores_and_queues(self):
        r = self.bbs.submit_user_msg('md2usr', 'P', 'MD4FAR', '', 'Hello', b'line1\r\nline2\n')
        self.assertEqual((r['ok'], r['mid'], r['queued']), (True, 42, True))
        m = self.stored[0]
        self.assertEqual((m['sender'], m['sender_bbs'], m['receiver'], m['recipient_bbs']),
                         ('MD2USR', 'MD1BBS.#TST.DEU.EU', 'MD4FAR', 'MD5BBS.#ABC.DEU.EU'))
        footered(self, m['msg'], b'line1\rline2\r')                     # PRIO 90: a web mail, kind user
        self.bbs.add_cli_msg_to_fwd_by_id.assert_not_called()              # not in the web thread
        self.bbs._user_msg_task()
        self.bbs.add_cli_msg_to_fwd_by_id.assert_called_once_with(42)
        self.assertEqual(self.bbs._user_msg_q, [])

    def test_web_typed_bbs_wins(self):
        """ TESTBBS>BBS-28 on the web way: the @BBS the user gives is stored and forwarded, not the learned one """
        r = self.bbs.submit_user_msg('MD2USR', 'P', 'MD4FAR', 'MD9BBS.#AB.DEU.EU', 'S', b'a')
        self.assertTrue(r['ok'])
        self.assertEqual(self.stored[-1]['recipient_bbs'], 'MD9BBS.#AB.DEU.EU')
        self.bbs.submit_user_msg('MD2USR', 'P', 'MD4FAR', '', 'S', b'a')
        self.assertEqual(self.stored[-1]['recipient_bbs'], 'MD5BBS.#ABC.DEU.EU')

    def test_web_mail_logged_without_text(self):
        # LOGS>BBS-4 W1: origin web, never subject or text
        logging.disable(logging.NOTSET)             # setUp switches logging off
        with self.assertLogs('BBS', level='INFO') as logs:
            self.bbs.submit_user_msg('md2usr', 'P', 'MD4FAR', '', 'Secret subject', b'secret text')
        line = [x for x in logs.output if 'Web mail' in x]
        self.assertEqual(len(line), 1)
        self.assertIn('Web mail 42 from MD2USR (P to MD4FAR)', line[0])
        self.assertFalse(any('ecret' in x for x in logs.output))

    def test_web_refusals_store_nothing(self):
        for args, key in ((('MD!X', 'P', 'MD4FAR', '', 'S', b'a'), 'bbs_err_invalid_call'),
                          (('MD2USR', 'P', 'MD!X', '', 'S', b'a'), 'bbs_err_invalid_call'),
                          (('MD2USR', 'P', 'MD4FAR', '', '', b'a'), 'bbs_err_no_subject'),
                          (('MD2USR', 'P', 'MD4FAR', '', 'S', b'a\r/EX\rb'), 'bbs_err_text_eom'),
                          (('MD2USR', 'P', 'MD4FAR', '', 'S', b'x' * (sub.WEB_MAX_BYTES + 1)), 'bbs_err_text_long'),
                          (('MD2USR-\x1a', 'P', 'MD4FAR', '', 'S', b'a'), 'bbs_err_invalid_call'),
                          (('MD2USR', 'P', 'MD4FAR', '', 'S\x1a', b'a'), 'bbs_err_subject_ctrl'),
                          (('MD2USR', 'P', 'MD8USR', 'MD9BBS.EU@X', 'S', b'a'), 'bbs_err_address')):
            r = self.bbs.submit_user_msg(*args)
            self.assertEqual((r['ok'], r['text_key']), (False, key), args)
        self.assertEqual(self.stored, [])
        self.assertEqual(self.bbs._user_msg_q, [])

    def test_web_bulletin_only_listed_dist(self):
        # DEV-Security M2: empty list (default) = no bulletins from the web; any case
        for dist_list, at, key in (([], 'EU', 'bbs_err_web_bl_dist'), (None, 'EU', 'bbs_err_web_bl_dist'),
                                   (['deu'], 'EU', 'bbs_err_web_bl_dist'), (['deu', 'eu'], 'eu', ''),
                                   (['EU'], '', 'bbs_err_web_bl_dist'), (['EU'], 'Eu', '')):
            self.bbs._pms_cfg['web_bl_dist'] = dist_list
            r = self.bbs.submit_user_msg('MD2USR', 'B', 'TEST', at, 'S', b'a')
            self.assertEqual(r['text_key'], key, (dist_list, at))
        self.assertEqual(len(self.stored), 2)
        self.bbs._pms_cfg['web_bl_dist'] = []
        self.assertTrue(self.bbs.submit_user_msg('MD2USR', 'P', 'MD4FAR', '', 'S', b'a')['ok'])   # PN unaffected

    def test_web_queue_bounded(self):
        self.bbs._pms_cfg['web_bl_dist'] = ['EU']
        self.bbs._user_msg_q = [1] * self.bbs.USER_MSG_Q_MAX
        r = self.bbs.submit_user_msg('MD2USR', 'B', 'TEST', 'EU', 'S', b'a')
        self.assertTrue(r['ok'])                   # stored; the 60 s forward check takes it
        self.assertEqual(len(self.bbs._user_msg_q), self.bbs.USER_MSG_Q_MAX)

    def test_prompt_sync(self):
        out = dict(message_type='P', sender='MD2USR', sender_bbs='MD1BBS.#TST.DEU.EU', receiver='MD4FAR',
                   recipient_bbs='MD5BBS.#ABC.DEU.EU', subject='S', msg=b'a\r\n')
        r = self.bbs.submit_prepared(out, sync=True)
        self.assertEqual((r['ok'], r['bid'], r['fwd_bbs'], r['queued']), (True, '42_MD1BBS', ['MD5BBS'], False))
        footered(self, self.stored[0]['msg'], b'a\r')             # PRIO 90: box CLI, kind user; BBS-311: CR
        self.bbs.add_cli_msg_to_fwd_by_id.return_value = None
        r = self.bbs.submit_prepared(out, sync=True)
        self.assertEqual((r['ok'], r['mid'], r['text_key']), (False, 42, 'bbs_err_fwd'))
        self.bbs.new_msg = lambda m: 0
        self.assertEqual(self.bbs.submit_prepared(out)['text_key'], 'bbs_err_store')

    def test_check_address_combined_to(self):
        r = self.bbs.check_address('P', 'MD8USR @ MD9BBS.#AB.DEU.EU')
        self.assertEqual((r['ok'], r['route']), (True, 'fwd'))
        r = self.bbs.check_address('B', 'TEST', 'EU')
        self.assertEqual(r['recipient_bbs'], 'EU')


class TestStage2(unittest.TestCase):
    """ webmail stage 2 (WEB>BBS-7, DEV-Security M4): own PN only, foreign mid like 'not there', delete local """
    def setUp(self):
        b = self.bbs = object.__new__(BBS)
        b._db = self.db = MagicMock()
        rows = {(7, 'MD2USR'): [(7, '7_MD1BBS')]}
        self.db.bbs_get_pn_msg_by_msg_id.side_effect = lambda msg_id, call: rows.get((msg_id, call), [])
        self.db.bbs_del_pn_in_msg_by_IDs.side_effect = \
            lambda ids, call: [(7,)] if (ids, call) == ([7], 'MD2USR') else []

    def test_mark_read_own_only(self):
        self.assertTrue(self.bbs.mark_read('md2usr-3', '7'))
        self.db.bbs_set_in_msg_notNew.assert_called_once_with('7_MD1BBS')
        self.db.bbs_set_in_msg_notNew.reset_mock()
        for call, mid in (('MD3OTH', 7), ('MD2USR', 8), ('MD2USR', 'x'), ('MD2USR', -7), ('MD!X', 7), ('', 7)):
            self.assertFalse(self.bbs.mark_read(call, mid), (call, mid))
        self.db.bbs_set_in_msg_notNew.assert_not_called()

    def test_delete_own_only_local(self):
        self.assertTrue(self.bbs.delete_own('MD2USR', 7))
        self.assertFalse(self.bbs.delete_own('MD3OTH', 7))
        self.assertFalse(self.bbs.delete_own('MD2USR', 0))
        self.assertEqual(self.db.bbs_del_pn_in_msg_by_IDs.call_count, 2)       # mid 0 never reaches the DB
        self.assertFalse(any(n.startswith('bbs_del_out') or 'fwd' in n for n, *_ in self.db.mock_calls))

    def test_delete_own_logged(self):
        # LOGS>BBS-4 W2: a web delete leaves one log line; a refused one none
        with self.assertLogs('BBS', level='INFO') as logs:
            self.bbs.delete_own('md2usr-3', 7)
            self.bbs.delete_own('MD3OTH', 7)
        self.assertEqual([x for x in logs.output if 'deleted' in x and 'MD2USR deleted mail 7' in x],
                         [x for x in logs.output if 'deleted' in x])
        self.assertEqual(len([x for x in logs.output if 'deleted' in x]), 1)


class TestScheduledMailResult(unittest.TestCase):
    """ SCHEDULER>BBS-3: the AutoMail tells the planner what happened: mid / '' (empty) / False (not stored) """
    def setUp(self):
        b = self.bbs = object.__new__(BBS)
        b._logTag = 't: '
        b._port_handler = MagicMock()
        b.new_msg = MagicMock(return_value=17)
        b.add_local_msg_to_fwd_by_id = MagicMock()

    def conf(self, subject='Weekly', text='hello'):
        return dict(msg_conf=dict(subject=subject, raw_msg=text, receiver='MD8USR'), encoding='ASCII')

    def test_results(self):
        self.assertEqual(self.bbs.send_scheduled_mail(self.conf()), 17)
        self.bbs.add_local_msg_to_fwd_by_id.assert_called_once_with(mid=17)
        self.assertEqual(self.bbs.send_scheduled_mail(self.conf(subject='')), '')
        self.assertEqual(self.bbs.send_scheduled_mail(self.conf(text='')), '')
        self.bbs.new_msg.return_value = None
        self.bbs.add_local_msg_to_fwd_by_id.reset_mock()
        self.assertIs(self.bbs.send_scheduled_mail(self.conf()), False)
        self.bbs.add_local_msg_to_fwd_by_id.assert_not_called()          # nothing stored, nothing to forward


if __name__ == '__main__':
    unittest.main()
