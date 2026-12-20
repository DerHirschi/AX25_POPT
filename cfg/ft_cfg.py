"""
File transfer settings (DEV-FileTransfer S1, safe reception; keys after
DEV-FileTransfer/berichte/BERICHT_SETTINGS_TAB.md E.7, receive part only).
Tk-free, no imports from ax25/.

    POPT_CFG.get_ft_cfg() -> {'rx_enabled': True, 'rx_policy': 'ask', ...}

rx_enabled          detect incoming transfers (#BIN#, YAPP SI) at all; off: the data stays QSO text
rx_policy           'always' | 'ask' | 'known' | 'never'
                    'ask' needs an accept handler (GUI, later step S6); without one
                    rx_policy_headless applies
rx_policy_headless  policy when 'ask' cannot be asked: 'always' | 'known' | 'never'
rx_allow_calls      calls (without SSID) accepted by 'known' (and by 'ask' without a handler
                    if rx_policy_headless is 'known'); at most MAX_CALLS
rx_deny_calls       calls (without SSID) never accepted, before every policy
rx_max_size_kb      largest announced/received file in KiB, 0 = no limit (1..MAX_SIZE_KB)
rx_min_free_mb      reject when less than this would stay free on the target disk, 0 = no check
rx_dir              target directory; '' = CFG_ft_downloads (ft_downloads/ in the PoPT directory)

Always active, not an option: file names reduced to a safe base name, files received
into '<name>.part' and renamed when complete, existing files never overwritten.
Unknown keys are kept (settings of a newer PoPT); invalid values fall back to the default.
"""
import re

RX_POLICIES = ('always', 'ask', 'known', 'never')
RX_POLICIES_HEADLESS = ('always', 'known', 'never')
MAX_CALLS = 500
MAX_SIZE_KB = 4 * 1024 * 1024       # 4 GiB
MAX_FREE_MB = 1024 * 1024
_CALL_RE = re.compile(r'^(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{3,6}$')    # amateur call: letters and a digit


def getNew_ft_cfg() -> dict:
    return dict(
        rx_enabled=True,
        rx_policy='ask',
        rx_policy_headless='known',
        rx_allow_calls=[],
        rx_deny_calls=[],
        rx_max_size_kb=1024,
        rx_min_free_mb=50,
        rx_dir='',
    )


def base_call(call) -> str:
    """ 'md1abc-7' -> 'MD1ABC'; '' if it is no call """
    if not isinstance(call, str):
        return ''
    call = call.strip().upper().split('-')[0]
    if _CALL_RE.match(call):
        return call
    return ''


def _calls(raw) -> list:
    if not isinstance(raw, (list, tuple, set)):
        return []
    ret = []
    for call in raw:
        call = base_call(call)
        if call and call not in ret:
            ret.append(call)
        if len(ret) >= MAX_CALLS:
            break
    return ret


def _int(raw, default: int, lo: int, hi: int) -> int:
    if isinstance(raw, bool):
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    if lo <= val <= hi:
        return val
    return default


def normalize_ft_cfg(raw) -> dict:
    """ a valid copy of raw; never raises """
    default = getNew_ft_cfg()
    if not isinstance(raw, dict):
        return default
    ret = dict(raw)       # keeps unknown keys
    ret['rx_enabled'] = raw.get('rx_enabled') if isinstance(raw.get('rx_enabled'), bool) \
        else default['rx_enabled']
    pol = raw.get('rx_policy')
    ret['rx_policy'] = pol if pol in RX_POLICIES else default['rx_policy']
    pol = raw.get('rx_policy_headless')
    ret['rx_policy_headless'] = pol if pol in RX_POLICIES_HEADLESS else default['rx_policy_headless']
    ret['rx_allow_calls'] = _calls(raw.get('rx_allow_calls'))
    ret['rx_deny_calls'] = _calls(raw.get('rx_deny_calls'))
    ret['rx_max_size_kb'] = _int(raw.get('rx_max_size_kb'), default['rx_max_size_kb'], 0, MAX_SIZE_KB)
    ret['rx_min_free_mb'] = _int(raw.get('rx_min_free_mb'), default['rx_min_free_mb'], 0, MAX_FREE_MB)
    rx_dir = raw.get('rx_dir')
    ret['rx_dir'] = rx_dir if isinstance(rx_dir, str) and '\x00' not in rx_dir else default['rx_dir']
    return ret
