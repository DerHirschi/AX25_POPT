"""
DEV-BBS PRIO 9: the port hands UI frames to MAIL (FBB) / MAILS (OpenBCM) to bbs.on_ui_frame (queued there,
cheap in the port thread). An error of the BBS side is logged once a minute per port, the port goes on.
Test after the DEV-BBS patch (berichte/patches/ax25port_mail_beacon.patch), invented calls only.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from cfg import log_helpers


def _port(bbs, with_get_bbs=True):
    port = AX25Port.__new__(AX25Port)
    port.port_id = 1
    port._logTag = 'Port-Test: '
    handler = SimpleNamespace(get_aprs_ais=lambda: None, get_routing_engine=lambda: None)
    if with_get_bbs:
        handler.get_bbs = lambda: bbs
    port._popt_handler = handler
    return port


def _frame(to_call):
    conf = {'to_call': to_call, 'from_call_str': 'MD2BBS', 'pid_hex': '0xf0', 'payload': b'Mail for: MD3USR'}
    return SimpleNamespace(get_frame_conf=lambda: dict(conf), pid_byte=SimpleNamespace(hex=0xF0))


class MailBeaconHook(unittest.TestCase):
    def test_mail_and_mails_to_bbs(self):
        bbs = MagicMock()
        for dest in ('MAIL', 'MAILS'):
            _port(bbs)._rx_UI_handler(_frame(dest))
        self.assertEqual(bbs.on_ui_frame.call_count, 2)
        port_id, conf = bbs.on_ui_frame.call_args[0]
        self.assertEqual((port_id, conf['to_call']), (1, 'MAILS'))

    def test_other_ui_not(self):
        bbs = MagicMock()
        for dest in ('CQ', 'MAILX', 'BEACON'):
            _port(bbs)._rx_UI_handler(_frame(dest))
        bbs.on_ui_frame.assert_not_called()

    def test_no_bbs(self):
        _port(None)._rx_UI_handler(_frame('MAIL'))
        _port(None, with_get_bbs=False)._rx_UI_handler(_frame('MAIL'))
        _port(SimpleNamespace())._rx_UI_handler(_frame('MAIL'))          # BBS without the hook (older BBS)

    def test_errors_logged_throttled_port_goes_on(self):
        bbs = MagicMock()
        bbs.on_ui_frame.side_effect = RuntimeError('boom')
        with mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()), \
                mock.patch.object(port_mod, 'logger') as log:
            for _ in range(5):
                _port(bbs)._rx_UI_handler(_frame('MAIL'))
        self.assertEqual(bbs.on_ui_frame.call_count, 5)
        errors = [c for c in log.log.call_args_list if c.args[0] == logging.ERROR]
        self.assertEqual(len(errors), 1)
        self.assertIn('BBS MAIL beacon', errors[0].args[1])


if __name__ == '__main__':
    unittest.main()
