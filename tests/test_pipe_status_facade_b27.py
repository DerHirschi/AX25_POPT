"""Audit B27 (KOORDINATION>CORE-243, R82): pipe.status - the state of every pipe (PipeManager.status, pipe.md 4)
for the GUI and the remote GUI. Role admin (local_only as ext.instance: open to a network admin, N172); only the
fields of STATUS_FIELDS; for a network client target and last_error masked as the Direwolf log lines (secrets
always, addresses unless plain); an unknown client is remote (fail closed); the local GUI gets the rows
unchanged. Counter-check: without the mask in status_row
test_remote_masks_addresses_and_secrets is red. Addresses RFC 5737, ports 10093+n, calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from core import pipe_ui_port as pu
from core.ui_port import queries

ROW = {'key': '1-MD1ABC', 'port': 1, 'own_call': 'MD1ABC', 'dest': 'MD2XYZ', 'kind': 'conn', 'backend': 'tcp_client',
       'target': '192.0.2.7:10093', 'state': 'error', 'rx_bytes': 10, 'tx_bytes': 20, 'waiting': 0, 'dropped': 0,
       'client': False, 'since': 1.5, 'conn_uid': 'u1', 'rnr': False, 'rx_pending': 0,
       'last_error': 'connect to 192.0.2.7:10093 failed, password=geheim', 'secret_extra': 'never out'}


class _Manager:
    def status(self, key=None):
        if key is None:
            return [dict(ROW), dict(ROW, key='2-MD1ABC', kind='ui', ports=[1, 2], target='rx / tx')]
        return dict(ROW) if key == ROW['key'] else {}


def _ask(origin, key='', plain=False):
    core = SimpleNamespace(pipe_manager=_Manager())
    rec = None if origin is None else SimpleNamespace(origin=origin, role='admin')
    with mock.patch('core.ui_port.net_chan.client_rec', return_value=rec), \
            mock.patch('core.ui_port.net_admin.error_addresses_plain', return_value=plain), \
            mock.patch('core.ui_port.secret_gate.standing', return_value=None):
        return pu._status(core, 'c1', key)


class TestPipeStatus(unittest.TestCase):
    def test_registered_admin_for_the_remote_admin(self):
        q = queries.QUERIES['pipe.status']
        self.assertEqual(q.role, 'admin')
        self.assertTrue(q.local_only)           # viewer/operator over the net: shut; a network admin: open (N172)

    def test_local_gets_the_rows_through_the_allow_list(self):
        rows = _ask('local')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['target'], '192.0.2.7:10093')
        self.assertNotIn('secret_extra', rows[0])
        self.assertEqual(rows[1]['ports'], [1, 2])

    def test_remote_masks_addresses_and_secrets(self):
        for origin in ('net', None):
            row = _ask(origin)[0]
            self.assertNotIn('192.0.2.7', row['target'] + row['last_error'], origin)
            self.assertNotIn('geheim', row['last_error'], origin)
            self.assertEqual((row['state'], row['own_call'], row['tx_bytes']), ('error', 'MD1ABC', 20))

    def test_plain_addresses_switch_keeps_the_address_never_the_secret(self):
        row = _ask('net', plain=True)[0]
        self.assertIn('192.0.2.7', row['last_error'])
        self.assertNotIn('geheim', row['last_error'])

    def test_key_and_limits(self):
        self.assertEqual([r['key'] for r in _ask('local', key='1-MD1ABC')], ['1-MD1ABC'])
        self.assertEqual(_ask('local', key='9-MD9NOP'), [])
        with self.assertRaises(ValueError):
            _ask('local', key='x' * (pu.STATUS_KEY_MAX + 1))
        self.assertEqual(pu._status(SimpleNamespace(), 'c1', ''), [])          # no pipe manager

    def test_status_rows_for_prp(self):
        core = SimpleNamespace(pipe_manager=_Manager())
        rows = pu.status_rows(core, fields=('key', 'state', 'target', 'last_error', 'client', 'nonsense'))
        self.assertEqual(set(rows[0]), {'key', 'state', 'target', 'last_error', 'client'})
        self.assertNotIn('192.0.2.7', rows[0]['target'] + rows[0]['last_error'])       # default: remote, masked
        self.assertNotIn('geheim', rows[0]['last_error'])
        self.assertEqual(pu.status_rows(SimpleNamespace()), [])

    def test_paths_cut_to_the_last_part_for_every_client(self):
        # SECURITY>CORE-177 SOLL 1: an OSError text carries the full path - status() itself keeps only the name
        from core import pipe_manager as pm
        err = FileNotFoundError(2, 'No such file or directory', '/home/md1abc/pipes/rx.fifo')
        mgr = pm.PipeManager.__new__(pm.PipeManager)
        mgr._last_error = {'1-MD1ABC': f'not built: {err}', '2-MD1ABC': r'open C:\pipes\tx.txt failed'}
        for key in ('1-MD1ABC', '2-MD1ABC'):
            text = mgr._row(key, {'pipe_parm_backend': 'file'}, 1, 'ui', 'off', '')['last_error']
            self.assertNotIn('/', text)
            self.assertNotIn('\\', text)
        self.assertIn("'rx.fifo'", mgr._row('1-MD1ABC', {}, 1, 'ui', 'off', '')['last_error'])
        self.assertEqual(pm.short_paths('bind 127.0.0.1:10093, net 10.0.0.0/24'),
                         'bind 127.0.0.1:10093, net 10.0.0.0/24')          # addresses are not paths
        self.assertEqual(pm.short_paths('open /dev/ttyUSB0: busy'), 'open ttyUSB0: busy')
        self.assertEqual(pm.short_paths('GET http://10.0.0.5/x failed'), 'GET http://10.0.0.5/x failed')

    def test_wire_form(self):
        from core.ui_port.wire import dumps, loads
        self.assertEqual(loads(dumps(_ask('net'))), _ask('net'))


if __name__ == '__main__':
    unittest.main()
