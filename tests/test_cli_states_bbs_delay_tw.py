"""
TESTWACHE-207: the mail writing tests of test_cli_states_bbs_tw.py in the delay form (relay with DELAY_S, TXD 50);
the class with the skips is that of test_cli_states_bbs_forms_tw.py (real form).
"""
import unittest

from cli_states_harness import form_classes
from test_cli_states_bbs_forms_tw import _BbsForms
from test_cli_states_bbs_tw import box_mails  # noqa: F401  (the hook lives in that module)

globals().update(form_classes(_BbsForms, forms=('delay',)))

if __name__ == '__main__':
    unittest.main()
