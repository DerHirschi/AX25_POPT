"""
N132 second sequence (user 26.12., anonymised): two hops, the second one over an XRouter node that answers without
'***' and with its prefix in the order CALL:ALIAS}. Both hops are taken. The failure answers of the same format end
the expectation: the channel stays at the last safe hop and takes no call from a late line.
"""
import unittest

from test_ax25_fwd_connect_r42 import _Base

HOP1 = (b'MD1GW:MD1SAW> Interlink setup (AXIP) ...\r{XRouter-505c}\r'
        b'  Welcome to the XRouter Node Ortsname, Land, JO00AA, Sysop: MD4OP\r'
        b'                 Type ? for list of available commands.\r'
        b'MD4ALI:MD4NOD} BBS BYE CHAT CONNECT INFO MHEARD NODES PORTS ROUTES STATS USERS\r'
        b'*** Connected to MD4ALI:MD4NOD\r')


class TestXRouterTwoHops(_Base):
    def first_hop(self):
        self.send(b'c md4nod\r')
        self.rx(HOP1)
        self.assertEqual(self.remote(), ('MD4NOD', 'MD4ALI'))

    def test_both_hops(self):
        self.first_hop()
        self.send(b'c md5saw\r')
        self.rx(b'MD4NOD:MD4ALI} Trying MD5SAW...\r')
        self.assertEqual(self.remote(), ('MD4NOD', 'MD4ALI'))
        self.rx(b'MD4NOD:MD4ALI} Connected to MD5SAW\r')
        self.assertEqual(self.remote(), ('MD5SAW', ''))
        self.assertEqual(self.log_book.info.call_count, 2)

    def failure(self, answer):
        self.first_hop()
        self.send(b'c md5saw\r')
        self.rx(b'MD4NOD:MD4ALI} Trying MD5SAW...\r')
        self.rx(answer)
        self.assertEqual(self.remote(), ('MD4NOD', 'MD4ALI'), answer)
        self.rx(b'MD4NOD:MD4ALI} Connected to MD5SAW\r')             # late or foreign: the expectation is gone
        self.assertEqual(self.remote(), ('MD4NOD', 'MD4ALI'), answer)

    def test_failure_with(self):
        self.failure(b'MD4NOD:MD4ALI} Failure with MD5SAW\r')

    def test_busy_from(self):
        self.failure(b'MD4NOD:MD4ALI} Busy from MD5SAW\r')

    def test_link_failure(self):
        self.failure(b'MD4NOD:MD4ALI} Link failure with MD5SAW\r')

    def test_link_lost_keeps_the_hop(self):
        """ 'Link to X lost' is no end answer in the list: the hop stays, a wrong call is never taken """
        self.first_hop()
        self.send(b'c md5saw\r')
        self.rx(b'MD4NOD:MD4ALI} Link to MD5SAW lost\r')
        self.rx(b'MD4NOD:MD4ALI} Connected to MD6OTH\r')
        self.assertEqual(self.remote(), ('MD4NOD', 'MD4ALI'))


if __name__ == '__main__':
    unittest.main()
