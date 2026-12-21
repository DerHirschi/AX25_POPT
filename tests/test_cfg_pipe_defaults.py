import cli  # noqa: F401  (test convention: import cli first)
""" Pipe defaults (cfg/default_config.getNew_pipe_cfg), CONFIG>PRP-8.

pipe_be_address must not get a default here: the code reads it with a default that depends on the
backend. For a TCP server that is loopback only (SECURITY-57); a default like ('', 0) here would make
a new pipe server listen on all addresses. """
import unittest

from cfg.default_config import getNew_pipe_cfg


class PipeDefaultsTest(unittest.TestCase):
    def test_no_address_default(self):
        self.assertNotIn('pipe_be_address', getNew_pipe_cfg())

    def test_dead_key_gone(self):
        self.assertNotIn('pipe_be_c_address', getNew_pipe_cfg())


if __name__ == '__main__':
    unittest.main()
