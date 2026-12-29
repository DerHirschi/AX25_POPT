"""
PRIO 176 (A), KOORDINATION>TESTWACHE-126 (user: "a hunting test on the remote GUI protocol"): every query of the
test core over each GUI way (gui_compare/iface.py: core_query, core_query_then, core_query_async) once in the local
GUI and once in the real remote GUI (admin, 100 ms line, no area modules in that process) - answers compared:
type, keys, masked value, error text.

Verdicts per (name, way): same | shape (type and keys equal, the value moved: counters, times, '***') | refused
(local_only, refused remotely as it must) | error (both failed alike) | diff. Table name x way, printed.
RATCHET: ALLOWED_DIFF holds the known open 'diff' (name way) -> reason; a new one fails, a fixed one must be taken
out. Needs a display (xvfb-run, suite.sh). Half the catalog here (~2.5 min), the other half in
test_gui_iface_b_p176 - suite_split.sh puts both on their own slots.
"""
import json
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare import iface  # noqa: E402
from gui_compare.run import run_pair  # noqa: E402

_JOB_ID = """
aprs.mon_text bbs.msg_list bbs.msg_read bbs.route_why bbs.folders bbs.fwd_net bbs.fwd_paths bbs.mailsrv_users bbs.mid bbs.queue_partners bbs.route_why_box
bbs.rubrics bbs.suggestions boxmail.boxes boxmail.list boxmail.read converse.win_state converse.win_view ext.dw_audio
ext.dw_gpio_pins ext.rx_own_fec ft.private ft.uploads gpio.check_pin gpio.pin_live map.tile_source mh.conn_hist_page
net.graph net.nr_route net.route notify.report_preview onewire.sensors routing.history sched.history
security.archive security.cfg security.port_allow security.stats security.window telnet.access_log userdb.conn_history
userdb.net_seen userdb.peer_params userdb.sys_profiles
""".split()
ALLOWED_DIFF = {
    # GUI-2-124 (fix running): core_query in the remote GUI returns the job id of a slow query it does not know
    **{f'{name} query': 'GUI-2-124: remote core_query returns the job id (slow query unknown remotely)'
       for name in _JOB_ID},
}
# findings that come and go with the timing (seen both ways): allowed, not under the shrink rule
FLAKY_DIFF = {
    'routing.status then': 'finding 29.12.: local None, remote the status dict (owner proposal DEV-Routing)',
    'routing.status async': 'finding 29.12.: local None, remote the status dict (owner proposal DEV-Routing)',
    'schema.circuits query': 'finding 29.12.: local the dict, remote None now and then (owner proposal DEV-GUI-2)',
}


def _load(out, side):
    path = os.path.join(out, side, 'iface.json')
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


class TestCompare(unittest.TestCase):
    """ the verdicts without Tk: a job id where the local side has the answer is a diff (the GUI-2-118 shape) """

    def test_job_id_is_a_diff(self):
        cat = {'converse.win_state': {'local_only': False}}
        local = {'converse.win_state then': iface.record(True, '', {'rows': [], 'snapshot': {}})}
        remote = {'converse.win_state then': iface.record(True, '', 17)}
        self.assertEqual('diff', iface.compare(cat, local, remote)['converse.win_state then'][0])

    def test_verdicts(self):
        cat = {'a': {'local_only': True}, 'b': {'local_only': False}}
        ok1, ok2 = iface.record(True, '', {'n': 1}), iface.record(True, '', {'n': 2})
        no = iface.record(False, 'refused: local only', None)
        got = iface.compare(cat, {'a query': ok1, 'b query': ok1, 'b then': ok1, 'b async': no},
                            {'a query': no, 'b query': ok2, 'b then': ok1, 'b async': no})
        self.assertEqual({'a query': 'refused', 'b query': 'shape', 'b then': 'same', 'b async': 'error'},
                         {k: v[0] for k, v in got.items()})

    def test_masked_leak_and_unlisted_mask(self):
        from unittest import mock
        from gui_compare import masks
        cat = {'a': {'local_only': False}}
        plain, star = iface.record(True, '', {'pw': 'geheim-1'}), iface.record(True, '', {'pw': '***'})
        with mock.patch.dict(masks.QUERY_MASKS, {'a': 'test'}):
            self.assertEqual('masked', iface.compare(cat, {'a query': plain}, {'a query': star})['a query'][0])
            self.assertEqual('leak', iface.compare(cat, {'a query': plain}, {'a query': plain})['a query'][0])
        self.assertEqual('diff', iface.compare(cat, {'a query': plain}, {'a query': star})['a query'][0])

    def test_frozen_local_equals_wire(self):
        from types import MappingProxyType
        local = iface.record(True, '', MappingProxyType({0: MappingProxyType({'a': (1, 2)})}))
        self.assertEqual(local, iface.record(True, '', {'0': {'a': [1, 2]}}))

    def test_args(self):
        self.assertEqual({}, iface.args_of({'args': {'offset': 0}}))
        self.assertIsNone(iface.args_of({'args': {}}, 'automation.rules_check'))      # SKIP in the register
        self.assertEqual({'call': 'MD2AAA'}, iface.args_of({'args': {'call': '<required>'}}))
        self.assertIsNone(iface.args_of({'args': {'zz_unknown': '<required>'}}))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class IfaceCase:
    """ one half of the catalog per module (every second name), so a block stays well below 5 min """
    PART = '1-2'

    @classmethod
    def setUpClass(cls):
        cls.base, cls.out, cls.rc_station, cls.rc_remote = run_pair([], mode='iface', part=cls.PART)
        with open(os.path.join(cls.out, 'catalog.json'), encoding='utf-8') as fh:
            cls.cat = json.load(fh)
        cls.local, cls.remote = _load(cls.out, 'local'), _load(cls.out, 'remote')
        cls.verdicts = iface.compare(cls.cat, cls.local, cls.remote)
        counts = {}
        for key, (verdict, _detail) in cls.verdicts.items():
            counts[verdict] = counts.get(verdict, 0) + 1
        part, parts = (int(x) for x in cls.PART.split('-'))
        cls.mine = {n for i, n in enumerate(sorted(cls.cat)) if i % parts == part - 1}
        lines = [f'PRIO 176 (A) interface part {cls.PART}: {len(cls.mine)} of {len(cls.cat)} queries, {len(cls.verdicts)} name x way, {counts}, '
                 f"left out (required argument without test value): {cls.local.get('skipped')}"]
        by_name = {}
        for key, (verdict, _d) in cls.verdicts.items():
            name, way = key.rsplit(' ', 1)
            by_name.setdefault(name, {})[way] = verdict
        lines += ['| Name | query | then | async |', '|---|---|---|---|']
        lines += [f"| {n} | {w.get('query', '')} | {w.get('then', '')} | {w.get('async', '')} |"
                  for n, w in sorted(by_name.items())]
        cls.table = '\n'.join(lines)
        print('\n' + cls.table, file=sys.stderr)
        for key, (verdict, detail) in sorted(cls.verdicts.items()):
            if verdict in ('diff', 'error', 'refused', 'masked', 'leak'):
                print(f'GC176A {verdict} {key}: {detail}'[:700], file=sys.stderr)
        slowest = sorted(((v.get('s', 0), k) for k, v in cls.remote.items() if isinstance(v, dict)), reverse=True)
        print(f'GC176A slowest remote: {slowest[:10]}', file=sys.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_both_sides_ran(self):
        self.assertEqual((0, 0), (self.rc_station, self.rc_remote),
                         open(os.path.join(self.out, 'remote.log')).read()[-3000:])
        self.assertGreater(len(self.verdicts), 100 if self.PART.endswith('-1') else 300 // int(self.PART[-1]))

    def test_every_query_registered(self):
        from gui_compare.iface_args import QUERY_ARGS
        self.assertEqual([], sorted(n for n in self.cat if n not in QUERY_ARGS),
                         'query without test arguments: add it to tests/gui_compare/iface_args.QUERY_ARGS')

    def test_no_new_diff(self):
        new = {k: d for k, (v, d) in self.verdicts.items() if v in ('diff', 'leak') and k not in ALLOWED_DIFF
               and k not in FLAKY_DIFF}
        self.assertEqual({}, new, 'local and remote GUI got different answers (PRIO 176 A)')

    def test_allowed_only_shrinks(self):
        gone = sorted(k for k in ALLOWED_DIFF if k.rsplit(' ', 1)[0] in self.mine
                      and self.verdicts.get(k, ('',))[0] != 'diff')
        self.assertEqual([], gone, 'fixed - take these out of ALLOWED_DIFF (the list only shrinks)')


class TestIfacePart1(IfaceCase, unittest.TestCase):
    PART = '1-2'


if __name__ == '__main__':
    unittest.main()
