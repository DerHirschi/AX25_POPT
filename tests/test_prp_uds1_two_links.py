"""
R66 bug hunt (OPT 29): two PRP links to the same partner share the hub's one sender per partner. The first link
owns it until it goes down; a second link neither overwrites it nor tears it down, and its frames still reach the
hub. Before, the second link replaced the sender and closing either one called hub.link_down for both.
Calls made up (MD<n>xxx); the hub is a recording stand-in.
"""
import unittest

from tests.prp_uds1_link import PrpEnd


class _Hub:
    def __init__(self):
        self.senders, self.downs, self.payloads = {}, [], []

    def set_link(self, partner, send, own_call=''):
        self.senders[partner] = send

    def link_down(self, partner):
        self.downs.append(partner)
        self.senders.pop(partner, None)

    def on_payload(self, partner, payload, sysop_ok):
        self.payloads.append((partner, bytes(payload)))

    def tick(self):
        pass


def _end(hub):
    end = PrpEnd('MD1AAA', hub)
    end.to_call_str = 'MD2BBB'
    end.peer_logged_in = True
    return end


class TwoLinksTest(unittest.TestCase):
    def setUp(self):
        self.hub = _Hub()
        self.first, self.second = _end(self.hub), _end(self.hub)
        self.first.prp_userdb_sync.task()
        self.second.prp_userdb_sync.task()

    def tearDown(self):
        for end in (self.first, self.second):
            end.prp_userdb_sync.close()

    def test_second_link_keeps_the_first_sender(self):
        self.assertEqual(self.hub.senders['MD2BBB'], self.first.prp_userdb_sync.send)

    def test_closing_the_second_leaves_the_first(self):
        self.second.prp_userdb_sync.close()
        self.assertEqual(self.hub.downs, [])
        self.assertEqual(self.hub.senders['MD2BBB'], self.first.prp_userdb_sync.send)

    def test_frames_on_the_second_link_reach_the_hub(self):
        self.second.prp_userdb_sync.handle_rx(True, b'UDS1 test')
        self.assertEqual(self.hub.payloads, [('MD2BBB', b'UDS1 test')])

    def test_counter_check_second_takes_over_after_the_first_is_down(self):
        self.first.prp_userdb_sync.close()
        self.assertEqual(self.hub.downs, ['MD2BBB'])
        self.second.prp_userdb_sync.task()
        self.assertEqual(self.hub.senders['MD2BBB'], self.second.prp_userdb_sync.send)

    def test_counter_check_second_without_login_gets_nothing_through(self):
        self.second.peer_logged_in = False
        self.second.prp_userdb_sync.handle_rx(True, b'UDS1 test')
        self.assertEqual(self.hub.payloads, [])


if __name__ == '__main__':
    unittest.main()
