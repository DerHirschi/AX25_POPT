"""
B1 (DEV-PRP, KOORDINATION): an AX.25 connection that serves a link (digi, node), a file transfer, a BBS forward,
a pipe, an app binding or a node interlink runs no PRP tasker - so it sends no PRP either: no remote monitor
frames, no CLI-ESC, no PRP bytes out of the PRP buffer (they would land in the middle of a file transfer or a
forward). The rights recheck still runs: a remote lock or a loss of rights ends the subscriptions then too.
NET/ROM L4 gates the same way (_has_prp, tests/test_prp_netrom_l4.py).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_l3 import ax25Connection as AC
from ax25.ax25_l3.ax25Connection import AX25Conn, prp_may_run
from cfg.constant import CLI_TYP_TASK_FWD
from prp.prp_tx_buffer import PrpTxBuffer

BUSY = (('is_link', True), ('LINK_Connection', object()), ('l3_link', object()), ('ft_obj', object()),
        ('bbs_connection', object()), ('app_bind', object()), ('cli_type', CLI_TYP_TASK_FWD))  # pipe: an app_bind


def conn(**kw):
    """ an AX25Conn without __init__: only what the PRP paths read """
    c = object.__new__(AX25Conn)
    from classes.CLbuffers import ByteArrayBuffer
    prp = SimpleNamespace(prp_tx_buffer=PrpTxBuffer(), wants_remote_monitor=lambda: True,
                          remote_monitor_update=mock.Mock(), recheck_rights=mock.Mock(),
                          prp_tx_esc_cli=mock.Mock(return_value=True), tasker=mock.Mock())
    c.__dict__.update(dict(_prp_remote=prp, tx_buf_rawData=ByteArrayBuffer(), comp=None, parm_PacLen=64,
                           is_link=False, LINK_Connection=None, l3_link=None, ft_obj=None, bbs_connection=None,
                           app_bind=None, cli_type='USER'))
    c.__dict__.update(kw)
    return c


class TestGate(unittest.TestCase):
    def test_states(self):
        self.assertTrue(prp_may_run(conn()))
        for attr, value in BUSY:
            with self.subTest(attr):
                self.assertFalse(prp_may_run(conn(**{attr: value})))
                self.assertFalse(conn(**{attr: value}).prp_active())
        self.assertTrue(prp_may_run(SimpleNamespace()))         # a holder without the fields: the old way

    def test_same_states_as_the_cli_cron(self):
        """ the states in which _cron_cli does not run the CLI (so the PRP tasker stands) are all closed """
        import inspect
        src = inspect.getsource(AX25Conn._cron_cli) + inspect.getsource(AX25Conn._app_cron)
        for name in ('is_link', 'ft_obj', 'pipe', 'app_bind', 'l3_link', '_bbsFwd_cron', '_link_crone'):
            self.assertIn(name, src)

    def test_no_prp_payload_while_busy(self):
        for attr, value in BUSY:
            with self.subTest(attr):
                c = conn(**{attr: value})
                c._prp_remote.prp_tx_buffer.write_to_buffer((20, b'#PRP#frame'), prio=True)
                c.tx_buf_rawData.buffer_write(b'link data')
                self.assertEqual(bytes(c._get_payload_fm_tx_buffer()), b'link data')
                self.assertTrue(c._prp_remote.prp_tx_buffer.is_tx_buffer)       # held, not lost
        c = conn()
        c._prp_remote.prp_tx_buffer.write_to_buffer((20, b'#PRP#frame'), prio=True)
        self.assertIn(b'#PRP#frame', bytes(c._get_payload_fm_tx_buffer()))         # a CLI connection: as before

    def test_held_prp_goes_out_when_the_state_ends(self):
        """ SECURITY>CORE-112 KANN: the transfer / link / forward ends - PRP runs again on the same connection: the
        held PRP buffer goes out after that, not one byte of it before """
        idle = {'is_link': False, 'LINK_Connection': None, 'l3_link': None, 'ft_obj': None,
                'bbs_connection': None, 'app_bind': None, 'cli_type': 'USER'}
        for attr, value in BUSY:
            with self.subTest(attr):
                c = conn(**{attr: value})
                c._prp_remote.prp_tx_buffer.write_to_buffer((20, b'#PRP#held'), prio=True)
                for chunk in (b'ft block 1', b'ft block 2'):
                    c.tx_buf_rawData.buffer_write(chunk)
                    self.assertEqual(bytes(c._get_payload_fm_tx_buffer()), chunk)     # no PRP byte in between
                setattr(c, attr, idle[attr])                                          # the state ends
                self.assertTrue(c.prp_active())
                self.assertIn(b'#PRP#held', bytes(c._get_payload_fm_tx_buffer()))
                self.assertFalse(c._prp_remote.prp_tx_buffer.is_tx_buffer)          # all of it, once

    def test_no_remote_monitor_while_busy(self):
        for attr, value in BUSY:
            with self.subTest(attr):
                c = conn(**{attr: value})
                self.assertFalse(c.wants_remote_monitor())
                c.remote_monitor_update_tx({'x': 1})
                c._prp_remote.remote_monitor_update.assert_not_called()
        c = conn()
        self.assertTrue(c.wants_remote_monitor())
        c.remote_monitor_update_tx({'x': 1})
        c._prp_remote.remote_monitor_update.assert_called_once_with({'x': 1})

    def test_rights_recheck_goes_on(self):
        for attr, value in BUSY:
            with self.subTest(attr):
                c = conn(**{attr: value})
                c._app_cron_prp()
                c._prp_remote.recheck_rights.assert_called_once_with()
                c._prp_remote.tasker.assert_not_called()
        c = conn()
        c._app_cron_prp()                       # the tasker runs (with its own recheck): nothing twice
        c._prp_remote.recheck_rights.assert_not_called()

    def test_exec_cron_calls_it(self):
        import inspect
        src = inspect.getsource(AX25Conn.exec_cron)
        self.assertLess(src.index('self._app_cron()'), src.index('self._app_cron_prp()'))

    def test_recheck_is_public_and_fail_closed(self):
        from prp.prp_remote import PRPremote
        prp = object.__new__(PRPremote)
        prp._uid = 'u'
        own = {'gui_rem_mon': True, 'cli_rem_mon': True, 'cli_esc': True, 'log_stream': True}
        prp._state_manager = SimpleNamespace(recheck_rights=mock.Mock(side_effect=RuntimeError('x')), own=own)
        with self.assertLogs('PoPT', 'ERROR'):
            prp.recheck_rights()
        self.assertEqual(set(own.values()), {False})

    def test_no_cli_esc_while_busy(self):
        """ send_data(use_prp=True) of a busy connection goes plain (no PRP CLI-ESC frame) """
        c = conn(app_bind=object(), _await_disco=False, _incoming_conn=True)
        with mock.patch.object(AX25Conn, '_link_holder_reset', create=True), \
                mock.patch.object(AX25Conn, '_send_gui_QSO_tx', create=True):
            self.assertTrue(c.send_data(b'hi', use_prp=True))
        c._prp_remote.prp_tx_esc_cli.assert_not_called()
        self.assertEqual(bytes(c.tx_buf_rawData.buffer_read(10)), b'hi')
        c = conn(_await_disco=False, _incoming_conn=True)
        with mock.patch.object(AX25Conn, '_link_holder_reset', create=True), \
                mock.patch.object(AX25Conn, '_send_gui_QSO_tx', create=True), \
                mock.patch.object(AX25Conn, 'send_gui_QSO_PRPstatus', create=True):
            c._prp_remote.get_cli_esc_sender_status = lambda: ''
            c.send_data(b'hi', use_prp=True)
        c._prp_remote.prp_tx_esc_cli.assert_called_once_with(b'hi')

    def test_module_function_exported(self):
        self.assertIs(AC.prp_may_run, prp_may_run)


if __name__ == '__main__':
    unittest.main()
