""" KOORDINATION>BBS-5: a partner BBS on a connection without bbsFwd_start (NET/ROM L4) must not crash _s1. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from cli_fake import make_cli


def _box(call='MD7BOX'):
    c, _ = make_cli('BOX', call=call)
    bbs = c._port_handler.get_bbs.return_value
    bbs.get_pms_cfg.return_value = {'fwd_bbs_cfg': {call: {}}}
    c._to_call = call
    return c


class TestFwdWithoutSupport(unittest.TestCase):

    def test_no_exception_and_warn_once(self):
        c = _box()
        del c._connection.bbsFwd_start
        with self.assertLogs(level=logging.WARNING) as logs:
            c._s1()     # must not raise AttributeError
            c._s1()
            c._s1()
        self.assertEqual(1, sum('no BBS forward' in line for line in logs.output))

    def test_ax25_still_starts_forward(self):
        c = _box()
        c._connection.bbsFwd_start.return_value = True
        self.assertEqual('', c._s1())
        c._connection.bbsFwd_start.assert_called_once()


if __name__ == '__main__':
    unittest.main()
