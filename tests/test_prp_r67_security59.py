"""
R67 polish (SECURITY>PRP-59 KANN, KOORDINATION>PRP-67 point 1):
- auto_login: a state manager that raises on get_remote('login_ok') ends the auto login with False and one log
  line, not with an exception out of the handshake.
- OPT 29 on a second PRP link to the same partner: there is no answer path (our fetch runs on the first link), so
  sysop_ok decides by the peer's login on this link alone, without the "sync state unreadable" exception path.
Calls made up (MD<n>xxx), no password is used (cmd_login_request is replaced).
"""
import unittest
from types import SimpleNamespace

from cfg.log_helpers import _THROTTLE
from prp.prp_remote import PRPremote
from tests.log_assert import assert_no_logs
from tests.prp_uds1_link import PrpEnd
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret


def _remote(get_remote):
    r = PRPremote.__new__(PRPremote)
    sent = []
    r.__dict__.update(_state_manager=SimpleNamespace(get_remote=get_remote, pending_states={}),
                      _to_call_str='MD2BBB', no_auto_login_once=False, _uid='MD2BBB-t',
                      _rights=SimpleNamespace(get_prp_auto_login=lambda c: True, get_auth_password=lambda c: 'x',
                                              get_prp_secret=secret_of(lambda c: 'x'),
                                              get_sys_password=lambda c: None),
                      _call_unproven=lambda: False,
                      cmd_login_request=lambda password='': sent.append(1) or True)
    return r, sent


def _broken(key):
    raise RuntimeError('state manager gone')


class AutoLoginStateErrorTest(unittest.TestCase):
    def setUp(self):
        prop = PRPremote.is_handshake
        PRPremote.is_handshake = property(lambda _s: True)
        self.addCleanup(setattr, PRPremote, 'is_handshake', prop)
        _THROTTLE.reset()

    def test_unreadable_login_state_is_no_auto_login(self):
        r, sent = _remote(_broken)
        with self.assertLogs('PoPT', level='ERROR') as cm:
            self.assertFalse(r.auto_login())
        self.assertEqual(sent, [])
        self.assertIn('login state unreadable', cm.output[0])

    def test_counter_check_readable_state_logs_in(self):
        r, sent = _remote(lambda key: None)
        self.assertTrue(r.auto_login())
        self.assertEqual(sent, [1])


class _Hub:
    """ a hub without link_state and partners: any use of the answer path raises """

    def __init__(self):
        self.senders, self.payloads = {}, []

    def set_link(self, partner, send, own_call='', z3=False):
        self.senders[partner] = send

    def link_down(self, partner):
        self.senders.pop(partner, None)

    def on_payload(self, partner, payload, sysop_ok):
        self.payloads.append((partner, bytes(payload), sysop_ok))

    def tick(self):
        pass


def _end(hub):
    end = PrpEnd('MD1AAA', hub)
    end.to_call_str = 'MD2BBB'
    end.we_logged_in = True
    return end


class SecondLinkAnswerPathTest(unittest.TestCase):
    def setUp(self):
        _THROTTLE.reset()
        self.hub = _Hub()
        self.first, self.second = _end(self.hub), _end(self.hub)
        self.first.prp_userdb_sync.task()
        self.second.prp_userdb_sync.task()

    def tearDown(self):
        for end in (self.first, self.second):
            end.prp_userdb_sync.close()

    def test_second_link_data_without_peer_login_quietly_refused(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.second.prp_userdb_sync.handle_rx(True, b'UDS1 DATA x')
        self.assertEqual(self.hub.payloads, [('MD2BBB', b'UDS1 DATA x', False)])

    def test_second_link_peer_login_here_counts(self):
        self.second.peer_logged_in = True
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.second.prp_userdb_sync.handle_rx(True, b'UDS1 DATA x')
        self.assertEqual(self.hub.payloads, [('MD2BBB', b'UDS1 DATA x', True)])

    def test_counter_check_first_link_still_asks_the_hub(self):
        # the first link keeps its answer path: with this hub it fails closed and says so
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.first.prp_userdb_sync.handle_rx(True, b'UDS1 DATA x')
        self.assertEqual(self.hub.payloads, [('MD2BBB', b'UDS1 DATA x', False)])
        self.assertIn('sync state unreadable', '\n'.join(cm.output))


if __name__ == '__main__':
    unittest.main()
