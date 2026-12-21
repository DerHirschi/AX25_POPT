import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import errno
import logging
import unittest
from unittest import mock

from fnc import str_fnc
from ax25.ax25_ports import ax25Port_KISS
from log_capture import LogCapture


class TestTranslationWarnedOnce(unittest.TestCase):
    def setUp(self):
        str_fnc._STR_WARNED.clear()

    def test_missing_key_once(self):
        with LogCapture() as cap:
            for _ in range(50):
                self.assertEqual(str_fnc.get_strTab('__no_such_key_for_test__'), '__no_such_key_for_test__')
        warn = cap.messages(logging.WARNING)
        self.assertEqual(len(warn), 1)
        self.assertIn('__no_such_key_for_test__', warn[0])

    def test_no_warning_flag(self):
        with LogCapture() as cap:
            str_fnc.get_strTab('__no_such_key_for_test__', warning=False)
        self.assertEqual(cap.records, [])


class TestCloseErrors(unittest.TestCase):
    def test_ebadf_is_debug(self):
        with LogCapture() as cap:
            ax25Port_KISS._log_close_error(2, OSError(errno.EBADF, 'Bad file descriptor'))
        self.assertEqual([r.levelno for r in cap.records], [logging.DEBUG])

    def test_other_error_one_warning(self):
        with LogCapture() as cap:
            ax25Port_KISS._log_close_error(2, RuntimeError('boom'))
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)
        self.assertIn('Port 2', cap.messages(logging.WARNING)[0])


class _FailSock:
    def sendall(self, data):
        raise BrokenPipeError(32, 'Broken pipe')


class _Proto:
    @staticmethod
    def encode_tnc(data, ch=0):
        return data


class _Frame:
    data_bytes = b'x'


class TestKissTcpTxThrottled(unittest.TestCase):
    """ L9: a dead KISS TCP device gave 2 ERROR lines per frame plus 2 per failed reinit.
        X3b (PRIO 39 G1): no inline reinit in _tx_device any more - the driver raises AX25DeviceERROR
        without a line of its own; the port thread logs the loss once and restarts the device """
    def test_no_line_per_frame(self):
        from cfg import log_helpers
        from ax25.ax25Error import AX25DeviceERROR
        log_helpers._THROTTLE.reset()
        port = ax25Port_KISS.KissTCP.__new__(ax25Port_KISS.KissTCP)
        port.port_id = 5
        port.device = _FailSock()
        port.tnc_protocol = _Proto()
        port._port_param = ('192.0.2.7', 10093)
        port.init = mock.Mock(side_effect=AssertionError('no inline init'))
        with LogCapture('PoPT') as cap:
            for _ in range(3):
                with self.assertRaises(AX25DeviceERROR):
                    port._tx_device(_Frame())
        self.assertEqual(cap.messages(logging.WARNING), [])
        self.assertEqual(cap.messages(logging.ERROR), [])
        port.init.assert_not_called()

if __name__ == '__main__':
    unittest.main()
