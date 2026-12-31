"""
GCV-81: reconnect after the end of a session (tests/test_cli_reconnect_after_state_gcv81.py) in the delay form, one
module per form so that each block stays under 5 min.
"""
import unittest

from test_cli_reconnect_after_state_gcv81 import _classes

globals().update(_classes(('delay',)))

if __name__ == '__main__':
    unittest.main()
