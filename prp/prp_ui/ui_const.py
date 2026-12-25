"""
PRP over UI (PRIO 76): the constants and pure helpers the settings page needs, without the hub, the burst
planner or the key store (R61). Standard library only; the old modules keep every name as the same object:

    burst.MODES, burst.DEFAULT_MODE      sending modes and their defaults
    obj_cfg.BC_FROM_MAX                  most senders of the broadcast list
    service.UI_AVAILABLE                 the R43 switch (gap audit A8-A11): until R43 PRP over UI counts as off
    ui_sig.KEY_LEN, ui_sig.FILE_NAME     key length, key file name (data/prp_ui_keys.json)
    ui_sig.new_key, parse_key, format_key, norm_call

The settings page reads the key store through the facade (prp.ui_keys, prp.ui_key_set, prp.ui_key_remove).
"""
import os
import re

MODES = {
    'passive':    {'quiet_s': 30.0, 'burst': 2, 'per_min': 10},
    'normal':     {'quiet_s': 10.0, 'burst': 4, 'per_min': 20},
    'aggressive': {'quiet_s': 3.0,  'burst': 7, 'per_min': 30},
}
DEFAULT_MODE = 'normal'

BC_FROM_MAX = 50

# Gap audit A8-A11 / B3 (b), KOORDINATION>PRP-39/-40/-43: no service uses PRP over UI before R43. Until then
# a 'ui_enabled' / 'ui_obj_enabled' = True saved before r42 counts as off (the settings show both greyed out,
# so it could not be switched off there); the value in the file stays as it is. R43: set True.
UI_AVAILABLE = False

KEY_LEN   = 16
FILE_NAME = 'prp_ui_keys.json'

_HEX_SEP = re.compile(r'[\s:\-]')


def new_key() -> bytes:
    return os.urandom(KEY_LEN)


def parse_key(text) -> bytes:
    """ '1a2b 3c4d …' (32 hex digits, spaces, '-' and ':' allowed) -> 16 bytes; ValueError otherwise """
    raw = _HEX_SEP.sub('', str(text or ''))
    if len(raw) != KEY_LEN * 2:
        raise ValueError(f'key needs {KEY_LEN * 2} hex digits')
    return bytes.fromhex(raw)


def format_key(key: bytes) -> str:
    """ 16 bytes -> '1a2b-3c4d-…' (8 groups of 4 hex digits, for typing it in at the other end) """
    raw = bytes(key).hex()
    return '-'.join(raw[i:i + 4] for i in range(0, len(raw), 4))


def norm_call(call) -> str:
    return str(call or '').strip().upper()
