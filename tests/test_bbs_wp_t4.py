"""PRIO 153 T4 (bbs_netx.md 3.11, SECURITY>BBS-117): the pure parts - answer parser, WP server, WP ask, FWDNEG LOC /
NETX, K1 keys. Edge cases beside the Testwache tests (test_bbs_wp_ask_server_t4_r80). Invented calls only."""
import cli  # noqa: F401  (import order)
import datetime
import os
import shutil
import tempfile
import unittest

from bbs import bbs_cfg_compat as k1
from bbs import bbs_fwdneg as neg
from bbs import bbs_wp
from bbs import bbs_wp_ask as wa
from bbs import bbs_wp_server as ws

NOW = 1798761600.0
TODAY = datetime.datetime.utcfromtimestamp(NOW)


def row(call, ts=NOW - 86400, **kw):
    return dict(dict(call=call, haddr='MD1BBS.#TST.DEU.EU', zip='12345', name='Ann', qth='Town', changed_date=ts), **kw)


class TestAnswerParser(unittest.TestCase):
    def test_trailer_and_not_found_are_not_counted_as_skipped(self):
        res = bbs_wp.parse_answer('***  MD9XYZ not found.\r***  not found.\r[ From WP @ MD4FBB ]\r', TODAY)
        self.assertEqual((res.rows, res.queries, res.skipped), ([], [], 0))

    def test_queries_in_an_answer_are_not_taken(self):
        res = bbs_wp.parse_answer('MD2ABC ?\r', TODAY)
        self.assertEqual((res.rows, res.queries), ([], []))

    def test_markup_in_qth_drops_the_line(self):
        res = bbs_wp.parse_answer('On 261229 MD5USR @ MD5BBS zip ? Ann (09:14:36)>\r', TODAY)
        self.assertEqual(res.rows, [])
        self.assertEqual(res.skipped, 1)


class TestServer(unittest.TestCase):
    def setUp(self):
        self.clock = [NOW]
        self.data = [row('MD2AAA', locator='AA00AA', A='10.0.0.9', private_note='x')]

    def srv(self):
        return ws.WpServer(lambda: self.data, lambda: self.clock[0], own='MD1BBS')

    def test_only_the_public_fields(self):
        lines, why = self.srv().answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB')
        self.assertEqual(why, 'ok')
        self.assertEqual(lines, ['On 261231 MD2AAA @ MD1BBS.#TST.DEU.EU zip 12345 Ann Town', '[ From WP @ MD1BBS ]'])

    def test_fields_are_cleaned(self):
        self.data = [row('MD2AAA', name='An n\rX', qth='Big\rTown  x', zip=None, haddr='')]
        lines, _why = self.srv().answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB')
        self.assertEqual(lines[0], 'On 261231 MD2AAA @ ? zip ? An Big Town x')    # CR: a blank, never sent
        self.assertNotIn('\r', ''.join(lines))

    def test_ssid_of_the_session_counts_as_the_call(self):
        srv = self.srv()
        self.assertIsNotNone(srv.answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB-1')[0])
        self.assertEqual(srv.answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB-2'), (None, ws.RATE_GAP))

    def test_new_day_new_counts(self):
        srv = self.srv()
        for _ in range(ws.SESSION_DAY):
            srv.answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB')
            self.clock[0] += ws.SESSION_GAP_S
        self.assertEqual(srv.answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB'), (None, ws.RATE_SESSION))
        self.clock[0] += 86400
        self.assertIsNotNone(srv.answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB')[0])

    def test_no_request_counts_nothing(self):
        srv = self.srv()
        self.assertEqual(srv.answer('Hello\rOn 261230 MD5USR/U @ MD5BBS zip ? ? ?\r', 'MD8USR', 'MD2BBB'),
                         (None, ws.NO_REQUEST))
        self.assertIsNotNone(srv.answer('MD2AAA ?\r', 'MD8USR', 'MD2BBB')[0])     # no gap used up

    def test_changes_only_after_30_days_all_again(self):
        srv = self.srv()
        srv.answer('?\r', 'MD8USR', 'MD2BBB')
        self.clock[0] += 31 * 86400
        lines, _why = srv.answer('?\r', 'MD8USR', 'MD2BBB')
        self.assertEqual(len(lines), 2)                         # the whole list again

    def test_request_parser_each_once(self):
        self.assertEqual(ws.parse_request('MD2AAA ?\rmd2aaa ?\rMD2AAA-3 ?\r?\r? \r'), ['MD2AAA', '?'])


class TestAsk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_wpask_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = [NOW]
        self.ask = wa.WpAsk(self.dir, lambda: self.clock[0])

    def test_auto_waits_30_days_after_the_last_run_the_button_not(self):
        self.ask.start('MD4FBB', calls=['MD2ABC'])
        self.ask.cancel('MD4FBB')
        self.assertFalse(self.ask.start('MD4FBB', calls=['MD2ABC'], auto=True))
        self.assertTrue(self.ask.start('MD4FBB', calls=['MD2ABC']))              # the button
        self.ask.cancel('MD4FBB')
        self.clock[0] += wa.RUN_PAUSE_S + 1
        self.assertTrue(self.ask.start('MD4FBB', calls=['MD2ABC'], auto=True))

    def test_one_run_at_a_time(self):
        self.assertTrue(self.ask.start('MD4FBB'))
        self.assertFalse(self.ask.start('MD4FBB'))

    def test_late_answer_is_no_answer(self):
        self.ask.start('MD4FBB', calls=['MD2ABC'])
        self.ask.next_request('MD4FBB')
        self.clock[0] += wa.NO_ANSWER_S + 1
        self.assertFalse(self.ask.answer_in('MD4FBB', 'MD4FBB', ['MD2ABC']))
        self.assertEqual(self.ask.state('MD4FBB')['done'], {'MD2ABC': -1})

    def test_answer_after_end_is_an_update(self):
        self.ask.start('MD4FBB', calls=['MD2ABC'])
        self.ask.next_request('MD4FBB')
        self.ask.end('MD4FBB')
        self.assertFalse(self.ask.answer_in('MD4FBB', 'MD4FBB', ['MD2ABC']))

    def test_gap_from_the_partner(self):
        self.ask.start('MD4FBB', calls=[f'MD2A{c}' for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'] * 1
                       + [f'MD3{c}{d}' for c in 'ABCD' for d in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'], gap_h=2)
        self.ask.next_request('MD4FBB')
        self.ask.answer_in('MD4FBB', 'MD4FBB', [])
        self.clock[0] += 2 * 3600 - 1
        self.assertIsNone(self.ask.next_request('MD4FBB'))
        self.clock[0] += 2
        self.assertTrue(self.ask.next_request('MD4FBB'))

    def test_big_or_broken_state_is_not_read(self):
        path = os.path.join(self.dir, wa.FILE)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('{"runs": {"MD4FBB": {"todo": [' + ','.join(['"A*"'] * 200000) + ']}}}')
        self.assertIsNone(wa.WpAsk(self.dir, lambda: NOW).state('MD4FBB'))
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('{broken')
        self.assertIsNone(wa.WpAsk(self.dir, lambda: NOW).state('MD4FBB'))

    def test_gap_hours(self):
        self.assertEqual([wa.gap_hours(v) for v in (1, 168, 0, 169, True, '6', 6.0)], [1, 168, 6, 6, 6, 6, 6])


class TestFwdneg(unittest.TestCase):
    def test_loc_and_netx_helpers(self):
        self.assertEqual(neg.loc_of(' jo62qm '), 'JO62QM')
        for bad in ('JO62Q', 'SO62QM', 'JO62QY', 'J062QM'):
            self.assertEqual(neg.loc_of(bad), '', bad)
        self.assertEqual(neg.netx_of('status,ROUTES,routes,x-y,u2,' + 'a' * 13), ['status', 'routes'])
        self.assertEqual(len(neg.netx_of(','.join('abcdefghijk'))), neg.NETX_MAX)

    def test_old_offer_encodes_as_before(self):
        lines = neg.encode_offer(neg.new_offer(haddr='MD1BBS.#TST.DEU.EU', pn=True))
        self.assertEqual(lines, ['NEG HADDR MD1BBS.#TST.DEU.EU', 'NEG BIN', 'NEG PN yes', 'NEG BL no', 'NEG END'])

    def test_bad_loc_is_dropped_not_a_protocol_error(self):
        block = neg.OfferBlock()
        for key, value in (('HADDR', 'MD2BBS.#TST.DEU.EU'), ('LOC', '10.0.0.1'), ('NETX', 'status')):
            block.add(key, value)
        offer = block.offer()
        self.assertEqual((offer['loc'], offer['netx']), ('', ['status']))


class TestK1(unittest.TestCase):
    def test_wp_keys(self):
        self.assertFalse(k1.new_key({}, 'wp_server'))
        self.assertTrue(k1.new_key(k1.factory_new_install({}), 'wp_server'))
        self.assertFalse(k1.new_key(k1.factory_new_partner({}), 'wp_ask_auto'))
        self.assertEqual(k1.new_key({'wp_ask_gap_h': 24}, 'wp_ask_gap_h'), 24)
        self.assertEqual(k1.new_key({'wp_ask_gap_h': 0}, 'wp_ask_gap_h'), 6)


if __name__ == '__main__':
    unittest.main()
