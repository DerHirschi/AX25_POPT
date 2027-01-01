"""
TESTWACHE-207: the side stop tests of test_cli_states_paging_tw.py (mock-up form there) in the counter-check forms:
real (two PoPT instances over AXIP on localhost, TXD 0 / T2 0) and delay (relay with DELAY_S). PoPT as the user's
terminal joins lines typed quickly into one frame, so the test of Returns typed at once is the frame case of the
mock-up there (KNOWN GCV-43) and is skipped here.
"""
import unittest

from cli_states_harness import form_classes
from test_cli_states_paging_tw import _Paging


class _PagingForms(_Paging):
    @unittest.skip('PoPT as terminal joins the Returns into one frame: GCV-43, mock-up form')
    def test_return_typed_at_once(self):
        pass


globals().update(form_classes(_PagingForms, forms=('real', 'delay')))

if __name__ == '__main__':
    unittest.main()
