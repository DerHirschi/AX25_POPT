"""
Testwache (KOORDINATION, SECURITY>KOORDINATION-461): guard against bypassing the cfg.set rules of
core/ui_port/net_admin.py through other write commands of the facade. cfg.set refuses a field of cfg/schema
LOCAL_FIELDS in a FILE_AREA from a network admin without gui.remote_system (REMOTE_SYSTEM_TEXT) and asks a step-up
('switch') for a network endpoint or a secret. A command that writes the same config fields by another way must
give a network admin at least the same: refused where cfg.set refuses, a step-up (or a refusal) where cfg.set
asks one.

Ratchet: every command whose handler (followed 3 calls deep) calls a POPT_CFG setter is in WRITERS - a new one
fails until it is entered with its case or its reason. Known bypasses are expectedFailure with the owner; they
turn into 'unexpected success' when fixed: then remove the decorator.
"""
import cli  # noqa: F401
import copy
import inspect
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS

REC = SimpleNamespace(account='MD5ADM')

# name -> what it writes and why that is covered (case below) or harmless
WRITERS = {
    'cfg.set': 'the rule itself (ARG_RULES)',
    'cfg.set_many': 'the rule itself (ARG_RULES)',
    'cfg.patch': 'the rule itself (ARG_RULES, on the patched area, CORE-158)',
    'udbsync.get_enabled_set': 'bbs udb_get_enabled only (the UDB GET switch: "get" is the protocol command, the '
                               'name says set) - admin + local_only, audit; test_userdb_p122_s1 SwitchFacade',
    'sched.set_options': 'planner_cfg incl. cmd_enabled (LOCAL_FIELDS) - case BypassCases (FACADE_ITEMS)',
    'aprs.settings_save': 'aprs_ais (ais_host), aprs_srv (on, bind, port, allow, public, secret) - case BypassCases',
    'bbs.mailsrv_apply': 'bbs_mail_servers (on, bind, port, tls_cert, tls_key ...) - case BypassCases',
    'dx.set_cfg': 'dx_mode_cfg: no LOCAL_FIELDS area',
    'mh.set_alarm_cfg': 'mh_cfg alarm part: no LOCAL_FIELDS area',
    'sound.set': 'gui_main_parm sound switches: no LOCAL_FIELDS area',
    'sound.voice_set': 'gui_main_parm gui_cfg_sprech_voice/_variant/_rate (PRIO 193): no LOCAL_FIELDS area; names '
                       'only from the program\'s own list (sound_port._checked)',
    'rights.block_list_set': 'the rights block list: no LOCAL_FIELDS area; an opening asks step-up (rights_opening)',
    'ext.txlock_set': 'txlock_cfg (R83 N2): port ids and times only, no LOCAL_FIELDS area; admin, also remote by '
                      'decision (KOORDINATION DW-150), checked (tx_lock.check_rules) and audited - NET_WRITERS',
}
NO_LOCAL_AREAS = ('dx_mode_cfg', 'mh_cfg', 'gui_main_parm')
# writers open to the net on purpose: the area they write has no field of this computer (NET_WRITER_AREAS)
NET_WRITERS = {'ext.txlock_set'}
NET_WRITER_AREAS = ('txlock_cfg',)

CALL = re.compile(r'\b([A-Za-z_][A-Za-z_0-9]*)\s*\(')
PKGS = ('core', 'cfg', 'schedule', 'ax25aprs', 'bbs', 'prp', 'UserDB', 'ax25', 'automation', 'gui')


def setUpModule():
    from core.ui_port import areas
    areas.load()


def _setter_re():
    from cfg.popt_config import POPT_CFG
    names = sorted(n for n in dir(POPT_CFG) if n.startswith('set_') and callable(getattr(POPT_CFG, n)))
    return re.compile(r'\.(' + '|'.join(map(re.escape, names)) + r')\s*\(|\bset_[a-z_]*_cfg\s*\(')


def writes(fnc, rx, depth=0, seen=None):
    seen = set() if seen is None else seen
    if fnc in seen or depth > 3:
        return set()
    seen.add(fnc)
    try:
        src = inspect.getsource(fnc)
    except (OSError, TypeError):
        return set()
    out = {m.group(0) for m in rx.finditer(src)}
    glb = getattr(fnc, '__globals__', {})
    for name in set(CALL.findall(src)):
        f = glb.get(name)
        if inspect.isfunction(f) and (f.__module__ or '').split('.')[0] in PKGS:
            out |= writes(f, rx, depth + 1, seen)
    return out


class Ratchet(unittest.TestCase):
    def test_every_config_writer_is_listed(self):
        rx = _setter_re()
        found = {n for n, e in COMMANDS.items() if writes(e.fnc, rx)}
        self.assertEqual(sorted(found - set(WRITERS)), [],
                         'new write command(s) of config fields: enter them in WRITERS with a case or a reason')
        self.assertEqual(sorted(set(WRITERS) - found), [], 'listed but no longer found: update WRITERS')

    def test_no_local_areas_really_have_no_local_fields(self):
        from cfg.schema import LOCAL_FIELDS
        self.assertEqual([a for a in NO_LOCAL_AREAS if a in LOCAL_FIELDS], [])
        self.assertEqual([a for a in NET_WRITER_AREAS if a in LOCAL_FIELDS], [])

    def test_writers_are_local_only(self):
        """ refusal() returns '' at once for a name open to the net: a writer must be local_only """
        self.assertEqual([n for n in WRITERS if not COMMANDS[n].local_only and n not in NET_WRITERS], [])


class Verdict:
    @staticmethod
    def of(name, args, switch=False, step_up=True):
        with mock.patch.object(na, 'remote_system_on', return_value=switch):
            why = na.refusal(COMMANDS[name], 'net', 'admin', args, REC)
            need = na.step_up_need(COMMANDS[name], args, REC) if step_up else ''
        return why, need

    @classmethod
    def cfg_set(cls, area, change):
        """ the verdict of cfg.set for the stored area with change applied (change(value) edits a copy) """
        old = na._stored(area)
        new = copy.deepcopy(old if old is not None else {})
        change(new)
        return cls.of('cfg.set', {'area': area, 'value': new})


class Base(unittest.TestCase):
    def assertNoBypass(self, facade, cfg_set):
        (why_f, need_f), (why_c, need_c) = facade, cfg_set
        self.assertTrue(why_c or need_c, 'precondition: cfg.set guards this field')
        if why_c:
            self.assertTrue(why_f, f'cfg.set refuses ({why_c!r}), the facade command does not')
        else:
            self.assertTrue(why_f or need_f, f'cfg.set asks step-up {need_c!r}, the facade command neither refuses '
                                             f'nor asks')


def _set(key, value, sub=None):
    def change(d):
        (d.setdefault(sub, {}) if sub else d)[key] = value
    return change


class BypassCases(Base):
    # SECURITY>KOORDINATION-461 a: fixed by DEV-Rechte (net_admin.FACADE_ITEMS, R71)
    def test_sched_set_options_cmd_enabled(self):
        self.assertNoBypass(Verdict.of('sched.set_options', {'options': {'cmd_enabled': True}}),
                            Verdict.cfg_set('planner_cfg', _set('cmd_enabled', True)))

    # SECURITY>KOORDINATION-461 c: fixed by DEV-APRS (net_admin CFG_CMDS, R71)
    def test_aprs_settings_save_srv_listener(self):
        srv = copy.deepcopy(na._stored('aprs_srv') or {})
        srv.update(on=True, bind='0.0.0.0', allow=['0.0.0.0/0'])
        self.assertNoBypass(Verdict.of('aprs.settings_save', {'ais': {}, 'areas': {'aprs_srv': srv}}),
                            Verdict.cfg_set('aprs_srv', lambda d: d.update(on=True, bind='0.0.0.0',
                                                                         allow=['0.0.0.0/0'])))

    # SECURITY>KOORDINATION-461 c: fixed by DEV-APRS (net_admin CFG_CMDS, R71)
    def test_aprs_settings_save_ais_host(self):
        self.assertNoBypass(Verdict.of('aprs.settings_save', {'ais': {'ais_host': ['192.0.2.7', 14580]}}),
                            Verdict.cfg_set('aprs_ais', _set('ais_host', ['192.0.2.7', 14580])))

    def test_mailsrv_apply_tls_file(self):           # fixed: cfg_apply.mailsrv_items in net_admin.FACADE_ITEMS (R71)
        self.assertNoBypass(Verdict.of('bbs.mailsrv_apply', {'cfg': {'pop3': {'tls_cert': '/tmp/x.pem'}}}),
                            Verdict.cfg_set('bbs_mail_servers', _set('tls_cert', '/tmp/x.pem', 'pop3')))

    def test_mailsrv_apply_listener(self):           # fixed: cfg_apply.mailsrv_items in net_admin.FACADE_ITEMS (R71)
        self.assertNoBypass(Verdict.of('bbs.mailsrv_apply', {'cfg': {'pop3': {'on': True, 'bind': '0.0.0.0'}}}),
                            Verdict.cfg_set('bbs_mail_servers', lambda d: d.setdefault('pop3', {}).update(
                                on=True, bind='0.0.0.0')))


class CfgSetItself(unittest.TestCase):
    def test_prp_admin_run_cmd_not_from_the_net(self):       # SECURITY>KOORDINATION-461 b: fixed (DEV-PRP)
        """ PRP SET_CONFIG keeps admin_run_cmd* local (_PROTECTED_PRP_PREFIX); cfg.set from the net must too """
        for key, value in (('admin_run_cmd', True), ('admin_run_cmd_whitelist', ['sh'])):
            with self.subTest(key=key):
                why, need = Verdict.cfg_set('prp_cfg', _set(key, value))
                self.assertTrue(why, f'cfg.set prp_cfg.{key} from a network admin is not refused')

    def test_port_cfgs_devices_not_from_the_net(self):
        """ SECURITY>KOORDINATION-464 (DEV-Rechte, net_admin.DEVICE_RULES): a serial device, kernel interface,
        PTY link or managed instance of port_cfgs only with gui.remote_system """
        stored = {0: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('192.0.2.5', 10093)}}
        for port in ({'parm_PortTyp': 'KISSSER', 'parm_PortParm': ('/dev/ttyUSB9', 9600)},
                     {'parm_PortTyp': 'AX25KERNEL', 'parm_PortParm': ('ax9', 0)},
                     {'parm_PortTyp': 'TNC2-EMU', 'parm_tnc2emu': {'transport': 'pty', 'pty_link': '/tmp/md5tnc'}},
                     {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('127.0.0.1', 10094), 'parm_ext_instance': 'dw'}):
            with self.subTest(port=port), mock.patch.object(na, '_stored', return_value=copy.deepcopy(stored)):
                why, _need = Verdict.of('cfg.set', {'area': 'port_cfgs', 'value': {**stored, 1: port}})
                self.assertEqual(why, na.REMOTE_SYSTEM_TEXT, f'cfg.set port_cfgs {port} from the net is not refused')

    def test_cfg_set_guards_hold(self):
        """ counter-check of the comparison: cfg.set itself guards the fields used above """
        for area, change in (('planner_cfg', _set('cmd_enabled', True)),
                             ('bbs_mail_servers', _set('tls_cert', '/tmp/x.pem', 'pop3'))):
            with self.subTest(area=area):
                self.assertEqual(Verdict.cfg_set(area, change)[0], na.REMOTE_SYSTEM_TEXT)
        self.assertEqual(Verdict.cfg_set('aprs_srv', lambda d: d.update(on=True, bind='0.0.0.0'))[1], 'switch')


if __name__ == '__main__':
    unittest.main()
