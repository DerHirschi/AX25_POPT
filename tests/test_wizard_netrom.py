"""
Wizard W6 'add a NET/ROM link' (DEV-Wizard): node station needed, partner/alias/digis checks, no Telnet
ports, radio rule (link and routing stay off without the tick), store through RoutingAdmin.apply_config
(fake) or directly into the config, real save in a temp dir. Example values: calls MD<n>xxx, RFC 5737.
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest

from core.wizard import netrom_wizard
from core.wizard.model import WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIONS = {'MD1ABC': {'stat_parm_cli': 'USER'}, 'MD2NOD': {'stat_parm_cli': 'NODE'}}
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP'},
    1: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET'},
    2: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'},
}


def _routing(**kw):
    from core.routing.config import getNew_routing_cfg
    return dict(getNew_routing_cfg(), **kw)


class _FakeCfg:

    def __init__(self, routing=None):
        self.routing = routing or _routing()
        self.saves = 0

    def get_routing_cfg(self):
        import copy
        return copy.deepcopy(self.routing)

    def set_routing_cfg(self, routing):
        from core.routing.config import normalize_routing_cfg
        self.routing = normalize_routing_cfg(routing)

    def save_MAIN_CFG_to_file(self):
        self.saves += 1


class _FakeAdmin:

    def __init__(self, fail=None, delay=0.0):
        self.calls = []
        self.fail = fail
        self.delay = delay

    def apply_config(self, draft, base=None):
        time.sleep(self.delay)
        self.calls.append((draft, base))
        if self.fail is not None:
            raise self.fail
        return dict(cfg=draft, warnings=[], overwritten=[])


def _build(routing=None, ports=None, stations=None):
    return netrom_wizard.build(_routing() if routing is None else routing, PORTS if ports is None else ports,
                               STATIONS if stations is None else stations)


def _walk(state, ctx=None, **kw):
    wizard = _build(**kw)
    if ctx is not None:
        ctx.setdefault('node', wizard.node)
    run = WizardRun(wizard, state=state, ctx=ctx)
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


def _wait(poll, sec=5.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        answer = poll()
        if answer is not None:
            return answer
        time.sleep(0.02)
    return None


class TestSteps(unittest.TestCase):

    def test_walk(self):
        run = _walk({'call': 'md5nod', 'alias': 'tsthan'})
        self.assertEqual([s.id for s in run.visible_steps()], ['start', 'partner', 'typ', 'port', '_preview', '_done'])
        self.assertEqual(run.get('typ'), 'N')
        self.assertEqual(run.get('port_id'), 0)
        self.assertEqual(run.wizard.node, 'MD2NOD')
        self.assertEqual([f.key for f in run.sends_fields()], ['link_on', 'routing_on'])
        self.assertFalse(run.get('link_on') or run.get('routing_on'))

    def test_node_needed(self):
        run = WizardRun(_build(stations={'MD1ABC': {'stat_parm_cli': 'USER'}}))
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_nl_no_node')
        two = dict(STATIONS, MD3NOD={'stat_parm_cli': 'NODE'})
        run = WizardRun(_build(stations=two))
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''], ('wz_err_nl_node_unclear', ('MD2NOD, MD3NOD',)))
        run = WizardRun(_build(routing=_routing(node_call='MD3NOD'), stations=two))
        self.assertTrue(run.next())
        self.assertEqual(run.wizard.node, 'MD3NOD')

    def test_node_info_text(self):
        run = WizardRun(_build())
        field = run.wizard.steps[0].fields[0]
        self.assertEqual(field.text_args(run.state), ('MD2NOD',))

    def test_partner_checks(self):
        for state, key, err in (({'call': ''}, 'call', 'wz_err_required'),
                                ({'call': 'MD1-A-B'}, 'call', 'wz_err_call'),
                                ({'call': 'MD2NOD'}, 'call', 'wz_err_nl_own'),
                                ({'call': 'MD5NOD', 'alias': 'TOO-LONG1'}, 'alias', 'wz_err_nl_alias'),
                                ({'call': 'MD5NOD', 'alias': 'A B'}, 'alias', 'wz_err_nl_alias')):
            run = WizardRun(_build(), state=state)
            run.next()
            self.assertEqual(run.current_step().id, 'partner')
            self.assertFalse(run.next(), state)
            self.assertEqual(run.errors[key][0], err, state)

    def test_ports_without_telnet_and_axip_fields(self):
        run = WizardRun(_build(), state={'call': 'MD5NOD'})
        for _ in range(3):
            run.next()
        step = run.current_step()
        self.assertEqual(step.id, 'port')
        self.assertEqual([c.value for c in step.fields[0].get_choices(run.state)], [0, 2])
        visible = lambda: [f.key for f in step.fields if f.is_visible(run.state) and not f.sends]
        self.assertEqual(visible(), ['port_id', 'digis'])
        run.set('port_id', 2)
        self.assertEqual(visible(), ['port_id', 'axip_ip', 'axip_port', 'digis'])
        run.set('axip_ip', '192.0.2.10')
        run.set('axip_port', '99999')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['axip_port'][0], 'wz_err_port_number')
        run.set('axip_port', '10093')
        run.set('digis', 'MD6DIG MD7DIG MD8DIG')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['digis'][0], 'wz_err_nl_digis')
        run.set('digis', 'md6dig')
        self.assertTrue(run.next())

    def test_existing_link_and_no_port(self):
        routing = _routing(links=[{'call': 'MD5NOD', 'port_id': 0, 'typ': 'N'}])
        run = WizardRun(_build(routing=routing), state={'call': 'MD5NOD'})
        for _ in range(3):
            run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors['port_id'], ('wz_err_nl_exists', ('MD5NOD', 0)))
        run.set('port_id', 2)
        self.assertTrue(run.next())
        run = WizardRun(_build(ports={1: PORTS[1]}), state={'call': 'MD5NOD'})
        for _ in range(3):
            run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_nl_no_port')

    def test_plan_and_notes(self):
        run = _walk({'call': 'MD5NOD', 'alias': 'TSTHAN', 'port_id': 2, 'digis': 'MD6DIG'})
        plan = {c.text_key: c.new for c in run.plan()}
        self.assertEqual(plan['wz_ch_nl_partner'], 'TSTHAN:MD5NOD')
        self.assertEqual(plan['wz_ch_nl_port'], '2 via MD6DIG')
        self.assertEqual(plan['wz_ch_nl_node'], 'MD2NOD')
        self.assertEqual([n.text_key for n in run.notes()],
                         ['wz_note_nl_radio', 'wz_note_nl_routing_off', 'wz_note_nl_axip_empty'])
        run = _walk({'call': 'MD5NOD'}, routing=_routing(enabled=True, node_call='MD2NOD'))
        self.assertEqual([f.key for f in run.sends_fields()], ['link_on'])
        self.assertEqual([n.text_key for n in run.notes()], ['wz_note_nl_radio'])


class TestApply(unittest.TestCase):

    def test_through_admin_switched_off(self):
        cfg, admin = _FakeCfg(), _FakeAdmin()
        run = _walk({'call': 'MD5NOD', 'alias': 'TSTHAN', 'port_id': 2, 'axip_ip': '192.0.2.10',
                     'axip_port': '10093'}, ctx={'cfg': cfg, 'admin': admin, 'backup': None})
        run.set('link_on', True)          # set() never switches on a sends-field
        self.assertTrue(run.finish(), run.results)
        self.assertEqual([r.text_key for r in run.results], ['wz_res_nl_saved', 'wz_res_nl_off'])
        self.assertEqual(_wait(run.results[0].poll), (True, 'wz_res_nl_active', ()))
        draft, base = admin.calls[0]
        self.assertFalse(draft['enabled'])
        link = draft['links'][-1]
        self.assertEqual((link['call'], link['alias'], link['typ'], link['port_id'], link['enabled']),
                         ('MD5NOD', 'TSTHAN', 'N', 2, False))
        self.assertEqual((link['axip_ip'], link['axip_port']), ('192.0.2.10', 10093))
        self.assertEqual(base['links'], [])
        self.assertEqual(cfg.saves, 0)        # the admin saves

    def test_switched_on_with_ticks(self):
        cfg, admin = _FakeCfg(), _FakeAdmin()
        run = _walk({'call': 'MD5NOD', 'digis': 'MD6DIG'}, ctx={'cfg': cfg, 'admin': admin, 'backup': None})
        run.set_sends('link_on', True)
        run.set_sends('routing_on', True)
        self.assertTrue(run.finish())
        _wait(run.results[0].poll)
        draft = admin.calls[0][0]
        self.assertTrue(draft['enabled'])
        self.assertEqual(draft['node_call'], 'MD2NOD')
        self.assertTrue(draft['links'][-1]['enabled'])
        self.assertEqual(draft['links'][-1]['digis'], ['MD6DIG'])
        self.assertEqual(run.results[-1].text_key, 'wz_res_nl_on')

    def test_admin_refuses(self):
        from core.routing.admin import AdminValidationError
        from core.routing.config_check import Problem, ERROR
        err = AdminValidationError([Problem(ERROR, 'link MD5NOD/0', 'rt_val_port_virtual', dict(port=0))])
        run = _walk({'call': 'MD5NOD'}, ctx={'cfg': _FakeCfg(), 'admin': _FakeAdmin(fail=err), 'backup': None})
        self.assertTrue(run.finish())
        ok, key, args = _wait(run.results[0].poll)
        self.assertFalse(ok)
        self.assertEqual(key, 'wz_res_nl_fail')
        self.assertIn('link MD5NOD/0', args[0])

    def test_slow_engine(self):
        run = _walk({'call': 'MD5NOD'}, ctx={'cfg': _FakeCfg(), 'admin': _FakeAdmin(delay=0.5), 'backup': None,
                                             'save_timeout': 0.05})
        run.finish()
        poll = run.results[0].poll
        time.sleep(0.1)
        self.assertEqual(poll(), (False, 'wz_res_nl_slow', ()))
        poll.thread.join(2)

    def test_without_engine_writes_config(self):
        cfg = _FakeCfg()
        run = _walk({'call': 'MD5NOD', 'typ': 'I'}, ctx={'cfg': cfg, 'admin': None, 'backup': None})
        self.assertTrue(run.finish(), run.results)
        self.assertEqual([r.text_key for r in run.results], ['wz_res_nl_saved', 'wz_res_nl_next_start'])
        self.assertEqual(cfg.saves, 1)
        self.assertEqual([(lk['call'], lk['typ'], lk['enabled']) for lk in cfg.routing['links']],
                         [('MD5NOD', 'I', False)])
        self.assertFalse(cfg.routing['enabled'])

    def test_clash_appearing_later_is_refused(self):
        cfg = _FakeCfg()
        run = _walk({'call': 'MD5NOD'}, ctx={'cfg': cfg, 'admin': None, 'backup': None})
        cfg.routing['links'].append({'call': 'MD5NOD', 'port_id': 0, 'typ': 'N'})
        self.assertFalse(run.finish())
        self.assertEqual(run.results[0].text_key, 'wz_err_nl_exists')
        self.assertEqual(cfg.saves, 0)

    def test_cancel_writes_nothing(self):
        cfg, admin = _FakeCfg(), _FakeAdmin()
        run = _walk({'call': 'MD5NOD'}, ctx={'cfg': cfg, 'admin': admin, 'backup': None})
        run.cancel()
        self.assertFalse(run.finish())
        self.assertEqual((admin.calls, cfg.saves), ([], 0))

    def test_texts_exist(self):
        import re
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        with open(netrom_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-z0-9_A-Z]+)'", src))):
            self.assertIn(key, STR_TABLE_WIZARD, key)
        self.assertIn('wz_area_netrom', STR_TABLE_WIZARD)
        self.assertIn('wz_nl_menu', STR_TABLE_WIZARD)


REAL_SAVE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import netrom_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
stations = {'MD2NOD': {'stat_parm_cli': 'NODE'}}
ports = {0: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'}}
wizard = netrom_wizard.build(POPT_CFG.get_routing_cfg(), ports, stations)
run = WizardRun(wizard, state=json.loads(sys.argv[2]), ctx={'admin': None, 'node': wizard.node})
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
POPT_CFG.close_saves()      # as PoPT at shutdown: the wizard saves in the background (R28 S1)
"""

REAL_ADMIN = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.routing.admin import RoutingAdmin
from core.wizard import netrom_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG


class Engine:          # only what RoutingAdmin.apply_config needs; no routing thread
    popt = None
    virtual_ports = {1}
    reloads = 0

    def reload_config(self, wait=0):
        Engine.reloads += 1


stations = {'MD2NOD': {'stat_parm_cli': 'NODE'}}
ports = {0: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'}}
wizard = netrom_wizard.build(POPT_CFG.get_routing_cfg(), ports, stations)
run = WizardRun(wizard, state=json.loads(sys.argv[2]), ctx={'admin': RoutingAdmin(Engine()), 'node': wizard.node})
while not run.is_preview():
    assert run.next(), run.errors
run.set_sends('routing_on', True)
print('finish', run.finish(), [r.text_key for r in run.results])
poll = next(r.poll for r in run.results if r.poll is not None)
poll.thread.join(10)
print('poll', poll(), 'reloads', Engine.reloads)
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
r = POPT_CFG.get_routing_cfg()
print('routing', r['enabled'], [(l['call'], l['alias'], l['typ'], l['port_id'], l['enabled'], l['axip_ip'])
                                 for l in r['links']])
"""


class TestRealSave(unittest.TestCase):

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_two_links(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_SAVE, tmp, json.dumps({'call': 'MD5NOD', 'alias': 'TSTHAN',
                                                       'axip_ip': '192.0.2.10', 'axip_port': '10093'}))
            self.assertIn("finish True", out)
            out = self._py(REAL_SAVE, tmp, json.dumps({'call': 'MD6NOD', 'typ': 'F'}))
            self.assertIn("'wz_res_nl_saved', 'wz_res_nl_next_start'", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("routing False [('MD5NOD', 'TSTHAN', 'N', 0, False, '192.0.2.10'), "
                          "('MD6NOD', '', 'F', 0, False, '')]", out)


    def test_through_real_routing_admin(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_ADMIN, tmp, json.dumps({'call': 'MD5NOD', 'typ': 'I'}))
            self.assertIn("finish True ['wz_res_backup', 'wz_res_nl_saved', 'wz_res_nl_off']", out)
            self.assertIn("poll (True, 'wz_res_nl_active', ()) reloads 1", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("routing True [('MD5NOD', '', 'I', 0, False, '')]", out)


class TestNoTk(unittest.TestCase):

    def test_core_part_without_tk(self):
        code = ('import sys\n'
                'class Block:\n'
                '    def find_spec(self, name, path=None, target=None):\n'
                '        if name.split(".")[0] in ("tkinter", "_tkinter", "gui", "matplotlib"):\n'
                '            raise ImportError("blocked " + name)\n'
                'sys.meta_path.insert(0, Block())\n'
                'from core.wizard import netrom_wizard\n'
                'from core.wizard.model import WizardRun\n'
                'w = netrom_wizard.build({}, {0: {"parm_PortTyp": "AXIP"}}, {"MD2NOD": {"stat_parm_cli": "NODE"}})\n'
                'run = WizardRun(w, state={"call": "MD5NOD"})\n'
                'print("ok", len(w.steps), netrom_wizard.build_link(run.state)["call"])\n')
        out = subprocess.run([sys.executable, '-c', code], cwd=REPO, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), 'ok 4 MD5NOD')


if __name__ == '__main__':
    unittest.main()
