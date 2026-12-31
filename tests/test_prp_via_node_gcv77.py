""" GCV-77 (A, LIVE, KOORDINATION>PRP-162): after a connect on over a node to a PoPT station the PRP side bar said
"no PRP station on this channel" and no handshake was possible. Here the way of the user in the 207 pair: the
user's PoPT (U) connects to the node MD2TND and there 'C MD2TBX' (a PoPT box, its SID after the link line); then
what the side bar of U reads (prp.chan_states) and its manual handshake (prp.chan_handshake).
PRP handbook: the side bar offers the handshake on every user channel - for a station the list does not take
(no PoPT identity seen yet) the handshake only (R56 2b), so a station that is PoPT behind a node can always be
asked. Forms real and delay (U is a real PoPT); the mock-up form has no user instance.
The node way of the pair is a local link in the host of S (node CLI 'C MD2TBX'): no PRP runs over it by design
(LocalLinkSession._init_prp), so the handshake is checked on the direct way. """
import time
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, T

HOOKS = 'prp_gcv77_hooks:'


class _ViaNode(PairCase):
    USERS = {'MD1TVA': {}, 'MD1TVC': {}}

    def setUp(self):
        if self.FORM == 'mock':
            self.skipTest('needs the user instance (real / delay)')

    def u_hook(self, fn: str, **args):
        got = self.pair.u.cmd('hook', fn=HOOKS + fn, args=args)
        self.assertIn('result', got, got)
        return got['result']

    def wait_hs(self, own: str) -> dict:
        end, st = time.monotonic() + T, {}
        while time.monotonic() < end:
            st = self.u_hook('hs_state', own=own)
            if st.get('hs') or st.get('pending') is None:
                break
            time.sleep(0.3)
        return st

    def test_side_bar_has_the_channel_after_the_connect_on(self):
        s = self.pair.via_node('MD1TVA', BOX_CALL)
        got = self.u_hook('chan_rows', own='MD1TVA')
        self.assertIsNotNone(got.get('conn'), got)
        self.assertTrue(got['prp'], 'the connection of the channel has no PRP link: %r' % got)
        self.assertTrue(got['user_channel'], 'not a user channel: %r' % got)
        self.assertIsNotNone(got['row'], 'prp.chan_states has no row - the side bar says "no PRP station": %r'
                             % got)
        s.disc()

    def test_manual_handshake_direct_station_without_cli(self):
        """ the user's calls of U have no CLI (NO-CLI, an operator's terminal): handbook "Handshake starten ...
        geht immer" - before GCV-77 the handshake had no own identity and did not start """
        s = self.pair.connect('MD1TVC', BOX_CALL)
        self.assertEqual(self.u_hook('cli_of', own='MD1TVC')['cli_type'], 'NO-CLI')
        self.assertTrue(self.u_hook('handshake', own='MD1TVC').get('started'))
        self.assertTrue(self.wait_hs('MD1TVC').get('hs'), 'no PRP handshake with the PoPT box')
        s.disc()

globals().update(form_classes(_ViaNode, forms=('real', 'delay')))


if __name__ == '__main__':
    unittest.main()
