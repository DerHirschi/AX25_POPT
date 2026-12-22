"""
U5b preparation (KOORDINATION, 22.12.): one instance for node and BBS, set up the way a user does it, saved
and read back by a second interpreter (the real POPT_CFG in an empty temp dir), then exported and imported
into a second empty instance.
Setup: W1 first start (own call, KISS TCP port to a modem), W2 twice (two AXIP ports), W10 node (MD1ABC-5,
routing on with the preview tick, no engine), W9 mailbox (MD1ABC-8, forward, no running BBS), then the
port settings model turns port 0 into a managed Dire Wolf port (KISSTCP + ext_process instance).
Expected: three stations (USER, NODE, BOX), node and BBS call on every port, routing and BBS config as set,
the TX confirmation 'ptt' of a new KISS port, the instance reference; after an import into an empty
instance the same, except what the import never takes over (routing is not switched on, the program path
and conf of the instance stay local). Example values only: MD<n>xxx, RFC 5737, ports 10093+n.
"""
import cli  # noqa: F401  (test convention: import order like PoPT)
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SETUP = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import first_start, port_wizard, node_wizard, bbs_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG as C


def walk(wiz, state, ctx=None, sends=()):
    run = WizardRun(wiz, state=state, ctx=ctx or {})
    while not run.is_preview():
        assert run.next(), run.errors
    for field in sends:
        run.set_sends(field, True)
    assert run.finish(), [r.text_key for r in run.results]
    print('done', [r.text_key for r in run.results if not r.ok])


walk(first_start.build(themes=['clam'], cur_theme='clam', cur_lang=0),
     {'call': 'md1abc', 'locator': 'jo62qm', 'way': 'modem', 'lang': 0,
      'modem_host': '192.0.2.10', 'modem_port': '10093'})
for name, udp in (('AXIP1', '10094'), ('AXIP2', '10095')):
    cli_types = {c: s.get('stat_parm_cli') for c, s in C.get_stat_CFGs().items()}
    walk(port_wizard.build(C.get_port_CFGs(), cli_types, devices=lambda: []),
         {'kind': 'axip', 'axip_port': udp, 'port_name': name}, ctx={'port_manager': None, 'backup': None})
walk(node_wizard.build(C.get_routing_cfg(), C.get_port_CFGs(), C.get_stat_CFGs()), {'alias': 'MDABC'},
     ctx={'admin': None, 'backup': None}, sends=('routing_on',))
walk(bbs_wizard.build(C.get_BBS_cfg(), C.get_port_CFGs(), C.get_stat_CFGs()), {'kind': 'fwd', 'regio': '#HH.DEU.EU'},
     ctx={'bbs': None, 'backup': None})

# port 0 -> managed Dire Wolf through the (Tk-free) port settings model, as the port settings tab saves it
from gui.settings.port_settings import direwolf_model, model
exe = os.path.abspath('fake_direwolf')
with open(exe, 'w') as f:
    f.write('#!/bin/sh\n')
os.chmod(exe, 0o755)
conf = os.path.abspath('direwolf.conf')
with open(conf, 'w') as f:
    f.write('MYCALL MD1ABC\nKISSPORT 10093\n')
keys = list(C.get_stat_CFGs())
port0 = C.get_port_CFG_fm_id(0)
form = model.form_from_cfg(port0, 'linux', station_keys=keys)
form['choice'] = direwolf_model.TYPE_CHOICE
form['direwolf'].update(exe=exe, conf=conf, tx_confirm=True)
new, errors = model.collect(port0, form, station_keys=keys)
assert not errors, errors
assert C.set_port_CFG_fm_id(0, new)
assert direwolf_model.save_instance(form, C, new)
C.save_PORT_CFG_to_file()
C.save_MAIN_CFG_to_file()
C.close_saves()
'''

READ = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG as C
r = C.get_routing_cfg()
b = C.get_BBS_cfg()
print(json.dumps(dict(
    stations={c: s.get('stat_parm_cli') for c, s in C.get_stat_CFGs().items()},
    ports={str(i): [p['parm_PortTyp'], list(p['parm_PortParm']), sorted(p['parm_StationCalls']),
                    p.get('parm_tx_confirm'), p.get('parm_ext_instance', '')]
           for i, p in C.get_port_CFGs().items()},
    routing=[r.get('enabled'), r.get('node_call'), r.get('alias')],
    bbs=[b['user'], b['sysop'], b['regio'], b['enable_fwd'], b['auto_conn']],
    ext={e['name']: [bool(e.get('exe')), bool(e.get('conf')), e.get('tx_confirm')] for e in C.get_ext_process_cfg()},
)))
'''

TRANSFER = r'''
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG as C
from cfg import cfg_transfer as X
if sys.argv[2] == 'export':
    X.save_export(sys.argv[3], X.build_export(C))
else:
    res = X.apply_import(C, X.load_export(sys.argv[3]), backup=False, who='MD1ABC')
    print('review', res.get('review'), 'refused', res.get('refused'))
    C.close_saves()
'''

CALLS = ['MD1ABC', 'MD1ABC-5', 'MD1ABC-8']


class NodeAndBBSInOneInstance(unittest.TestCase):

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=180, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])
        return res.stdout

    def _read(self, cwd) -> dict:
        return json.loads(self._py(READ, cwd).strip().splitlines()[-1])

    def _instance(self, tmp, name):
        path = os.path.join(tmp, name)
        os.makedirs(os.path.join(path, 'data', 'userdata'))
        return path

    def test_setup_reload_export_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            one = self._instance(tmp, 'one')
            out = self._py(SETUP, one)
            self.assertEqual(out.count('done []'), 5, out)
            got = self._read(one)
            self.assertEqual(got['stations'], {'MD1ABC': 'USER', 'MD1ABC-5': 'NODE', 'MD1ABC-8': 'BOX'})
            self.assertEqual(got['ports'], {
                # a managed Dire Wolf runs here: the remote modem host becomes 127.0.0.1 (DEV-Direwolf ff0ba705)
                '0': ['KISSTCP', ['127.0.0.1', 10093], CALLS, 'ptt', 'dw-port0'],
                '1': ['AXIP', ['0.0.0.0', 10094], CALLS, 'off', ''],
                '2': ['AXIP', ['0.0.0.0', 10095], CALLS, 'off', ''],
            })
            self.assertEqual(got['routing'], [True, 'MD1ABC-5', 'MDABC'])
            self.assertEqual(got['bbs'][:4], ['MD1ABC-8', 'MD1ABC', '#HH.DEU.EU', True])   # auto_conn: W9 decides
            self.assertEqual(got['ext'], {'dw-port0': [True, True, True]})

            export = os.path.join(tmp, 'export.json')
            self._py(TRANSFER, one, 'export', export)
            two = self._instance(tmp, 'two')
            out = self._py(TRANSFER, two, 'import', export)
            self.assertIn("review ['dw-port0'] refused []", out)
            imported = self._read(two)
            for key in ('stations', 'ports', 'bbs'):
                self.assertEqual(imported[key], got[key], key)
            # what an import never does: switch routing on, take over program path, conf and TX confirmation
            # ('-d o', SECURITY>CONFIG-15) of an instance - a new instance here starts with it off
            self.assertEqual(imported['routing'], [False, 'MD1ABC-5', 'MDABC'])
            self.assertEqual(imported['ext'], {'dw-port0': [False, False, False]})


if __name__ == '__main__':
    unittest.main()
