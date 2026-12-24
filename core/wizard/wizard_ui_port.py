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


def _bbs_apply(core, state, lang):
    from core.wizard import bbs_wizard
    getter = getattr(core, 'get_bbs', None)
    bbs = getter() if callable(getter) else None
    return bbs_wizard.apply(state, ctx={'bbs': bbs, 'lang': lang})


def _fwd_apply(core, state, lang):
    from core.wizard import fwd_wizard
    getter = getattr(core, 'get_bbs', None)
    bbs = getter() if callable(getter) else None
    return fwd_wizard.apply(state, ctx={'bbs': bbs, 'lang': lang})


APPLY = {
    'bbs': _bbs_apply,          # mailbox wizard W9 (gui/wizard/bbs_app.py)
    'fwd': _fwd_apply,          # forward partner wizard W7 (gui/wizard/fwd_app.py)
}

_lock = threading.Lock()
_results = OrderedDict()        # token -> [[ok, text_key, [args]], ...]


def _check_token(token: str):
    if not token or len(token) > TOKEN_MAX or not all(c in '0123456789abcdef' for c in token):
        raise ValueError('token: 1-64 hex digits (lower case)')


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _rows(results) -> list:
    """ ApplyResults -> plain rows; a poll of a result stays in the core (none of the wizards here has one) """
    return [[bool(r.ok), str(r.text_key), [_plain(a) for a in r.args]] for r in results]


def _keep(token: str, rows: list):
    with _lock:
        _results[token] = rows
        while len(_results) > KEEP:
            _results.popitem(last=False)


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
        rows = _rows(fnc(core, dict(state), int(lang)) or [])
    except Exception as ex:     # noqa: like WizardRun.finish - the window shows the error, the log has it too
        _keep(token, [[False, 'wz_apply_error', [f'{type(ex).__name__}: {ex}']]])
        raise
    _keep(token, rows)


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


@query('wizard.apply_result', role='admin', local_only=True, args={'token': str})
def _wizard_apply_result(core, token):
    """ the result rows of wizard.apply [[ok, text_key, [args]], ...]; None while it runs (read once) """
    _check_token(token)
    with _lock:
        return _results.pop(token, None)
