"""
S2 facade, area prp (R61): the pair keys of PRP over UI (PRIO 76) for the settings page, so that
gui/settings/prp_ui_section.py needs no key store of its own (prp/prp_ui/service.get_store is core runtime).

    prp.ui_keys        (query, admin, local only)    -> {'usable': bool, 'pairs': [[own, peer], ...], 'more': bool}
                       the calls of every pair with a key, at most PAIRS_MAX; never a key, a hash or a part of one
    prp.ui_key_set     (command, admin, local only)  own, peer, secret: the key as text (32 hex digits)
    prp.ui_key_remove  (command, admin, local only)  own, peer -> {'removed': bool, 'reason': str}

SECURITY>PRP-23 MUSS-1: a key is entered locally at both ends and never sent over the air. It reaches the core
here through the local facade only (local_only: never a network client, KOORDINATION>PRP-63). The argument is
called 'secret' so that leaks.redact masks it wherever arguments are shown. The key is in no log line, no audit
entry, no error text, no exception (raised 'from None', nothing chained) and no result: the checks name only
what is wrong. The audit entry (security center) holds own and peer only.
Checks in the core: own and peer valid AX.25 calls of at most CALL_MAX characters, not the same; the key text at
most SECRET_MAX characters, exactly 32 hex digits. A bad value -> ValueError, a store that fails -> JobFailed.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from fnc.ax25_fnc import validate_ax25Call
from prp.prp_ui.ui_const import norm_call, parse_key

PAIRS_MAX = 200          # pairs in one answer (the list of the settings page)
CALL_MAX = 9             # 'MD1ABC-15'
CALL_RAW_MAX = CALL_MAX + 16    # the call as given, spaces around it included (stripped below)
SECRET_MAX = 64          # 32 hex digits with separators ('1a2b-3c4d-…' is 39)


def _store():
    """ the one key store of the core (hub and settings share it: its counters are in memory) """
    from prp.prp_ui.service import get_store
    return get_store()


def _pair(name: str, own, peer):
    """ -> (own, peer) normalised; ValueError naming the argument, never its value beyond the call """
    out = []
    for arg, call in (('own', own), ('peer', peer)):
        if not isinstance(call, str) or len(call) > CALL_RAW_MAX or len(call.strip()) > CALL_MAX:
            raise ValueError(f'{name}: {arg} must be a call of at most {CALL_MAX} characters')
        call = norm_call(call)
        if not validate_ax25Call(call):
            raise ValueError(f'{name}: {arg} is not a valid call')
        out.append(call)
    if out[0] == out[1]:
        raise ValueError(f'{name}: own and peer must differ')
    return out[0], out[1]


def _key(secret) -> bytes:
    """ the key text -> 16 bytes; the error says what is wrong, never what was given """
    if not isinstance(secret, str) or len(secret) > SECRET_MAX:
        raise ValueError(f'prp.ui_key_set: the key must be text of at most {SECRET_MAX} characters')
    try:
        return parse_key(secret)
    except ValueError:
        raise ValueError('prp.ui_key_set: the key needs 32 hex digits') from None


def _store_failed(name: str, ex) -> JobFailed:
    """ JobFailed for a store error: its type only (an OSError may name the data path) """
    log_throttled(logger, logging.WARNING, ('prp_ui_port_keys', name, type(ex).__name__),
                  f'{name}: key store failed ({type(ex).__name__})')
    if isinstance(ex, OSError) and str(ex) == 'key file not readable':
        return JobFailed(f'{name}: key file not readable')
    return JobFailed(f'{name}: key store failed ({type(ex).__name__})')


def _audit(action: str, own: str, peer: str):
    """ security center audit: own and peer only. Never stops the change, never silent. """
    try:
        from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.audit('prp', action, own=own, peer=peer)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_ui_port_keys_audit', type(ex).__name__),
                      f'PRP keys: no audit entry for {action} ({type(ex).__name__})')


@query('prp.ui_keys', role='admin', local_only=True)
def ui_keys(core):
    """ the pairs of PRP over UI with a key and whether the key file is usable; never a key """
    try:
        store = _store()
        usable = bool(store.usable)
        pairs = [[str(own), str(peer)] for own, peer in store.pairs()]
    except Exception as ex:
        raise _store_failed('prp.ui_keys', ex) from None
    return {'usable': usable, 'pairs': pairs[:PAIRS_MAX], 'more': len(pairs) > PAIRS_MAX}


@command('prp.ui_key_set', role='admin', slow=True, local_only=True, key='', result=True,
         args={'own': str, 'peer': str, 'secret': str})
def ui_key_set(core, own, peer, secret):
    """ sets the key of a pair (both counters start at 0); the key is never logged, audited or answered """
    own, peer = _pair('prp.ui_key_set', own, peer)
    key = _key(secret)
    try:
        _store().set_key(own, peer, key)
    except Exception as ex:
        raise _store_failed('prp.ui_key_set', ex) from None
    finally:
        key = secret = None     # noqa: F841  (no reference left in this frame)
    _audit('ui_key_set', own, peer)
    return {'own': own, 'peer': peer}


@command('prp.ui_key_remove', role='admin', slow=True, local_only=True, key='', result=True,
         args={'own': str, 'peer': str})
def ui_key_remove(core, own, peer):
    """ removes the key of a pair; an unknown pair gives the reason, no error """
    own, peer = _pair('prp.ui_key_remove', own, peer)
    try:
        store = _store()
        if not store.has_key(own, peer):
            if not store.usable:
                raise OSError('key file not readable')
            return {'removed': False, 'reason': 'no key for this pair'}
        store.remove_key(own, peer)
    except Exception as ex:
        raise _store_failed('prp.ui_key_remove', ex) from None
    _audit('ui_key_remove', own, peer)
    return {'removed': True, 'reason': ''}
