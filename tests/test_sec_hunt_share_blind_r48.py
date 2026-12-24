"""
Security re-check NETROM-15 (fa0dfebdd): residual attack with a forged source IP and a BLIND L2 link.
AX.25 over AXIP has no handshake secret: a SABM with a forged UDP sender gets a UA to the forged address, the
attacker never needs to see it. So 'bound only over its own link' still binds the attacker's call to the victim's
address. Secure expectation: the healthy victim link is not locked. Red = the attack works.
"""
import unittest

from tests.test_sec_hunt_share_r48 import (_Base, VICTIM, VICTIM_ADDR, ATT1, rsim, l3rtt_from)


class TestBlindSpoofedLink(_Base):

    def test_blind_link_from_victim_address_locks_victim(self):
        victim = self.peer(VICTIM)
        victim.conn = rsim.FakeConn(self.eng, 'MD1NOD', VICTIM)
        victim.conn.axip_add = VICTIM_ADDR
        victim.set_link_state('up')
        att = self.peer(ATT1)
        att.conn = rsim.FakeConn(self.eng, 'MD1NOD', ATT1)      # blind SABM, forged sender = victim address
        att.conn.axip_add = VICTIM_ADDR
        att.set_link_state('up')
        self.eng.links._requests.clear()
        self.ui(VICTIM, VICTIM_ADDR)        # the victim's real NODES
        self.ui(ATT1, VICTIM_ADDR)          # forged NODES, same forged sender
        for _ in range(3):
            self.eng.l3.rx_frame(att, l3rtt_from(VICTIM))     # blind I-frames on the forged link
        self.assertFalse(self.share.locked(victim), 'victim locked over a blind forged L2 link')
        # (b) NETROM-16: only the link with the anomalies (ATT1) is cut; the victim's running link stays
        # links._requests holds (action, peer.conn)
        self.assertNotIn(VICTIM, [getattr(c, 'to_call_str', '') for a, c in self.eng.links._requests
                                  if a == 'disconnect'],
                         'victim link cut over a blind forged L2 link')


if __name__ == '__main__':
    unittest.main()
