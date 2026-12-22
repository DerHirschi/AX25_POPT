"""Protocol tests: BBS forward proposals from a partner (FBB FA/FB lines, W0RLI SEND_CMD), hard input.

The address fields of a proposal (sender, receiver, recipient BBS) go into the mail DB as they are and from there
into the box list (L/LL) of every user and into our own proposals when the mail is forwarded on. They are calls
and hierarchical addresses: printable ASCII, short. Calls invented (MD<n>xxx). Finding TESTWACHE 22.12. fixed by DEV-BBS in 794f717c.
"""
import unittest

import cli  # noqa: F401  (import order)
from bbs.bbs_fnc import parse_forward_header
from bbs import bbs_fwd_w0rli as w0rli
from tests.proto_helpers import rng, mutate, FUZZ_CASES

FIELDS = ('sender', 'receiver', 'recipient_bbs')
ADDR_MAX = 40       # bbs_submit.ADDRESS_MAX: what a local user may type


def _clean(value) -> bool:
    value = str(value)
    return len(value) <= ADDR_MAX and all(32 < ord(ch) < 127 for ch in value)


class TestProposalParsers(unittest.TestCase):

    def test_valid_lines(self):
        m = w0rli.parse_send_cmd(b'SP MD3USR @ MD2BBS < MD1ABC $1234_MD1ABC', 'MD9PAR')
        self.assertEqual((m['message_type'], m['receiver'], m['recipient_bbs'], m['sender'], m['bid_mid']),
                         ('P', 'MD3USR', 'MD2BBS', 'MD1ABC', '1234_MD1ABC'))
        m = parse_forward_header('FB P MD1ABC MD2BBS MD3USR 18243-MD2BBS 502')
        self.assertEqual((m['sender'], m['recipient_bbs'], m['receiver'], m['bid_mid']),
                         ('MD1ABC', 'MD2BBS', 'MD3USR', '18243-MD2BBS'))

    def test_fuzz_never_raises(self):
        r = rng('bbs-proposals')
        seeds = (b'SP MD3USR @ MD2BBS < MD1ABC $1234_MD1ABC', b'SB ALL @ WW < MD1ABC $ABC123', b'S MD3USR',
                 b'FB P MD1ABC MD2BBS MD3USR 18243-MD2BBS 502', b'FA B MD1ABC EU MH 61157_MD1ABC 8082 365')
        for _ in range(FUZZ_CASES * 10):
            raw = r.choice(seeds)
            for _ in range(r.randint(1, 3)):
                raw = mutate(r, raw)
            for m in (w0rli.parse_send_cmd(raw, 'MD9PAR'), parse_forward_header(raw.decode('latin-1'))):
                for f in FIELDS:
                    if m is not None:       # accepted: only clean address fields (fixed in 794f717c, DEV-BBS)
                        self.assertTrue(_clean(m[f]), (f, m[f][:50], raw[:40]))

    def test_w0rli_address_fields_clean_or_refused(self):
        """ ESC, NUL, ^Z or high bytes in a call of the SEND_CMD: refused (None) or never in the fields """
        for line in (b'SP MD3USR\x1b[2J @ MD2BBS < MD1ABC $1234_MD1ABC',
                     b'SP MD3USR @ MD2BBS < MD1\x1b]0;x\x07 $1234_MD1ABC',
                     b'SP MD3USR @ MD2\x00BBS < MD1ABC $1234_MD1ABC',
                     b'SP MD3USR\x1a @ MD2BBS < MD1ABC $1234_MD1ABC',
                     b'SP ' + b'X' * 300 + b' @ MD2BBS < MD1ABC $1234_MD1ABC'):
            m = w0rli.parse_send_cmd(line, 'MD9PAR')
            if m is None:
                continue
            for f in FIELDS:
                self.assertTrue(_clean(m[f]), (f, m[f][:50], line[:40]))

    def test_fbb_address_fields_clean_or_refused(self):
        for line in ('FB P MD1ABC MD2BBS MD3USR\x1b[2J 18243-MD2BBS 502',
                     'FA P MD1\x1b]0;x\x07 MD2BBS MD3USR 18243-MD2BBS 502',
                     'FB P MD1ABC MD2\x00BBS MD3USR 18243-MD2BBS 502',
                     'FB P MD1ABC MD2BBS ' + 'X' * 300 + ' 18243-MD2BBS 502'):
            m = parse_forward_header(line)
            if m is None:
                continue
            for f in FIELDS:
                self.assertTrue(_clean(m[f]), (f, m[f][:50], line[:40]))


if __name__ == '__main__':
    unittest.main()
