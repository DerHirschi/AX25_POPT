"""
Review R17b P3-M1: CLEAR_LOGS, CLEAR_STATS and DISCONNECT_ALL ran without PRP login (the admin level has
no_login ['all'] by default; with a spoofed call that is an attack). Now the handler allows only the
listed read-only ops without login (NO_LOGIN_OPS), everything else needs a login on the connection.
P3-S1: stat_cfgs.<call> went into os.path.join unchecked (read/write any .ctx/.btx file).
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.default_config import getNew_pipe_cfg, getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP, NO_LOGIN_OPS, SUB_OP_OPS, needs_login
from prp.prp_admin.prp_admin_modules import prpAdminMod_config, prpAdminMod_log
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode, _valid_call
from tests.test_prp_phase1 import _admin, _last_response

LOGIN_REQUIRED = 'login required'


class TestLoginGate(unittest.TestCase):
    def _req(self, sub_op, payload, logged_in):
        admin, root = _admin(logged_in=logged_in)
        admin.execute_sub_op('u', ADMIN_SUB_OP[sub_op], json.dumps(payload).encode(), request_seq=7)
        return _last_response(root)['json']

    def test_only_read_ops_without_login(self):
        for sub_op_id, op in NO_LOGIN_OPS:
            self.assertIn(op, SUB_OP_OPS[sub_op_id][1])
            self.assertTrue(op in ('get', 'list', 'info', 'sysinfo', 'ping'), (sub_op_id, op))
        # every other (sub-op, op) pair, also future ones, needs a login
        for sub_op_id, (_default, ops) in SUB_OP_OPS.items():
            for op in ops:
                self.assertEqual(needs_login(sub_op_id, op), (sub_op_id, op) not in NO_LOGIN_OPS)
        self.assertTrue(needs_login(99, 'get'))

    def test_state_changing_ops_refused_without_login(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, 'bbs_old.log'), 'w') as fh:
            fh.write('x')
        with mock.patch.object(prpAdminMod_log, 'CFG_logging_path', tmp):
            for sub_op, payload in (('CLEAR_LOGS', {'log': 'bbs'}),
                                    ('CLEAR_STATS', {'call': 'MD1XXX'}),
                                    ('DISCONNECT_ALL', {}),
                                    ('SET_CONFIG', {'op': 'set', 'key': 'digi_cfg', 'value': {}}),
                                    ('SET_CONFIG', {'op': 'reset', 'key': 'netplan'}),
                                    ('SET_USERDB', {'call': 'MD1XXX', 'data': {}}),
                                    ('RESTART_POPT', {}),
                                    ('FILE_DOWNLOAD', {'op': 'list', 'path': ''})):
                resp = self._req(sub_op, payload, logged_in=False)
                self.assertEqual(resp, {'status': 'error', 'reason': LOGIN_REQUIRED}, sub_op)
            self.assertTrue(os.path.exists(os.path.join(tmp, 'bbs_old.log')))

    def test_clear_logs_after_login(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, 'bbs_old.log'), 'w') as fh:
            fh.write('x')
        with mock.patch.object(prpAdminMod_log, 'CFG_logging_path', tmp):
            resp = self._req('CLEAR_LOGS', {'log': 'bbs'}, logged_in=True)
        self.assertEqual(resp['deleted'], 1)

    def test_read_ops_still_work_without_login(self):
        resp = self._req('PING', {}, logged_in=False)
        self.assertNotEqual(resp.get('reason'), LOGIN_REQUIRED)
        resp = self._req('GET_CONFIG', {'op': 'list'}, logged_in=False)
        self.assertNotEqual(resp.get('reason'), LOGIN_REQUIRED)

    def test_logs_and_userdb_need_login(self):
        # decision DEV-Koordination (SECURITY>PRP-3 KANN 2): data of third parties
        for sub_op, payload in (('GET_LOGS', {'log': 'popt'}), ('GET_USERDB', {'op': 'list'}),
                                ('GET_USERDB', {'call': 'MD1XXX'})):
            resp = self._req(sub_op, payload, logged_in=False)
            self.assertEqual(resp, {'status': 'error', 'reason': LOGIN_REQUIRED}, payload)

    def test_module_second_line(self):
        # the modules refuse on their own too (handler check bypassed)
        with mock.patch.object(prpAdmin_handler, 'needs_login', lambda *_a: False):
            for sub_op, payload in (('CLEAR_LOGS', {'log': 'bbs'}), ('CLEAR_STATS', {'call': 'MD1XXX'}),
                                    ('DISCONNECT_ALL', {})):
                resp = self._req(sub_op, payload, logged_in=False)
                self.assertIn(LOGIN_REQUIRED, json.dumps(resp), sub_op)

    def test_refusal_is_reported_to_security(self):
        with mock.patch('core.security.report_conn') as rep:
            self._req('CLEAR_LOGS', {'log': 'bbs'}, logged_in=False)
            self._req('PING', {}, logged_in=False)
        self.assertEqual(rep.call_count, 1)
        args, kwargs = rep.call_args
        self.assertEqual(args[1:], ('prp', 'cmd_denied'))
        self.assertEqual(kwargs, {'cmd': 'CLEAR_LOGS'})

    def test_failing_security_report_does_not_break_the_answer(self):
        with mock.patch('core.security.report_conn', side_effect=RuntimeError('x')):
            resp = self._req('CLEAR_STATS', {'call': 'MD1XXX'}, logged_in=False)
        self.assertEqual(resp, {'status': 'error', 'reason': LOGIN_REQUIRED})


class TestStationCallPath(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        with open(os.path.join(self.root, 'secret.ctx'), 'w') as fh:
            fh.write('geheim')
        p = mock.patch.object(prpAdminMod_config, 'CFG_data_path', os.path.join(self.root, 'data') + '/')
        p.start()
        self.addCleanup(p.stop)
        handler = mock.Mock(prp_root=mock.Mock(prp_rights=None, port_handler=None), uid='A:B',
                            has_admin_access=True, remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _req(self, **req):
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def test_valid_call(self):
        for call in ('MD1XXX', 'MD1XXX-7', 'CQ'):
            self.assertTrue(_valid_call(call), call)
        for call in ('..', '../x', 'MD1X/..', 'md1xxx', 'A-B-C', 'MD1XXX-16', '', None, 'MD1X\\..', 7):
            self.assertFalse(_valid_call(call), call)

    def test_traversal_call_cannot_read_or_write_texts(self):
        for call in ('..', '../..', '../../secret'):
            resp = self._req(op='get', key=f'stat_cfgs.{call}.stat_parm_ctext')
            self.assertEqual(resp['status'], 'error', call)
            resp = self._req(op='set', key=f'stat_cfgs.{call}.stat_parm_ctext', value='x')
            self.assertEqual(resp['status'], 'error', call)
            resp = self._req(op='set', key=f'stat_cfgs.{call}', value={'stat_parm_ctext': 'x'})
            self.assertEqual(resp['status'], 'error', call)
        with open(os.path.join(self.root, 'secret.ctx')) as fh:
            self.assertEqual(fh.read(), 'geheim')
        written = [os.path.join(d, f) for d, _s, fs in os.walk(self.root) for f in fs]
        self.assertEqual(written, [os.path.join(self.root, 'secret.ctx')])


class TestLocalOnlyFields(TmpDataDirMixin, unittest.TestCase):
    """ files, directories and network endpoints of pipes (and filetransfer) only locally """
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        p = mock.patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        handler = mock.Mock(prp_root=mock.Mock(prp_rights=None, port_handler=None), uid='A:B',
                            has_admin_access=True, remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _set(self, key, value):
        req = {'op': 'set', 'key': key, 'value': _cfg_encode(value)}
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _pipe(self, **kw):
        pipe = getNew_pipe_cfg()
        pipe.update(pipe_parm_own_call='MD1XXX', pipe_parm_port=0, pipe_parm_pipe_tx='/tmp/x/tx',
                    pipe_parm_pipe_rx='/tmp/x/rx', **kw)
        self.cfg.set_pipe_CFG(pipe)
        return pipe

    def test_pipe_file_and_backend_fields_refused(self):
        self._pipe()
        for key, value in (('pipe_cfgs.0-MD1XXX.pipe_parm_pipe_tx', '/home/u/.ssh/id_rsa'),
                           ('pipe_cfgs.0-MD1XXX.pipe_parm_pipe_rx', '/home/u/.ssh/authorized_keys'),
                           ('pipe_cfgs.0-MD1XXX.pipe_parm_backend', 'tcp-server'),
                           ('pipe_cfgs.0-MD1XXX.pipe_be_c_address', ['192.0.2.1', 22])):
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
            self.assertIn('locally only', ret['reason'])
        self.assertEqual(self.cfg.get_pipe_CFG()['0-MD1XXX']['pipe_parm_pipe_tx'], '/tmp/x/tx')

    def test_pipe_whole_section_only_without_path_changes(self):
        pipe = self._pipe()
        changed = dict(pipe, pipe_parm_PacLen=64)
        self.assertEqual(self._set('pipe_cfgs.0-MD1XXX', changed)['status'], 'ok')
        self.assertEqual(self.cfg.get_pipe_CFG()['0-MD1XXX']['pipe_parm_PacLen'], 64)
        evil = dict(changed, pipe_parm_pipe_rx='/etc/cron.d/x')
        self.assertEqual(self._set('pipe_cfgs', {'0-MD1XXX': evil})['status'], 'error')
        new_pipe = dict(pipe, pipe_parm_own_call='MD2XXX')
        self.assertEqual(self._set('pipe_cfgs.0-MD2XXX', new_pipe)['status'], 'error')
        self.assertEqual(self.cfg.get_pipe_CFG()['0-MD1XXX']['pipe_parm_pipe_rx'], '/tmp/x/rx')

    def test_filetransfer_rx_dir_refused(self):
        # ft_cfg comes with feature/filetransfer; the rule must already hold
        self.assertIsNotNone(prpAdminMod_config.local_only_reason('ft_cfg.rx_dir', '/home/u/.ssh', {}))
        self.assertIsNotNone(prpAdminMod_config.local_only_reason('ft_cfg', {'rx_dir': '/home/u/.ssh'},
                                                                  {'rx_dir': 'data/ft'}))
        self.assertIsNone(prpAdminMod_config.local_only_reason('ft_cfg', {'rx_dir': 'data/ft', 'x': 1},
                                                               {'rx_dir': 'data/ft'}))


    # -- CONFIG>PRP-2: external programs, database, secrets ------------------------
    def _get(self, key):
        req = {'op': 'get', 'key': key}
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def test_program_and_database_sections_refused(self):
        for key, value in (('ext_process', {'exe': '/bin/sh'}), ('ext_process.0.exe', '/bin/sh'),
                           ('ext_process.0.autostart', True), ('db_cfg', {}), ('db_cfg.password', 'x'),
                           ('db_maint_cfg', {}), ('security', {}), ('security.enabled', False),
                           ('block_list', {}), ('block_list.0', ['MD1XXX']), ('routing', {}),
                           ('routing.node_call', 'MD9XXX'), ('stat_cfgs.MD1XXX.stat_parm_Name', 'x')):
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
            self.assertIn('not writable remotely', ret['reason'], key)

    def test_port_ext_instance_refused(self):
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_ext_instance='')
        self.cfg.set_port_CFG_fm_id(0, port)
        self.assertEqual(self._set('port_cfgs.0.parm_ext_instance', 'dw1')['status'], 'error')
        self.assertEqual(self._set('port_cfgs', {'0': dict(port, parm_ext_instance='dw1')})['status'], 'error')
        # unchanged (empty) instance: the rest of the port may be set
        self.assertEqual(self._set('port_cfgs.0', dict(port, parm_ext_instance='dw1'))['status'], 'error')
        stored = self.cfg.get_port_CFG_fm_id(0)
        self.assertEqual(self._set('port_cfgs.0', dict(stored, parm_PortName='P1'))['status'], 'ok')
        self.assertFalse(self.cfg.get_port_CFG_fm_id(0).get('parm_ext_instance'))

    def test_port_device_fields_local_only_until_p3(self):
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='KISSSER', parm_PortParm=('/dev/ttyUSB0', 9600))
        self.cfg.set_port_CFG_fm_id(0, port)
        for field, value in (('parm_PortParm', ['/dev/ttyS1', 9600]), ('parm_PortTyp', 'AXIP'),
                             ('parm_baud', 9600), ('parm_kiss_TXD', 5), ('parm_set_kiss_param', False),
                             ('parm_serial_rts', False), ('parm_StationCalls', ['MD9XXX']),
                             ('parm_full_duplex', True), ('parm_telnet', {'x': 1}), ('parm_PortNr', 3)):
            ret = self._set(f'port_cfgs.0.{field}', value)
            self.assertEqual(ret['status'], 'error', field)
            self.assertIn('locally only', ret['reason'], field)
            self.assertEqual(self._set('port_cfgs.0', dict(port, **{field: value}))['status'], 'error', field)
        self.assertEqual(self.cfg.get_port_CFG_fm_id(0)['parm_PortParm'], ('/dev/ttyUSB0', 9600))
        # a new port with a device is refused too
        new = dict(port, parm_PortNr=1)
        self.assertEqual(self._set('port_cfgs.1', new)['status'], 'error')
        # still remote: name, timers, PacLen ...
        for field, value in (('parm_PortName', 'Neu'), ('parm_T2', 1500), ('parm_PacLen', 128),
                             ('parm_MaxFrame', 2), ('parm_TXD', 300), ('parm_mon_clr_rx', 'blue')):
            self.assertEqual(self._set(f'port_cfgs.0.{field}', value)['status'], 'ok', field)
        self.assertEqual(self._set('port_cfgs.0', dict(self.cfg.get_port_CFG_fm_id(0), parm_N2=10))['status'],
                         'ok')
        # the round trip is lossy for non UTF-8 bytes (KISS commands): the local value is kept
        stored = self.cfg.get_port_CFG_fm_id(0)
        self.assertEqual(stored['parm_kiss_end_cmd'], port['parm_kiss_end_cmd'])
        self.assertEqual(stored['parm_N2'], 10)

    def test_web_section_local_only_and_read_partly(self):
        web = {'bbs': {'enabled': True, 'host': '192.0.2.7', 'port': 8080, 'tls_cert': '/etc/x.pem',
                       'tls_key': '/etc/x.key', 'allow_plain': False, 'behind_proxy': True},
               'sys': {'enabled': False, 'host': '127.0.0.1', 'port': 8081, 'allow_plain': False}}
        self.cfg.set_CFG_by_key('web', web)
        for key, value in (('web', {}), ('web.sys.allow_plain', True), ('web.bbs.tls_key', '/tmp/k'),
                           ('web.bbs.host', '0.0.0.0')):
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
        self.assertEqual(self.cfg.get_CFG_by_key('web')['sys']['allow_plain'], False)
        self.assertEqual(self._get('web')['value'], {'bbs': {'enabled': True, 'port': 8080},
                                                     'sys': {'enabled': False, 'port': 8081}})
        self.assertEqual(self._get('web.bbs.host')['status'], 'error')
        text = json.dumps(self._get('*')) + json.dumps(self._get('web.bbs'))
        for secret in ('192.0.2.7', 'x.pem', 'x.key', 'behind_proxy'):
            self.assertNotIn(secret, text)

    def test_hashes_and_private_keys_masked(self):
        self.cfg.set_CFG_by_key('db_cfg', {'pw_hash': 'h1', 'web_pw_hash': 'h2', 'salt': 's1', 'tls_key': 'k1',
                                           'private_key': 'k2', 'tls_cert': 'public.pem', 'host': 'db.example'})
        val = self._get('db_cfg')['value']
        for k in ('pw_hash', 'web_pw_hash', 'salt', 'tls_key', 'private_key'):
            self.assertEqual(val[k], '********', k)
        self.assertEqual(val['tls_cert'], 'public.pem')

    def test_get_masks_db_password_and_aprs_passcode(self):
        self.cfg.set_CFG_by_key('db_cfg', {'host': 'db.example', 'user': 'popt', 'password': 'geheim123'})
        ais = self.cfg.get_CFG_aprs_ais()
        ais['ais_pass'] = '12345'
        self.cfg.set_CFG_aprs_ais(ais)
        for key in ('db_cfg', 'db_cfg.password', 'aprs_ais', 'aprs_ais.ais_pass', '*'):
            text = json.dumps(self._get(key))
            self.assertNotIn('geheim123', text, key)
            self.assertNotIn('12345', text, key)
        info = json.loads(self.mod.handle(json.dumps({'op': 'info', 'key': 'db_cfg'}).encode()).decode())
        self.assertNotIn('geheim123', json.dumps(info))


if __name__ == '__main__':
    unittest.main()
