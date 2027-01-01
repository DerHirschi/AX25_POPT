""" PRIO 211 (user 31.12., KOORDINATION>BBS-312): the charset of PR mails in the message center.
Reading: Auto reads as GCV-55 decides (valid UTF-8 is UTF-8, else CP437); the old guess (cp1252 / latin-1) only
where CP437 is plainly wrong. Writing: Auto of a PR mail - a) the hand value of the station in the user DB,
b) the charset of the mail answered, c) the station's found / station ID value, d) UTF-8; a hand choice in the
window always wins and is never changed by the window again, never written into the user DB. Bulletins as before.
Invented calls MD<n>xxx only. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from bbs import bbs_msg_charset as mc
from bbs.bbs_charset import display_text
from gui.bbs_gui.compose_charset import ComposeCharset, addressee_call

TEXT = 'Grüße aus Köln'
BOX = '┌──┐ Grüße\r└──┘'                   # CP437 with box drawing


class TestReading(unittest.TestCase):
    def test_found_per_mail(self):
        self.assertEqual(mc.mail_charset(TEXT.encode('utf-8')), 'UTF-8')
        self.assertEqual(mc.mail_charset(TEXT.encode('cp437')), 'CP437')
        self.assertEqual(mc.mail_charset(BOX.encode('cp437')), 'CP437')
        self.assertIsNone(mc.mail_charset(b'plain ASCII 73'))                 # plain ASCII: the default stays
        self.assertIsNone(mc.mail_charset(b''))

    def test_old_guess_only_where_cp437_is_wrong(self):
        self.assertEqual(mc.mail_charset(TEXT.encode('latin-1')), 'LATIN_1')     # ä ö ü ß of latin-1
        self.assertEqual(mc.mail_charset('Grüße, 5 € MD1ABC'.encode('cp1252')), 'cp1252')
        self.assertEqual(mc.mail_charset('Straße'.encode('cp437')), 'CP437')     # ß (0xE1) only: CP437 stays

    def test_auto_reads_the_found_charset(self):
        for raw in (TEXT.encode('utf-8'), TEXT.encode('cp437'), TEXT.encode('latin-1'), BOX.encode('cp437')):
            with self.subTest(raw=raw):
                self.assertIn(mc.decode_body(raw), (TEXT, BOX))

    def test_counter_check_box_drawing_was_latin1(self):
        """ GCV-69: a CP437 box drawing (0xC4 is its line sign, not the latin-1 A umlaut) reads as CP437 """
        # before: a CP437 text with box drawing but no 0x80-0x9F byte read as latin-1 (display_text)
        raw = '┌──┐ ok'.encode('cp437')
        self.assertNotEqual(display_text(raw), '┌──┐ ok')
        self.assertEqual(mc.decode_body(raw), '┌──┐ ok')

    def test_auto_label(self):
        self.assertEqual(mc.auto_label('CP437'), 'Auto (CP437)')
        self.assertEqual(mc.auto_label('cp1252'), 'Auto (LATIN_1)')
        self.assertEqual(mc.auto_label(''), 'Auto')
        self.assertTrue(mc.is_auto('Auto (UTF-8)') and mc.is_auto('Auto') and not mc.is_auto('UTF-8'))


class TestReplyOrder(unittest.TestCase):
    """ rule 2 a-d, each alone """
    def test_a_hand_value_of_the_station_wins(self):
        self.assertEqual(mc.out_charset(('LATIN_1', 'manual'), 'CP437'), 'LATIN_1')

    def test_b_the_mail_answered(self):
        self.assertEqual(mc.out_charset(('UTF-8', 'auto'), 'CP437'), 'CP437')
        self.assertEqual(mc.out_charset(None, 'CP437'), 'CP437')

    def test_c_the_station_found_or_sid(self):
        self.assertEqual(mc.out_charset(('CP437', 'auto'), ''), 'CP437')
        self.assertEqual(mc.out_charset(('LATIN_1', 'sid'), ''), 'LATIN_1')

    def test_d_utf8(self):
        self.assertEqual(mc.out_charset(None, ''), 'UTF-8')
        self.assertEqual(mc.out_charset(('CP437', ''), ''), 'UTF-8')          # never set: the class default only

    def test_counter_check_old_reply_was_utf8(self):
        self.assertEqual(mc.out_encoding('Auto'), 'UTF-8')                    # the old way for a CP437 mail
        cc = ComposeCharset(TEXT.encode('cp437'), 'Auto')
        self.assertEqual(cc.effective('P'), 'CP437')


class TestComposeWindowModel(unittest.TestCase):
    def test_reply_follows_the_mail(self):
        cc = ComposeCharset(TEXT.encode('cp437'), 'Auto')
        self.assertEqual((cc.effective('P'), cc.label('P')), ('CP437', 'Auto (CP437)'))
        self.assertEqual(cc.entries('P')[0], 'Auto (CP437)')

    def test_read_in_a_fixed_charset(self):
        self.assertEqual(ComposeCharset(TEXT.encode('latin-1'), 'LATIN_1').effective('P'), 'LATIN_1')

    def test_bulletins_as_before(self):
        cc = ComposeCharset(TEXT.encode('cp437'), 'Auto')
        cc.station_came('MD2ABC', {'encoding': 'LATIN_1', 'src': 'manual'})
        self.assertEqual(cc.effective('B'), 'UTF-8')

    def test_new_mail_rule_3_without_b(self):
        cc = ComposeCharset()
        self.assertEqual(cc.effective('P'), 'UTF-8')
        self.assertTrue(cc.station_came('MD2ABC', {'encoding': 'CP437', 'src': 'auto'}))
        self.assertEqual(cc.effective('P'), 'CP437')
        cc.station_came('MD3XYZ', {'encoding': 'LATIN_1', 'src': 'manual'})     # addressee changed
        self.assertEqual(cc.effective('P'), 'LATIN_1')
        cc.station_came('MD4QRP', None)                                       # no entry
        self.assertEqual(cc.effective('P'), 'UTF-8')

    def test_hand_choice_stays_on_addressee_change(self):
        cc = ComposeCharset()
        cc.pick('KOI8-R')
        self.assertFalse(cc.station_came('MD2ABC', {'encoding': 'CP437', 'src': 'manual'}))
        self.assertEqual((cc.effective('P'), cc.label('P')), ('KOI8-R', 'KOI8-R'))
        cc.pick('Auto (UTF-8)')                                               # automatic again
        self.assertEqual(cc.effective('P'), 'CP437')

    def test_draft_keeps_its_charset(self):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        cc = BBS_newMSG._draft_charset({'enc': 'CP437'})
        cc.station_came('MD2ABC', {'encoding': 'UTF-8', 'src': 'manual'})
        self.assertEqual(cc.effective('P'), 'CP437')
        reply = BBS_newMSG._draft_charset({'enc': 'Auto', 'answered_charset': 'CP437'})
        self.assertEqual(reply.effective('P'), 'CP437')

    def test_addressee_call(self):
        self.assertEqual(addressee_call('md2abc@MD1BBS.#BAY.DEU.EU'), 'MD2ABC')
        self.assertEqual(addressee_call(' MD3XYZ-2 '), 'MD3XYZ-2')
        for bad in ('', 'x', 'MD2ABC DEF', 'MD2!X@WW'):
            self.assertEqual(addressee_call(bad), '', bad)


class TestMessageCenterReply(unittest.TestCase):
    def test_reply_carries_what_the_mail_was_read_in(self):
        from gui.msgcenter import center_win
        mail = {'typ': 'P', 'msg': TEXT.encode('cp437'), 'enc': 'Auto', 'from_call': 'MD2ABC', 'from_bbs': 'MD1BBS',
                'to_call': 'MD1USR', 'subject': b'Test', 'time': ''}
        with mock.patch.object(center_win, 'quote_cfg', return_value={'on': True, 'max_lines': 0, 'cut_old': 0}):
            draft = center_win.compose_msg('reply', mail)
        self.assertEqual(draft['answered_charset'], 'CP437')
        self.assertIn(TEXT, draft['msg'])


class TestAddresseeQuery(unittest.TestCase):
    """ bbs.addressee_charset (freigegeben 31.12.): two fields only, read only, both empty for an unknown or invalid
        call, operator yes / viewer no - locally and from the net """
    ENT = NS(call_str='MD2ABC', encoding_src='manual', Encoding='LATIN_1', Name='Secretname', QTH='Secretqth',
             PRmail='x@y', Sysop_Call='MD2ABC')
    EMPTY = {'encoding': '', 'src': ''}

    def core(self, entry=None, boom=False):
        def get_entry(call, add_new=True):
            self.asked.append((call, add_new))
            if boom:
                raise RuntimeError('Secretname broke')
            return entry if call in ('MD2ABC', 'MD2ABC-7') else None
        self.asked = []
        return NS(get_userDB=lambda: NS(get_entry=get_entry))

    def test_two_fields_only(self):
        from bbs import bbs_ui_port_msg as up
        got = up._addressee_charset(self.core(self.ENT), 'md2abc')
        self.assertEqual(got, {'encoding': 'LATIN_1', 'src': 'manual'})
        self.assertEqual(set(got), {'encoding', 'src'})
        self.assertNotIn('Secret', repr(got))
        self.assertEqual(self.asked, [('MD2ABC', False)])       # read only: never creates an entry

    def test_ssid_as_the_user_db(self):
        from bbs import bbs_ui_port_msg as up
        up._addressee_charset(self.core(self.ENT), ' md2abc-7 ')
        self.assertEqual(self.asked, [('MD2ABC-7', False)])     # get_entry falls back to the base call itself

    def test_unknown_invalid_or_broken_gives_both_empty(self):
        from bbs import bbs_ui_port_msg as up
        core = self.core(self.ENT)
        for call in ('MD3XYZ', '', None, 'MD2 ABC', 'MD2ABC;', 'ÄÖÜ', 'X' * 13, 7, b'MD2ABC'):
            with self.subTest(call=call):
                self.assertEqual(up._addressee_charset(core, call), self.EMPTY)
        got = up._addressee_charset(self.core(boom=True), 'MD2ABC')
        self.assertEqual(got, self.EMPTY)
        self.assertEqual(up._addressee_charset(NS(), 'MD2ABC'), self.EMPTY)
        self.assertEqual(up._addressee_charset(self.core(NS(call_str='MD2ABC')), 'MD2ABC'), self.EMPTY)

    def test_registered_for_operator_local(self):
        from core.ui_port.queries import QUERIES
        import bbs.bbs_ui_port_msg  # noqa: F401  (registers)
        q = QUERIES['bbs.addressee_charset']
        self.assertEqual((q.role, q.local_only), ('operator', True))


class TestAddresseeRights(unittest.TestCase):
    """ the facade: operator and admin yes, viewer no; from the net the same (remote admin = local, the role decides);
        the counter check: without its inventory line the inventory test is red """
    def setUp(self):
        from tests.test_ui_port_s2_facade import fake_core
        import bbs.bbs_ui_port_msg  # noqa: F401
        self.core = fake_core()
        ent = TestAddresseeQuery.ENT
        self.core.get_userDB = lambda: NS(get_entry=lambda call, add_new=True: ent if call == 'MD2ABC' else None)

    def ask(self, role, origin, name='bbs.addressee_charset', args=None):
        """ ('ok', answer) / ('refused', text): the query from another thread, the core's tasker rounds here """
        from tests.test_ui_port_s2_facade import in_thread, rq, tasker_round
        th, box = in_thread(lambda: rq(self.core, role, name, {'call': 'MD2ABC'} if args is None else args,
                                       origin=origin))
        for _ in range(200):
            tasker_round(self.core)
            th.join(0.01)
            if not th.is_alive():
                break
        if 'error' in box:
            return 'refused', str(box['error'])
        return 'ok', dict(box['value'])

    def test_role_decides_as_for_the_compose_window(self):
        """ operator and admin locally, viewer never; from the net the remote admin (= local, FERN-ADMIN), a remote
            operator refused - exactly like bbs.compose_cfg, the window's own query of the same class """
        want = {('local', 'admin'): True, ('local', 'operator'): True, ('local', 'viewer'): False,
                ('net', 'admin'): True, ('net', 'operator'): False, ('net', 'viewer'): False}
        for (origin, role), ok in want.items():
            with self.subTest(origin=origin, role=role):
                got, val = self.ask(role, origin)
                self.assertEqual(got == 'ok', ok, val)
                if ok:
                    self.assertEqual(val, {'encoding': 'LATIN_1', 'src': 'manual'})
                self.assertEqual(self.ask(role, origin, 'bbs.compose_cfg', {})[0], got)

    def test_counter_check_without_the_inventory_line(self):
        import rights_facade_inventory as inv
        from rights_facade_inventory_lib import current
        self.assertEqual(inv.INVENTORY.get('bbs.addressee_charset'), 'Q:operator:local')
        without = {k: v for k, v in inv.INVENTORY.items() if k != 'bbs.addressee_charset'}
        self.assertEqual(sorted(set(current()) - set(without)), ['bbs.addressee_charset'])


if __name__ == '__main__':
    unittest.main()
