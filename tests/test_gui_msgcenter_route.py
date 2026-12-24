"""PRIO 86 E8: the way of a mail from its R: lines (gui/msgcenter/route_model, Tk-free), planned way without
R: lines. Example calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from log_assert import assert_no_logs
from gui.msgcenter import route_model as rm

# newest first, as a BBS writes them; aligned like FBB does (several spaces)
HEADER = (b'Treffen\r\n'
          b'R:261223/1812Z @:MD2BBS.#HH.DEU.EU #:18445 [Hamburg] $:18445-MD5BBS\r\n'
          b'R:261223/1801z @:MD3BBS.#NDS.DEU.EU                 $:18445-MD5BBS\r\n'
          b'R:261223/1755Z 18445@MD5BBS.#BY.DEU.EU BPQK6.0.23\r\n'
          b'\r\n'
          b'From: MD5ABC@MD5BBS.#BY.DEU.EU\r\nTo: MD1HST@MD1BBS\r\n')


class TestPath(unittest.TestCase):
    def test_travel_direction_with_times(self):
        hops = rm.path_hops(HEADER)
        self.assertEqual([h['bbs'] for h in hops], ['MD5BBS', 'MD3BBS', 'MD2BBS'])
        self.assertEqual(hops[0]['time'], '23.12. 17:55')
        self.assertEqual(hops[0]['address'], 'MD5BBS.#BY.DEU.EU')

    def test_bad_lines_are_skipped_quietly(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            hops = rm.path_hops(b'R:261223/1812Z\r\nR:garbage\r\nR:261223/1801Z @:MD3BBS.#NDS.DEU.EU $:1-MD3BBS')
        self.assertEqual([h['bbs'] for h in hops], ['MD3BBS'])
        # an origin line with only two parts (no software tag): bbs_fnc.parse_path_line would log an ERROR
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            hops = rm.path_hops(b'R:261223/1801Z @:MD3BBS.#NDS $:1-MD2BBS\rR:261223/1740Z 1@MD2BBS.#HH.DEU.EU')
        self.assertEqual([h['bbs'] for h in hops], ['MD2BBS', 'MD3BBS'])
        self.assertEqual(hops[0]['time'], '23.12. 17:40')

    def test_host_not_at_the_second_place(self):
        """ R49-MC-1: a host part after other fields (e.g. a box that writes its number first) is still found """
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            hops = rm.path_hops(b'R:261223/1801Z #:18445 @:MD3BBS.#NDS.DEU.EU $:1-MD2BBS')
        self.assertEqual([h['bbs'] for h in hops], ['MD3BBS'])
        self.assertEqual(rm.path_hops(None), [])
        self.assertEqual(rm.path_hops('R:261223/1801Z @:MD3BBS.#NDS $:1-MD3BBS'), [{'bbs': 'MD3BBS',
                         'address': 'MD3BBS.#NDS', 'time': '23.12. 18:01'}])


class TestRoute(unittest.TestCase):
    def kinds(self, routes):
        return [(h['bbs'], h['kind'], h['used']) for h in routes[0]]

    def test_received_mail_ends_at_us(self):
        routes = rm.mail_route({'header': HEADER}, 'MD1BBS')
        self.assertEqual(self.kinds(routes), [('MD5BBS', 'sender', True), ('MD3BBS', 'digi', True),
                                              ('MD2BBS', 'digi', True), ('MD1BBS', 'own', True)])
        self.assertEqual(routes[0][0]['call'], 'MD5BBS\n23.12. 17:55')       # the time under the call
        self.assertIn('MD5BBS 23.12. 17:55 → MD3BBS', rm.route_summary(routes))

    def test_own_stamp_already_there(self):
        routes = rm.mail_route({'header': HEADER}, 'MD2BBS')
        self.assertEqual(self.kinds(routes)[-1], ('MD2BBS', 'own', True))
        self.assertEqual(len(routes[0]), 3)

    def test_passing_through_waits_for_the_partner(self):
        routes = rm.mail_route({'header': HEADER, 'to_bbs': 'MD7BBS.#SH.DEU.EU'}, 'MD1BBS', partner='MD6BBS')
        self.assertEqual(self.kinds(routes)[-3:], [('MD1BBS', 'own', True), ('MD6BBS', 'digi', False),
                                                   ('MD7BBS', 'dest', False)])

    def test_planned_way_without_r_lines(self):
        routes = rm.mail_route({'to_bbs': b'MD7BBS.#SH.DEU.EU'}, 'MD1BBS', partner='MD2BBS')
        self.assertEqual(self.kinds(routes), [('MD1BBS', 'own', True), ('MD2BBS', 'digi', False),
                                              ('MD7BBS', 'dest', False)])
        self.assertEqual(self.kinds(rm.mail_route({'to_bbs': 'MD7BBS'}, 'MD1BBS')),
                         [('MD1BBS', 'own', True), ('MD7BBS', 'dest', False)])
        self.assertEqual(rm.mail_route({'to_bbs': 'MD1BBS'}, 'MD1BBS'), [])      # local mail: nothing to draw
        self.assertEqual(rm.mail_route({}, ''), [])
        self.assertIsNone(rm.route_summary([]))

    def test_long_chain_is_cut_in_the_middle(self):
        lines = b''.join(b'R:261223/1%03dZ @:MD%dBBS.#X.EU $:1-MD9BBS\r' % (i, i) for i in range(20, 0, -1))
        hops = rm.mail_route({'header': lines}, 'MD0BBS')[0]
        self.assertLessEqual(len(hops), rm.ROUTE_MAX_HOPS + 1)
        self.assertEqual(hops[0]['bbs'], 'MD1BBS')
        self.assertEqual(hops[1]['bbs'], '…')
        self.assertEqual(hops[-1]['bbs'], 'MD0BBS')

    def test_draws_with_the_aprs_schema_model(self):
        from ax25aprs.aprs_msg_route import layout_routes, route_graph
        routes = rm.mail_route({'header': HEADER}, 'MD1BBS')
        nodes, edges = route_graph(routes)
        self.assertEqual(len(nodes), 4)
        self.assertEqual(len(edges), 3)
        self.assertEqual(sorted(c for c, _r in layout_routes(routes).values()), [0, 1, 2, 3])


if __name__ == '__main__':
    unittest.main()
