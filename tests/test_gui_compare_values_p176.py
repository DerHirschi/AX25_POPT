"""
PRIO 176 value comparison (KOORDINATION 30.12., user): the window comparison with a test core whose config differs
from the factory values in every seeded field (gui_compare/values.py, GC_SEED=values) - so a remote window that shows
factory values instead of the core's (routing > network > check showed every switch off, budget 0) is a difference.
Before, the core of the comparison held the factory values and such a window looked equal.

Per window / page (KEYS, grows window by window):
    value     every widget value local (the core's own GUI) against the remote GUI, as the P176 comparison
    default   a second pair with the factory seed (REF): a remote value equal to the factory-seed local value while
              the seeded local value differs is marked "shows default" in the finding text
    KNOWN     reported findings (window key, widget path) -> text; red is only a new difference, a KNOWN one that is
              gone is red too (the list only shrinks)
    times     GCVT lines: host, window, load, build ms local / remote (drive 'built_ms': the take that first showed
              the end state), factor - a report, never red; over BUILD_MAX_S remote or BUILD_FACTOR x local is
              printed as GCVT-SLOW

Switches (pi_suite passes POPT_FUNK_* only): POPT_FUNK_GC_ONLY (as P176), POPT_FUNK_GC_HOST (host column, default the
host name), POPT_FUNK_GC_REF (code ref column), POPT_FUNK_GC_NOREF=1 (no factory pair: half the processes),
POPT_FUNK_GC_FORM=klein|x1|x10 (the data form: a few entries, the live counts, x10 as P147; column 'load' of the
GCVT lines), POPT_FUNK_GC_VDUMP=1 (every take as GCVJ lines).
Also per class: NOAPPLY (Apply / OK without a change must write nothing in the core: gui_compare/values.watch_writes),
STATES (a report of an action of both sides, GCVS), CHANGES (a change saved remote, the core's lines, GCVC).
"""
import os
import socket
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare import snap, values  # noqa: E402
from gui_compare.cases import ADMIN_FIELDS, ALLOWED, CompareCase, SHOWN, admin_fields, classify, only  # noqa: E402
from gui_compare.run import Pair  # noqa: E402
from gui_compare.windows import ROUTING_PAGES, VOLATILE, all_keys  # noqa: E402

BUILD_MAX_S = 5.0
BUILD_FACTOR = 10.0
# a take not before this (drive SETTLE_MIN_S): a late answer (a count asked after the window's first answer) must be
# in - with 1 s (P176 without line delay) bbs:themes was taken before its counts came (GCV-10 withdrawn)
SETTLE_MIN_S = os.environ.get('POPT_FUNK_GC_SETTLE_MIN_S', '4')
LATE_S = 4.0         # a write of the core that comes late (a loaded core: x1 / x10) still counts
HOST = os.environ.get('POPT_FUNK_GC_HOST') or socket.gethostname()
REF = os.environ.get('POPT_FUNK_GC_REF', '-')
FORM = os.environ.get('POPT_FUNK_GC_FORM', 'klein')     # klein | x1 | x10 (gui_compare/values.FORMS)

# (window key, widget path or '*' for every value of the window) -> (forms, finding text as reported to the
# coordination); only shrinks
# GCV-20 (31.12.): operator / viewer - these windows show the factory values as if they were the core's (cfg.get
# needs admin, no mask / hint); role classes only, the list only shrinks
KNOWN_ROLE = {
    'klein': (
    'bbs:box_keys',
    'converse',
    'mh',
    'routing:neighbour_check',
    'rpage:config.config',
    'rpage:diag.debug',
    'rpage:network.check',
    'sett:aprs_sett',
    'settings:converse_settings',
    'settings:db_settings',
    'settings:dx_mode_settings',
    'settings:ft_settings',
    'settings:general_settings',
    'settings:net_inventory_settings',
    'settings:prp_settings',
    'sett:pms_all_sett',
    'window:dx_mode',
    'window:pms_signatures',
    ),
}
KNOWN_ROLE['x1'] = KNOWN_ROLE['x10'] = KNOWN_ROLE['klein']       # GCV-20 holds in every form (31.12.)
# known findings whose press raises in the remote GUI (the part of the error text that must be in it)
KNOWN_ERRORS = {'noapply_page_stat_settings': "KeyError('digi_cfg')"}      # GCV-18, with station texts
# known findings that do not show in every run (timing): absent is no 'fixed' - they leave KNOWN by hand
SPORADIC = {('settings:port', '.!scrollnotebook.!frame.!frame.!label3')}     # GCV-11
KNOWN = {
    # GCV-1 (route check remote without the core's values from the live form on): fixed by e19cd9938
    ('rpage:config.config', '.!notebook.!frame7.*'): (
        ('klein', 'x1', 'x10'),
        'GCV-2 (30.12.): routing > configuration > AXIP sharing - remote the factory values (switches, anomalies, '
        'window, recheck 1-3), the other sub tabs show the core'),
    ('rpage:config.config', '.!notebook.!frame6.!labelframe3.!spinbox2'): (
        ('klein', 'x1', 'x10'),
        'GCV-10 (30.12.): routing > configuration > audit, APRS "share pct" - remote the factory value 50 instead of '
        'the core\'s 64 (route_audit p2_share_pct, sub word share)'),
    ('settings:port', '.!scrollnotebook.!frame.!frame.!label3'): (
        ('klein', 'x1', 'x10'),
        'GCV-11 (31.12.): settings > port, status line - remote "port not initialised" while the port runs; '
        'settings.port_live answers too late (0.5 s query timeout) and the page never asks again (sporadic)'),
    ('settings:port', '*'): (
        ('x10',),
        'GCV-12 (31.12.): x10 only - the remote GUI has no stations, no ports and the APRS factory values (stations / ports / aprs_ais not in its mirror)'),
    ('settings:stat_settings', '*'): (
        ('x10',),
        'GCV-12 (31.12.): x10 only - the remote GUI has no stations, no ports and the APRS factory values (stations / ports / aprs_ais not in its mirror)'),
    ('settings:converse_settings', '.!notebook.!frame2.!frame.!treeview'): (
        ('x10',),
        'GCV-12 (31.12.): x10 only - the remote GUI has no stations, no ports and the APRS factory values (stations / ports / aprs_ais not in its mirror)'),
    ('settings:converse_settings', '.!notebook.!frame2.!labelframe.!combobox2'): (
        ('x10',),
        'GCV-12 (31.12.): x10 only - the remote GUI has no stations, no ports and the APRS factory values (stations / ports / aprs_ais not in its mirror)'),
    ('settings:mqtt_settings', '.!notebook.!frame.!label2'): (
        ('x10',),
        'GCV-12 (31.12.): x10 only - the remote GUI has no stations, no ports and the APRS factory values (stations / ports / aprs_ais not in its mirror)'),
    ('sett:aprs_sett', '*'): (
        ('x10',),
        'GCV-12 (31.12.): x10 only - the remote GUI has no stations, no ports and the APRS factory values (stations / ports / aprs_ais not in its mirror)'),
    ('noapply_page_port', '*'): (
        ('klein', 'x1', 'x10'),
        'GCV-13 (31.12., class C): settings > port, OK unchanged - the AXIP port\'s parm_baud / parm_kiss_is_on '
        'normalized (local too, seed artefacts; a KISSTCP port keeps every field); GCV-19 (class B, remote only): '
        'port.apply_cfg reinit + port.unblock_all after the unchanged OK (and guestbook of GCV-9)'),
    ('noapply_page_stat_settings', '*'): (
        ('klein', 'x1', 'x10'),
        'GCV-14 (31.12.): settings > stations, OK unchanged in the remote GUI - stat.texts_save with '
        'deletes, digi_cfg written; GCV-18: with station texts the OK raises KeyError(digi_cfg), nothing saved'),
    ('menu:user_db', '.!frame.!frame.!frame.!frame2.!treeview'): (
        ('x10',),
        'GCV-17 (31.12.): menu > user DB, x10 - the remote list stays empty (local 500 rows of 2073), no hint'),
    ('settings:ft_settings', '.!notebook.!frame3.!frame5.!spinbox'): (
        ('klein', 'x1', 'x10'),
        'GCV-6 (30.12.): settings > file transfer > share, "upload total" - remote the factory '
        'value 32768 instead of the core\'s 631954 (ft_cfg.share_upload_total_kb)'),
    ('settings:ft_settings', '.!notebook.!frame3.!frame2.!spinbox'): (
        ('klein', 'x1', 'x10'),
        'GCV-6 (30.12.): settings > file transfer > share, "gets per hour" - remote the factory value 10 instead of the '
        'core\'s 152 (ft_cfg.share_gets_per_hour)'),
    ('settings:prp_settings', '.!notebook.!frame.!labelframe.!spinbox'): (
        ('klein', 'x1', 'x10'),
        'GCV-7 (30.12.): settings > PRP, handshake timeout - remote the factory value 90 '
        'instead of the core\'s 93 (prp_cfg.handshake_timeout)'),
    ('noapply_sett_aprs_sett', '*'): (
        ('klein', 'x1', 'x10'),
        'GCV-8 (30.12.): APRS settings, save unchanged in the remote GUI - aprs.settings_save writes aprs_ais / '
        'igate / digi, aprs_ais.be_tracer_wide back to its default'),
    ('noapply_sett_all_sett', '*'): (
        ('klein', 'x1', 'x10'),
        'GCV-9 (30.12.): settings window, OK unchanged in the remote GUI before every page was shown - cfg.patch '
        'guestbook, 4 guestbook values back to their defaults'),
    # 'Apply' without a change (check_noapply, key 'noapply_<target>'): GCV-3 (remote Apply wrote the shown factory
    # values) and GCV-5 (Apply unchanged saved the config) fixed by the GUI guard 88264aadc - the lists are as on the
    # integration head e78b10b5b
}

# wanted differences (not under the shrink rule): (window key, path) -> (forms, reason)
ALLOWED_DIFF = {
    ('settings:mqtt_settings', '.!frame.!label2'): (
        ('klein', 'x1', 'x10'), 'the remote GUI\'s own hint line (cases.ALLOWED settings:mqtt_settings)'),
    ('window:remote_gpio', '*'): (
        ('klein', 'x1', 'x10'), 'local-only window, the remote one shows a hint (cases.ALLOWED)'),
    ('rpage:network.check', '.!panedwindow.!frame.!frame.!label'): (
        ('x10',), 'long lists shortened (GCV-1 fix e19cd9938): "ways 50/50" for 240, the status line says so'),
    ('rpage:network.check', '.!panedwindow.!frame.!sortabletree.!treeview'): (
        ('x10',), 'long lists shortened (GCV-1 fix e19cd9938): the first 50 of 240 ways'),
}


def _match(key, path, entry) -> bool:
    k, p = entry
    return k == key and (p == path or (p.endswith('*') and path.startswith(p[:-1])))


def known(key, path) -> bool:
    """ a KNOWN entry of this form: the exact path, '*' (the whole window) or a prefix ending in '*' """
    return any(FORM in forms and _match(key, path, entry)
               for entry, (forms, _t) in list(KNOWN.items()) + list(ALLOWED_DIFF.items()))


# table rows of a live counter (first cell): their numbers change between the two takes without meaning anything
LIVE_ROWS = ('tic10',)


def _live(kind, value):
    if kind != 'tree':
        return value
    rows = [[d, t, [v[0]] + ['<LIVE>'] * (len(v) - 1) if v and str(v[0]) in LIVE_ROWS else v]
            for d, t, v in value.get('rows', [])]
    return dict(value, rows=rows)


def _rows(take, key):
    return {r[0]: [r[1], _live(r[1], r[2])]
            for r in snap.drop_volatile(take.get('rows', []), VOLATILE.get(key, ()))}


def value_diffs(key, local, remote, ref_local=None):
    """ [(path, text)] of the values that differ; with the factory-seed take: 'shows default' where remote ==
        factory-local != seeded-local """
    a, b = _rows(local, key), _rows(remote, key)
    d = ref_local and _rows(ref_local, key)
    out = []
    for path in sorted(set(a) | set(b)):
        if a.get(path) == b.get(path):
            continue
        text = snap.explain((path, a.get(path), b.get(path)))
        if d and path in d and b.get(path) == d[path] != a.get(path):
            text = 'shows default: ' + text
        out.append((path, text))
    return out


def _values(rows):
    out = set()
    for _path, kind, value in rows:
        if kind == 'tree':
            for r in value['rows']:
                out.update(str(v) for v in r[2])
                out.add(str(r[1]))
        elif kind == 'check':
            out.add(f'{value[0]}={value[1]}')
        elif isinstance(value, list):
            out.update(str(v) for v in value)
        else:
            out.add(str(value))
    return out


def seed_seen(seed, take):
    """ {field: value} of the seeded numbers / texts whose seeded value (not the default) is a widget value of the
        take - a rough look whether the window shows the seed at all (bools cannot be matched by value) """
    shown = _values(take.get('rows', []))
    got = {}
    for path, (default, new) in (seed or {}).get('seeded', {}).items():
        if isinstance(new, bool) or str(new) == str(default):
            continue
        if str(new) in shown:
            got[path] = new
    return got


def _ask_both(pairs, key):
    got = {}

    def one(name, pair):
        got[name] = pair.ask(key)
    threads = [threading.Thread(target=one, args=(n, p)) for n, p in pairs.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return got


class ValuesCase(CompareCase):
    ENV = {'GC_SEED': 'values'}

    @classmethod
    def setUpClass(cls):
        cls.ENV = dict(cls.ENV, GC_FORM=FORM, GC_SETTLE_MIN_S=SETTLE_MIN_S)
        super().setUpClass()
        cls.ref = None
        cls.times = []
        if os.environ.get('POPT_FUNK_GC_NOREF') != '1':
            cls.ref = Pair(cls.LINE_S, role=cls.ROLE, env={'GC_FORM': FORM, 'GC_SETTLE_MIN_S': SETTLE_MIN_S})
            cls.ref.start()
        cls._seed_report()

    @classmethod
    def _seed_report(cls):
        import json
        path = os.path.join(cls.pair.out, 'seed_values.json')
        end = time.monotonic() + 30
        data = {}
        while time.monotonic() < end:
            try:
                with open(path, encoding='utf-8') as fh:
                    data = json.load(fh)
                if 'back' in data and 'runtime' in data:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        cls.seed = data
        print(f"\nGCV-SEED {len(data.get('seeded', {}))} fields seeded, {len(data.get('skipped', {}))} left out, "
              f"{len(data.get('back', {}))} back at their default; runtime: {data.get('runtime')}", file=sys.stderr)
        for p, why in sorted(data.get('skipped', {}).items()):
            print(f'GCV-SKIP {p}: {why}', file=sys.stderr)
        for rule, paths in sorted(data.get('leak_keys', {}).items()):
            print(f'GCV-KEYHIT {rule} ({len(paths)}): {paths}', file=sys.stderr)
        for p, v in sorted(data.get('back', {}).items()):
            print(f'GCV-BACK {p}: default {v[0]!r}, seeded {v[1]!r}, core holds {v[2]!r}', file=sys.stderr)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, 'ref', None) is not None:
            cls.ref.stop()
            import shutil
            shutil.rmtree(cls.ref.base, ignore_errors=True)
        load = FORM
        for key, lm, rm in getattr(cls, 'times', []):
            factor = round(rm / lm, 1) if lm else 0.0
            print(f'GCVT\t{time.strftime("%Y-%m-%d")}\t{REF}\t{HOST}\t{key}\t{load}\t{lm}\t{rm}\t{factor}',
                  file=sys.stderr)
            if rm > 1000 * BUILD_MAX_S or (lm and rm > BUILD_FACTOR * lm):
                print(f'GCVT-SLOW {HOST} {key} load {load}: remote {rm} ms, local {lm} ms', file=sys.stderr)
        super().tearDownClass()

    def check(self, key):
        if key not in only([key]):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        pairs = {'values': self.pair}
        if self.ref is not None:
            pairs['ref'] = self.ref
        got = _ask_both(pairs, key)
        local, remote, sec = got['values']
        ref_local = got['ref'][0] if 'ref' in got else None
        type(self).times.append((key, local.get('built_ms', 0), remote.get('built_ms', 0)))
        found = classify(key, local, remote, getattr(self.pair, 'clear_net', True))
        type(self).results[key] = (found, sec)
        diffs = value_diffs(key, local, remote, ref_local)
        if 'ref' in got:            # the factory-seed pair: does the difference come with the seed at all
            ref_d = value_diffs(key, got['ref'][0], got['ref'][1])
            print(f'GCV {key} factory pair: {len(ref_d)} differences' + (f' ({ref_d[0][1][:300]})' if ref_d else ''),
                  file=sys.stderr)
        for item in found.get('log', [])[:SHOWN]:
            print(f'GCV {key} log: {str(item)[:400]}', file=sys.stderr)
        for what in ('error', 'leak', 'empty'):
            for item in found.get(what, [])[:SHOWN]:
                print(f'GCV {key} {what}: {str(item)[:600]}', file=sys.stderr)
        for path, text in diffs:
            print(f"GCV {key} {'known' if known(key, path) else 'diff'}: {text[:600]}", file=sys.stderr)
        for side, take in (('station', local), ('remote', remote)):
            if take.get('missing'):
                print(f'GCV {key} {side}.log (tail):\n' + self.pair.log(side)[-3000:], file=sys.stderr)
        if os.environ.get('POPT_FUNK_GC_VDUMP') == '1':
            import json
            for side, take in (('local', local), ('remote', remote), ('ref', ref_local or {})):
                print(f'GCVJ {key} {side} ' + json.dumps(take.get('rows', []), default=str)[:20000], file=sys.stderr)
        seen_l, seen_r = seed_seen(self.seed, local), seed_seen(self.seed, remote)
        print(f'GCV {key} seed values shown: local {len(seen_l)}, remote {len(seen_r)}; only local '
              f'{sorted(set(seen_l) - set(seen_r))[:20]}', file=sys.stderr)
        new = [t for p, t in diffs if not known(key, p)]
        bad = {w: found[w][:SHOWN] for w in ('error', 'leak', 'empty') if found.get(w) and (key, w) not in ALLOWED}
        if self.ROLE in ('operator', 'viewer'):
            # B32: the role gets redacted and refused answers on purpose (cases.ADMIN_FIELDS, masks.py) - those are
            # allowed (GCV-MASK lines); red is a remote value that shows the FACTORY value at a place that is no mask
            # (the bug class of GCV-1/6/7) and a mask place with the plain value (admin_leak)
            masked = set(ADMIN_FIELDS.get(self.ROLE, {}).get(key, {}))
            for p, t in diffs:
                if p in masked:
                    print(f'GCV-MASK {self.ROLE} {key} {p}: {ADMIN_FIELDS[self.ROLE][key][p]}', file=sys.stderr)
            new = [t for p, t in diffs if t.startswith('shows default') and p not in masked and not known(key, p)]
            if key in KNOWN_ROLE.get(FORM, ()):
                print(f'GCV {key} known (GCV-20, {self.ROLE}): {len(new)} factory values', file=sys.stderr)
                if not known(key, '*'):     # a window-wide KNOWN of this form (GCV-12 x10) hides the values
                    self.assertNotEqual([], new, f'{key}: {self.ROLE} fixed - take it out of KNOWN_ROLE')
                new = []
            for what, items in admin_fields(self.ROLE, key, local, remote).items():
                if what == 'admin_leak':
                    bad[what] = items[:SHOWN]
            bad.pop('empty', None)
            self.assertEqual(({}, []), (bad, new[:SHOWN]), f'{key}: {self.ROLE} sees factory values or a plain mask')
            return
        self.assertEqual(({}, []), (bad, new[:SHOWN]), f'{key}: remote values differ from the core (value seed)')
        paths = {p for p, _t in diffs}
        gone = sorted(p for (k, p), (forms, _t) in KNOWN.items() if k == key and FORM in forms
                      and (k, p) not in SPORADIC and not any(_match(key, path, (k, p)) for path in paths))
        self.assertEqual([], gone, f'{key}: fixed - take it out of KNOWN (the list only shrinks)')


    def check_noapply(self, target):
        """ 'Apply' / 'OK' pressed in the remote GUI without a change: the core must write nothing (no config area
            changed, no config file saved); the commands sent are printed (GCVW) """
        if f'noapply_{target}' not in only([f'noapply_{target}']):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        t0 = time.time()
        local, remote, sec = self.pair.ask(f'do:noapply_{target}@remote', budget=60.0)
        data = remote.get('data', {})
        time.sleep(LATE_S)
        lines = values.read_writes(os.path.join(self.pair.out, 'writes.log'), float(data.get('at') or t0) - 0.05)
        print(f'GCVW {target} {FORM}: pressed {data.get("pressed")} {data.get("error", "")}; core lines: {lines}',
              file=sys.stderr)
        if KNOWN_ERRORS.get(f'noapply_{target}', '\0') in str(data.get('error', '')):
            return                  # a known finding (GCV-18): the press itself fails - nothing else to see
        self.assertNotIn('error', data, f'noapply {target}: the remote side did not press ({data})')
        # the user DB's Save writes its file unchanged on purpose (KOORDINATION 31.12., no finding); a delete counts
        wrote = [line for line in lines if line.split(' ')[1] in ('cfg', 'save')
                 and not line.split(' ', 1)[1].startswith('save udb.save_data')]
        if (f'noapply_{target}', '*') in KNOWN and FORM in KNOWN[(f'noapply_{target}', '*')][0]:
            self.assertNotEqual([], wrote, f'noapply {target}: fixed - take it out of KNOWN')
            return
        self.assertEqual([], wrote, f'noapply {target}: Apply without a change wrote in the core')


    def check_noapply_local(self, target):
        """ the same press in the LOCAL GUI of the core - a report (GCVL), never red: does the local window write too """
        if f'noapply_{target}' not in only([f'noapply_{target}']):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        local, _remote, _sec = self.pair.ask(f'do:noapply_{target}@local', budget=60.0)
        data = local.get('data', {})
        time.sleep(LATE_S)
        lines = values.read_writes(os.path.join(self.pair.out, 'writes.log'), float(data.get('at') or 0) - 0.05)
        print(f'GCVL {target} {FORM}: pressed {data.get("pressed")} {data.get("error", "")}; core lines: {lines}',
              file=sys.stderr)

    def check_state(self, name):
        """ a report, never red: what an action of both sides gives (e.g. rcheck_state: greyed controls, status) """
        if name not in only([name]):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        local, remote, _sec = self.pair.ask(f'do:{name}', budget=60.0)
        for side, take in (('local', local), ('remote', remote)):
            print(f"GCVS {name} {FORM} {side}: {take.get('data')}", file=sys.stderr)


    def check_change(self, name):
        """ a report, never red: a change saved in the remote GUI (do:<name>@remote) and the core's lines (GCVC) """
        if name not in only([name]):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        _local, remote, _sec = self.pair.ask(f'do:{name}@remote', budget=60.0)
        data = remote.get('data', {})
        lines = values.read_writes(os.path.join(self.pair.out, 'writes.log'), float(data.get('at') or 0) - 0.05)
        print(f"GCVC {name} {FORM}: {data.get('pressed')} {data.get('error', '')}; core lines: {lines}",
              file=sys.stderr)


def add_methods(cls):
    import re
    for key in cls.KEYS:
        setattr(cls, 'test_' + re.sub(r'\W+', '_', key).strip('_'), lambda self, k=key: self.check(k))
    for name in getattr(cls, 'STATES', ()):
        setattr(cls, 'test_zy_state_' + name, lambda self, n=name: self.check_state(n))
    for name in getattr(cls, 'CHANGES', ()):
        setattr(cls, 'test_zzz_change_' + name, lambda self, n=name: self.check_change(n))
    for target in getattr(cls, 'NOAPPLY', ()):
        setattr(cls, 'test_noapply_' + re.sub(r'\W+', '_', target), lambda self, t=target: self.check_noapply(t))
    for target in getattr(cls, 'NOAPPLY_LOCAL', ()):
        setattr(cls, 'test_noapply_local_' + target, lambda self, t=target: self.check_noapply_local(t))
    return cls


@add_methods
class TestValues(ValuesCase):
    KEYS = tuple(f'rpage:{p}' for p in ROUTING_PAGES)      # window 1: routing, every tab
    STATES = ('rcheck_state',)
    CHANGES = ('change_rflap',)     # after the noapply tests (test order: zy, zz, zzz)
    LINE_S = 0.0



@add_methods
class TestValuesSettings(ValuesCase):
    """ window 2: the settings window (all_sett), every page of the register; Apply / OK of the window unchanged """
    KEYS = tuple(k for k in all_keys(os.path.dirname(HERE)) if k.startswith('settings:'))
    LINE_S = 0.0



SETT_WINDOWS = tuple(k for k in all_keys(os.path.dirname(HERE)) if k.startswith('sett:'))


@add_methods
class TestValuesSettWindows(ValuesCase):
    """ window 3 ff.: the other settings windows (sett:*: BBS, APRS, file transfer, pipes ...) """
    KEYS = SETT_WINDOWS
    LINE_S = 0.0


# windows 4 ff.: every other window of the register (frame, menu, open_window, panes, dialogs), in three blocks of
# their own pair each (blocks <= 5 min); the routing window is TestValues (tab by tab)
WIN_KEYS = tuple(k for k in all_keys(os.path.dirname(HERE)) if not k.startswith(('sett:', 'settings:'))
                 and k != 'routing')


@add_methods
class TestValuesWin1(ValuesCase):
    KEYS = WIN_KEYS[0::3]
    LINE_S = 0.0


@add_methods
class TestValuesWin2(ValuesCase):
    KEYS = WIN_KEYS[1::3]
    LINE_S = 0.0


@add_methods
class TestValuesWin3(ValuesCase):
    KEYS = WIN_KEYS[2::3]
    LINE_S = 0.0


# roles (B32): every window and page of the value comparison logged in as operator / viewer, in blocks (POPT_FUNK_GC_ROLE
# picks nothing: one class per role and block)
ROLE_KEYS = tuple(f'rpage:{p}' for p in ROUTING_PAGES) + tuple(
    k for k in all_keys(os.path.dirname(HERE)) if k.startswith(('settings:', 'sett:'))) + WIN_KEYS


def _role_class(role, part, parts):
    keys = ROLE_KEYS[part::parts]
    return add_methods(type(f'TestValuesRole{role.capitalize()}{part + 1}', (ValuesCase,),
                            {'KEYS': keys, 'LINE_S': 0.0, 'ROLE': role, '__module__': __name__}))


ROLE_PARTS = 4
for _role in ('operator', 'viewer'):
    for _part in range(ROLE_PARTS):
        _cls = _role_class(_role, _part, ROLE_PARTS)
        globals()[_cls.__name__] = _cls


# KOORDINATION 31.12. (GCV-20): OK / Apply unchanged as operator / viewer on the pages that show factory values -
# does the core take the cfg.patch (writes the shown defaults: class B) or refuse it
def _role_noapply_class(role, keys, tag):
    return add_methods(type(f'TestValuesRoleNoApply{role.capitalize()}{tag}', (ValuesCase,),
                            {'KEYS': (), 'LINE_S': 0.0, 'ROLE': role, '__module__': __name__,
                             'NOAPPLY': tuple(f'key_{k}' for k in keys)}))


_GCV20 = KNOWN_ROLE['klein']
for _cls in (_role_noapply_class('operator', _GCV20[0::2], 1), _role_noapply_class('operator', _GCV20[1::2], 2),
             _role_noapply_class('viewer', ('settings:general_settings', 'rpage:network.check', 'window:dx_mode'),
                                 'Probe')):
    globals()[_cls.__name__] = _cls

# KOORDINATION 31.12.: roles in x1 / x10 as a sample - the GCV-20 pages plus port and stations
for _role in ('operator', 'viewer'):
    _cls = add_methods(type(f'TestValuesRoleSample{_role.capitalize()}', (ValuesCase,),
                            {'KEYS': tuple(_GCV20) + ('settings:port', 'settings:stat_settings'), 'LINE_S': 0.0,
                             'ROLE': _role, '__module__': __name__}))
    globals()[_cls.__name__] = _cls


# 'Apply' / 'OK' without a change, on a pair of their own: a press that writes (GCV-8 / GCV-9) changes the core's
# config, the value comparisons of the window classes must not see that. Every window is opened fresh by its press:
# no page built before (GCV-9: the remote settings window saved the factory values of a page never shown)
NOAPPLY_ALL = ('rcheck', 'rflap', 'sett_all_sett') + tuple(
    f"sett_{k.split(':', 1)[1]}" for k in SETT_WINDOWS if k not in ('sett:about', 'sett:keybinds'))


@add_methods
class TestValuesNoApply(ValuesCase):
    """ remote GUI: Apply / OK of every window with one, unchanged - the core must write nothing """
    KEYS = ()
    LINE_S = 0.0
    NOAPPLY = NOAPPLY_ALL


@add_methods
class TestValuesNoApplyB(ValuesCase):
    """ KOORDINATION 31.12. (GCV-12, class B): OK unchanged on the pages whose values the remote GUI lacks in x10 -
        port, stations, APRS, then the settings window as a whole; the lines carry the port / station counts """
    KEYS = ()
    LINE_S = 0.0
    NOAPPLY = ('page_port', 'page_stat_settings', 'sett_aprs_sett', 'sett_all_sett')


@add_methods
class TestValuesNoApplyBLocal(ValuesCase):
    """ the class B presses in the LOCAL GUI of the core: a report (GCVL) - does the local page write the same """
    KEYS = ()
    LINE_S = 0.0
    NOAPPLY_LOCAL = ('page_port', 'page_stat_settings')


@add_methods
class TestValuesNoApplyUserDB(ValuesCase):
    """ KOORDINATION 31.12.: the user DB window remote empty in x10 - Save, then OK unchanged; the core lines carry
        UserDB deletes / file saves with the entry count """
    KEYS = ()
    LINE_S = 0.0
    NOAPPLY = ('userdb_save_btn_cmd', 'userdb_ok_btn_cmd')


@add_methods
class TestValuesNoApplyLocal(ValuesCase):
    """ the same presses in the local GUI of the core: a report (GCVL lines) whether the local window writes too """
    KEYS = ()
    LINE_S = 0.0
    NOAPPLY_LOCAL = NOAPPLY_ALL


if __name__ == '__main__':
    unittest.main()
