"""
PRIO 86 M5 (KOORDINATION>GUI-170): the signatures of the message center - what the dialog 'Signatures...' and the
menu 'Signature: <name>' of the compose window do with pms_signatures / pms_quote. Tk-free.
The rule and the limits are DEV-Config's (cfg/pms_compose_cfg: normalize_*, default_signature): every change goes
through normalize_pms_signatures_cfg; a change it does not keep is refused with the reason, nothing is checked twice.
"""
from typing import Iterable, List, Optional, Tuple

import cfg.pms_compose_cfg as pcc            # pure (IMPORT_PURE, R62)
from gui.msgcenter import compose_model as cm

# reasons a change is refused (string keys of cfg/string_tab_msgcenter.py)
R_NAME = 'mc_sig_err_name'          # no name
R_TWICE = 'mc_sig_err_twice'        # the name is there already (without case)
R_FULL = 'mc_sig_err_full'          # SIG_MAX signatures already
R_GONE = 'mc_sig_err_gone'          # the signature to change is not there (any more)


def norm(cfg) -> dict:
    return pcc.normalize_pms_signatures_cfg(cfg)


def names(cfg) -> List[str]:
    return [s['name'] for s in norm(cfg)['sigs']]


def text_of(cfg, name: str) -> str:
    """ the text of a signature by its name (without case), '' for none / unknown """
    want = str(name or '').strip().lower()
    for sig in norm(cfg)['sigs']:
        if want and sig['name'].lower() == want:
            return sig['text']
    return ''


def _find(cfg, name: str) -> Optional[int]:
    want = str(name or '').strip().lower()
    for i, sig in enumerate(cfg['sigs']):
        if want and sig['name'].lower() == want:
            return i
    return None


def _refused(cfg, name: str, keep: Optional[int] = None) -> str:
    """ why normalize would drop this name: '' if it would keep it """
    name = str(name or '').strip()
    if not name:
        return R_NAME
    found = _find(cfg, name)
    if found is not None and found != keep:
        return R_TWICE
    if keep is None and len(cfg['sigs']) >= pcc.SIG_MAX:
        return R_FULL
    return ''


def add(cfg, name: str, text: str) -> Tuple[dict, str]:
    """ (new cfg, '') or (cfg as it was, reason) """
    cfg = norm(cfg)
    why = _refused(cfg, name)
    if why:
        return cfg, why
    out = norm(dict(cfg, sigs=cfg['sigs'] + [{'name': str(name).strip(), 'text': str(text or '')}]))
    return out, ''


def change(cfg, old: str, name: str, text: str) -> Tuple[dict, str]:
    """ rename and / or new text; the defaults that named the old name follow the new one """
    cfg = norm(cfg)
    i = _find(cfg, old)
    if i is None:
        return cfg, R_GONE
    why = _refused(cfg, name, keep=i)
    if why:
        return cfg, why
    new_name = str(name).strip()
    old_name = cfg['sigs'][i]['name']
    sigs = list(cfg['sigs'])
    sigs[i] = {'name': new_name, 'text': str(text or '')}
    default = {call: {typ: (new_name if n == old_name else n) for typ, n in per.items()}
               for call, per in cfg['default'].items()}
    return norm({'sigs': sigs, 'default': default}), ''


def delete(cfg, name: str) -> dict:
    """ without this signature; defaults that named it become '' (none) - normalize does that """
    cfg = norm(cfg)
    i = _find(cfg, name)
    if i is None:
        return cfg
    return norm(dict(cfg, sigs=cfg['sigs'][:i] + cfg['sigs'][i + 1:]))


def set_default(cfg, call: str, typ: str, name: str) -> dict:
    """ the signature put in by itself for this own call ('*' = all others) and type; '' = none """
    cfg = norm(cfg)
    call = str(call or '').strip().upper()
    per = dict(cfg['default'].get(call) or {t: '' for t in pcc.SIG_TYPES})
    per[str(typ).upper()] = str(name or '')
    default = dict(cfg['default'])
    default[call] = per
    return norm(dict(cfg, default=default))


def default_name(cfg, call: str, typ: str) -> str:
    """ the entry of exactly this call (no fall back to '*'): the dialog's table """
    per = norm(cfg)['default'].get(str(call or '').strip().upper()) or {}
    return per.get(str(typ).upper(), '')


def rows(cfg, own_calls: Iterable[str]) -> List[str]:
    """ the calls of the defaults table: '*' first, then the own calls, then those only in the config """
    out = [pcc.ALL_CALLS]
    for call in list(own_calls or []) + sorted(norm(cfg)['default']):
        call = str(call or '').strip().upper()
        if call and call not in out:
            out.append(call)
    return out


def used_name(cfg, own_call: str, typ: str) -> str:
    """ the name of the signature default_signature() puts in for this call and type ('' = none) """
    text = pcc.default_signature(cfg, own_call, typ)
    if not text:
        return ''
    return next((s['name'] for s in norm(cfg)['sigs'] if s['text'] == text), '')


def signed_calls(cfg, calls: Iterable[str]) -> List[str]:
    """ GUI-210 (b): the calls (in their order) with a signature of their own - a default entry of the call (with
        SSID, else without) naming a signature of the list for PN or BL; '*' does not count """
    cfg = norm(cfg)
    names = {s['name'] for s in cfg['sigs']}
    out = []
    for call in calls or ():
        call = str(call or '').strip().upper()
        per = cfg['default'].get(call) or cfg['default'].get(call.split('-')[0]) or {}
        if call and any(per.get(typ) in names for typ in pcc.SIG_TYPES):
            out.append(call)
    return out


def name_in_body(cfg, body: str) -> str:
    """ the signature at the end of a body (below '-- '), by its text; '' if none or not one of the list """
    lines = str(body or '').replace('\r\n', '\n').split('\n')
    above = cm.strip_signature(lines)                   # the same separator rule as insert_signature
    if len(above) == len(lines):
        return ''
    text = '\n'.join(lines[len(above) + 1:]).strip('\n')
    return next((s['name'] for s in norm(cfg)['sigs'] if s['text'].strip('\n') == text), '')


def switch(body: str, cfg, name: str) -> str:
    """ the body with this signature instead of the old one ('' = none): never two (insert_signature) """
    return cm.insert_signature(body, text_of(cfg, name))
