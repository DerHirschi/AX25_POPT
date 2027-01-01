"""
PRIO 176 live updates (KOORDINATION>TESTWACHE-204): the local GUI and the remote GUI hold the same window, side frame
page or main window part open (drive.py do:hold); something changes in the local GUI or right in the core
(gui_compare/live.py, do:live_<name>@local) - the remote GUI must show the same new state within the window's
refresh plus a buffer (LIVE_DEADLINE), WITHOUT closing and opening again. The other way (a change in the remote GUI,
@remote) where it is cheap.

Per case and step:
    quiet     two takes of both sides before the change: paths that move by themselves (clocks, counters) are left out
    base      the takes before the change
    change    the trigger on its side; 'at' its wall time (same host: the test's clock)
    follow    both sides taken every POLL_S: the source side's changed paths (against base) must reach the other
              side - a path equal on both sides in base must become equal again (the value the source shows now); a
              path that differed already in base (a mask of the role, a known difference) only counts as moved
    red       the source changed and the other side did not follow within the deadline (a finding: 'remote stays
              old'); a trigger that changed nothing on its own side is a report (GCLX), never red

Settings (check_settings): the core's dx_mode_cfg.tail_min changes while both settings windows show the DX mode page;
the remote page must show the new value or a hint - silent old value is red (class B). Then the remote OK: the core
must keep the new value (class A when the old one comes back; watch_writes lines GCLW).

Connection loss (check_lost, GUI-2-176): the station's listener stops during the session - the remote main window
must show the band, 'as of hh:mm' in its titles; 'Reconnect ...' with the test password restores the state (the
band goes, a held window follows a change again).

Switches: POPT_FUNK_GC_FORM=klein|x1|x10 (data form), POPT_FUNK_GC_ONLY (cases by name), POPT_FUNK_GC_GPIO_OUT=<pin>
(the GPIO case switches this output - only with the coordination's release; without, the GPIO case only reads).
Runs only through AGENTS/tools/suite.sh (GUI, two PoPT processes per class; blocks <= 5 min).
"""
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_gui_compare_values_p176 as tv  # noqa: E402  (module only: its classes stay out of this module)
import test_gui_compare_main_p176 as tm  # noqa: E402,F401  (its VOLATILE / LIVE_TEXT of the main window parts)
from gui_compare import cases, live, snap  # noqa: E402
from gui_compare.cases import CompareCase, only  # noqa: E402

POLL_S = 0.5
OBSERVE = float(os.environ.get('POPT_FUNK_GC_OBSERVE', '2'))      # watched for OBSERVE x the deadline
DEADLINE_S = 10.0
# key -> seconds from the change to the other side's new state: the window's refresh plus a buffer
LIVE_DEADLINE = {
    'main:ch_buttons': 6.0, 'main:conn_status': 6.0, 'main:ax25_status': 6.0, 'main:alarm_looks': 6.0,
    'main:alarm': 6.0, 'main:pre_txt': 6.0,
    'side:1.connects': 10.0, 'side:2.kanal': 10.0, 'side:1.mh': 15.0, 'mh': 15.0,
    'menu:user_db': 15.0, 'window:userDB_tree': 15.0, 'window:PortStat': 20.0,   # PortStat: its own 15 s round
    'window:guestbook_entries': 15.0, 'side:1.gpio': 10.0, 'pane:gpio_status': 10.0,
    'side:1.aprs': 10.0, 'window:aprs_msg': 10.0,
    'settings:dx_mode_settings': 15.0, 'settings:general_settings': 15.0, 'settings:ft_settings': 15.0,
}
# GCV-28: settings pages and the area the core changes while they are open (gui_compare/live.CFG_FIELDS)
SETTINGS_AREAS = {'settings:dx_mode_settings': 'dx_mode_cfg', 'settings:general_settings': 'shutdown_cfg',
                  'settings:ft_settings': 'ft_cfg'}
FORM_FACTOR = {'klein': 1.0, 'x1': 1.5, 'x10': 3.0}      # a loaded core answers later: the deadline grows

# case -> (held keys, steps (trigger, side), roles); one page per side frame (a page not shown does not refresh)
CASES = {
    'connect': (('main:ch_buttons', 'main:conn_status', 'side:1.connects', 'side:2.kanal'),
                (('live_connect', 'local'), ('live_disco', 'local')), ('admin', 'operator', 'viewer')),
    'alarm': (('main:alarm_looks',),
              (('live_mail_on', 'local'), ('live_mail_off', 'remote'), ('live_tracer_on', 'local'),
               ('live_tracer_off', 'local')), ('admin', 'operator')),
    'alarm_ro': (('main:alarm_looks',), (('live_mail_on', 'local'), ('live_mail_off', 'local')), ('viewer',)),
    'pre_txt': (('main:pre_txt',),
                (('live_pre', 'local'), ('live_pre_remote', 'remote'), ('live_pre_clear', 'local')), ('admin',)),
    'mh': (('side:1.mh', 'mh'), (('live_mh', 'local'),), ('admin', 'operator', 'viewer')),
    'userdb': (('menu:user_db', 'window:userDB_tree'), (('live_udb', 'local'), ('live_udb_del', 'local')),
               ('admin', 'operator', 'viewer')),
    'port_block': (('window:PortStat', 'main:ax25_status', 'side:1.connects'),
                   (('live_block', 'local'), ('live_unblock', 'local')), ('admin', 'operator', 'viewer')),
    'guestbook': (('window:guestbook_entries',), (('live_guest', 'local'),), ('admin',)),
    'aprs_msg': (('side:1.aprs', 'window:aprs_msg'), (('live_aprs_msg', 'local'),), ('admin', 'operator', 'viewer')),
    # GCV-31 decision (coordination + user, 31.12.): statistics and user DB are locked remotely for operator and
    # viewer on purpose ('Q:operator:local') - a hint instead of an empty table; no live check for these roles
    'role_hint': (('window:PortStat', 'menu:user_db', 'window:userDB_tree'), (), ('operator', 'viewer')),
    # GCV-84: aprs.msg_pool is local_only (net: admin only) - operator/viewer see the role note, not 'No APRS messages'
    'role_hint_aprs': (('side:1.aprs', 'window:aprs_msg'), (), ('operator', 'viewer')),
    # GCV-27: the snapshot connections is local_only (core/ui_port/connections_port.py) - the side page shows the cover
    'role_hint_conn': (('side:1.connects',), (), ('operator', 'viewer')),
}
# GCV-27/30/84: not released remotely for operator / viewer (local_only = net admin only, core/ui_port/REGISTRIEREN.md):
# snapshot connections (core/ui_port/connections_port.py), aprs.msg_pool (ax25aprs/aprs_ui_port.py) - no rows are
# followed there, the page shows the role cover instead (role_hint_conn / role_hint_aprs check it)
_GCV27 = ('side:1.connects', 'side:2.kanal', 'side:1.aprs', 'window:aprs_msg')
ROLE_LOCKED = {'operator': frozenset(CASES['role_hint'][0] + _GCV27), 'viewer': frozenset(CASES['role_hint'][0] + _GCV27)}
NOT_YET = {      # case -> why it has no live check (yet); only shrinks
    # gpio_view / onewire_view: out since GCV-29 (head >= f4a3a1f0f: snapshot gpio.live) - TestLive*GpioView,
    # TestLive*OneWire, TestLiveOneWireReal below
    'userdb': 'user DB window and tree: a new / deleted entry does not show locally either while open (no refresh)',
    'guestbook': 'guestbook entries dialog: guestbook.add does not show locally while it is open (no refresh)',
    'boxmail': 'side page box mail: its list is the local copy of mails read on a box over a channel (R n) - '
               'needs a scripted read session on the peer box (TESTWACHE-205: next stage)',
    'pre_txt_roles': 'pre-write text, operator / viewer: a channel not their own is not shared on purpose '
                     '(gui/guiMain/pre_share.py: the refused channel stays the GUI\'s own) - admin only',
}
ROLES = ('admin', 'operator', 'viewer')
# A12 (gui/guiMain/pre_share.py): a change of another GUI is taken at once unless the field has the focus - then a
# hint line with 'Take over' (no silent old text): the hint counts as following. key -> (path, text in the hint)
HINTS = {'main:pre_txt': ('.!frame2.!label', 'another GUI')}


def _rows(take, key):
    return tv._rows(take, key)


def _moving(takes, key) -> set:
    """ paths whose value differs between takes of one side without a change (clocks, counters) """
    rows = [_rows(t, key) for t in takes]
    out = set()
    for a, b in zip(rows, rows[1:]):
        out |= {p for p in set(a) | set(b) if a.get(p) != b.get(p)}
    return out


def follow_state(src_base, src_now, dst_base, dst_now, quiet) -> tuple:
    """ (changed paths of the source, paths the other side follows, paths it does not, paths with a base
        difference) """
    changed = sorted(p for p in set(src_base) | set(src_now) if src_base.get(p) != src_now.get(p) and p not in quiet)
    ok, missing, masked = [], [], []
    for p in changed:
        if src_base.get(p) == dst_base.get(p):
            (ok if dst_now.get(p) == src_now.get(p) else missing).append(p)
        else:
            masked.append(p)
    return changed, ok, missing, masked


class LiveCase(tv.ValuesCase):
    CASES = ()
    ROLE = ''
    MUST_MOVE = frozenset()     # keys whose source side must change on the trigger (GCLX red: the page stays old)

    @classmethod
    def setUpClass(cls):
        cls.ENV = dict(tv.ValuesCase.ENV, GC_FORM=tv.FORM, GC_SETTLE_MIN_S=tv.SETTLE_MIN_S,
                       **getattr(cls, 'ENV_EXTRA', {}))
        CompareCase.setUpClass.__func__(cls)
        cls.ref = None
        cls.times = []
        cls.live = []
        cls._seed_report()

    @classmethod
    def tearDownClass(cls):
        for line in getattr(cls, 'live', []):
            print(line, file=sys.stderr)
        super().tearDownClass()

    def _role(self):
        return self.ROLE or 'admin'

    def _deadline(self, key):
        return LIVE_DEADLINE.get(key, DEADLINE_S) * FORM_FACTOR.get(tv.FORM, 1.0)

    def _ask(self, key, budget=60.0):
        local, remote, _sec = self.pair.ask(key, budget=budget)
        return local, remote

    def _hold(self, keys):
        for key in keys:
            local, remote = self._ask(f'do:hold:{key}')
            for side, take in (('local', local), ('remote', remote)):
                if take.get('errors') or take.get('missing'):
                    print(f'GCL hold {key} {side}: {take.get("errors")} missing={take.get("missing", False)}',
                          file=sys.stderr)

    def _takes(self, keys):
        return {k: self._ask(f'do:take:{k}') for k in keys}

    def _note(self, text):
        type(self).live.append(text)
        print(text, file=sys.stderr)

    def check_live(self, name):
        if name not in only([name]):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        keys, steps, _roles = CASES[name]
        role, form = self._role(), tv.FORM
        keys = tuple(k for k in keys if k not in ROLE_LOCKED.get(role, ()))     # GCV-31: locked, see role_hint
        if not keys:
            self.skipTest(f'{name}: every window locked for {role} (role_hint)')
        self._hold(keys)
        found = []
        try:
            q1 = self._takes(keys)
            time.sleep(1.0)
            q2 = self._takes(keys)
            quiet = {k: (_moving((q1[k][0], q2[k][0]), k), _moving((q1[k][1], q2[k][1]), k)) for k in keys}
            for k in keys:
                d = tv.value_diffs(k, q2[k][0], q2[k][1])
                self._note(f'GCLB {name} {k} {role} {form}: {len(_rows(q2[k][0], k))} paths local, {len(d)} differ '
                           f'remote before the change' + (f' ({d[0][1][:200]})' if d else ''))
            for trigger, side in steps:
                found += self._step(name, keys, trigger, side, quiet, role, form)
        finally:
            self._ask('do:release')
        self.assertEqual([], found, f'{name} ({role}, {form}): the other side stays old')

    def _after_trigger(self, trigger):
        pass

    def _trigger(self, trigger, side):
        """ the change: one step of the side's driver (do:<trigger>@<side>) -> (local take, remote take) """
        return self._ask(f'do:{trigger}@{side}')

    def _source_wait(self, trigger) -> float:
        """ extra watch time when the source side changes only after the core (peer station: link, forward) """
        return 0.0

    def _lag(self, followed, source):
        """ the time judged against the deadline: from the trigger (TESTWACHE-204) """
        return followed

    def _lag_text(self) -> str:
        return ''

    def _detail(self, key, paths, now, src_i) -> str:
        return ''

    def check_role_hint(self, name='role_hint'):
        """ GCV-31: a window locked for the role shows a hint remotely, not an empty table (green: a hint) """
        keys, _steps, _roles = CASES[name]
        role, form = self._role(), tv.FORM
        self._hold(keys)
        red, known, fixed = [], [], []
        try:
            time.sleep(4.0)
            for k in keys:
                local, remote = self._ask(f'do:take:{k}')
                hints, empty = role_hint(local, remote, k)
                ok = bool(hints)
                self._note(f'GCLR role_hint {k} {role} {form}: hint {hints[:3]}, empty tables remote {empty}')
                if (k, role) in KNOWN_ROLE:
                    (fixed if ok else known).append(k)
                elif not ok:
                    red.append(f'{k}: no hint, empty tables {empty}')
        finally:
            self._ask('do:release')
        for k in fixed:
            self._note(f'GCLK role_hint {k} {role}: a hint shows now - {KNOWN_ROLE[(k, role)].split(":")[0]} fixed? '
                       f'remove it from KNOWN_ROLE')
        self.assertEqual([], red, f'role_hint ({role}, {form}): locked window without a hint')
        if known:
            self._note(f'GCLK role_hint {role}: known {KNOWN_ROLE[(known[0], role)]}: {known}')
            self.skipTest(f'known {KNOWN_ROLE[(known[0], role)].split(":")[0]} ({role}): {known}')

    def _step(self, name, keys, trigger, side, quiet, role, form) -> list:
        base = self._takes(keys)
        src_i, dst_i = (1, 0) if side == 'remote' else (0, 1)     # 'peer' (TESTWACHE-205): the station shows it
        dst_side = 'local' if side == 'remote' else 'remote'
        local, remote = self._trigger(trigger, side)
        data = (remote if side == 'remote' else local).get('data', {})
        at = float(data.get('at') or time.time())
        self._note(f'GCLT {name} {trigger}@{side} {role} {form} {time.strftime("%H:%M:%S", time.localtime(at))}: '
                   f'{data}')
        self._after_trigger(trigger)
        if data.get('error') or data.get('skipped'):
            return [] if data.get('skipped') else [f'{trigger}@{side}: trigger failed {data}']
        pending = {k: None for k in keys}
        src_seen, result, last, hinted = {}, {}, {}, {}
        end = at + OBSERVE * max(self._deadline(k) for k in keys) + self._source_wait(trigger)
        while pending and time.time() < end:
            for key in list(pending):
                now = self._ask(f'do:take:{key}')
                rows = [_rows(t, key) for t in now]
                b = [_rows(t, key) for t in base[key]]
                q = quiet[key][0] | quiet[key][1]
                changed, ok, missing, masked = follow_state(b[src_i], rows[src_i], b[dst_i], rows[dst_i], q)
                last[key] = (changed, ok, missing, masked, now)
                if changed and key not in src_seen:
                    src_seen[key] = round(time.time() - at, 1)
                hint = HINTS.get(key)
                if missing and hint and hint[1] in str(rows[dst_i].get(hint[0])) and \
                        rows[dst_i].get(hint[0]) != b[dst_i].get(hint[0]):
                    result[key] = round(time.time() - at, 1)
                    hinted[key] = str(rows[dst_i].get(hint[0]))[:120]
                    del pending[key]
                    continue
                if changed and not missing:
                    result[key] = round(time.time() - at, 1)
                    del pending[key]
            time.sleep(POLL_S)
        bad = []
        for key in keys:
            changed, ok, missing, masked, now = last.get(key, ([], [], [], [], ({}, {})))
            deadline = round(self._deadline(key), 1)
            head = f'{name} {key} {trigger}@{side}->{dst_side} {role} {form} deadline {deadline} s'
            if key in hinted:
                self._note(f'GCLH {head}: {dst_side} shows the hint after {result[key]} s: {hinted[key]}')
            elif not changed:
                self._note(f'GCLX {head}: the source side changed nothing (no effect of the trigger here)')
                if key in self.MUST_MOVE:
                    bad.append(f'GCLX {head}: the source page did not follow the core (it must since GCV-29)')
            elif key in result and ok and self._lag(result[key], src_seen.get(key)) > deadline:
                msg = (f'GCLF {head}: {dst_side} followed late, after {result[key]} s (source {src_seen.get(key)} s)'
                       + self._lag_text())
                self._note(msg)
                bad.append(msg)
            elif key in result and ok:
                self._note(f'GCL {head}: followed in {result[key]} s (source {src_seen.get(key)} s), '
                           f'{len(ok)} paths' + (f', {len(masked)} base differences' if masked else '')
                           + self._lag_text() + self._detail(key, ok, now, src_i))
            elif key in result:
                b = [_rows(t, key) for t in base[key]]
                n = [_rows(t, key) for t in now]
                detail = [f'{p}: {side} {b[src_i].get(p)} -> {n[src_i].get(p)}, {dst_side} {b[dst_i].get(p)} -> '
                          f'{n[dst_i].get(p)}'[:300] for p in masked[:3]]
                self._note(f'GCLM {head}: only base differences moved ({len(masked)}): {detail}')
            else:
                src_rows, dst_rows = _rows(now[src_i], key), _rows(now[dst_i], key)
                texts = [snap.explain((p, src_rows.get(p), dst_rows.get(p)))[:300] for p in missing[:cases.SHOWN]]
                msg = (f'GCLF {head}: {dst_side} stays old, not even after '
                       f'{round(OBSERVE * deadline + self._source_wait(trigger), 1)} s (source '
                       f'changed after '
                       f'{src_seen.get(key)} s): {texts}; title {now[dst_i].get("title", "")!r}')
                self._note(msg)
                bad.append(msg)
        return bad

    # ---------------------------------------------------------------------------------------------- settings
    def check_settings(self, key='settings:dx_mode_settings'):
        if key not in only([key]):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        area = SETTINGS_AREAS[key]
        role, form = self._role(), tv.FORM
        self._hold([key])
        try:
            b_local, b_remote = self._ask(f'do:take:{key}')
            before = self._ask(f'do:live_cfg_value_{area}@local')[0].get('data', {})
            local, _r = self._ask(f'do:live_cfg_{area}@local')
            data = local.get('data', {})
            self._note(f'GCLT settings {key} {area} {role} {form}: {data} (core before {before})')
            new = str(data.get('new'))
            end, shown, moved, now = time.time() + self._deadline(key), False, [], (b_local, b_remote)
            while time.time() < end and not shown:
                now = self._ask(f'do:take:{key}')
                r_base, r_now = _rows(b_remote, key), _rows(now[1], key)
                moved = sorted(p for p in set(r_base) | set(r_now) if r_base.get(p) != r_now.get(p))
                shown = any(new in str(r_now.get(p)) for p in moved) or bool(moved)
                time.sleep(POLL_S)
            l_moved = sorted(p for p in set(_rows(b_local, key)) | set(_rows(now[0], key))
                             if _rows(b_local, key).get(p) != _rows(now[0], key).get(p))
            old = str(before.get('value'))
            holds = sorted(p for p, v in _rows(b_local, key).items() if old in str(v))
            self._note(f'GCLS settings {key} {role} {form}: local page paths with the old value {old}: {holds[:6]}')
            self._note(f'GCLS settings {key} {role} {form}: remote page moved {len(moved)} {moved[:4]} '
                       f'(new value {new} shown: {any(new in str(_rows(now[1], key).get(p)) for p in moved)}), '
                       f'local page moved {len(l_moved)}; remote title {now[1].get("title", "")!r}')
            # GCV-70: the cover of GCV-20 ('Visible to admin only ... locked' for operator / viewer: cfg.get is admin
            # only; 'not loaded yet' under load) is the hint - the page shows no value as the core's
            cover = sorted(str(v)[:160] for p, v in _rows(now[1], key).items() if p.rsplit('.', 1)[-1] == tv.NOTE_NAME)
            if cover:
                self._note(f'GCLH settings {key} {role} {form}: the remote page is covered: {cover[0]}')
            t_press = time.time()
            pressed = self._ask(f'do:press:{key}@remote')[1].get('data', {})
            time.sleep(tv.LATE_S)
            after = self._ask(f'do:live_cfg_value_{area}@local')[0].get('data', {})
            lines = tv.values.read_writes(os.path.join(self.pair.out, 'writes.log'), t_press - 0.05)
            dialogs = pressed.get('dialogs') or []
            self._note(f'GCLW settings {key} {role} {form}: pressed {pressed}; core after {after}; core lines {lines}')
        finally:
            self._ask('do:release')
        problems = []
        if role == 'admin' and str(after.get('value')) != new:
            problems.append(f'class A: the remote OK of the stale page wrote {after.get("value")!r} back '
                            f'(core had {new})')
        if not shown and not dialogs and not cover:
            problems.append(f'class B: the remote page silently shows the old value after {self._deadline(key)} s')
        self.assertEqual([], problems, f'settings {key} ({role}, {form})')

    # ---------------------------------------------------------------------------------------------- loss
    def check_lost(self, how='lock'):
        """ how 'lock': the station's remote lock on and off (remote_off, as 'remote access locked'); 'listener':
            the listener stopped and the SAME object started again - a report only, not a test of the product (it
            builds a new GuiListener on a restart, web/service._new_listener): the relogin there fails """
        if 'lost' not in only(['lost']):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        key = 'main:alarm_looks'
        role, form = self._role(), tv.FORM
        down, up = ('live_lock', 'live_unlock') if how == 'lock' else ('live_listener_stop', 'live_listener_start')
        self._hold([key])
        problems = []
        try:
            t0 = time.time()
            self._ask(f'do:{down}@local')
            end, r = time.time() + 30.0, {}
            while time.time() < end:
                _l, r = self._ask(f'do:take:{key}')
                if r.get('band', {}).get('shown'):
                    break
                time.sleep(POLL_S)
            band = r.get('band', {})
            self._note(f'GCLL {how} lost {role} {form}: after {round(time.time() - t0, 1)} s band {band}; title '
                       f'{r.get("title")!r}; main {r.get("main_title")!r}')
            if not band.get('shown'):
                problems.append(f'no band 30 s after {down}: {band}')
            if 'no connection' not in str(r.get('title', '')) or ':' not in str(r.get('title', '')).rsplit('–', 1)[-1]:
                problems.append(f'held window title without "no connection - as of hh:mm": {r.get("title")!r}')
            start = self._ask(f'do:{up}@local')[0].get('data', {})
            time.sleep(1.5)                    # the listener's tick (about once a second) sees the lock gone
            t1 = time.time()
            rec = self._ask('do:live_reconnect@remote')[1].get('data', {})
            end = time.time() + 30.0
            while time.time() < end:
                _l, r = self._ask(f'do:take:{key}')
                if not r.get('band', {}).get('shown') and not r.get('band', {}).get('lost'):
                    break
                time.sleep(POLL_S)
            self._note(f'GCLL {how} reconnect {role} {form}: {up} {start}; reconnect {rec}; after '
                       f'{round(time.time() - t1, 1)} s band {r.get("band")}; title {r.get("title")!r}')
            if r.get('band', {}).get('shown') or r.get('band', {}).get('lost'):
                problems.append(f'still lost 30 s after Reconnect: {r.get("band")}; reconnect {rec}')
        finally:
            self._ask('do:release')
        if how != 'lock':
            for side in ('station', 'remote'):
                for line in [x for x in self.pair.log(side).splitlines() if 'GUI' in x or 'login' in x][-12:]:
                    print(f'GCLL {how} {side}.log: {line[:300]}', file=sys.stderr)
            return                          # a report: the product starts a new listener on a change
        self.assertEqual([], problems, f'connection loss ({role}, {form})')
        # the state after the new login: a change reaches the held window again
        self.check_live('alarm' if role in ('admin', 'operator') else 'alarm_ro')


# (key, role) -> a known red role case until its fix; the case prints GCLK and is skipped, not failed
KNOWN_ROLE = {(k, r): 'GCV-31: remote shows an empty table instead of a hint (locked for the role on purpose, '
                      'DEV-GUI-2 builds the hint)'
              for k in CASES['role_hint'][0] for r in CASES['role_hint'][2]}


NO_HINT = re.compile(r'^\s*(no data|no entries|-|…|\.\.\.'
                     r'|no prp station on this channel\.?)\s*$', re.I)     # an empty view, not a hint
# (TESTWACHE-205: the PRP side bar's own empty text - with a PRP link at the station it is no hint but wrong)


def role_hint(local, remote, key):
    """ the remote texts that say something the local window does not (a hint), and whether the remote tables
        are all empty while the local ones are not """
    lrows, rrows = _rows(local, key), _rows(remote, key)
    lvals = {str(v) for v in lrows.values()}
    hints = [f'{p}: {v[1]}' for p, v in rrows.items()
             if isinstance(v, list) and v and v[0] in ('label', 'text') and str(v[1]).strip()
             and str(v) not in lvals and not NO_HINT.search(str(v[1]))]
    empty = [p for p, v in rrows.items() if isinstance(v, list) and v and v[0] == 'tree'
             and not (v[1] or {}).get('rows') and ((lrows.get(p) or [None, {}])[1] or {}).get('rows')]
    return hints, empty


class TestLiveNotYet(unittest.TestCase):
    def test_report(self):
        for name, why in sorted(NOT_YET.items()):
            print(f'GCL-NOT_YET {name}: {why}', file=sys.stderr)
        for (key, role), why in sorted(KNOWN_ROLE.items()):
            print(f'GCL-KNOWN_ROLE {key} {role}: {why}', file=sys.stderr)
        for key, why in sorted(KNOWN_LIVE.items()):
            print(f'GCL-KNOWN_LIVE {key}: {why}', file=sys.stderr)


def _cls(role, block, names, extra=()):
    attrs = {'KEYS': tuple(k for n in names for k in CASES[n][0]) + tuple(extra), 'LINE_S': 0.0,
             'ROLE': '' if role == 'admin' else role, '__module__': __name__, 'CASES': names}
    cls = type(f'TestLive{role.capitalize()}{block}', (LiveCase,), attrs)
    for n in names:
        if n.startswith('role_hint'):
            setattr(cls, f'test_live_{n}', lambda self, c=n: self.check_role_hint(c))
            continue
        setattr(cls, f'test_live_{n}', lambda self, c=n: self.check_live(c))
    return cls


# blocks <= 5 min on ws: one pair per class
BLOCKS = {
    1: ('connect', 'alarm', 'alarm_ro', 'pre_txt', 'role_hint_conn'),
    2: ('mh', 'userdb', 'port_block', 'guestbook', 'role_hint'),
    3: ('aprs_msg', 'role_hint_aprs'),
}
for _role in ROLES:
    for _b, _names in BLOCKS.items():
        _mine = tuple(n for n in _names if _role in CASES[n][2])
        if _mine:
            _c = _cls(_role, _b, _mine)
            globals()[_c.__name__] = _c
    _c = _cls(_role, 'Settings', (), tuple(SETTINGS_AREAS))
    for _key in SETTINGS_AREAS:
        setattr(_c, f"test_settings_{_key.split(':')[1]}", lambda self, k=_key: self.check_settings(k))
    globals()[_c.__name__] = _c
    _c = _cls(_role, 'Lost', (), ('main:alarm_looks',))
    _c.test_lost = lambda self: self.check_lost()
    globals()[_c.__name__] = _c
del _c


# ---------------------------------------------------------------------------------------------- peer station
# TESTWACHE-205 (31.12.): tracer, routing, BBS and PRP with real triggers, no shortcut into the core - a second PoPT
# instance P (gui_compare/peer.py) next to the station A, AXIP on 127.0.0.1 (free ports), or frames the test builds
# into A's AXIP port (tracer: the digi's position, the echo of A's beacon), or the local GUI's own commands. Steps
# with side 'peer' run in the test (P up / down / nodes / mail); the station's local GUI is the source then. The
# source side changes only after the core (a link, a broadcast, a forward): the deadline counts from the source's
# change (src_seen), the watch is PEER_WAIT_S longer. Every peer data the stations read: admin only (local_only +
# role admin / operator of routing.status, aprs.traces, bbs.state, prp.chan_states) - operator and viewer see none
# of it remotely on purpose (same decision as GCV-31), so these cases run for admin.
from gui_compare import peer as gc_peer  # noqa: E402

PEER_WAIT_S = 60.0
PEER_N = {'klein': 2, 'x1': 5, 'x10': 20}           # P's local stations announced (nodes) / mails per kind
LIVE_DEADLINE.update({'side:1.routing': 10.0, 'rpage:operation.nodes': 15.0, 'rpage:operation.links': 15.0,
                      'side:1.bbs': 10.0, 'bbs:window_queue': 15.0, 'window:pms_msg_center': 15.0,
                      'side:1.tracer': 10.0, 'side:1.prp': 10.0})
# KNOWN_LIVE: a late remote step of a key (GCLK, the case skipped) until its fix - GCV-32 (part of GCV-26:
# snapshot_changed of a local_only snapshot went only to origin local, ~20 s late remotely) was side:1.bbs,
# window:pms_fwq_q and side:1.tracer; after the fix they follow within the deadline
# GCV-26 (GCV-32) bbs.state / aprs.traces: fixed with CORE-GCV26 (head >= c0180717f), taken out.
# GCV-38 (coordination 31.12., class A): after the PRP disconnect the side bar's CLI-ESC check stays 1 remotely
# (> 120 s, local 0) - x10 only, 2 of 4 runs: sporadic (absent is no 'fixed')
# GCV-39 (coordination 31.12., class B): after the PRP disconnect the channel button stays 'MD6...' green remotely
# (> 96 s, local '1' red) - x10 only, 2 of 7 runs: sporadic
KNOWN_LIVE = {'side:1.prp@live_disco': 'GCV-38 PRP side bar CLI-ESC check after the disconnect',
              'main:ch_buttons@live_disco': 'GCV-39 channel button after the PRP disconnect'}
KNOWN_LIVE_FORMS = {'side:1.prp@live_disco': ('x10',),     # entry -> forms it holds in (absent: every form)
                    'main:ch_buttons@live_disco': ('x10',)}
SPORADIC_LIVE = {'side:1.prp@live_disco', 'main:ch_buttons@live_disco'}


def _known_live(form) -> dict:
    return {k: v for k, v in KNOWN_LIVE.items() if form in KNOWN_LIVE_FORMS.get(k, (form,))}
# an entry '<key>@<step>' is known for that step only (GCV-35, the channel button's compression mark after the PRP
# connect: fixed with CORE-501 on c0180717f, taken out)


def _known_hit(entry: str, msg: str) -> bool:
    key, _, step = entry.partition('@')
    return f' {key} {step}@' in msg if step else f' {key} ' in msg
PREP_STEPS = {('peer_tracer', 'live_tracer_pos'), ('peer_tracer', 'live_tracer_send'),    # (case, step): nothing
              ('peer_prp', 'peer_up')}             # shows on the held pages - not watched
PEER_STEPS = ('peer_up', 'peer_down', 'peer_nodes', 'peer_nodes_off', 'peer_mail')
CASES.update({
    # P comes up (it calls A: N+ link), announces its local stations, takes them back, goes down (DISC)
    'peer_routing': (('side:1.routing', 'rpage:operation.nodes'),
                     (('peer_up', 'peer'), ('peer_nodes', 'peer'), ('peer_nodes_off', 'peer'), ('peer_down', 'peer')),
                     ('admin',)),
    'peer_links': (('rpage:operation.links',), (('peer_up', 'peer'), ('peer_down', 'peer')), ('admin',)),
    # P forwards PN + bulletins to A's box; a user writes a PN in A's local GUI (forward queue to P)
    'peer_bbs': (('side:1.bbs', 'bbs:window_queue'),
                 (('peer_up', 'peer'), ('peer_mail', 'peer'), ('live_bbs_write', 'local')), ('admin',)),
    'peer_center': (('window:pms_msg_center',), (('peer_up', 'peer'), ('peer_mail', 'peer')), ('admin',)),
    # the digi's position, A's beacon (the side page's button), its echo over the digi: a trace and the alarm
    'peer_tracer': (('side:1.tracer', 'main:alarm_looks'),
                    (('live_tracer_pos', 'local'), ('live_tracer_send', 'local'), ('live_tracer_echo', 'local')),
                    ('admin',)),
    # A connects P (local GUI), the PRP handshake of the side bar, disconnect
    'peer_prp': (('side:1.prp', 'main:ch_buttons'),
                 (('peer_up', 'peer'), ('live_peer_connect', 'local'), ('live_prp_handshake', 'local'),
                  ('live_disco', 'local')), ('admin',)),
})
# operator / viewer: the peer's data is admin only remotely (see above) - with P up and its data at the station, the
# remote pages must say so (GCV-31 rule: a hint, not an empty view); one side frame page per case
CASES.update({
    'peer_hint_routing': (('side:1.routing', 'rpage:operation.nodes'), (), ('operator', 'viewer')),
    'peer_hint_bbs': (('side:1.bbs', 'bbs:window_queue'), (), ('operator', 'viewer')),
    'peer_hint_prp': (('side:1.prp',), (), ('operator', 'viewer')),
    'peer_hint_tracer': (('side:1.tracer',), (), ('operator', 'viewer')),
})
# GCV-36 (coordination 31.12., class B): no hint on these remote pages for operator / viewer while the station has
# the peer's data - the PRP side bar even says 'No PRP station on this channel.' (wrong); skipped (GCLK) until the fix
# GCV-36 fixed (DEV-GUI-2, GCV-90): routing, bbs, prp and tracer show the hint - no KNOWN_ROLE entries left
PEER_HINT_SETUP = {'peer_hint_routing': ('peer_up', 'peer_nodes'), 'peer_hint_bbs': ('peer_up', 'peer_mail'),
                   'peer_hint_prp': ('peer_up', 'live_peer_connect', 'live_prp_handshake'),
                   'peer_hint_tracer': ('live_tracer_pos', 'live_tracer_send', 'live_tracer_echo')}
PEER_KINDS = {'peer_routing': 'routing', 'peer_links': 'routing', 'peer_bbs': 'bbs', 'peer_center': 'bbs',
              'peer_tracer': 'tracer', 'peer_prp': 'prp', 'peer_hint_routing': 'routing', 'peer_hint_bbs': 'bbs',
              'peer_hint_prp': 'prp', 'peer_hint_tracer': 'tracer'}


def _free_udp_ports(n: int) -> list:
    import socket
    socks = []
    try:
        for _ in range(n):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(('127.0.0.1', 0))
            socks.append(s)
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


class PeerLiveCase(LiveCase):
    """ one pair and (when a step needs it) the peer P per class: P is stopped after every case and at the end
        of the class, also after a failure (killed when it does not end) """
    KIND = ''

    @classmethod
    def setUpClass(cls):
        a_udp, p_udp = _free_udp_ports(2)
        n = PEER_N.get(tv.FORM, 2)
        cls.PEER_ENV = {'GC_PEER': cls.KIND, 'GC_PEER_UDP': str(p_udp), 'GC_AXIP_UDP': str(a_udp),
                        'GC_PEER_NODES': '0', 'GC_PEER_MAX': str(n)}
        cls.ENV = dict(GC_FORM=tv.FORM, GC_SETTLE_MIN_S=tv.SETTLE_MIN_S, **cls.PEER_ENV)
        cls.peer = None
        cls.ref, cls.times, cls.live = None, [], []
        CompareCase.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        cls._peer_stop()
        LiveCase.tearDownClass.__func__(cls)

    @classmethod
    def _peer_stop(cls) -> dict:
        p, cls.peer = getattr(cls, 'peer', None), None
        if p is None:
            return {'error': 'no peer'}
        got = p.stop()
        for line in [x for x in p.log().splitlines() if 'ERROR' in x or 'CRITICAL' in x or 'Traceback' in x][-8:]:
            print(f'GCLP peer.log: {line[:300]}', file=sys.stderr)
        return got

    def _trigger(self, trigger, side):
        if side != 'peer':
            return super()._trigger(trigger, side)
        n = PEER_N.get(tv.FORM, 2)
        cls = type(self)
        if trigger == 'peer_up':
            cls._peer_stop()
            cls.peer = gc_peer.PeerProc(self.pair.base, self.pair.out, self.PEER_ENV)
            data = cls.peer.start()
        elif trigger == 'peer_down':
            data = cls._peer_stop()
        elif cls.peer is None:
            data = {'error': 'peer not up'}
        elif trigger == 'peer_nodes':
            data = cls.peer.cmd('nodes', n=n)
        elif trigger == 'peer_nodes_off':
            data = cls.peer.cmd('nodes', n=0)
        elif trigger == 'peer_mail':
            data = cls.peer.cmd('mail', budget=120.0, pn=n, bl=n)
        else:
            data = {'error': f'unknown peer step {trigger}'}
        if cls.peer is not None and trigger != 'peer_down':
            data = dict(data, peer=cls.peer.cmd('state', budget=10.0))
        return {'data': data}, {}

    def _after_trigger(self, trigger):
        rep = self._ask('do:live_peer_report@local')[0].get('data', {})
        self._note(f'GCLP {trigger} station: {str(rep)[:600]}')

    def _source_wait(self, trigger) -> float:
        return PEER_WAIT_S

    def _lag(self, followed, source):
        self._last_lag = round(followed - (source or 0.0), 1)
        return self._last_lag

    def _lag_text(self) -> str:
        return f', {getattr(self, "_last_lag", 0.0)} s after the source'

    def _detail(self, key, paths, now, src_i) -> str:
        rows = _rows(now[src_i], key)
        return '; now ' + '; '.join(f'{p[-50:]}={str(rows.get(p))[:160]}' for p in paths[:2])

    def _step(self, name, keys, trigger, side, quiet, role, form) -> list:
        if (name, trigger) in PREP_STEPS:           # a preparation: nothing to see on the held pages (not watched)
            local, _remote = self._trigger(trigger, side)
            self._note(f'GCLT {name} {trigger}@{side} {role} {form} (preparation, not watched): {local.get("data")}')
            time.sleep(2.0)
            return []
        bad = super()._step(name, keys, trigger, side, quiet, role, form)
        rep = self._ask('do:live_peer_report@local')[0].get('data', {})
        self._note(f'GCLP {trigger} station after the watch: {str(rep)[:600]}')
        kl = _known_live(form)
        known = [m for m in bad if any(_known_hit(k, m) for k in kl)]
        for m in known:
            self._note(f'GCLK known {kl[next(k for k in kl if _known_hit(k, m))]}: {m[:200]}')
        type(self).known_late = getattr(type(self), 'known_late', []) + known
        return [m for m in bad if m not in known]

    def check_peer_hint(self, name):
        """ the station gets the peer's data (the setup steps), then the role check of the remote pages """
        try:
            for step in PEER_HINT_SETUP[name]:
                side = 'peer' if step.startswith('peer_') else 'local'
                local, _remote = self._trigger(step, side)
                self._note(f'GCLT {name} {step}@{side} {self._role()} {tv.FORM} (setup): {str(local.get("data"))[:300]}')
                time.sleep(3.0)
            rep = self._ask('do:live_peer_report@local')[0].get('data', {})
            self._note(f'GCLP {name} station before the check: {str(rep)[:600]}')
            self.check_role_hint(name)
        finally:
            type(self)._peer_stop()

    def check_peer(self, name):
        type(self).known_late = []
        try:
            self.check_live(name)
        finally:
            type(self)._peer_stop()
        steps = {t for t, _side in CASES[name][1]}
        kl = _known_live(tv.FORM)
        held = [k for k in kl if k.partition('@')[0] in CASES[name][0]
                and (not k.partition('@')[2] or k.partition('@')[2] in steps)]
        late = type(self).known_late
        for k in held:
            if not any(_known_hit(k, m) for m in late) and k not in SPORADIC_LIVE:
                self._note(f'GCLK {name} {k}: followed in time in every step - {kl[k].split()[0]} fixed? remove it '
                           f'from KNOWN_LIVE')
        if late:
            self.skipTest(f'known {sorted({kl[k].split()[0] for k in held})}: {len(late)} late steps of {held}')


for _name, _kind in PEER_KINDS.items():
    for _role in CASES[_name][2]:
        _c = type(f'TestLive{_role.capitalize()}Peer{_name[5:].capitalize()}', (PeerLiveCase,),
                  {'KEYS': CASES[_name][0], 'LINE_S': 0.0, 'ROLE': '' if _role == 'admin' else _role,
                   '__module__': __name__, 'CASES': (_name,), 'KIND': _kind,
                   f'test_live_{_name}': (lambda self, c=_name: self.check_peer_hint(c)) if _name in PEER_HINT_SETUP
                   else (lambda self, c=_name: self.check_peer(c))})
        globals()[_c.__name__] = _c
del _c


# ---------------------------------------------------------------------------------------------- 1-Wire page
class TestOneWirePage(LiveCase):
    """ KOORDINATION 31.12. (GCV-24/25 check): the station's fake w1 bus (seed.seed_onewire_fake: good, 85 degC,
        gone, EIO) - the 1-Wire settings page shows the good value and a state for every faulty sensor, the remote
        page the same (notes of onewire.sensors) """
    KEYS = ('settings:1-Wire',)
    ENV_EXTRA = {'GC_ONEWIRE_FAKE': '1'}
    CASES = ()

    def test_onewire_page_states(self):
        from gui_compare import seed
        key = 'settings:1-Wire'
        self._hold([key])
        try:
            time.sleep(3)
            local, remote = self._ask(f'do:take:{key}')
        finally:
            self._ask('do:release')
        rows = _rows(local, key)
        diffs = tv.value_diffs(key, local, remote)
        print(f'GC1W page local: {sorted(rows.items())}', file=sys.stderr)
        print(f'GC1W page remote differs: {diffs}', file=sys.stderr)
        problems = [f'remote: {t[:300]}' for _p, t in diffs]
        tree = [v for v in rows.values() if isinstance(v, list) and v and v[0] == 'tree']
        lines = {r[2][1]: r[2] for r in (tree[0][1].get('rows', []) if tree else []) if len(r[2]) >= 4}
        print(f'GC1W page rows: {lines}', file=sys.stderr)
        good = lines.get(seed.W1_GOOD)
        if not good or not good[2] or good[3] != 'found':     # the temperature is masked as <TEMP> (VOLATILE)
            problems.append(f'good sensor row {good}')
        for dev in (seed.W1_HOT, seed.W1_GONE, seed.W1_CRC):  # no value, a state that says why
            row = lines.get(dev)
            if not row or row[2] or row[3] in ('', 'found'):
                problems.append(f'faulty sensor {dev} row {row}')
        self.assertEqual([], problems, '1-Wire page with faulty sensors (local / remote)')


# ---------------------------------------------------------------------------------------------- GPIO (Pi only)
GPIO_OUT = os.environ.get('POPT_FUNK_GC_GPIO_OUT', '')
GPIO_PIN = GPIO_OUT if GPIO_OUT.isdigit() else os.environ.get('POPT_FUNK_GC_GPIO_PIN', '17')
CASES['gpio'] = (('side:1.gpio', 'pane:gpio_status', 'settings:GPIO', 'window:remote_gpio'),
                 (('live_gpio_on', 'local'), ('live_gpio_off', 'local')) * 3 if GPIO_OUT.isdigit()
                 else (('live_gpio_read', 'local'),), ROLES)
LIVE_DEADLINE.update({'settings:GPIO': 10.0, 'window:remote_gpio': 10.0})


def pinctrl(*args) -> str:
    import subprocess
    try:
        return subprocess.run(['pinctrl', *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError) as ex:
        return f'pinctrl failed: {ex!r}'


def onewire_pins() -> set:
    """ the 1-Wire pin(s) of this Pi from /boot/firmware/config.txt (read only): dtoverlay=w1-gpio[,gpiopin=N],
        without gpiopin GPIO4; none without the overlay """
    import re
    out = set()
    for path in ('/boot/firmware/config.txt', '/boot/config.txt'):
        try:
            with open(path, encoding='utf-8', errors='replace') as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.split('#', 1)[0].strip()
            if re.match(r'^dtoverlay\s*=\s*w1-gpio', line):
                m = re.search(r'gpiopin\s*=\s*(\d+)', line)
                out.add(int(m.group(1)) if m else 4)
        break
    return out


def _pull(line: str) -> str:
    return pin_state(line)[1] or 'pn'


def pin_state(line: str) -> tuple:
    """ (function, pull, level) of one 'pinctrl get' line - '17: op -- pd | lo // GPIO17 = output',
        '17: ip    pn | hi // ...'; the drive field (dh / dl / --) is not kept: it follows the level of an output.
        ('', '', '') when the line cannot be read """
    import re
    m = re.match(r'^\s*\d+:\s*(\S+)\s+(?:(?:d[hl]|--)\s+)?(p[udn])?\s*\|\s*(hi|lo)\b', str(line or ''))
    return (m.group(1), m.group(2) or '', m.group(3)) if m else ('', '', '')


def pin_restore(pin: str, before: str) -> list:
    """ KOORDINATION 31.12. (Pi 2: GPIO17 'op -- pd | lo' before, 'ip pn | lo' after): the pin back to exactly the
        state read before - function, pull and, for an output, its level; then read back. -> the differences
        (empty: restored) """
    func, pull, level = pin_state(before)
    if not func:
        return [f'state before not readable: {before!r}']
    args = [func] + ([pull] if pull else [])
    if func == 'op':
        args.append('dh' if level == 'hi' else 'dl')
    pinctrl('set', pin, *args)
    after = pinctrl('get', pin)
    want, got = pin_state(before), pin_state(after)
    if func != 'op':                # an input's level is the line's, not ours
        want, got = want[:2], got[:2]
    return [] if want == got else [f'pin {pin} not back: before {before!r}, after {after!r} (set {args})']


GPIO_RESTORE = os.environ.get('POPT_FUNK_GC_GPIO_RESTORE', '')     # '<pin>.<func>.<pull>.<level>', e.g. 17.op.pd.lo


GPIO_READ = os.environ.get('POPT_FUNK_GC_GPIO_READ', '')     # pins, '.' between: only read (pinctrl get)


@unittest.skipUnless(GPIO_READ and __import__('shutil').which('pinctrl'), 'POPT_FUNK_GC_GPIO_READ not set')
class TestGpioReadA(unittest.TestCase):
    """ TESTWACHE R83: the pins' states before / after the other tests of a run (TestGpioReadZ), read only """
    def test_read(self):
        for pin in GPIO_READ.split('.'):
            if pin.isdigit():
                print(f'GCLG read {type(self).__name__[-1]} {time.strftime("%H:%M:%S")}: {pinctrl("get", pin)!r}',
                      file=sys.stderr)


class TestGpioReadZ(TestGpioReadA):
    pass


@unittest.skipUnless(GPIO_RESTORE and __import__('shutil').which('pinctrl'), 'POPT_FUNK_GC_GPIO_RESTORE not set')
class TestGpioRestore(unittest.TestCase):
    """ TESTWACHE R83: one pin back to a state read before (coordination's release only): GCLG lines """
    def test_restore(self):
        pin, func, pull, level = GPIO_RESTORE.split('.')
        self.assertTrue(pin.isdigit() and int(pin) not in onewire_pins(), f'pin {pin}: not used (1-Wire)')
        before = f'{pin}: {func} {"-- " if func == "op" else ""}{pull} | {level} // wanted'
        now = pinctrl('get', pin)
        print(f'GCLG restore {time.strftime("%H:%M:%S")} pin {pin} now {now!r}, wanted {before!r}', file=sys.stderr)
        problems = pin_restore(pin, before)
        print(f'GCLG restore {time.strftime("%H:%M:%S")} pin {pin} after {pinctrl("get", pin)!r} {problems}',
              file=sys.stderr)
        self.assertEqual([], problems)


@unittest.skipUnless(__import__('shutil').which('pinctrl'), 'GPIO case: a Raspberry Pi with pinctrl (SUITE_PI=pi2)')
class TestLiveGpio(LiveCase):
    """ side frame page GPIO and the pane 'GPIO status' with one pin of gpio_cfg (seed.seed_gpio): without
        POPT_FUNK_GC_GPIO_OUT the pin is an input and only read (nothing switched); with it (the coordination's
        release, Pi 2 LEDs) the output goes on and off. Every run ends with the pin off and an input again with
        its pull as before (tearDownClass, also after a failure), read back: GCLG lines """
    KEYS = CASES['gpio'][0]
    ROLE = os.environ.get('POPT_FUNK_GC_ROLE', '')
    CASES = ('gpio',)
    # GCV-29 (head >= f4a3a1f0f): the GPIO page follows gpio.live - a switched pin must show on it (admin)
    MUST_MOVE = frozenset({'settings:GPIO'}) if GPIO_OUT.isdigit() and not ROLE else frozenset()

    @classmethod
    def setUpClass(cls):
        w1 = onewire_pins()
        print(f'GCLG 1-Wire pin(s) of this Pi: {sorted(w1)}', file=sys.stderr)
        if int(GPIO_PIN) in w1:         # KOORDINATION 31.12.: the 1-Wire pin stays untouched - hard stop
            raise RuntimeError(f'GPIO{GPIO_PIN} is the 1-Wire pin of this Pi: not used, test stopped')
        cls.pin_before = pinctrl('get', GPIO_PIN)
        print(f'GCLG pin {GPIO_PIN} before: {cls.pin_before!r} (switch: {GPIO_OUT.isdigit()})', file=sys.stderr)
        cls.ENV_EXTRA = {'GC_SEED_GPIO': '1', 'GC_GPIO_PIN': GPIO_PIN, 'GC_GPIO_IN': '' if GPIO_OUT.isdigit() else '1'}
        try:
            super().setUpClass()
        except BaseException:
            cls._gpio_back()
            raise

    @classmethod
    def _gpio_back(cls) -> list:
        # TESTWACHE R83 (pi1 31.12. 07:38): the read-only run set the pin up as an input too (op lo -> ip) - the
        # state before comes back in every run, not only after switching
        problems = pin_restore(GPIO_PIN, getattr(cls, 'pin_before', ''))
        print(f'GCLG pin {GPIO_PIN} after: {pinctrl("get", GPIO_PIN)!r} (before {getattr(cls, "pin_before", "")!r})'
              f'{"; " + "; ".join(problems) if problems else ""}', file=sys.stderr)
        return problems

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            problems = cls._gpio_back()
        if problems:            # red: the pin is not in the state it had before the test
            raise AssertionError(f'GPIO{GPIO_PIN} not restored: {problems}')

    def _after_trigger(self, trigger):
        time.sleep(0.3)
        print(f'GCLG {trigger} {time.strftime("%H:%M:%S")}: {pinctrl("get", GPIO_PIN)!r}', file=sys.stderr)

    def test_live_gpio(self):
        try:
            self.check_live('gpio')
        finally:
            if GPIO_OUT.isdigit():
                self._ask('do:live_gpio_off@local')

    def test_gcv29_sensors(self):
        """ GCV-29: the sensor choice of the remote GPIO frame shows the station's sensors, not 'no sensors' """
        if self._role() != 'admin':
            self.skipTest('gpio.remote_sensors: admin only')
        self.assertEqual([], gcv29_sensor_problems(self, 'settings:GPIO'))


def gcv29_sensor_problems(case, key) -> list:
    case._hold([key])
    try:
        time.sleep(3)
        local, remote = case._ask(f'do:take:{key}')
    finally:
        case._ask('do:release')
    lrows, rrows = _rows(local, key), _rows(remote, key)
    paths = sorted(p for p in set(lrows) | set(rrows) if 'remotegpioframe' in p and 'combobox' in p)
    case._note(f'GCLS gcv29 {key} {case._role()}: ' + '; '.join(f'{p}: local {lrows.get(p)} / remote {rrows.get(p)}'
                                                                 for p in paths))
    out = [f'{p}: remote {rrows.get(p)} (local {lrows.get(p)})' for p in paths
           if 'no sensors' in str(rrows.get(p)) and 'no sensors' not in str(lrows.get(p))]
    return out + ([] if paths else ['no sensor choice found in the remote GPIO frame'])


# ---------------------------------------------------------------------------------------------- GCV-29 live views
# TESTWACHE R83 (KOORDINATION 31.12., head >= f4a3a1f0f): the GPIO page and the 1-Wire page follow the snapshot
# gpio.live (1 s, admin, also from the network) - locally and remotely with the same values. operator / viewer:
# gpio.live is admin only - the remote page must say so (a hint), a silent old value is red.
CASES['gpio_view'] = (('settings:GPIO',),
                      (('live_gpio_on', 'local'), ('live_gpio_off', 'local')) if GPIO_OUT.isdigit()
                      else (('live_gpio_read', 'local'),), ROLES)
CASES['onewire_view'] = (('settings:1-Wire',),
                         (('live_w1_value', 'local'), ('live_w1_gone', 'local'), ('live_w1_back', 'local')), ROLES)
# 1-Wire: the sensor manager reads every seed.W1_LOOP_S (5 s, its floor) + snapshot 1 s + page tick 1 s + buffer
LIVE_DEADLINE.update({'settings:1-Wire': 15.0})
W1_WATCH_S = float(os.environ.get('POPT_FUNK_GC_W1_WATCH', '90'))     # real bus: watched this long
W1_LAG_S = 10.0                    # real bus: a local reading not remote after this long is red


# (case, role) -> a known red role case until its fix (GCLK, skipped); only shrinks
KNOWN_VIEW = {}    # GCV-41 withdrawn (31.12.): the operator's remote 1-Wire page is covered ('Visible to admin only')
# GCV-45 (coordination 31.12., B, DEV-GUI-2): after 'not saved - the core's values were not loaded' the settings
# window still praises the save (lob_gen, _save_btn True); test_w1_save_refused skips with GCLK until its fix
KNOWN_SAVE = {'operator': 'GCV-45: praise after "not saved" (settings window, remote save of an unread page)'}


class ViewCase(LiveCase):
    """ one live view case for a role: admin must follow; operator / viewer follow or show a hint """
    def check_view(self, name):
        if self._role() == 'admin':
            self.check_live(name)
            return
        failed, n0 = None, len(type(self).live)
        try:
            self.check_live(name)
        except AssertionError as ex:
            failed = ex
        followed = [x for x in type(self).live[n0:] if x.startswith(f'GCL {name} ')]
        keys = CASES[name][0]
        time.sleep(3)               # the release closes the windows first (a take at once: 'bad window path name')
        self._hold(keys)
        try:
            time.sleep(4)
            takes = {k: self._ask(f'do:take:{k}') for k in keys}
        finally:
            self._ask('do:release')
        red = []
        for k, (local, remote) in takes.items():
            hints, empty = role_hint(local, remote, k)
            diffs = tv.value_diffs(k, local, remote)
            self._note(f'GCLR {name} {k} {self._role()}: followed {len(followed)} steps, failed {failed is not None}, '
                       f'hint {hints[:3]}, empty tables {empty}, {len(diffs)} differ: '
                       f'{[t[:240] for _p, t in diffs[:4]]}; remote {len(_rows(remote, k))} paths '
                       f'{[(p, str(v)[:160]) for p, v in sorted(_rows(remote, k).items())[:6]]}, title '
                       f'{remote.get("title", "")!r}, errors {str(remote.get("errors"))[:300]}')
            if not _rows(remote, k) and not remote.get('errors') and _rows(local, k):
                # the settings window of the role has no such page (viewer: no 1-Wire / GPIO tab) - nothing shown,
                # nothing old: a report
                self._note(f'GCLR {name} {k} {self._role()}: page not offered to the role remotely (0 paths)')
                continue
            if (failed is not None or not followed) and not hints:
                red.append(k)
        known = KNOWN_VIEW.get((name, self._role()))
        if known and red:
            self._note(f'GCLK {name} {self._role()}: known {known}: {red}')
            self.skipTest(f'known {known.split(":")[0]} ({self._role()}): {red}')
        if known:
            self._note(f'GCLK {name} {self._role()}: follows or hints now - {known.split(":")[0]} fixed? remove it from '
                       f'KNOWN_VIEW')
        if red:
            raise AssertionError(f'{name} ({self._role()}): remote does not follow and shows no hint {red}'
                                 + (f': {failed}' if failed else ''))


def _view_cls(name, role, base, attrs):
    cls = type(f'TestLive{role.capitalize()}{attrs.pop("_suffix")}', (base,),
               dict(attrs, KEYS=CASES[name][0], LINE_S=0.0, ROLE='' if role == 'admin' else role,
                    __module__=__name__, CASES=(name,), MUST_MOVE=frozenset(CASES[name][0])))
    setattr(cls, f'test_live_{name}', lambda self, c=name: self.check_view(c))
    return cls


class OneWireView(ViewCase):
    ENV_EXTRA = {'GC_ONEWIRE_FAKE': '1', 'GC_ONEWIRE_CFG': 'fake', 'GC_TEMP_RAW': '1'}

    def _detail(self, key, paths, now, src_i) -> str:
        return f'; local {_w1_values([_rows(now[0], key).get(p) for p in paths])}, remote ' \
               f'{_w1_values([_rows(now[1], key).get(p) for p in paths])}'


@unittest.skipUnless(__import__('shutil').which('pinctrl'), 'GPIO view: a Raspberry Pi with pinctrl (SUITE_PI=pi2)')
class GpioView(ViewCase, TestLiveGpio):
    """ the pin as TestLiveGpio (read / restored the same way: its setUpClass / tearDownClass), only the GPIO page;
        one on / off """
    test_live_gpio = None           # not the switching case of TestLiveGpio again
    test_gcv29_sensors = None

    def check_view(self, name):
        try:
            super().check_view(name)
        finally:
            if GPIO_OUT.isdigit():
                self._ask('do:live_gpio_off@local')


for _role in ROLES:
    _c = _view_cls('onewire_view', _role, OneWireView, {'_suffix': 'OneWire'})
    globals()[_c.__name__] = _c
    _c = _view_cls('gpio_view', _role, GpioView, {'_suffix': 'GpioView'})
    if not GPIO_OUT.isdigit():
        _c.MUST_MOVE = frozenset()          # nothing switched: the page has nothing to follow
    globals()[_c.__name__] = _c
del _c


class OneWireSave(OneWireView):
    """ GCV-41 (coordination 31.12.): operator / viewer - the remote 1-Wire page, another field changed (a sensor taken
        off the list) and Save: the refusal must show (a dialog or a monitor line), the core keeps its read interval
        (seed.W1_LOOP_S) and its sensors; GCLW lines: what the remote page showed, the core before / after """
    def test_w1_save_refused(self):
        from gui_compare import seed
        role = self._role()
        before = self._ask('do:live_w1_cfg@local')[0].get('data', {})
        _local, remote = self._ask('do:live_w1_save@remote', budget=90.0)
        data = remote.get('data', {})
        time.sleep(2)
        after = self._ask('do:live_w1_cfg@local')[0].get('data', {})
        from gui_compare import values
        lines = values.read_writes(os.path.join(self.pair.out, 'writes.log'), float(data.get('at') or 0) - 0.05)
        self._note(f'GCLW w1_save {role}: remote {data}')
        self._note(f'GCLW w1_save {role}: core before {before}, after {after}; core writes {lines}')
        problems = []
        if data.get('error'):
            self._note(f'GCLW w1_save {role}: no save possible ({data["error"]}) - nothing to refuse')
        else:
            if not data.get('seen'):
                problems.append('save refused silently: no dialog, no monitor line')
        if after.get('loop_timer') != seed.W1_LOOP_S or after.get('sensors') != before.get('sensors'):
            problems.append(f'core changed: before {before}, after {after} (class A)')
        self.assertEqual([], problems, f'1-Wire page remote save ({role})')
        seen = list(data.get('seen') or [])
        refused = [i for i, x in enumerate(seen) if 'not saved' in x]
        praise = [x for x in seen[refused[0] + 1:] if 'not saved' not in x] if refused else []
        known = KNOWN_SAVE.get(role)
        if known and praise:
            self._note(f'GCLK w1_save {role}: known {known}: {praise}')
            self.skipTest(f'known {known.split(":")[0]} ({role})')
        if known:
            self._note(f'GCLK w1_save {role}: no praise after "not saved" now - {known.split(":")[0]} fixed? remove it '
                       f'from KNOWN_SAVE')
        self.assertEqual([], praise, f'no praise after "not saved" ({role})')


for _role in ('operator', 'viewer'):
    _c = type(f'TestW1Save{_role.capitalize()}', (OneWireSave,),
              {'KEYS': ('settings:1-Wire',), 'LINE_S': 0.0, 'ROLE': _role, '__module__': __name__, 'CASES': ()})
    globals()[_c.__name__] = _c
del _c


def _w1_real():
    from gui_compare import seed
    return seed.w1_real_devices()


@unittest.skipUnless(_w1_real(), '1-Wire real bus: a Pi with sensors on /sys/bus/w1 (SUITE_PI=pi1)')
class TestLiveOneWireReal(LiveCase):
    """ Pi 1, read only: the real sensors in the test station's 1wire_cfg (seed.seed_onewire_cfg); the 1-Wire page
        held on both sides for W1_WATCH_S - every local reading must show remotely within W1_LAG_S (same value);
        GC1R lines: the changes seen and the remote lag """
    KEYS = ('settings:1-Wire',)
    ROLE = os.environ.get('POPT_FUNK_GC_ROLE', '')
    ENV_EXTRA = {'GC_ONEWIRE_CFG': 'real', 'GC_TEMP_RAW': '1'}
    CASES = ()

    def test_live_onewire_real(self):
        key = 'settings:1-Wire'
        devs = _w1_real()
        self._note(f'GC1R sensors on the bus: {[d[-4:] for d in devs]}')
        self._hold([key])
        problems, changes, lags, open_since, last_local, polls = [], 0, [], None, None, 0
        try:
            time.sleep(8.0)             # first round of the sensor manager (5 sensors ~ 5 s) + snapshot + tick
            end = time.time() + W1_WATCH_S
            while time.time() < end:
                local, remote = self._ask(f'do:take:{key}')
                polls += 1
                lrows, rrows = _rows(local, key), _rows(remote, key)
                tree = sorted(p for p, v in lrows.items() if isinstance(v, list) and v and v[0] == 'tree')
                lt = [lrows.get(p) for p in tree]
                rt = [rrows.get(p) for p in tree]
                now = time.time()
                if last_local is not None and lt != last_local:
                    changes += 1
                    self._note(f'GC1R local change {time.strftime("%H:%M:%S")}: {_w1_values(lt)}')
                last_local = lt
                if lt != rt:
                    open_since = open_since or now
                    if now - open_since > W1_LAG_S * FORM_FACTOR.get(tv.FORM, 1.0):
                        problems.append(f'remote behind > {W1_LAG_S} s at {time.strftime("%H:%M:%S")}: local '
                                        f'{_w1_values(lt)} / remote {_w1_values(rt)}')
                        open_since = None
                elif open_since:
                    lags.append(round(now - open_since, 1))
                    open_since = None
                time.sleep(POLL_S)
            final = _w1_values(lt)
        finally:
            self._ask('do:release')
        self._note(f'GC1R {self._role()} {W1_WATCH_S} s, {polls} takes: {changes} local changes, remote lags {lags}, '
                   f'last {final}')
        if not final or not any(v[2] for v in final):
            problems.append(f'no reading on the page: {final}')
        self.assertEqual([], problems[:5], f'1-Wire real bus live ({self._role()})')


def _w1_values(trees) -> list:
    """ (sensor id end, var, value, state) of the 1-Wire page's tree(s) """
    out = []
    for t in trees or ():
        for r in ((t or [None, {}])[1] or {}).get('rows', []):
            v = r[2] if len(r) > 2 else []
            if len(v) >= 4:
                out.append((str(v[1])[-4:], v[0], v[2], v[3]))
    return out


if __name__ == '__main__':
    unittest.main()
