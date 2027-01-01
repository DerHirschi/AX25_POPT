"""
PRIO 176 (A), KOORDINATION>TESTWACHE-126: every query of core/ui_port/queries.QUERIES over each GUI way, once in
the local GUI and once in the real remote GUI - the converse fault sat in the way (core_query_then gave the job id,
not the answer). Ways (gui/guiMain/ui_access): 'query' (core_query_why, blocking, the remote GUI's short-time
cache included), 'then' (core_query_try, done(ok, error, value)), 'async' (core_query_async). Large answers come
in parts by themselves (fern_gui.md 5.3).

The catalog (names, role, slow, local_only, arguments) comes from process A, which has every area module loaded;
process B asks with what it knows itself - like the remote GUI. Arguments: the defaults, required ones from ARGS
(register gui_compare/iface_args.py; a SKIP entry is left out and listed).
One record per (name, way): ok, error (masked), type, keys / length, value (masked text, cut).
"""
import json
import os
import time

from gui_compare import snap

WAIT_S = float(os.environ.get('GC_IFACE_WAIT_S', '20'))
VALUE_MAX = 400
WAYS = ('query', 'then', 'async')
# snapshot names whose first answer of a fresh core can still be empty (GUI-2-284): asked once on both sides before
# the hunt, not recorded, then WARM_S of rest - so 'local None / remote dict' is no matter of who asked first
WARMUP = ('schema.circuits', 'routing.status', 'station.snapshot', 'routing.snapshot')
WARM_S = 1.5
ARGS = {'call': 'MD2AAA', 'port_id': 0, 'ch_id': 1, 'name': 'md2nod', 'calls': ['MD2AAA', 'MD2BBB'], 'text': 'MD',
        'port': 0, 'token': 'gc-none', 'pin': 4, 'limit': 10, 'rule_id': 'gc1', 'own': 'MD5ABC', 'box': 'MD5ABC',
        'dest': 'MD2AAA', 'kind': 'all', 'id': 1, 'nr': 0, 'days': 1, 'since': 0.0, 'index': 0, 'peer': 'MD2AAA',
        'uid': 'gc-none', 'area': 'gui', 'mode': 'all', 'level': 'info', 'loc': 'JO40AA', 'path': '', 'address': '',
        'provider': '', 'range_key': 'day', 'wizard': 'station', 'parts': [], 'sizes': [], 'packs': []}


def catalog() -> dict:
    """ process A: {name: {role, slow, local_only, kind, args: {arg: default | '<required>'}}} """
    from core.ui_port.queries import QUERIES
    out = {}
    for name, q in sorted(QUERIES.items()):
        args = {}
        for arg, spec in q.args.items():
            args[arg] = spec[1] if isinstance(spec, tuple) and len(spec) > 1 else '<required>'
        out[name] = {'role': q.role, 'slow': q.slow, 'local_only': q.local_only, 'kind': q.kind,
                     'args': {k: v if isinstance(v, (int, float, str, bool, list, type(None))) else repr(v)
                              for k, v in args.items()}}
    return out


def args_of(entry: dict, name: str = ''):
    """ the arguments to send, or None (SKIP or no test value). With a name the register (iface_args.QUERY_ARGS)
    decides; a name not in it falls back to the arguments' defaults and ARGS and is reported as unregistered """
    from gui_compare.iface_args import QUERY_ARGS
    reg = QUERY_ARGS.get(name) if name else None
    if isinstance(reg, tuple):
        return None
    if isinstance(reg, dict):
        return dict(reg)
    got = {}
    for arg, default in entry['args'].items():
        if default == '<required>':
            if arg not in ARGS:
                return None
            got[arg] = ARGS[arg]
    return got


def wire_form(value):
    """ the answer as the wire gives it (JSON): a frozen local snapshot (mappingproxy, tuple) compares equal to the
    remote one (dict, list); keys as text """
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {str(k): wire_form(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [wire_form(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((wire_form(v) for v in value), key=repr)
    return value


def record(ok, error, value) -> dict:
    value = wire_form(value) if ok else value
    text = json.dumps(value, sort_keys=True, default=repr) if ok else ''
    rec = {'ok': bool(ok), 'error': snap.mask(str(error or ''))[:300], 'type': type(value).__name__ if ok else ''}
    if ok and isinstance(value, dict):
        rec['keys'] = sorted(map(str, value))
    elif ok and isinstance(value, (list, tuple)):
        rec['len'] = len(value)
    rec['value'] = snap.mask(text)[:VALUE_MAX]
    return rec


# counter check of the role hunt (KOORDINATION>TESTWACHE-199): GC_IFACE_CUT_AFTER=<n> cuts the remote side's
# connection after n records for good (every request of the net client then raises Lost, as a dead link does);
# the role tests must turn red then ('lost'), not count the rest as refused
CUT_AFTER = int(os.environ.get('GC_IFACE_CUT_AFTER') or '0')
_CUT = []


def _cut_check(side: str, records: int):
    if side != 'remote' or not CUT_AFTER or _CUT or records < CUT_AFTER:
        return
    from core.ui_port.net import client

    def dead(*_a, **_k):
        raise client.Lost(client.NO_CONNECTION)
    client._Conn.request = dead
    _CUT.append(records)
    print(f'GC176 cut: remote connection cut after {records} records (GC_IFACE_CUT_AFTER)', flush=True)


class IfaceDrive:
    """ in the Tk thread of a main window: every (name, way) after the other; <out>/<side>/iface.json at the end """

    def __init__(self, gui, side, out, cat: dict, done):
        self.gui, self.side, self.out, self.done = gui, side, out, done
        self.root = gui.main_win
        part, parts = (int(x) for x in (os.environ.get('GC_IFACE_PART') or '1-1').split('-'))
        cat = {n: e for i, (n, e) in enumerate(sorted(cat.items())) if i % parts == part - 1}   # blocks <= 5 min
        ways = [w for w in (os.environ.get('GC_IFACE_WAYS') or ','.join(WAYS)).split(',') if w in WAYS]
        self.todo = [(n, w) for n in sorted(cat) for w in ways if args_of(cat[n], n) is not None]
        self.todo[:0] = [(n, 'warm') for n in WARMUP if n in cat and args_of(cat[n], n) is not None]
        self.cat = cat
        self.got = {'skipped': sorted(n for n in cat if args_of(cat[n], n) is None)}

    def start(self):
        self.root.after(4000, self._next)

    def _write(self):
        os.makedirs(os.path.join(self.out, self.side), exist_ok=True)
        with open(os.path.join(self.out, self.side, 'iface.json'), 'w', encoding='utf-8') as fh:
            json.dump(self.got, fh, indent=0)

    def _next(self):
        if not self.todo:
            self._write()
            self.done()
            return
        _cut_check(self.side, len(self.got) - 1)
        name, way = self.todo.pop(0)
        args = args_of(self.cat[name], name)
        from gui.guiMain import ui_access
        if way == 'warm':
            try:
                ui_access.core_query_try(self.gui, name, lambda *_a: None, **args)
            except Exception:       # noqa: BLE001 - only a warm-up
                pass
            last = not self.todo or self.todo[0][1] != 'warm'
            self.root.after(int(WARM_S * 1000) if last else 50, self._next)
            return
        box = []
        t0 = time.monotonic()

        def done(ok, error, value):
            if not box:
                box.append(record(ok, error, value))
        try:
            if way == 'query':
                value, why = ui_access.core_query_why(self.gui, name, **args)
                done(value is not None or not why, why, value)
            elif way == 'then':
                job, why = ui_access.core_query_try(self.gui, name, done, **args)
                if not job:
                    done(False, f'not sent: {why}', None)
            else:
                if not ui_access.core_query_async(self.gui, name, done, **args):
                    done(False, 'not sent', None)
        except Exception as ex:     # noqa: BLE001 - recorded, the hunt goes on
            done(False, f'raised {type(ex).__name__}: {ex}', None)
        self._wait(name, way, box, t0)

    def _wait(self, name, way, box, t0):
        if box or time.monotonic() - t0 > WAIT_S:
            rec = box[0] if box else {'ok': False, 'error': f'no answer within {WAIT_S:.0f} s', 'type': ''}
            rec['s'] = round(time.monotonic() - t0, 2)
            self.got[f'{name} {way}'] = rec
            self.root.after(10, self._next)
            return
        self.root.after(50, lambda: self._wait(name, way, box, t0))


def compare(cat: dict, local: dict, remote: dict, has_standing: bool = False) -> dict:
    """ {'name way': (verdict, detail)}: same | shape (type and keys equal, value differs) | refused (local_only
    refused remotely, as it must) | masked (a listed wanted mask, masks.py) | leak (a listed mask shows the plain
    value) | diff | error (both failed) """
    out = {}
    for key, a in local.items():
        if key == 'skipped':
            continue
        b = remote.get(key, {'ok': False, 'error': 'no record', 'type': ''})
        name = key.split(' ')[0]
        lo = cat.get(name, {}).get('local_only')
        from gui_compare import masks
        mask = masks.query_verdict(name, a, b, has_standing)
        remote_masked = '***' in b.get('value', '') and '***' not in a.get('value', '')
        if mask == 'leak':
            verdict = 'leak'
        elif mask == 'masked' and (remote_masked or not b['ok'] or a == dict(b, s=a.get('s'))):
            verdict = 'masked'
        elif remote_masked:
            verdict = 'diff'            # a mask outside the list (masks.QUERY_MASKS) is a difference
        elif a['ok'] and b['ok']:
            if a == dict(b, s=a.get('s')) or (a.get('value') == b.get('value') and a.get('type') == b.get('type')):
                verdict = 'same'
            elif a.get('type') == b.get('type') and a.get('keys') == b.get('keys'):
                verdict = 'shape'
            else:
                verdict = 'diff'
        elif not a['ok'] and not b['ok']:
            verdict = 'error'
        elif a['ok'] and not b['ok'] and lo:
            verdict = 'refused'
        else:
            verdict = 'diff'
        out[key] = (verdict, f"local {a.get('type') or a.get('error')} {a.get('keys', a.get('len', ''))} / remote "
                             f"{b.get('type') or b.get('error')} {b.get('keys', b.get('len', ''))} "
                             f"[{a.get('value', '')[:120]} | {b.get('value', '')[:120]}]")
    return out
