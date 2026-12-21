"""
Wizard W17 'switch from TNN' (DEV-Wizard, sketch SKIZZE_W17_TNN_UMSTIEG.md, interface NETROM>PLAN-WIZARD-2):
TNB file checks, port mapping (default 'ignore' unless number and name match), the radio rule (what would send
only with the tick, else switched off), host links on ports that are not mapped left out, nothing written on a
validation error, the order backup -> station -> converse -> routing, the list to tick off, and a real run with
POPT_CFG in a temp dir. The TNB is made up: calls MD<n>xxx, addresses RFC 5737.
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import tnn_wizard
from core.wizard.model import WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TNB = """\
; made up start file
PORT 0 NAME=Funk on MAXFRAME=4 L4AUTO=2
PORT 1 NAME=AXIP on
LINKS + I 1 inp1:MD1INP INFO=Testlink INP
LINKS + N+ 0 tnn2:MD2TNN-3 MD5DIG
PAR 17 60
PARMS Statusbake 900
BEACON 0 10 3 STATUS
BEACON 1 = Test node MD9NOD
IPA 192.0.2.10/24
SYSPASS secret-word-here
CONV HOSTNAME mdnode
CONV C md7cnv MD7CNV 0
CONV C md8cnv MD8CNV
PAR ConvSSID 7
"""

PORTS = {
    0: {'parm_PortName': 'Funk', 'parm_PortTyp': 'KISSTCP'},
    1: {'parm_PortName': 'Internet', 'parm_PortTyp': 'AXIP'},
    2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET'},
}
STATIONS = {'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'},
            'MD1ABC-5': {'stat_parm_Call': 'MD1ABC-5', 'stat_parm_cli': 'NODE'}}


def _routing(**kw):
    from core.routing.config import getNew_routing_cfg
    r = getNew_routing_cfg()
    r['node_call'] = 'MD1ABC-5'
    r.update(kw)
    return r


def _conv():
    from cfg.converse_cfg import getNew_converse_cfg
    return getNew_converse_cfg()


def _reader(texts):
    def read(path):
        if path in texts:
            return texts[path], None
        return tnn_wizard.read_tnb(path)
    return read


class _FakeCfg:

    def __init__(self, routing=None, stations=None):
        self.routing = routing or _routing()
        self.stations = copy.deepcopy(STATIONS if stations is None else stations)
        self.conv = _conv()
        self.log = []

    def get_routing_cfg(self):
        return copy.deepcopy(self.routing)

    def set_routing_cfg(self, routing):
        self.log.append('routing')
        self.routing = copy.deepcopy(routing)

    def get_stat_CFGs(self):
        return copy.deepcopy(self.stations)

    def set_stat_CFG_fm_conf(self, conf):
        self.log.append('station')
        self.stations[conf['stat_parm_Call']] = dict(conf)
        return True

    def get_converse_cfg(self):
        return copy.deepcopy(self.conv)

    def set_converse_cfg(self, conv):
        self.log.append('converse')
        self.conv = copy.deepcopy(conv)

    def request_save(self):
        self.log.append('save')
        return True

    def set_station_text_cfg(self, call, text_cfg):
        self.log.append('text_cfg')
        self.text_cfg = (call, text_cfg)
        return True


def _build(routing=None, stations=None, text=TNB, settings_open=None, text_exists=None):
    return tnn_wizard.build(routing or _routing(), PORTS, STATIONS if stations is None else stations, _conv(),
                            settings_open=settings_open, reader=_reader({'node.tnb': text}),
                            text_exists=text_exists or (lambda call, kind, var: False))


def _walk(state=None, **kw):
    run = WizardRun(_build(**kw), state=dict({'tnb': 'node.tnb'}, **(state or {})))
    while not run.is_preview():
        assert run.next(), (run.current_step().id, run.errors)
    return run


def _apply(run, cfg, admin=None):
    return run.wizard.apply(run.state, {'cfg': cfg, 'admin': admin, 'backup': None, 'converse': None})


class TestFile(unittest.TestCase):

    def test_read_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = os.path.join(tmp, 'tnn179.tnb')
            with open(good, 'wb') as fh:
                fh.write('PORT 0 NAME=Funk\n; Grüße\n'.encode('latin-1'))
            self.assertEqual(tnn_wizard.read_tnb(good), ('PORT 0 NAME=Funk\n; Grüße\n', None))
            big = os.path.join(tmp, 'big.tnb')
            with open(big, 'wb') as fh:
                fh.write(b'x' * (tnn_wizard.MAX_BYTES + 1))
            self.assertEqual(tnn_wizard.read_tnb(big)[1][0], 'wz_err_tn_big')
            binary = os.path.join(tmp, 'bin.tnb')
            with open(binary, 'wb') as fh:
                fh.write(b'PORT\x00')
            self.assertEqual(tnn_wizard.read_tnb(binary)[1][0], 'wz_err_tn_binary')
            self.assertEqual(tnn_wizard.read_tnb(os.path.join(tmp, 'none.tnb'))[1][0], 'wz_err_tn_file')
            self.assertEqual(tnn_wizard.read_tnb('')[1][0], 'wz_err_required')

    def test_file_step(self):
        run = WizardRun(_build(), state={'tnb': 'missing.tnb'})
        self.assertFalse(run.next())
        self.assertEqual(run.errors['tnb'][0], 'wz_err_tn_file')
        run = WizardRun(_build(text='; only a comment\n'), state={'tnb': 'node.tnb'})
        self.assertFalse(run.next())
        self.assertEqual(run.errors['tnb'][0], 'wz_err_tn_empty')


class TestSteps(unittest.TestCase):

    def test_port_defaults(self):
        run = _walk()
        # TNN 0 'Funk' = PoPT 0 'Funk' -> taken; TNN 1 'AXIP' != PoPT 1 'Internet' -> ignore
        self.assertEqual((run.get('map_0'), run.get('map_1')), (0, '-'))
        self.assertFalse(run.wizard.steps[2].fields[2].is_visible(run.state))     # only two TNN ports
        self.assertEqual(run.wizard.result(run.state)['routing']['links'][0]['call'], 'MD2TNN-3')

    def test_no_node(self):
        run = WizardRun(_build(stations={'MD1ABC': {'stat_parm_cli': 'USER'}}), state={'tnb': 'node.tnb'})
        run.next()
        self.assertEqual(run.current_step().id, 'node')
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_tn_no_node')

    def test_nothing_mapped(self):
        run = WizardRun(_build(), state={'tnb': 'node.tnb', 'map_0': '-'})
        run.next(), run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_tn_no_map')

    def test_preview_counts_report_and_notes(self):
        run = _walk({'map_1': 1}, settings_open=lambda: True)
        changes = {c.text_key: c for c in run.plan()}
        self.assertEqual(changes['wz_ch_tn_ports'].new, '0→0, 1→1')
        self.assertIn('wz_ch_tn_link_new', changes)
        self.assertEqual(changes['wz_ch_cw_station_new'].new, 'MD1ABC-7')      # node call base + ConvSSID
        self.assertIn('Testlink INP', run.report())
        self.assertNotIn('secret-word-here', run.report())                  # SYSPASS never repeated
        keys = [n.text_key for n in run.notes()]
        for key in ('wz_note_tn_radio', 'wz_note_tn_manual', 'wz_note_tn_settings_open'):
            self.assertIn(key, keys)
        self.assertEqual([f.key for f in run.sends_fields()], ['allow_send'])


class TestRadioRule(unittest.TestCase):

    def test_without_tick_nothing_new_sends(self):
        from core.routing import tnb_import
        run = _walk({'map_1': 1})
        base = _routing()
        res = run.wizard.result(run.state)
        self.assertTrue(tnb_import.sending_changes(base, res['routing']))
        new = tnn_wizard.final_routing(run.state, base, res)
        self.assertEqual(tnb_import.sending_changes(base, new), [])
        self.assertEqual({lk['call'] for lk in new['links']}, {'MD1INP', 'MD2TNN-3'})   # saved, but off
        self.assertFalse(any(lk['enabled'] for lk in new['links']))
        self.assertEqual(new['params']['min_quality'], 60)                              # parameters taken

    def test_with_tick(self):
        run = _walk({'map_1': 1})
        run.set_sends('allow_send', True)
        new = tnn_wizard.final_routing(run.state, _routing(), run.wizard.result(run.state))
        self.assertTrue(all(lk['enabled'] for lk in new['links']))
        self.assertEqual(new['beacon']['status_ports'], [0])

    def test_running_routing_and_links_stay(self):
        old = {'call': 'MD2TNN-3', 'port_id': 0, 'typ': 'N+', 'enabled': True}
        base = _routing(enabled=True, links=[old])
        from core.routing.config import normalize_routing_cfg
        base = normalize_routing_cfg(base)
        run = _walk(routing=base)
        new = tnn_wizard.final_routing(run.state, base, run.wizard.result(run.state))
        self.assertTrue(new['enabled'])
        self.assertTrue([lk for lk in new['links'] if lk['call'] == 'MD2TNN-3'][0]['enabled'])


class TestApply(unittest.TestCase):

    def test_order_and_converse(self):
        cfg = _FakeCfg()
        run = _walk()
        results = _apply(run, cfg)
        self.assertEqual(cfg.log, ['station', 'converse', 'save', 'routing', 'save'])
        self.assertEqual(cfg.stations['MD1ABC-7']['stat_parm_cli'], 'CONV')
        self.assertEqual(cfg.routing['node_call'], 'MD1ABC-5')
        names = [lk['name'] for lk in cfg.conv['host_links']]
        self.assertIn('md8cnv', names)                  # NET/ROM: no port needed
        self.assertIn('md7cnv', names)                  # TNN port 0 is mapped
        self.assertFalse(cfg.conv['host_enabled'])
        self.assertEqual(cfg.conv['hostname'], 'mdnode')
        self.assertEqual([r.text_key for r in results][-2:], ['wz_res_tn_saved', 'wz_res_nl_next_start'])
        self.assertFalse(cfg.routing['enabled'])

    def test_host_link_on_ignored_port_left_out(self):
        cfg = _FakeCfg()
        run = _walk(text=TNB.replace('CONV C md7cnv MD7CNV 0', 'CONV C md7cnv MD7CNV 1'))
        _apply(run, cfg)
        self.assertNotIn('md7cnv', [lk['name'] for lk in cfg.conv['host_links']])
        todo = dict(run.wizard.checklist(run.state, []))
        self.assertTrue(any('MD7CNV' in i for items in todo.values() for i in items))

    def test_validation_error_writes_nothing(self):
        run = _walk()
        cfg = _FakeCfg(stations={'MD1ABC': {'stat_parm_cli': 'USER'}})      # the node station is gone meanwhile
        results = _apply(run, cfg)
        self.assertEqual((len(results), results[0].ok, results[0].text_key), (1, False, 'wz_res_nl_fail'))
        self.assertEqual(cfg.log, [])                                       # not even the converse

    def test_checklist(self):
        cfg = _FakeCfg()
        run = _walk()
        results = _apply(run, cfg)
        todo = run.wizard.checklist(run.state, results)
        heads = [h for h, _items in todo]
        self.assertTrue(any('Station MD1ABC-7 (Typ CONV) ist angelegt' in h for h in heads))
        self.assertTrue(any('nicht eingeschaltet' in h for h in heads))       # sending left off
        self.assertTrue(all(items for _h, items in todo))

    def test_with_admin(self):
        class Admin:
            def __init__(self):
                self.calls = []

            def apply_config(self, draft, base=None, node_stations=None):
                self.calls.append((draft, base, node_stations))
                return {'overwritten': []}
        cfg = _FakeCfg()
        admin = Admin()
        results = _apply(_walk(), cfg, admin)
        done = [r for r in results if r.text_key == 'wz_res_tn_saved'][0]
        done.poll.thread.join(5)
        self.assertEqual(len(admin.calls), 1)
        self.assertNotIn('routing', cfg.log)

    def test_texts_exist(self):
        import re
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        with open(tnn_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-zA-Z0-9_]+)'", src))):
            if not key.endswith('_'):
                self.assertIn(key, STR_TABLE_WIZARD, key)
        for k in ('taken', 'manual', 'ignored', 'error'):
            self.assertIn('wz_ch_tn_' + k, STR_TABLE_WIZARD)
        for key in ('wz_tn_menu', 'wz_sc_tnn_help', 'wz_area_tnn', 'wz_area_tnn_links', 'wz_area_tnn_routing'):
            self.assertIn(key, STR_TABLE_WIZARD)
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_tn_', 'wz_ch_tn_', 'wz_note_tn_', 'wz_res_tn_', 'wz_err_tn_')):
                self.assertEqual(len({t.count('{}') for t in texts}), 1, key)


def _text_dir(tmp, files):
    for name, text in files.items():
        with open(os.path.join(tmp, name), 'wb') as fh:
            fh.write(text.encode('latin-1'))
    return os.path.join(tmp, 'TNN179.TNB')


TEXTS = {'TNN179.TNB': TNB, 'CTEXT.TXT': 'Willkommen auf MD1ABC\r\n', 'ctext.0': 'Funk-Einstieg\n',
         'CTEXT.1': 'AXIP-Einstieg\n', 'INFO.TXT': 'Info zum Knoten\n', 'CTEXT.BAK': 'alt\n'}


class TestTexts(unittest.TestCase):
    """ Phase 2: CTEXT.TXT / CTEXT.<n> / INFO.TXT -> texts of the node station (DEV-CLI writer). """

    def test_scan(self):
        from core.wizard import tnn_texts
        with tempfile.TemporaryDirectory() as tmp:
            path = _text_dir(tmp, dict(TEXTS, **{'CTEXT.3': 'x' * (tnn_texts.MAX_TEXT_BYTES + 1)}))
            found = tnn_texts.scan(path)
            self.assertEqual(found['ctx'], ('CTEXT.TXT', 'Willkommen auf MD1ABC\n'))       # CRLF -> LF
            self.assertEqual(found['itx'][0], 'INFO.TXT')
            self.assertEqual(sorted(found['ports']), [0, 1])                             # case ignored
            self.assertEqual(found['bad'], ['CTEXT.3'])                                  # too big
            self.assertEqual(tnn_texts.found_names(found), ['CTEXT.TXT', 'INFO.TXT', 'ctext.0', 'CTEXT.1'])
            self.assertEqual(tnn_texts.scan(tmp)['ctx'][0], 'CTEXT.TXT')                  # the folder itself

    def test_jobs_rules(self):
        from core.wizard import tnn_texts as X
        found = {'ctx': ('CTEXT.TXT', 'c'), 'itx': ('INFO.TXT', 'i'),
                 'ports': {0: ('CTEXT.0', 'p0'), 1: ('CTEXT.1', 'p1'), 2: ('CTEXT.2', 'p2')}}
        todo, skipped = X.jobs(found, {0: 0, 1: None, 2: 0}, {}, lambda k, v: k == 'itx', False)
        self.assertEqual([(j['name'], j['variant'], j['port']) for j in todo],
                         [('CTEXT.TXT', '', None), ('CTEXT.0', 'tnnport0', 0)])
        self.assertEqual([(n, r) for n, r, _e in skipped],
                         [('INFO.TXT', X.SKIP_EXISTS), ('CTEXT.1', X.SKIP_UNMAPPED), ('CTEXT.2', X.SKIP_DOUBLE)])
        todo, _ = X.jobs(found, {0: 0}, {}, lambda k, v: True, True)                     # overwrite tick
        self.assertEqual(len(todo), 3)
        full = {'variants': [f'v{i}' for i in range(8)]}
        _todo, skipped = X.jobs({'ports': {0: ('CTEXT.0', 'p')}}, {0: 0}, full, lambda k, v: False, False)
        self.assertEqual(skipped[0][1], X.SKIP_FULL)
        replace = {'variants': ['kurz'], 'port_variant': {3: 'kurz'}}                    # port_mode replace
        _todo, skipped = X.jobs({'ports': {0: ('CTEXT.0', 'p')}}, {0: 0}, replace, lambda k, v: False, False)
        self.assertEqual(skipped[0][1], X.SKIP_MODE)
        new = X.new_text_cfg({'variants': ['kurz']}, [dict(kind='ctx', variant='tnnport0', text='p', name='n',
                                                            port=1)])
        self.assertEqual(new, {'variants': ['kurz', 'tnnport0'], 'port_variant': {1: 'tnnport0'},
                               'port_mode': 'append'})

    def test_wizard_flow_with_fake_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _text_dir(tmp, TEXTS)
            run = WizardRun(tnn_wizard.build(_routing(), PORTS, STATIONS, _conv(),
                                             reader=_reader({'node.tnb': TNB}),
                                             text_exists=lambda call, kind, var: kind == 'itx'),
                            state={'tnb': 'node.tnb', 'texts': 'yes', 'text_file': path})
            while not run.is_preview():
                assert run.next(), (run.current_step().id, run.errors)
            keys = {c.text_key: c for c in run.plan()}
            self.assertEqual(keys['wz_ch_tn_text_ctx'].new, 'CTEXT.TXT')
            self.assertEqual(keys['wz_ch_tn_text_port'].args, (0,))
            self.assertNotIn('wz_ch_tn_text_itx', keys)              # exists, no overwrite tick
            written = []
            cfg = _FakeCfg()
            results = run.wizard.apply(run.state, {'cfg': cfg, 'backup': None, 'admin': None, 'converse': None,
                                                   'write_text': lambda *a: written.append(a) or True})
            self.assertEqual(written, [('MD1ABC-5', 'ctx', 'Willkommen auf MD1ABC\n', ''),
                                       ('MD1ABC-5', 'ctx', 'Funk-Einstieg\n', 'tnnport0')])
            self.assertEqual(cfg.text_cfg, ('MD1ABC-5', {'variants': ['tnnport0'], 'port_variant': {0: 'tnnport0'},
                                                         'port_mode': 'append'}))
            self.assertLess(cfg.log.index('text_cfg'), cfg.log.index('routing'))
            run.finished, run.results = True, results
            todo = dict(run.checklist())
            lines = todo['Einstellungen → Station → Texte (Node-Station)']
            self.assertTrue(any('INFO.TXT' in t and 'nicht überschrieben' in t for t in lines))
            self.assertTrue(any('CTEXT.1' in t and 'nicht zugeordnet' in t for t in lines))

    def test_no_texts_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _text_dir(tmp, {'TNN179.TNB': TNB})
            run = WizardRun(_build(), state={'tnb': 'node.tnb', 'texts': 'yes', 'text_file': path})
            for _ in range(3):
                run.next()
            self.assertEqual(run.current_step().id, 'texts')
            self.assertFalse(run.next())
            self.assertEqual(run.errors['text_file'][0], 'wz_err_tn_no_texts')


REAL = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import tnn_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
if not POPT_CFG.get_stat_CFGs():
    for call, cli in (('MD1ABC', 'USER'), ('MD1ABC-5', 'NODE')):
        st = getNew_station_cfg(); st['stat_parm_Call'] = call; st['stat_parm_cli'] = cli
        POPT_CFG.set_stat_CFG_fm_conf(st)
    port = getNew_port_cfg(); port.update(parm_PortNr=0, parm_PortName='Funk', parm_PortTyp='AXIP',
                                          parm_StationCalls=['MD1ABC', 'MD1ABC-5'])
    POPT_CFG.set_port_CFG_fm_id(0, port)
wizard = tnn_wizard.build(POPT_CFG.get_routing_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs(),
                          POPT_CFG.get_converse_cfg())
state = {'tnb': sys.argv[2]}
state.update(json.loads(sys.argv[3]) if len(sys.argv) > 3 else {})
run = WizardRun(wizard, state=state, ctx={'admin': None, 'backup': None, 'converse': None})
while not run.is_preview():
    assert run.next(), (run.current_step().id, run.errors)
print('finish', run.finish(), [r.text_key for r in run.results])
print('texts', POPT_CFG.get_station_text_cfg('MD1ABC-5'))
POPT_CFG.close_saves()      # as PoPT at shutdown: the wizard saves in the background (R28 S1)
"""

READ = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
r = POPT_CFG.get_routing_cfg()
print('routing', r['enabled'], sorted((l['call'], l['port_id'], l['enabled']) for l in r['links']))
print('minq', r['params']['min_quality'])
c = POPT_CFG.get_converse_cfg()
print('conv', c['hostname'], c['host_enabled'], sorted(l['name'] for l in c['host_links']))
print('station', POPT_CFG.get_stat_CFGs().get('MD1ABC-7', {}).get('stat_parm_cli'))
from cfg.station_text_cfg import station_text_file
for kind, var in (('ctx', ''), ('itx', ''), ('ctx', 'tnnport0')):
    path = station_text_file('MD1ABC-5', kind, var)
    print('file', kind, var, open(path, encoding='utf-8').read().strip() if os.path.isfile(path) else None)
"""


class TestRealSave(unittest.TestCase):

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_real_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            path = os.path.join(tmp, 'TNN179.TNB')
            with open(path, 'wb') as fh:
                fh.write(TNB.encode('latin-1'))
            out = self._py(REAL, tmp, path)
            self.assertIn("finish True ['wz_res_cw_station', 'wz_res_cw_saved', 'wz_res_tn_saved'", out)
            out = self._py(READ, tmp)
            self.assertIn("routing False [('MD2TNN-3', 0, False)]", out)
            self.assertIn('minq 60', out)
            self.assertIn("conv mdnode False ['md7cnv', 'md8cnv']", out)
            self.assertIn('station CONV', out)
            self.assertIn('file ctx  None', out)        # no texts chosen: nothing written

    def test_real_run_with_texts(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            tnn = os.path.join(tmp, 'tnn')
            os.makedirs(tnn)
            path = _text_dir(tnn, TEXTS)
            out = self._py(REAL, tmp, path, json.dumps({'texts': 'yes', 'text_file': path}))
            self.assertIn("'wz_res_tn_text', 'wz_res_tn_text', 'wz_res_tn_text'", out)
            # checked in the same run: today the station loader drops the text variants at the next start
            # (popt_config._update_old_STAT_CFGs keeps only default keys; reported to DEV-CLI/DEV-Config)
            self.assertIn("texts {'variants': ['tnnport0'], 'port_variant': {0: 'tnnport0'}, 'port_mode': 'append'}",
                          out)
            out = self._py(READ, tmp)
            self.assertIn('file ctx  Willkommen auf MD1ABC', out)
            self.assertIn('file itx  Info zum Knoten', out)
            self.assertIn('file ctx tnnport0 Funk-Einstieg', out)


if __name__ == '__main__':
    unittest.main()
