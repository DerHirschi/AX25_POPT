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
        # CORE-264: paths outside data/pipe/<id>/ only as an old setting (stored so when PoPT started)
        from core.pipe import paths
        at_start = mock.patch.dict(paths._AT_START, {('0-MD1XXX', 'pipe_parm_pipe_tx'): '/tmp/x/tx',
                                                     ('0-MD1XXX', 'pipe_parm_pipe_rx'): '/tmp/x/rx'})
        at_start.start()
        self.addCleanup(at_start.stop)
        self.assertTrue(self.cfg.set_pipe_CFG(pipe))
        return pipe

    def test_pipe_file_and_backend_fields_refused(self):
        self._pipe()
        for key, value in (('pipe_cfgs.0-MD1XXX.pipe_parm_pipe_tx', '/home/u/.ssh/id_rsa'),
                           ('pipe_cfgs.0-MD1XXX.pipe_parm_pipe_rx', '/home/u/.ssh/authorized_keys'),
                           ('pipe_cfgs.0-MD1XXX.pipe_parm_backend', 'tcp-server'),
                           # CORE>PRP-1: the key the pipe really uses (TCP target/bind, serial device)
                           ('pipe_cfgs.0-MD1XXX.pipe_be_address', ['192.0.2.1', 22]),
                           ('pipe_cfgs.0-MD1XXX.pipe_be_address', ['/dev/ttyS0', 9600]),
                           ('pipe_cfgs.0-MD1XXX.pipe_be_send_at_init', 'AT&F')):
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

    def test_pipe_address_in_whole_section(self):
        """ CORE>PRP-1: a whole pipe entry may not move the backend address; unchanged it keeps the local
        value (tuple, the transfer brings a list) """
        pipe = self._pipe(pipe_parm_backend='tcp-client', pipe_be_address=('192.0.2.7', 10093),
                          pipe_be_send_at_init='hello')
        evil = dict(pipe, pipe_be_address=['198.51.100.9', 10094])
        ret = self._set('pipe_cfgs.0-MD1XXX', evil)
        self.assertEqual(ret['status'], 'error')
        self.assertIn('pipe_be_address', ret['reason'])
        evil = dict(pipe, pipe_be_send_at_init='rm -rf ~')
        self.assertEqual(self._set('pipe_cfgs.0-MD1XXX', evil)['status'], 'error')
        same = dict(pipe, pipe_parm_PacLen=64)
        self.assertEqual(self._set('pipe_cfgs.0-MD1XXX', same)['status'], 'ok')
        stored = self.cfg.get_pipe_CFG()['0-MD1XXX']
        self.assertEqual(stored['pipe_be_address'], ('192.0.2.7', 10093))
        self.assertEqual(stored['pipe_be_send_at_init'], 'hello')
        self.assertEqual(stored['pipe_parm_PacLen'], 64)

    def test_pipe_address_not_added_to_a_pipe_without_it(self):
        """ CONFIG>PRP-8: pipe_be_address has no default on purpose (loopback fallback of the TCP server,
        SECURITY-57) - a remote admin may not add one """
        bare = self._pipe(pipe_parm_backend='tcp-server')
        bare.pop('pipe_be_address', None)
        self.cfg.set_pipe_CFG(bare)
        self.assertNotIn('pipe_be_address', self.cfg.get_pipe_CFG()['0-MD1XXX'])
        self.assertEqual(self._set('pipe_cfgs.0-MD1XXX', dict(bare, pipe_be_address=['0.0.0.0', 10093]))['status'],
                         'error')
        self.assertEqual(self._set('pipe_cfgs.0-MD1XXX.pipe_be_address', ['0.0.0.0', 10093])['status'], 'error')
        self.assertEqual(self._set('pipe_cfgs.0-MD1XXX', dict(bare, pipe_parm_PacLen=64))['status'], 'ok')
        self.assertNotIn('pipe_be_address', self.cfg.get_pipe_CFG()['0-MD1XXX'])

    def test_filetransfer_settings_never_writable(self):
        # KOORDINATION>PRP-30 (CONFIG-32): ft_cfg is wholly local - also with rx_dir under data/
        for key, value in (('ft_cfg', {'rx_dir': 'data/ft', 'x': 1}), ('ft_cfg.rx_dir', 'data/ft'),
                           ('ft_cfg.rx_dir', '/home/u/.ssh'), ('ft_cfg.x', 1)):
            self.assertIn('not writable remotely', prpAdminMod_config.protected_cfg_reason(key), key)


    # -- CONFIG>PRP-2: external programs, database, secrets ------------------------
    def _get(self, key):
        req = {'op': 'get', 'key': key}
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def test_program_and_database_sections_refused(self):
        for key, value in (('ext_process', {'exe': '/bin/sh'}), ('ext_process.0.exe', '/bin/sh'),
                           ('ext_process.0.autostart', True), ('db_cfg', {}), ('db_cfg.password', 'x'),
                           ('db_maint_cfg', {}), ('security', {}), ('security.enabled', False),
                           ('routing', {}),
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

    def test_port_backend_dicts_and_peer_refused(self):
        """ CORE>KOORDINATION-31: TNC2-EMU (TCP bind, pty, serial device), mesh connection, INTERN peer """
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='TNC2-EMU',
                    parm_tnc2emu={'transport': 'tcp', 'tcp_bind': '127.0.0.1', 'tcp_port': 10093})
        self.cfg.set_port_CFG_fm_id(0, port)
        for field, value in (('parm_tnc2emu', {'transport': 'tcp', 'tcp_bind': '0.0.0.0', 'tcp_port': 10093}),
                             ('parm_tnc2emu', {'transport': 'serial', 'ser_dev': '/dev/ttyS0'}),
                             ('parm_meshtastic', {'conn': 'serial'}), ('parm_meshcore', {'conn': 'serial'}),
                             ('parm_intern_peer', 3)):
            ret = self._set(f'port_cfgs.0.{field}', value)
            self.assertEqual(ret['status'], 'error', field)
            self.assertIn('locally only', ret['reason'], field)
            self.assertEqual(self._set('port_cfgs.0', dict(port, **{field: value}))['status'], 'error', field)
        self.assertEqual(self.cfg.get_port_CFG_fm_id(0)['parm_tnc2emu']['tcp_bind'], '127.0.0.1')
        self.assertEqual(self._set('port_cfgs.0', dict(self.cfg.get_port_CFG_fm_id(0), parm_T3=200))['status'],
                         'ok')

    def test_port_tnc_switches_refused(self):
        """ R37 (45a/45b): probe, KISS exit, auto KISS and the consent to stored TNC commands - local only,
        as a path and inside the port; the other port fields stay remote """
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='KISSSER', parm_PortParm=('/dev/ttyUSB0', 9600))
        self.cfg.set_port_CFG_fm_id(0, port)
        for field in ('parm_tnc_probe', 'parm_tnc_probe_kiss_exit', 'parm_tnc_auto_kiss', 'parm_tnc_store_ok'):
            self.assertIn(field, port)
            ret = self._set(f'port_cfgs.0.{field}', True)
            self.assertEqual(ret['status'], 'error', field)
            self.assertIn('locally only', ret['reason'], field)
            self.assertEqual(self._set('port_cfgs.0', dict(port, **{field: True}))['status'], 'error', field)
            self.assertEqual(self._set('port_cfgs', {'0': dict(port, **{field: True})})['status'], 'error', field)
            self.assertIs(self.cfg.get_port_CFG_fm_id(0)[field], False, field)
        self.assertEqual(self._set('port_cfgs.0', dict(self.cfg.get_port_CFG_fm_id(0), parm_T2=1500))['status'],
                         'ok')
        self.assertNotIn('parm_tnc2emu', [f for f in prpAdminMod_config._LOCAL_ONLY_FIELDS['port_cfgs']
                                          if f.startswith('parm_tnc_')])

    def test_forward_path_onewire_device_and_gpio_refused(self):
        """ SECURITY-58: BBS forward connect path (L4), 1-Wire device path (L5), whole gpio_cfg (L3) """
        from cfg.default_config import getNew_1wire_cfg, getNew_1wire_device_cfg
        onewire = dict(getNew_1wire_cfg(), sensor_cfg={'$1wire-1': getNew_1wire_device_cfg('28-0000')})
        self.cfg.set_CFG_by_key('1wire_cfg', onewire)
        for key, value in (('1wire_cfg.sensor_cfg.$1wire-1.device_path', '../../etc'),
                           ('1wire_cfg', dict(onewire, sensor_cfg={'$1wire-1': dict(
                               onewire['sensor_cfg']['$1wire-1'], device_path='../x')})),
                           ('bbs_main', {'fwd_bbs_cfg': {'MD2XXX': {'conn_script': [{'cmd': 'C MD9XXX'}]}}}),
                           # SECURITY>BBS-12: web bulletin distributors only by the sysop on site
                           ('bbs_main.web_bl_dist', ['WW']), ('bbs_main', {'web_bl_dist': ['WW']}),
                           # guest exception (MUSS, guest without login): only on site
                           ('bbs_main.guest_sp_sysop', True), ('bbs_main', {'guest_sp_sysop': True}),
                           # UDB GET (PRIO 91 S3f): only on site
                           ('bbs_main.udb_get_enabled', True), ('bbs_main', {'udb_get_enabled': True})):
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
            self.assertIn('locally only', ret['reason'], key)
        self.assertEqual(self.cfg.get_CFG_by_key('1wire_cfg')['sensor_cfg']['$1wire-1']['device_path'], '28-0000')
        self.assertEqual(self._set('1wire_cfg.loop_timer', 120)['status'], 'ok')
        ret = self._set('gpio_cfg', {'pin_5': {'pin': 5, 'pin_dir_in': False, 'value': True}})
        self.assertEqual(ret['status'], 'error')
        self.assertIn('not writable remotely', ret['reason'])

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


class TestLocalOnlyFieldNames(unittest.TestCase):
    """ CORE>KOORDINATION-31: a lock on a key the program does not use protects nothing
    ('pipe_be_c_address' was locked while the pipe reads 'pipe_be_address'). """

    # read and written without a default on purpose: the fallback depends on the backend and is loopback for
    # the TCP server (CONFIG>PRP-8, SECURITY-57)
    NOT_IN_DEFAULTS = frozenset({'pipe_be_address'})

    @staticmethod
    def _defaults():
        from cfg import default_config as dc
        from ax25.ax25_ports.mesh.config import getNew_mesh_cfg
        from ax25.ax25_ports.telnet.config import getNew_telnet_cfg
        from ax25.ax25_ports.tnc_emu.config import getNew_tnc2emu_cfg
        from core.ext_process.direwolf import new_instance_cfg
        from cfg.ft_cfg import getNew_ft_cfg
        from cfg.planner_cfg import getNew_planner_cfg
        from cfg.stat_audit_export_cfg import getNew_stat_audit_export_cfg
        from cfg.printer_cfg import getNew_printer_cfg
        from automation.rules_store import getNew_automation_rules_cfg
        from cfg.mqtt_cfg import getNew_mqtt_cfg
        from cfg.db_cfg import getNew_db_maint_cfg
        port = dict(dc.getNew_port_cfg(), parm_meshtastic=getNew_mesh_cfg(), parm_meshcore=getNew_mesh_cfg())
        port['parm_telnet'], port['parm_tnc2emu'] = getNew_telnet_cfg(), getNew_tnc2emu_cfg()
        return {
            'pipe_cfgs': dc.getNew_pipe_cfg(),
            'port_cfgs': port,
            'beacon_tasks': dc.getNew_BEACON_cfg(),
            'aprs_ais': dc.getNew_APRS_ais_cfg(),
            'aprs_srv': dc.getNew_APRS_srv_cfg(),
            'mcast_cfg': dc.getNew_mcast_cfg(),
            'bbs_main': dict(dc.getNew_BBS_cfg(), fwd=dc.getNew_BBS_FWD_cfg()),
            '1wire_cfg': dict(dc.getNew_1wire_cfg(), sensor_cfg={'$1wire-1': dc.getNew_1wire_device_cfg('28-0')}),
            'ext_process': {'instances': {'dw1': new_instance_cfg()}},
            'ft_cfg': getNew_ft_cfg(),
            'planner_cfg': getNew_planner_cfg(),
            'stat_audit_export': getNew_stat_audit_export_cfg(),
            'printer_cfg': getNew_printer_cfg(),         # DEV-TNC R40 (printer, local only)
            'automation_rules_cfg': getNew_automation_rules_cfg(),     # own rules, local only (R40)
            'bbs_mail_servers': dc.getNew_bbs_mail_servers_cfg(),      # BBS POP3 server (BBS-126, local only)
            'mqtt_cfg': getNew_mqtt_cfg(),             # MQTT / Home Assistant (PRIO 107, local only)
            'db_maint_cfg': getNew_db_maint_cfg(),     # R83 folder rule: backup_dir local only
        }

    @staticmethod
    def _keys(value, out):
        if isinstance(value, dict):
            for k, v in value.items():
                out.add(str(k))
                TestLocalOnlyFieldNames._keys(v, out)
        return out

    @staticmethod
    def _match(field, keys) -> bool:
        if field.endswith('*'):
            return any(k.startswith(field[:-1]) for k in keys)
        return field in keys

    def test_every_locked_field_is_in_the_default_config(self):
        defaults = self._defaults()
        for section, fields in prpAdminMod_config._LOCAL_ONLY_FIELDS.items():
            # a new section in cfg/schema LOCAL_FIELDS needs its defaults in _defaults() above
            self.assertIn(section, defaults, f'{section}: add its default config to _defaults()')
            keys = self._keys(defaults[section], set())
            for field in fields - self.NOT_IN_DEFAULTS:
                self.assertTrue(self._match(field, keys), f'{section}: {field} not in the default config')

    def test_every_locked_field_is_used_by_the_program(self):
        """ the key text appears in program code besides the default config and the admin module """
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        skip_dirs = {os.path.join(root, d) for d in ('tests', os.path.join('prp', 'prp_admin'))}
        # where the lists and defaults are written down, not read
        skip_files = {os.path.join(root, 'cfg', 'default_config.py'), os.path.join(root, 'cfg', 'schema', '__init__.py')}
        texts = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if os.path.join(base, d) not in skip_dirs and not d.startswith('.')
                       and d not in ('__pycache__', 'data')]
            for name in files:
                path = os.path.join(base, name)
                if name.endswith('.py') and path not in skip_files:
                    with open(path, encoding='utf-8', errors='replace') as f:
                        texts.append(f.read())
        code = '\n'.join(texts)
        for section, fields in prpAdminMod_config._LOCAL_ONLY_FIELDS.items():
            for field in fields:
                needle = "'" + (field[:-1] if field.endswith('*') else field + "'")
                self.assertTrue(needle in code, f'{section}: {field} is not used by the program')


class TestLocalOnlyFieldsFromSchema(unittest.TestCase):
    """ Round 27 (skizze §10): PRP takes cfg/schema LOCAL_FIELDS and keeps its own additions """

    # the remote lock list of round 26 (f189ad1a): every field stays locked
    ROUND_26 = {
        'pipe_cfgs': {'pipe_parm_pipe_tx', 'pipe_parm_pipe_rx', 'pipe_parm_backend', 'pipe_be_address',
                      'pipe_be_send_at_init'},
        'port_cfgs': {'parm_ext_instance', 'parm_PortNr', 'parm_PortTyp', 'parm_PortParm', 'parm_baud',
                      'parm_serial_*', 'parm_kiss_*', 'parm_set_kiss_param', 'parm_full_duplex', 'parm_StationCalls',
                      'parm_telnet', 'parm_axip_*', 'parm_tnc2emu', 'parm_meshtastic', 'parm_meshcore',
                      'parm_intern_peer'},
        'beacon_tasks': {'text_filename'},
        'aprs_ais': {'ais_host'},
        'mcast_cfg': {'mcast_axip_list'},
        'bbs_main': {'axip_add', 'conn_script', 'web_bl_dist', 'guest_sp_sysop', 'udb_get_enabled'},
        '1wire_cfg': {'device_path'},
    }

    def test_round_26_fields_stay_locked(self):
        for section, fields in self.ROUND_26.items():
            self.assertLessEqual(fields, set(prpAdminMod_config._LOCAL_ONLY_FIELDS[section]), section)

    def test_every_shared_local_field_is_locked_remotely(self):
        from cfg.schema import LOCAL_FIELDS
        for section, fields in LOCAL_FIELDS.items():
            self.assertLessEqual(set(fields), set(prpAdminMod_config._LOCAL_ONLY_FIELDS[section]), section)

    def test_prp_additions_are_not_in_the_import_table(self):
        """ conn_script and the port device fields move with an import on purpose (CONFIG>PRP-10) """
        from cfg.schema import LOCAL_FIELDS
        self.assertNotIn('conn_script', LOCAL_FIELDS.get('bbs_main', ()))
        self.assertNotIn('port_cfgs', LOCAL_FIELDS)
        self.assertIn('conn_script', prpAdminMod_config._LOCAL_ONLY_FIELDS['bbs_main'])


if __name__ == '__main__':
    unittest.main()
