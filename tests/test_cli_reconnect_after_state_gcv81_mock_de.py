"""
GCV-81: reconnect after the end of a session (tests/test_cli_reconnect_after_state_gcv81.py) in the mock form,
cases d and e (a, b, c: the main module); blocks under 5 min.
"""
import unittest

from test_cli_reconnect_after_state_gcv81 import _classes

globals().update(_classes(('mock',), 'de'))

if __name__ == '__main__':
    unittest.main()
