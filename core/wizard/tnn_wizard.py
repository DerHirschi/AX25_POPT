"""
Wizard W17 'switch from TNN' (DEV-Wizard, sketch DEV-Plan-Wizard/SKIZZE_W17_TNN_UMSTIEG.md, interface agreed with
DEV-NetRom: NETROM>PLAN-WIZARD-2). Tk-free.

Steps: TNB file (the TheNetNode start file, read here: latin-1, at most MAX_BYTES, text only) -> node call
(an existing NODE station, W10 makes one) -> port mapping TNN -> PoPT (default 'ignore' unless a PoPT port has
the same number and name: a wrong port would send on the wrong frequency) -> preview with the counts taken /
by hand / ignored / errors, the changes and the full line by line report -> done page with the list of what is
left to do by hand (core.routing.tnb_import.manual_list) to tick off.

The proposal comes from core.routing.tnb_import.parse_tnb (owner DEV-NetRom, it changes nothing). Radio rule:
whatever the proposal would newly send (tnb_import.sending_changes: routing on, new or re-enabled links, STATUS
beacon ports, autorouting) is only taken over with the preview tick; without it those parts stay as they were
(new links are saved switched off). Converse host links stay off (converse/tnb_conv never switches them on);
a host link over AX.25 on a port that is not mapped is left out and put on the list.

Phase 2 (optional step 'texts'): CTEXT.TXT, CTEXT.<n> and INFO.TXT next to the TNB become texts of the node
station (core/wizard/tnn_texts.py; writer cfg/station_text_cfg.write_station_text by DEV-CLI).

Apply, one 'finish' for the user: check the routing proposal first (config_check.validate, nothing is written on
an error) -> backup -> CONV station if proposed -> converse (set_converse_cfg, request_save, reload) -> texts ->
routing
through RoutingAdmin.apply_config(proposal, base=routing at start, ...) like W6/W10; without a running engine
validate + set_routing_cfg + request_save.
"""
from __future__ import annotations

import copy
import os

from core.wizard import checks, tnn_texts
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_FILE, KIND_INFO)
from core.wizard.netrom_wizard import (SAVE_TIMEOUT, _save_poll, node_call, node_stations, problem_text,
                                       routing_ports)

WIZARD_ID = 'tnn'
MAX_BYTES = 256 * 1024          # real TNB files have a few KB (NETROM>PLAN-WIZARD-2 N6)
MAX_PORTS = 16                  # port mapping rows; TNN has at most 16 ports
IGNORE = '-'
TEXTS_NO, TEXTS_YES = 'no', 'yes'
LINK_KEYS = ('call', 'port_id')


# ------------------------------------------------------------ file
def read_tnb(path: str):
    """ -> (text, None) or (None, (error key, args)). latin-1: TNN writes bytes without an encoding. """
    path = str(path or '').strip()
    if not path:
        return None, ('wz_err_required', ())
    try:
        if not os.path.isfile(path):
            return None, ('wz_err_tn_file', (os.path.basename(path),))
        if os.path.getsize(path) > MAX_BYTES:
            return None, ('wz_err_tn_big', (MAX_BYTES // 1024,))
        with open(path, 'rb') as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError as ex:
        return None, ('wz_err_tn_read', (str(ex),))
    if b'\x00' in data:
        return None, ('wz_err_tn_binary', ())
    return data.decode('latin-1'), None


class _Source:
    """ Reads the file once per path and parses once per (path, port map, node call). """

    def __init__(self, reader=read_tnb):
        self._reader = reader
        self._text = {}
        self._parsed = {}

    def text(self, path):
        path = str(path or '').strip()
        if path not in self._text:
            self._text = {path: self._reader(path)}         # only the last file is kept
        return self._text[path]

    def parse(self, path, port_map: dict, node: str, routing: dict, conv_cfg: dict):
        from core.routing import tnb_import
        text, _err = self.text(path)
        if text is None:
            return None
        key = (str(path), tuple(sorted(port_map.items(), key=lambda kv: kv[0])), node)
        if key not in self._parsed:
            self._parsed = {key: tnb_import.parse_tnb(text, base=routing, port_map=port_map, node_call=node,
                                                      base_converse=conv_cfg)}
        return self._parsed[key]


def tnn_ports_of(source, state) -> list:
    from core.routing import tnb_import
    text, _err = source.text(state.get('tnb'))
    return tnb_import.tnn_ports(text)[:MAX_PORTS] if text else []


def port_map(source, state) -> dict:
    """ {tnn port: popt port id or None (ignore)} for every TNN port of the file (N2: None = not taken over). """
    out = {}
    for i, (tnn, _name) in enumerate(tnn_ports_of(source, state)):
        value = state.get(f'map_{i}', IGNORE)
        out[tnn] = None if value in (None, '', IGNORE) else checks.to_int(value)
    return out


def default_map(tnn: int, name: str, ports: dict):
    """ Same number and the same name (case ignored) -> that PoPT port, else ignore. """
    have = ports.get(tnn)
    if have is not None and name and have[0].strip().lower() == name.strip().lower():
        return tnn
    return IGNORE


# ------------------------------------------------------------ proposal without what sends
def _link_key(link) -> tuple:
    return tuple(link.get(k) for k in LINK_KEYS)


def without_sending(base: dict, proposal: dict) -> dict:
    """ The proposal with everything that would newly send set back to base: routing on/off as before, new or
    re-enabled links switched off, STATUS beacon ports and autorouting ports as before. """
    from core.routing.config import normalize_routing_cfg
    old = normalize_routing_cfg(copy.deepcopy(base))
    new = normalize_routing_cfg(copy.deepcopy(proposal))
    new['enabled'] = bool(old.get('enabled'))
    on_before = {_link_key(lk) for lk in old['links'] if lk.get('enabled', True)}
    for link in new['links']:
        if link.get('enabled', True) and _link_key(link) not in on_before:
            link['enabled'] = False
    new['beacon']['status_ports'] = list(old['beacon']['status_ports'])
    old_auto = old['auto'].get('ports', {})
    new_auto = new['auto'].setdefault('ports', {})
    for port_id, value in list(new_auto.items()):
        if value and not old_auto.get(port_id):
            if port_id in old_auto:
                new_auto[port_id] = old_auto[port_id]
            else:
                new_auto.pop(port_id)
    return normalize_routing_cfg(new)


def final_routing(state, base, result) -> dict:
    """ The routing config to save: the proposal with the chosen node call, without what would send unless
    the preview tick is set. """
    proposal = copy.deepcopy(result['routing'])
    if state.get('node'):
        proposal['node_call'] = checks.clean_call(state.get('node'))
    if state.get('allow_send'):
        return proposal
    return without_sending(base, proposal)


def final_converse(state, conv_cfg, result, mapped: set):
    """ -> (converse config, [left out host link]): AX.25 host links on a port that is not mapped are left out. """
    conv = copy.deepcopy(result['converse'])
    before = {str(lk.get('name', '')).lower() for lk in (conv_cfg or {}).get('host_links') or []}
    keep, left = [], []
    for link in conv.get('host_links') or []:
        new = str(link.get('name', '')).lower() not in before
        if new and link.get('mode') == 'l2' and link.get('port_id') not in mapped:
            left.append(link)
            continue
        keep.append(link)
    conv['host_links'] = keep
    conv['host_enabled'] = bool((conv_cfg or {}).get('host_enabled'))       # never switched on here
    return conv, left


# ------------------------------------------------------------ wizard
def build(routing: dict = None, port_cfgs: dict = None, stations: dict = None, conv_cfg: dict = None,
          settings_open=None, reader=read_tnb, text_exists=None) -> Wizard:
    """
    routing: POPT_CFG.get_routing_cfg(); port_cfgs: get_port_CFGs(); stations: get_stat_CFGs();
    conv_cfg: get_converse_cfg(); settings_open: fnc() -> True while a settings window is open;
    reader: fnc(path) -> (text, err) (tests); text_exists: fnc(call, kind, variant) -> bool (tests).
    """
    routing = copy.deepcopy(routing or {})
    port_cfgs = dict(port_cfgs or {})
    stations = dict(stations or {})
    conv_cfg = copy.deepcopy(conv_cfg or {})
    ports = routing_ports(port_cfgs)
    nodes = node_stations(stations)
    current = node_call(routing, nodes)
    source = _Source(reader)
    exists = text_exists or _text_exists
    scans = {}

    def found(state):
        path = str(state.get('text_file') or state.get('tnb') or '')
        if path not in scans:
            scans.clear()
            scans[path] = tnn_texts.scan(path)
        return scans[path]

    def old_text_cfg(state):
        from cfg.station_text_cfg import STAT_KEY, normalize_station_text_cfg
        node = checks.clean_call(state.get('node'))
        conf = next((c for k, c in stations.items() if checks.clean_call(k) == node), {}) or {}
        return normalize_station_text_cfg(conf.get(STAT_KEY))

    def text_jobs(state):
        if state.get('texts') != TEXTS_YES:
            return [], []
        node = checks.clean_call(state.get('node'))
        return tnn_texts.jobs(found(state), port_map(source, state), old_text_cfg(state),
                              lambda kind, var: exists(node, kind, var), bool(state.get('text_overwrite')))

    def any_exists(state):
        node = checks.clean_call(state.get('node'))
        f = found(state)
        return (any(f.get(k) and exists(node, k, '') for k in ('ctx', 'itx')) or
                any(exists(node, 'ctx', tnn_texts.variant(n)) for n in f.get('ports') or {}))

    def texts_check(state):
        if state.get('texts') == TEXTS_YES and not tnn_texts.found_names(found(state)):
            return [('text_file', 'wz_err_tn_no_texts', ())]
        return []

    def result(state):
        return source.parse(state.get('tnb'), port_map(source, state), state.get('node', ''), routing, conv_cfg)

    def file_check(value, _state=None):
        _text, err = source.text(value)
        return err

    def file_step_check(state):
        if not tnn_ports_of(source, state) and source.text(state.get('tnb'))[0] is not None:
            return [('tnb', 'wz_err_tn_empty', ())]
        return []

    def node_choices(_state):
        return [Choice(c, c, 'wz_tn_node_existing', icon='network') for c in nodes]

    def node_check(state):
        if not nodes:
            return [('', 'wz_err_tn_no_node', ())]
        return [] if state.get('node') in nodes else [('node', 'wz_err_required', ())]

    def map_choices(_state):
        return ([Choice(IGNORE, 'wz_tn_map_ignore')] +
                [Choice(pid, f'{pid}: {name} ({typ})') for pid, (name, typ) in sorted(ports.items())])

    def map_field(i):
        def visible(state):
            return i < len(tnn_ports_of(source, state))

        def args(state):
            found = tnn_ports_of(source, state)
            tnn, name = found[i] if i < len(found) else (i, '')
            return tnn, name or '–'

        def default(state):
            found = tnn_ports_of(source, state)
            if i >= len(found):
                return IGNORE
            return default_map(found[i][0], found[i][1], ports)
        return Field(f'map_{i}', KIND_CHOICE, 'wz_tn_map', choices=map_choices, default=default, visible=visible,
                     info_args=args, width=28)

    def ports_check(state):
        if not any(v is not None for v in port_map(source, state).values()):
            return [('', 'wz_err_tn_no_map', ())]
        return []

    def sends_now(state) -> bool:
        from core.routing import tnb_import
        res = result(state)
        return bool(res and tnb_import.sending_changes(routing, res['routing']))

    steps = [
        Step('file', 'wz_tn_file_title', help_key='wz_tn_file_help', image='network', icon='network',
             check=file_step_check, fields=[
                 Field('tnb', KIND_FILE, 'wz_tn_file', help_key='wz_tn_file_hint', required=True, check=file_check,
                       width=40),
                 Field('file_info', KIND_INFO, 'wz_tn_file_info'),
             ]),
        Step('node', 'wz_tn_node_title', help_key='wz_tn_node_help', icon='network', check=node_check, fields=[
            Field('node', KIND_CHOICE, 'wz_tn_node', choices=node_choices, default=current or (nodes[0] if nodes
                                                                                              else ''),
                  visible=lambda s: bool(nodes)),
            Field('node_none', KIND_INFO, 'wz_tn_node_none', visible=lambda s: not nodes),
        ]),
        Step('ports', 'wz_tn_ports_title', help_key='wz_tn_ports_help', icon='port', check=ports_check,
             fields=[map_field(i) for i in range(MAX_PORTS)] + [
                 Field('ports_info', KIND_INFO, 'wz_tn_ports_info'),
                 # radio rule: only in the preview block, never on by default; only when something would send
                 Field('allow_send', KIND_BOOL, 'wz_tn_allow_send', sends=True, visible=sends_now),
             ]),
        Step('texts', 'wz_tn_texts_title', help_key='wz_tn_texts_help', icon='info', check=texts_check, fields=[
            Field('texts', KIND_CHOICE, 'wz_tn_texts', default=TEXTS_NO,
                  choices=[Choice(TEXTS_NO, 'wz_tn_texts_no', 'wz_tn_texts_no_help', icon='later'),
                           Choice(TEXTS_YES, 'wz_tn_texts_yes', 'wz_tn_texts_yes_help', icon='info')]),
            Field('text_file', KIND_FILE, 'wz_tn_text_file', help_key='wz_tn_text_file_hint', width=30,
                  default=lambda s: s.get('tnb', ''), visible=lambda s: s.get('texts') == TEXTS_YES),
            Field('texts_found', KIND_INFO, 'wz_tn_texts_found', visible=lambda s: s.get('texts') == TEXTS_YES,
                  info_args=lambda s: (', '.join(tnn_texts.found_names(found(s))) or '–',)),
            Field('text_overwrite', KIND_BOOL, 'wz_tn_text_overwrite',
                  visible=lambda s: s.get('texts') == TEXTS_YES and any_exists(s)),
        ]),
    ]

    have = {checks.clean_call(c) for c in stations}

    def _plan(state):
        out = plan(state, routing, conv_cfg, result(state), port_map(source, state), have)
        todo, _skipped = text_jobs(state)
        node = checks.clean_call(state.get('node'))
        for job in todo:
            key = 'wz_ch_tn_text_port' if job['port'] is not None else 'wz_ch_tn_text_' + job['kind']
            over = exists(node, job['kind'], job['variant'])
            out.append(Change('tnn_texts', key, new=job['name'] + (' ⟳' if over else ''),
                              args=(job['port'],) if job['port'] is not None else ()))
        return out

    def _notes(state):
        return notes(state, routing, result(state), port_map(source, state), settings_open)

    def _report(state):
        from core.routing import tnb_import
        res = result(state)
        return tnb_import.report_text(res) if res else ''

    def _checklist(state, results):
        out = checklist(state, routing, conv_cfg, result(state), port_map(source, state), results)
        _todo, skipped = text_jobs(state)
        bad = found(state).get('bad') or [] if state.get('texts') == TEXTS_YES else []
        lines = [tnn_texts.skip_text(*s) for s in skipped] + [f'{n}: keine Textdatei oder zu groß' for n in bad]
        if lines:
            out.append(('Einstellungen → Station → Texte (Node-Station)', lines))
        return out

    def _apply(state, ctx=None):
        todo, _skipped = text_jobs(state)
        return apply(state, ctx, routing, conv_cfg, result(state), port_map(source, state),
                     texts=(todo, old_text_cfg(state)))

    wizard = Wizard(WIZARD_ID, 'wz_tn_title', steps, _plan, _apply, icon='network', needs_core=True,
                    notes=_notes, report=_report, checklist=_checklist)
    wizard.result = result
    return wizard


# ------------------------------------------------------------ preview
def _mapped(pmap: dict) -> set:
    return {v for v in (pmap or {}).values() if v is not None}


def plan(state: dict, routing: dict, conv_cfg: dict, res: dict, pmap: dict, have=frozenset()) -> list:
    from core.routing import tnb_import
    if not res:
        return []
    counts = res.get('counts', {})
    out = [Change('tnn', 'wz_ch_tn_' + key, new=str(counts.get(status, 0)))
           for key, status in (('taken', tnb_import.TAKEN), ('manual', tnb_import.MANUAL_ROW),
                               ('ignored', tnb_import.IGNORED), ('error', tnb_import.ERROR))]
    out.append(Change('tnn', 'wz_ch_tn_ports', new=', '.join(
        f"{tnn}→{'–' if pid is None else pid}" for tnn, pid in sorted(pmap.items())) or '–'))
    new = final_routing(state, routing, res)
    old_links = {_link_key(lk): lk for lk in (routing or {}).get('links') or []}
    for link in new.get('links') or []:
        before = old_links.get(_link_key(link))
        shown = f"{link['call']} Port {link['port_id']} ({link.get('typ', '')})" + ('' if link.get('enabled', True)
                                                                                    else ' ✖')
        if before is None:
            out.append(Change('tnn_links', 'wz_ch_tn_link_new', new=shown))
        elif before != link:
            out.append(Change('tnn_links', 'wz_ch_tn_link_changed', new=shown))
    old_params = (routing or {}).get('params') or {}
    for key, value in sorted((new.get('params') or {}).items()):
        if old_params.get(key) != value and key in old_params:
            out.append(Change('tnn_routing', 'wz_ch_tn_param', new=value, old=old_params.get(key), args=(key,)))
    for path, text_key in (('alias', 'wz_ch_tn_alias'), ('beacon.status_ports', 'wz_ch_tn_status'),
                           ('beacon.status_interval', 'wz_ch_tn_status_interval'), ('auto.ports', 'wz_ch_tn_auto'),
                           ('enabled', 'wz_ch_tn_routing_on')):
        a, b = _get(routing, path), _get(new, path)
        if a != b:
            out.append(Change('tnn_routing', text_key, new=_show(b), old=_show(a)))
    conv, left = final_converse(state, conv_cfg, res, _mapped(pmap))
    if conv.get('hostname') != (conv_cfg or {}).get('hostname'):
        out.append(Change('converse', 'wz_ch_cw_hostname', new=conv.get('hostname') or '–'))
    before = {str(lk.get('name', '')).lower() for lk in (conv_cfg or {}).get('host_links') or []}
    for link in conv.get('host_links') or []:
        if str(link.get('name', '')).lower() not in before:
            out.append(Change('converse_link', 'wz_ch_cw_partner', new=f"{link.get('call')} ({link.get('mode')}) ✖"))
    for link in left:
        out.append(Change('converse_link', 'wz_ch_tn_conv_left', new=str(link.get('call'))))
    station = res.get('station')
    call = checks.clean_call((station or {}).get('call'))
    if call and call not in have:
        out.insert(0, Change('station', 'wz_ch_cw_station_new', new=call))
    return out


def _get(cfg, path):
    cur = cfg or {}
    for part in path.split('.'):
        cur = (cur or {}).get(part) if isinstance(cur, dict) else None
    return cur


def _show(value) -> str:
    if isinstance(value, bool):
        return '✔' if value else '✖'
    if isinstance(value, dict):
        return ', '.join(f'{k}={v}' for k, v in sorted(value.items())) or '–'
    if isinstance(value, (list, tuple)):
        return ', '.join(str(v) for v in value) or '–'
    return '–' if value in (None, '') else str(value)


def notes(state: dict, routing: dict, res: dict, pmap: dict, settings_open=None) -> list:
    from core.routing import tnb_import
    ret = []
    if res:
        sending = tnb_import.sending_changes(routing, res['routing'])
        if sending:
            ret.append(Note('wz_note_tn_radio', (len(sending),), icon='warn', radio=True))
        errors = res.get('counts', {}).get(tnb_import.ERROR, 0)
        if errors:
            ret.append(Note('wz_note_tn_errors', (errors,), icon='warn'))
        ret.append(Note('wz_note_tn_manual', icon='info'))
    if pmap and not any(v is not None for v in pmap.values()):
        ret.append(Note('wz_note_tn_nothing_mapped', icon='warn'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_tn_settings_open', icon='warn'))
    return ret


def checklist(state: dict, routing: dict, conv_cfg: dict, res: dict, pmap: dict, results=()) -> list:
    """ manual_list of the import plus what the wizard left out (host links on ports that are not mapped, what
    would send without the tick). The texts are German like the import report (NETROM>PLAN-WIZARD-2 N4). """
    from converse import tnb_conv
    from core.routing import tnb_import
    if not res:
        return []
    made = {r.args[0] for r in results or () if r.ok and r.text_key in ('wz_res_cw_station',
                                                                         'wz_res_tn_station_have')}
    out = []
    for where, items in tnb_import.manual_list(res):
        for call in made:
            if where == tnb_conv.WHERE_STATION.format(call=call):
                where = f'Einstellungen → Station: Station {call} (Typ CONV) ist angelegt, an die Ports hängen'
        out.append((where, [f'Z. {num}: {what}' if num else str(what) for num, what in items]))
    _conv, left = final_converse(state, conv_cfg, res, _mapped(pmap))
    if left:
        out.append(('Einstellungen → Converse: Host-Link von Hand (Port in TNN nicht zugeordnet)',
                    [f"{lk.get('call')} ({lk.get('name')})" for lk in left]))
    if not state.get('allow_send'):
        sending = tnb_import.sending_changes(routing, res['routing'])
        if sending:
            out.append(('Routing-Fenster: was senden würde, wurde nicht eingeschaltet', [t for _p, t in sending]))
    return out


# ------------------------------------------------------------ apply
def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-tnn')


def apply(state: dict, ctx, routing: dict, conv_cfg: dict, res: dict, pmap: dict, texts=((), None)) -> list:
    """
    ctx: dict with cfg (POPT_CFG), admin (RoutingAdmin of the running engine or None), converse (running
    LocalConverse or None), backup (fnc or None), save_timeout, lang, write_text (fnc(call, kind, text, variant)
    -> bool, default cfg.station_text_cfg.write_station_text). routing / conv_cfg: as at the start of the wizard
    (base of apply_config), res: the proposal of parse_tnb, pmap: the port mapping, texts: (jobs of tnn_texts,
    station text config of the node before).
    """
    from core.routing.config import get_node_stations
    from core.routing.config_check import has_errors, validate
    from core.wizard.node_wizard import new_station
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    if not res:
        return [ApplyResult(False, 'wz_err_tn_file', (os.path.basename(str(state.get('tnb', ''))),))]
    base = routing
    new = final_routing(state, base, res)
    node_list = get_node_stations(cfg)
    lang = ctx.get('lang', 0)
    problems = validate(new, node_stations=node_list)
    if has_errors(problems):                     # nothing written
        return [ApplyResult(False, 'wz_res_nl_fail', (problem_text(problems, lang),))]
    results = []
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    station = res.get('station')
    if station:
        call = checks.clean_call(station.get('call'))
        have = {checks.clean_call(c): c for c in cfg.get_stat_CFGs()}
        if call in have:
            results.append(ApplyResult(True, 'wz_res_tn_station_have', (call,)))
        elif checks.is_valid_call(call):
            if not cfg.set_stat_CFG_fm_conf(new_station(call, 'CONV')):
                return results + [ApplyResult(False, 'wz_res_cw_station_fail', (call,))]
            results.append(ApplyResult(True, 'wz_res_cw_station', (call,)))
    from cfg.converse_cfg import normalize_converse_cfg
    conv, _left = final_converse(state, conv_cfg, res, _mapped(pmap))
    if normalize_converse_cfg(conv) != normalize_converse_cfg(copy.deepcopy(conv_cfg)):
        cfg.set_converse_cfg(conv)
        _save(cfg)
        results.append(ApplyResult(True, 'wz_res_cw_saved'))
        loc_conv = ctx.get('converse')
        if loc_conv is not None:
            try:
                loc_conv.reload_cfg()
            except Exception as ex:
                results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
    todo, old_text = texts
    if todo:
        results += apply_texts(cfg, checks.clean_call(state.get('node')), todo, old_text,
                               ctx.get('write_text'))
    admin = ctx.get('admin')
    if admin is None:
        cfg.set_routing_cfg(new)
        _save(cfg)
        results.append(ApplyResult(True, 'wz_res_tn_saved'))
        results.append(ApplyResult(True, 'wz_res_nl_next_start'))
        return results
    done = ApplyResult(True, 'wz_res_tn_saved')
    done.poll = _save_poll(lambda: admin.apply_config(new, base=base, node_stations=node_list),
                           ctx.get('save_timeout', SAVE_TIMEOUT), lang)
    results.append(done)
    results.append(ApplyResult(True, 'wz_res_rn_on' if new.get('enabled') else 'wz_res_rn_off'))
    return results


def _text_exists(call, kind, variant) -> bool:
    from cfg.station_text_cfg import station_text_file
    path = station_text_file(call, kind, variant)
    try:
        return bool(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def apply_texts(cfg, call: str, todo: list, old_text: dict, writer=None) -> list:
    """ Writes the text files, then the port variants into the station text config. """
    if writer is None:
        from cfg.station_text_cfg import write_station_text as writer
    out = []
    written = []
    for job in todo:
        if writer(call, job['kind'], job['text'], job['variant']):
            written.append(job)
            out.append(ApplyResult(True, 'wz_res_tn_text', (job['name'],)))
        else:
            out.append(ApplyResult(False, 'wz_res_tn_text_fail', (job['name'],)))
    if any(j['port'] is not None for j in written):
        new = tnn_texts.new_text_cfg(old_text, written)
        if not cfg.set_station_text_cfg(call, new):
            out.append(ApplyResult(False, 'wz_res_tn_text_cfg_fail', (call,)))
    return out


def _save(cfg):
    # in the background (R28 S1): the GUI does not wait for the disk; fakes without request_save: synchronous
    saver = getattr(cfg, 'request_save', None)
    saver() if callable(saver) else cfg.save_MAIN_CFG_to_file()
