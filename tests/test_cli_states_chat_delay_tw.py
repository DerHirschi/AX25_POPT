"""
TESTWACHE-207-M1: the chat states (10 ACHAT, 11 TALK, 12 BEACON text) of test_cli_states_chat_tw.py in the delay form,
one module per form so that each block stays under 5 min.
"""
import unittest

from cli_states_harness import form_classes
from test_cli_states_chat_tw import _Chat

globals().update(form_classes(_Chat, forms=('delay',)))

if __name__ == '__main__':
    unittest.main()
