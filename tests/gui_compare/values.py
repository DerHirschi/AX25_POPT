"""
PRIO 176 value comparison (KOORDINATION, user 30.12.): the seed "every field off its default" (GC_SEED=values).

The test core (station.py) starts with a config in which every field of the seeded sections differs from its factory
value, built from the factory functions (POPT_CFG._default_cfg_tab, getNew_*), not field by field by hand - a new
field comes along by itself:

    bool            turned over
    int / float     moved inside its limits: the (default, low, high) or (low, high) tables of the imported cfg.* and
                    core.* modules (CHECK_LIMITS, FLAP_DAMP_LIMITS, PARAM_LIMITS, ...), matched by field name (a
                    3-tuple table only where its default is the factory value); without a table +STEP_FREE
    str             a text field (TEXT_KEYS in its name) gets 'gcv <name>'; other strings stay (modes, calls,
                    addresses: their values are checked lists)
    list / dict     an empty one stays (no item schema to build from); filled ones are walked

Not seeded (SKIP_KEYS: by name, SKIP_SECTIONS: whole sections) - each with its reason, printed by the test
(GCV-SKIP lines). After the core has taken the config, effective() reads it back: a field the normalizer set back to
its default is reported as GCV-BACK (not seeded in effect, no finding).

Runtime states (seed_runtime): the route check gets ways (suspect, dead, probation) with events, used budget bytes
and flap damping entries over the engine's own objects, once the routing worker runs.
The remote GUI (remote.py) never calls any of this: its computer has the factory config only.
"""
import copy
import os
import re
import sys
import time

STEP_FREE = 3           # an int without a limits table: default + 3
TEXT_KEYS = ('text', 'info', 'comment', 'title', 'descr', 'note', 'sign', 'greet', 'hostname', 'qth', 'motd')

# sections seeded: GC_SEED_SECTIONS (comma list, default 'all' = every section of the factory table outside
# SKIP_SECTIONS)

SKIP_SECTIONS = {
    'stat_cfgs': 'station records: seed.seed_cfg builds the one station (calls, CLI type must stay valid)',
    'port_cfgs': 'port records: the AXIP port of the seed must bind (address, port)',
    'security': 'the gui listener and the test logins depend on it',
    'web': 'opens listeners (ports) - local only',
    'mqtt_cfg': 'connects to a broker',
    'aprs_igate': 'connects to APRS-IS (internet)',
    'aprs_srv': 'opens a listener',
    'bbs_mail_servers': 'opens listeners',
    'db_cfg': 'database backend: another backend would not start',
    'notify': 'sends notifications',
    'ext_process': 'starts programs',
    'gpio_cfg': 'hardware', '1wire_cfg': 'hardware', 'printer_cfg': 'hardware',
    'log_cfg': 'log files of the test', 'sd_mode_cfg': 'write behaviour of the test core',
    'shutdown_cfg': 'end of the test core',
    'gui_main_parm': 'GUI area: each computer its own', 'gui_channel_vars': 'GUI area', 'gui_pacman': 'GUI area',
    'netplan': 'GUI area', 'net_live_edges': 'runtime', 'conn_history': 'runtime',
    'unit_cfg': 'GUI area (units of this computer)',
    'first_setup': 'setup wizard would start',
    'cli_rights': 'migration state', 'glb_rights': 'rights of the test logins', 'right_level_tab': 'rights',
}
_SKIP_NAME = re.compile(
    r'(^|_)(enabled?|active|autostart|auto_start|host|hosts|addr|address|ip|ips|port|ports|port_id|server|servers|url|'
    r'path|dir|folder|file|files|call|calls|node_call|alias|lang|language|pass|password|pw|key|secret|token|user|'
    r'version|rev|params_rev|cli_rights|migrated_from|mode|typ|type|id|variant|listen|hostnet|shell|run_cmd|root|'
    r'backup|backup_on)($|_)', re.I)
SKIP_KEYS_WHY = 'name looks like a switch that starts a service, an address/port, a call, a secret, an enum or a ' \
                'version (_SKIP_NAME) - seeding it would stop the start or connect outward'


def _limit_tables():
    """ {field: [(low, high, default or None)]} from the module level tables of the imported cfg.* / core.* modules """
    out = {}
    for name, mod in list(sys.modules.items()):
        if mod is None or not (name.startswith('cfg.') or name.startswith('core.')):
            continue
        for var, table in list(vars(mod).items()):
            if not var.isupper() or not isinstance(table, dict) or not table:
                continue
            got = {}
            for key, spec in table.items():
                if not isinstance(key, str) or not isinstance(spec, tuple) or len(spec) not in (2, 3) \
                        or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in spec):
                    got = None
                    break
                got[key] = (spec[-2], spec[-1], spec[0] if len(spec) == 3 else None)
            for key, spec in (got or {}).items():
                if spec not in out.setdefault(key, []):
                    out[key].append(spec)
    return out


def _move_num(value, limits):
    """ value moved inside one fitting limit (low, high, default): about a seventh of the span, else +-1; of several
        fitting tables (a name in more than one) the narrowest """
    for low, high, default in sorted(limits, key=lambda t: (t[2] is None, t[1] - t[0])):
        if default is not None and default != value:
            continue
        if not low <= value <= high:
            continue
        step = max(1, (high - low) // 7) if isinstance(value, int) else (high - low) / 7.0
        for new in (value + step, value - step, value + 1, value - 1):
            if low <= new <= high and new != value:
                return type(value)(new) if isinstance(value, int) else round(new, 3)
        return None
    if limits:
        return None            # a table names the field but none fits: leave it (no guess outside its range)
    if isinstance(value, int):
        return value + STEP_FREE
    return round(value + 0.5, 3)


def perturb(value, default, path, limits, skipped, seeded):
    """ the seeded value of one config value (its factory value beside it) """
    name = path.rsplit('.', 1)[-1]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            sub = f'{path}.{key}'
            if isinstance(key, str) and _SKIP_NAME.search(key) and not isinstance(item, (dict, list)):
                skipped[sub] = SKIP_KEYS_WHY
                out[key] = item
                continue
            out[key] = perturb(item, default.get(key) if isinstance(default, dict) else None, sub, limits, skipped,
                               seeded)
        return out
    if isinstance(value, list):
        if not value:
            skipped[path] = 'empty list: no item schema to fill it from'
        return value
    if isinstance(value, bool):
        seeded[path] = (value, not value)
        return not value
    if isinstance(value, (int, float)):
        new = _move_num(value, limits.get(name, []))
        if new is None:
            skipped[path] = f'number without room in its limits {limits.get(name)}'
            return value
        seeded[path] = (value, new)
        return new
    if isinstance(value, str):
        if any(t in name.lower() for t in TEXT_KEYS):
            new = f'gcv {name}'[:20]
            seeded[path] = (value, new)
            return new
        skipped[path] = 'string that is no text field (mode, call, address, choice)'
        return value
    skipped[path] = f'type {type(value).__name__}'
    return value


def seed_values(cfg=None, sections=None) -> dict:
    """ before PoPTCore: every field of the seeded sections off its default; returns {'seeded', 'skipped'} and writes
    it to <GC_OUT>/seed_values.json (the test prints it) """
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    limits = _limit_tables()
    seeded, skipped = {}, {}
    wanted = sections or os.environ.get('GC_SEED_SECTIONS') or 'all'
    wanted = wanted if wanted == 'all' else tuple(wanted.split(','))
    for key in list(cfg._default_cfg_tab):
        if key in SKIP_SECTIONS:
            skipped[key] = SKIP_SECTIONS[key]
            continue
        if wanted != 'all' and key not in wanted:
            continue
        current = copy.deepcopy(cfg.get_CFG_by_key(key))
        new = perturb(current, cfg.get_default_CFG_by_key(key), key, limits, skipped, seeded)
        setter = getattr(cfg, f'set_{key}_cfg', None) if key == 'routing' else None
        if setter is not None:
            setter(new)
        else:
            cfg.set_CFG_by_key(key, new)
    cfg.save_MAIN_CFG_to_file()
    _write({'seeded': {p: list(v) for p, v in seeded.items()}, 'skipped': skipped})
    return {'seeded': seeded, 'skipped': skipped}


def _get(cfg, path):
    parts = path.split('.')
    value = cfg.get_CFG_by_key(parts[0])
    for part in parts[1:]:
        if not isinstance(value, dict) or part not in value:
            return '<gone>'
        value = value[part]
    return value


def effective(cfg=None) -> dict:
    """ after the core started: {path: value} of the seeded fields that are back at their default (GCV-BACK) """
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    with _LOCK:
        data = _read()
        back = {}
        for path, (default, new) in data.get('seeded', {}).items():
            got = _get(cfg, path)
            if got != new:
                back[path] = [default, new, got]
        data['back'] = back
        _write_now(__import__('json'), data)
    return back


def _out():
    return os.path.join(os.environ.get('GC_OUT', '.'), 'seed_values.json')


_LOCK = __import__('threading').Lock()


def _write(data):
    import json
    with _LOCK:
        _write_now(json, data)


def _write_now(json, data):
    with open(_out() + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=1, default=str)
    os.replace(_out() + '.tmp', _out())


def _read() -> dict:
    import json
    try:
        with open(_out(), encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


# ---- runtime states (after the start) -------------------------------------------------------------------------
# forms (KOORDINATION 30.12.): every window in three - 'klein' (a few ways), 'x1' (the live counts: 23 ways on the
# live station, GCV-1), 'x10' (blown up as P147). Each way with the full event history (route_check.MAX_EVENTS).
FORMS = ('klein', 'x1', 'x10')
FORM_WAYS = {'klein': 3, 'x1': 24, 'x10': 240}
FORM_FACTOR = {'klein': 0, 'x1': 1, 'x10': 10}      # tw_bloat_p147 factor of MH and UserDB (0: seed.seed_mh)
_STATES = ('suspect', 'dead', 'probation')


def form() -> str:
    got = os.environ.get('GC_FORM') or 'klein'
    if got not in FORMS:
        raise ValueError(f'GC_FORM {got!r}: one of {FORMS}')
    return got


def check_ways(n: int) -> list:
    from tw_bloat_p147 import call
    return [(call(2 * i, ssid=False), call(2 * (i % 8) + 1, ssid=False), _STATES[i % 3]) for i in range(n)]

def _engine(core):
    get = getattr(core, 'get_routing_engine', None)
    return get() if callable(get) else None


def seed_runtime(core, after, n=0):
    """ the route check with ways, budget bytes and flap entries (only where the engine has them; a failure is noted
    in seed_values.json 'runtime', never fatal). after: the Tk after of the main window """
    data = _read()
    try:
        eng = _engine(core)
        check = getattr(eng, 'check', None)
        if check is None:
            if n < 50:
                after(200, lambda: seed_runtime(core, after, n + 1))
                return
            data['runtime'] = 'no routing engine with a route check'
            _write(data)
            return
        import threading
        threading.Thread(target=_fill_check, args=(eng, check), daemon=True, name='gcv-seed').start()
        return
    except Exception as ex:          # noqa: BLE001 - noted, the comparison goes on
        data['runtime'] = f'route check not seeded: {ex!r}'
    _write(data)


def _fill_check(eng, check):
    """ in a thread of its own: the engine's lock never waits in the Tk thread """
    try:
        from core.routing import route_check as rc
        now = time.time()
        done = []
        with eng.db.lock:
            for dest, nbr, state in check_ways(FORM_WAYS[form()]):
                pair = rc.PairState(dest, nbr)
                pair.state = getattr(rc, state.upper())
                pair.since = pair.last = pair.last_check = now - 600
                for k in range(rc.MAX_EVENTS):
                    pair.events.append((now - 600 + k, k % 4 == 0, 'auto',
                                        f'NRR {dest} via {nbr}: no answer within 120 s (gcv {state} {k})'))
                if state == 'dead':
                    pair.lock = 3600
                if state == 'probation':
                    pair.factor, pair.step_since = 4, now - 60
                check.pairs[(dest, nbr)] = pair
                done.append(f'{dest}/{nbr}/{state}')
            check.budget.append((now - 60, 1234))
            check.manual_budget.append((now - 60, 321))
            check.sent.update(auto=7, manual=3)
        runtime = f'{form()}: {len(done)} ways, e.g. {done[:3]}'
    except Exception as ex:          # noqa: BLE001 - noted, the comparison goes on
        runtime = f'route check not seeded: {ex!r}'
    with _LOCK:
        data = _read()
        data['runtime'] = runtime
        _write_now(__import__('json'), data)



# ---- writes of the core ("Apply" without a change must write nothing) -------------------------------------------
SAVE_METHODS = ('save_MAIN_CFG_to_file', 'save_PORT_CFG_to_file', 'save_STAT_CFG_to_file', 'request_save')


def writes_path() -> str:
    return os.path.join(os.environ.get('GC_OUT', '.'), 'writes.log')


def _note(text):
    with open(writes_path(), 'a', encoding='utf-8') as fh:
        fh.write(f'{time.time():.3f} {text}\n')


SIZE_AREAS = ('port_cfgs', 'stat_cfgs', 'aprs_ais')


def seed_texts():
    """ GCV-14 (31.12.): station text files of every own station (ctx, btx, itx, litx, atx) with a test text, so a
        remote save shows whether it overwrites them ('changed') - in the test copy's data/userdata only """
    from cfg.popt_config import POPT_CFG
    from core.station_text_ui_port import save_texts
    for call in sorted(POPT_CFG.get_CFG_by_key('stat_cfgs') or {}):
        try:
            save_texts(call, {f'{call}.{kind}': f'gcv {kind} {call}' for kind in ('ctx', 'btx', 'itx', 'litx', 'atx')},
                       [])
        except Exception as e:      # noqa - a report
            _note(f'seed texts {call} failed: {e}')


def _texts_note(name, args) -> str:
    """ GCV-14: which station text files a stat.texts_save deletes or writes, against the files as they are
        (file names and same / changed / new only, never the texts) """
    if name != 'stat.texts_save' or not isinstance(args, dict):
        return ''
    try:
        from core.station_text_ui_port import read_texts
        have = read_texts(args.get('call', '')).get('texts', {})
    except Exception as e:      # noqa - a report
        return f' texts: ({e})'
    writes = args.get('writes') or {}
    marks = {f: ('same' if have.get(f) == text else f'changed {len(have[f])}->{len(str(text))} chars' if f in have
                 else 'new') for f, text in writes.items()} if isinstance(writes, dict) else {}
    gone = {f: ('existed' if f in have else 'absent') for f in (args.get('deletes') or [])}
    return f" texts call {args.get('call')} have {sorted(have)} writes {marks} deletes {gone}"


def watch_writes(cfg, api):
    """ station side: one line per config area change (cfg change listener), per save of a config file and per
        command a remote client sends (GuiApi.request way 'command') - the test reads the lines of one action """
    def size(area):
        try:
            value = cfg.get_CFG_by_key(area)
        except Exception:       # noqa - a report, the core's own errors are not the test's
            return None
        return len(value) if isinstance(value, (dict, list)) else None
    # GCV-12 / class B (31.12.): ports and stations are no seeded values - a write of these areas notes the entry
    # count before and after, so an emptied area shows (aprs_ais besides: its seeded values come with 'lost')
    sizes = {area: size(area) for area in SIZE_AREAS}

    def flat(area):
        out = {}

        def walk(value, path):
            if isinstance(value, dict):
                for key, item in value.items():
                    walk(item, f'{path}.{key}')
            else:
                out[path] = repr(value)[:40]
        try:
            walk(cfg.get_CFG_by_key(area), area)
        except Exception:       # noqa - a report
            pass
        return out
    flats = {area: flat(area) for area in SIZE_AREAS}

    def changed(area, version=None):
        lost = sorted(p for p in _read().get('seeded', {}) if p.split('.', 1)[0] == area and p not in
                      _read().get('back', {}) and _get(cfg, p) != _read()['seeded'][p][1])
        grown = ''
        if area in SIZE_AREAS:
            now = size(area)
            grown = f' entries {sizes.get(area)}->{now}'
            if now is not None and sizes.get(area) is not None and now < sizes[area]:
                grown += ' SHRUNK'
            sizes[area] = now
            before, after = flats.get(area, {}), flat(area)
            moved = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
            grown += f' changed {len(moved)}' + (
                f": {[f'{k} {before.get(k)}->{after.get(k)}' for k in moved[:12]]}" if moved else '')
            flats[area] = after
        _note(f'cfg {area} {version}' + grown + (f' lost {len(lost)} seeded: {lost[:40]}' if lost else ''))
    cfg.add_change_listener(changed)
    for name in SAVE_METHODS:
        fnc = getattr(cfg, name, None)
        if callable(fnc):
            def saved(*a, _fnc=fnc, _name=name, **kw):
                _note(f'save {_name}')
                return _fnc(*a, **kw)
            setattr(cfg, name, saved)
    # KOORDINATION 31.12. (user DB x10 remote empty): does a remote save / edit take entries away - deletes and file
    # saves of the core's UserDB with the entry count
    try:
        from UserDB.UserDBmain import USER_DB as udb
    except Exception:       # noqa - a report
        udb = None
    for name in ('del_entry', 'save_data'):
        fnc = getattr(udb, name, None)
        if callable(fnc):
            def wrapped(*a, _fnc=fnc, _name=name, **kw):
                out = _fnc(*a, **kw)
                _note(f'save udb.{_name} {list(a)[:3]} entries {len(getattr(udb, "db", {}) or {})}')
                return out
            setattr(udb, name, wrapped)
    request = api.request

    def req(way, token, body, *a, **kw):
        if way not in ('query', 'events', 'events/attach', 'part', 'parts', 'ticket', 'logout') \
                and isinstance(body, dict):
            args = body.get('args') or {}
            sized = {k: len(v) for k, v in args.items() if isinstance(v, (list, dict, tuple))} \
                if isinstance(args, dict) else {}
            _note(f"cmd {way} {body.get('name')} {sorted(args.keys())[:12] if isinstance(args, dict) else ''}"
                  + (f' sizes {sized}' if sized else '') + _texts_note(body.get('name'), args))
        return request(way, token, body, *a, **kw)
    api.request = req


def read_writes(path: str = '', since: float = 0.0) -> list:
    try:
        with open(path or writes_path(), encoding='utf-8') as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    return [line for line in lines if float(line.split(' ', 1)[0]) >= since]


# ---- which config keys the facade's redaction rules hit (KOORDINATION 30.12., GCV-6/7: 'sha\d*\w*' took share_* and
# handshake_*) - a report of every key path whose name one rule of core/ui_port/leaks matches, never a finding
LEAK_RULES = ('SECRET_KEY', 'ADDR_KEY', 'KEY_MATERIAL', 'NEVER_READ', 'FILE_KEY')


def leak_key_hits(cfg=None) -> dict:
    """ {rule: [key path, ...]} over every section of the running config (key names only, values not read) """
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    from core.ui_port import leaks
    rules = {name: getattr(leaks, name) for name in LEAK_RULES if hasattr(getattr(leaks, name, None), 'search')}
    out = {name: [] for name in rules}

    def walk(value, path):
        if isinstance(value, dict):
            for key, item in value.items():
                sub = f'{path}.{key}'
                if isinstance(key, str):
                    for name, rule in rules.items():
                        if rule.search(key):
                            out[name].append(sub)
                walk(item, sub)
    for key in list(cfg._default_cfg_tab):
        walk(cfg.get_CFG_by_key(key), key)
    return {name: sorted(set(paths)) for name, paths in out.items()}


def note_leak_keys(cfg=None):
    with _LOCK:
        data = _read()
        data['leak_keys'] = leak_key_hits(cfg)
        _write_now(__import__('json'), data)
