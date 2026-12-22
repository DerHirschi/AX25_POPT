"""
PRIO 32 M4: route of an APRS message (ax25aprs/aprs_msg_route.py) and the schema canvas.
Calls MD<n>xxx; positions are made up.
"""
import unittest

from ax25aprs.aprs_msg_route import (APRS_IS_NODE, ROUTE_MAX_HOPS, is_alias, layout_routes, message_route,
                                     own_route, route_graph)

POS = {'MD1ABC': (50.0, 8.0), 'MD2DIG': (50.2, 8.3), 'MD9OWN': (50.5, 8.5), 'MD3IG': (51.0, 9.0)}


def kinds(route):
    return [(h['call'], h['kind'], h['used']) for h in route]


class TestMessageRoute(unittest.TestCase):
    def test_rf_with_trace_and_rest(self):
        pack = {'from': 'MD1ABC', 'path': ['MD2DIG', 'WIDE1*', 'WIDE2-1'], 'port_id': '1'}
        route = message_route(pack, 'MD9OWN', POS)
        self.assertEqual(kinds(route), [('MD1ABC', 'sender', True), ('MD2DIG', 'digi', True),
                                        ('WIDE2-1', 'unused', False), ('MD9OWN', 'own', True)])
        self.assertEqual(route[-1]['port'], '1')
        self.assertEqual(route[1]['pos'], (50.2, 8.3))
        self.assertIsNone(route[2]['pos'])

    def test_alias_without_call_and_direct(self):
        route = message_route({'from': 'MD1ABC', 'path': ['WIDE1-1*'], 'port_id': '0'}, 'MD9OWN')
        self.assertEqual([h['kind'] for h in route], ['sender', 'alias', 'own'])
        route = message_route({'from': 'MD1ABC', 'path': [], 'port_id': '0'}, 'MD9OWN')
        self.assertEqual([h['kind'] for h in route], ['sender', 'own'])

    def test_aprs_is_q9(self):
        pack = {'from': 'MD1ABC', 'path': ['MD2DIG*', 'WIDE2-1', 'qAR', 'MD3IG'], 'via': 'MD3IG',
                'port_id': 'I-NET'}
        route = message_route(pack, 'MD9OWN', POS)
        self.assertEqual(kinds(route), [('MD1ABC', 'sender', True), ('MD2DIG', 'digi', True),
                                        ('MD3IG', 'igate', True), (APRS_IS_NODE, 'aprs-is', True),
                                        ('MD9OWN', 'own', True)])
        self.assertIsNone(route[3]['pos'])
        self.assertIsNone(route[-1]['port'])
        # client on the server (qAC): no IGate hop; TCPIP is no station
        route = message_route({'from': 'MD1ABC', 'path': ['TCPIP*', 'qAC', 'T2TEST'], 'port_id': 'I-NET'}, 'MD9OWN')
        self.assertEqual([h['kind'] for h in route], ['sender', 'aprs-is', 'own'])

    def test_bad_input_and_limits(self):
        self.assertEqual([h['kind'] for h in message_route(None)], ['sender', 'own'])
        route = message_route({'from': 'MD1ABC', 'path': [f'MD{n}X*' for n in range(30)]}, 'MD9OWN',
                              positions=lambda c: 1 / 0)
        self.assertEqual(len(route), ROUTE_MAX_HOPS)
        self.assertEqual(route[-1]['kind'], 'own')
        self.assertTrue(all(h['pos'] is None for h in route))
        self.assertTrue(is_alias('WIDE2-2') and is_alias('TRACE3*') and not is_alias('MD2DIG'))


class TestOwnRoute(unittest.TestCase):
    def test_planned_and_heard(self):
        route = own_route('MD9OWN', 'MD1ABC', 'WIDE1-1,WIDE2-1', '1', heard=['WIDE1-1'])
        self.assertEqual(kinds(route), [('MD9OWN', 'own', True), ('WIDE1-1', 'alias', True),
                                        ('WIDE2-1', 'alias', False), ('MD1ABC', 'dest', False)])
        route = own_route('MD9OWN', 'MD1ABC', '', 'I-NET')
        self.assertEqual([h['kind'] for h in route], ['own', 'aprs-is', 'dest'])


class TestGraph(unittest.TestCase):
    def test_merge_two_copies(self):
        rf = message_route({'from': 'MD1ABC', 'path': ['MD2DIG*'], 'port_id': '1'}, 'MD9OWN', POS)
        inet = message_route({'from': 'MD1ABC', 'path': ['MD2DIG*', 'qAR', 'MD3IG'], 'port_id': 'I-NET'},
                             'MD9OWN', POS)
        nodes, edges = route_graph([rf, inet])
        self.assertEqual(set(nodes), {'MD1ABC', 'MD2DIG', 'MD9OWN', 'MD3IG', APRS_IS_NODE})
        primary = {(e['a'], e['b']) for e in edges if e['primary']}
        self.assertEqual(primary, {('MD1ABC', 'MD2DIG'), ('MD2DIG', 'MD9OWN')})
        self.assertEqual(len(edges), 5)
        grid = layout_routes([rf, inet])
        self.assertEqual(grid['MD2DIG'], (1, 0))            # shared node stays in the first row
        self.assertEqual(grid['MD3IG'], (2, 1))
        self.assertEqual(grid['MD9OWN'], (4, 0))             # the end of all ways: last column


class TestSchema(unittest.TestCase):
    def test_canvas_draws_and_clicks(self):
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        from gui.aprs.guiAPRS_SMS.route_schema import RouteSchema, to_map
        clicked = []
        schema = RouteSchema(root, on_click=clicked.append, width=400, height=150)
        schema.pack()
        routes = [message_route({'from': 'MD1ABC', 'path': ['MD2DIG*', 'WIDE2-1'], 'port_id': '1'}, 'MD9OWN', POS)]
        schema.set_routes(routes)
        root.update()
        ovals = schema.find_withtag('n:MD2DIG')
        self.assertTrue(ovals)
        x1, y1, x2, y2 = schema.coords(ovals[0])
        schema.event_generate('<Motion>', x=int((x1 + x2) / 2), y=int((y1 + y2) / 2))
        schema.event_generate('<Button-1>', x=int((x1 + x2) / 2), y=int((y1 + y2) / 2))
        root.update()
        self.assertEqual(clicked, ['MD2DIG'])
        nodes, positions, edges = to_map(routes)
        self.assertEqual(set(positions), {'MD1ABC', 'MD2DIG', 'MD9OWN'})       # WIDE2-1 has no position
        self.assertEqual(nodes['MD9OWN'].kind, 'own')
        self.assertEqual({(e.a, e.b) for e in edges}, {('MD1ABC', 'MD2DIG')})
        schema.set_routes([])
        self.assertEqual(schema.find_all(), ())


if __name__ == '__main__':
    unittest.main()
