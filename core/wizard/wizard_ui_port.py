"""
S2 facade of the setup wizards (core/ui_port/REGISTRIEREN.md, Fern-GUI S2): a wizard window writes through the core.

    job_id = client.call('wizard.apply', wizard='bbs', state={...}, lang=0, token='9f3a...')
    rows = client.query('wizard.apply_result', token='9f3a...')   -> None while it runs, then
                                                                    [[ok, text_key, [args]], ...]

The window keeps the steps, checks and preview (pure, core/wizard/*); only the save (Wizard.apply) runs here in the
core, the same function as before, with the live objects of the core (running BBS). The window asks for the result
with core/wizard/remote.py (ApplyResult.poll). A result is kept until it is read once, at most KEEP of them.

Imports only core.ui_port, core.wizard, the config (read) and the standard library (no Tk, nothing from gui/).

    ports = client.query('wizard.port_cfgs')       -> {port_id: {key: value}} without bytes (cfg.get refuses the
                                                      area port_cfgs: KISS init strings are bytes)
"""
import threading
from collections import OrderedDict

from core.ui_port.commands import command
from core.ui_port.queries import query

KEEP = 16                       # results not read yet (a window closed before the answer)
TOKEN_MAX = 64


def _get(core, name: str):
    """ a live part of the core by its getter (None without one: the wizard saves for the next start) """
    getter = getattr(core, name, None)
    try:
        return getter() if callable(getter) else None
    except Exception:           # noqa: a part that is not up (start, DB init failed) - same as the windows did
        return None


def _routing_admin(core):
    """ RoutingAdmin of the running engine, None without one (then the wizard writes the config directly) """
    return getattr(_get(core, 'get_routing_engine'), 'admin', None)


def _netrom_node() -> str:
    """ the node call the NET/ROM wizard shows (Wizard.node, built from the same config as in the window) """
    from cfg.popt_config import POPT_CFG
    from core.wizard import netrom_wizard
    return netrom_wizard.build(POPT_CFG.get_routing_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs()).node


def _tnn_wizard():
    """ the TNN import wizard built from the same config as in the window: its save is a closure of build() """
    from cfg.popt_config import POPT_CFG
    from core.wizard import tnn_wizard
    return tnn_wizard.build(POPT_CFG.get_routing_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs(),
                            POPT_CFG.get_converse_cfg())


def _apply_of(module: str, ctx):
    """ the Wizard.apply of core/wizard/<module>.py with ctx(core, lang) of the live parts it needs """
    def run(core, state, lang):
        import importlib
        mod = importlib.import_module(f'core.wizard.{module}')
        return mod.apply(state, ctx=ctx(core, lang))
    return run


APPLY = {
    # the same live parts the windows gave before Fern-S2
    'bbs': _apply_of('bbs_wizard', lambda core, lang: {'bbs': _get(core, 'get_bbs'), 'lang': lang}),
    'fwd': _apply_of('fwd_wizard', lambda core, lang: {'bbs': _get(core, 'get_bbs'), 'lang': lang}),
    'beacon': _apply_of('beacon_wizard', lambda core, lang: {'popt_handler': core}),
    'access': _apply_of('access_wizard', lambda core, lang: {'lang': lang}),     # user_db: USER_DB (default)
    'aprs': _apply_of('aprs_wizard', lambda core, lang: {'ais': _get(core, 'get_aprs_ais')}),
    'converse': _apply_of('converse_wizard', lambda core, lang: {'converse': _get(core, 'get_loConverse')}),
    'port': _apply_of('port_wizard', lambda core, lang: {'port_manager': getattr(core, 'port_manager', None)}),
    'netrom': _apply_of('netrom_wizard', lambda core, lang: {'admin': _routing_admin(core), 'node': _netrom_node(),
                                                             'lang': lang}),
    'node': _apply_of('node_wizard', lambda core, lang: {'admin': _routing_admin(core), 'lang': lang}),
    'tnn': lambda core, state, lang: _tnn_wizard().apply(state, {'admin': _routing_admin(core),
                                                                 'converse': _get(core, 'get_loConverse'),
                                                                 'lang': lang}),
}

_lock = threading.Lock()
_results = OrderedDict()        # token -> [[ok, text_key, [args], has_poll], ...]
_polls = OrderedDict()          # token -> {row index: poll fnc} until each answered


def _check_token(token: str):
    if not token or len(token) > TOKEN_MAX or not all(c in '0123456789abcdef' for c in token):
        raise ValueError('token: 1-64 hex digits (lower case)')


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _rows(results) -> list:
    """ ApplyResults -> plain rows [ok, text_key, [args], has_poll]; a poll stays in the core (wizard.apply_poll) """
    return [[bool(r.ok), str(r.text_key), [_plain(a) for a in r.args], getattr(r, 'poll', None) is not None]
            for r in results]


def _keep(token: str, rows: list, polls=None):
    """ polls: {row index: poll fnc} of the results (port runs, routing took the config) """
    with _lock:
        _results[token] = rows
        while len(_results) > KEEP:
            _results.popitem(last=False)
        if polls:
            _polls[token] = dict(polls)
            while len(_polls) > KEEP:
                _polls.popitem(last=False)


@command('wizard.apply', role='admin', slow=True, local_only=True, key='wizard',
         args={'wizard': str, 'state': dict, 'lang': (int, 0), 'token': str})
def _wizard_apply(core, wizard, state, lang, token):
    """ saves a wizard run (its Wizard.apply in the core: backup, config, running parts); the result rows come
    from the query wizard.apply_result(token) """
    _check_token(token)
    try:
        fnc = APPLY.get(wizard)
        if fnc is None:
            raise ValueError(f'unknown wizard {wizard!r} (known: {", ".join(sorted(APPLY))})')
        results = list(fnc(core, dict(state), int(lang)) or [])
        rows = _rows(results)
    except Exception as ex:     # noqa: like WizardRun.finish - the window shows the error, the log has it too
        _keep(token, [[False, 'wz_apply_error', [f'{type(ex).__name__}: {ex}'], False]])
        raise
    _keep(token, rows, {i: r.poll for i, r in enumerate(results) if getattr(r, 'poll', None) is not None})


def _plain_only(value):
    """ a copy without what is not plain data (bytes such as KISS init strings): the wizards never read those """
    if isinstance(value, dict):
        return {k: _plain_only(v) for k, v in value.items()
                if isinstance(k, (str, int)) and _plain_only(v) is not _DROP}
    if isinstance(value, (list, tuple)):
        items = [_plain_only(v) for v in value]
        return _DROP if any(v is _DROP for v in items) else items
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return _DROP


_DROP = object()


@query('wizard.port_cfgs', role='admin', local_only=True, args={})
def _wizard_port_cfgs(core):
    """ the port configs for the wizard windows {port_id: {key: value}}, without values that are not plain data
    (cfg.get('port_cfgs') refuses the area: it holds bytes) """
    from cfg.popt_config import POPT_CFG
    return _plain_only(POPT_CFG.get_port_CFGs())


def _node_call(cfg) -> str:
    try:
        from core.routing.config import resolve_node_call
        return resolve_node_call(cfg, cfg.get_routing_cfg())
    except Exception as ex:     # noqa: only the converse hint needs it ('?' for the automatic host name)
        from cfg.logger_config import logger
        logger.warning(f'Converse wizard: node call not resolved: {ex!r}')
        return ''


# the config parts build() of a wizard window takes (R63: the windows read no POPT_CFG)
BUILD_PARTS = {
    'routing': lambda cfg: cfg.get_routing_cfg(),
    'ports': lambda cfg: cfg.get_port_CFGs(),
    'stations': lambda cfg: cfg.get_stat_CFGs(),
    'station_keys': lambda cfg: list(cfg.get_stat_CFG_keys()),
    'converse': lambda cfg: cfg.get_converse_cfg(),
    'aprs_ais': lambda cfg: cfg.get_CFG_aprs_ais(),
    'aprs_igate': lambda cfg: cfg.get_CFG_aprs_igate(),
    'beacon_tasks': lambda cfg: cfg.get_Beacon_tasks(),
    'node_call': _node_call,
}
BUILD_ARGS = {
    'access': ('stations',),
    'aprs': ('aprs_ais', 'aprs_igate', 'ports', 'station_keys'),
    'beacon': ('ports', 'station_keys', 'beacon_tasks'),
    'converse': ('converse', 'ports', 'node_call', 'stations'),
    'netrom': ('routing', 'ports', 'stations'),
    'node': ('routing', 'ports', 'stations'),
    'port': ('ports', 'stations'),
    'tnn': ('routing', 'ports', 'stations', 'converse'),
}


@query('wizard.build_args', role='admin', local_only=True, args={'wizard': str})
def _wizard_build_args(core, wizard):
    """ the config parts a wizard window builds its wizard from {part: value} (routing, ports, stations, ...),
    plain data only (no bytes), read only """
    from cfg.popt_config import POPT_CFG
    parts = BUILD_ARGS.get(wizard)
    if parts is None:
        raise ValueError(f'unknown wizard {wizard!r} (known: {", ".join(sorted(BUILD_ARGS))})')
    out = {}
    for part in parts:
        value = _plain_only(BUILD_PARTS[part](POPT_CFG))
        out[part] = None if value is _DROP else value
    return out


@query('wizard.access_info', role='admin', local_only=True, args={'call': str})
def _wizard_access_info(core, call):
    """ the access state of a call for the access wizard (prp_set, tn_mode, tn_pw_set, level), read only """
    from UserDB.UserDBmain import USER_DB
    from core.wizard.access_wizard import access_info
    if len(call) > 16:
        raise ValueError('call: at most 16 characters')
    return access_info(USER_DB, call)


@query('wizard.converse_l4', role='admin', local_only=True, args={})
def _wizard_converse_l4(core):
    """ True if the running converse can link over NET/ROM (L4) - the converse wizard asks it on every redraw """
    conv = _get(core, 'get_loConverse')
    try:
        return bool(conv is not None and conv.l4_available())
    except Exception:           # noqa: treated as 'NET/ROM not available' (as the window did)
        return False


@query('wizard.apply_result', role='admin', local_only=True, args={'token': str})
def _wizard_apply_result(core, token):
    """ the result rows of wizard.apply [[ok, text_key, [args], has_poll], ...]; None while it runs (read once) """
    _check_token(token)
    with _lock:
        return _results.pop(token, None)


@query('wizard.apply_poll', role='admin', local_only=True, args={'token': str, 'index': int})
def _wizard_apply_poll(core, token, index):
    """ the answer of the poll of result row index (e.g. 'port runs'): None while it waits, then
    [ok, text_key, [args]] (once) """
    _check_token(token)
    with _lock:
        poll = (_polls.get(token) or {}).get(index)
    if poll is None:
        return [False, 'wz_apply_error', ['no such result']]
    try:
        answer = poll()
    except Exception as ex:     # noqa: like tk_wizard._poll_result
        answer = (False, 'wz_apply_error', (repr(ex),))
    if answer is None:
        return None
    with _lock:
        (_polls.get(token) or {}).pop(index, None)
        if not _polls.get(token, True):
            _polls.pop(token, None)
    ok, key, args = answer
    return [bool(ok), str(key), [_plain(a) for a in args]]
