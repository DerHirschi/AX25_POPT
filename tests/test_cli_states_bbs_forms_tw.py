"""
TESTWACHE-207: the mail writing tests of test_cli_states_bbs_tw.py (mock-up form there) in the counter-check form
real (two PoPT instances over AXIP on localhost, TXD 0 / T2 0); the delay form: test_cli_states_bbs_delay_tw.py
(one module each: both together run over 5 min on ws2). PoPT as the user's
terminal joins lines typed quickly into one frame, so the typed-ahead test is the frame case of the mock-up there
(KNOWN GCV-44) and is skipped here.
"""
import unittest

from cli_states_harness import form_classes
from test_cli_states_bbs_tw import _Bbs, box_mails  # noqa: F401  (box_mails: the hook lives in that module)


class _BbsForms(_Bbs):
    @unittest.skip('PoPT as terminal joins the lines into one frame: GCV-44, mock-up form')
    def test_typed_ahead_no_wait(self):
        pass


globals().update(form_classes(_BbsForms, forms=('real',)))

if __name__ == '__main__':
    unittest.main()
