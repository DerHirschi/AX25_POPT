"""
Digipeater paths of AX.25 (layer 2, Tk-free).

duplicate_digi(via_calls) -> the first digi that occurs twice in a path ('' = none). The same station twice in one
path sends every frame twice over the same digi (live capture 22.12.: a 1200 Bd link over 'MD9DIG,MD9DIG', each
frame three times on the channel). Same station = same call and same SSID (SSID 0 is no SSID, case does not count,
a trailing '*' of a monitor string does not count). MD1ABC and MD1ABC-1 are two stations.
"""


def norm_digi(call) -> str:
    """ 'md9dig-0*' -> 'MD9DIG'; a Call object (call_str) or a string """
    call = str(getattr(call, 'call_str', call) or '').strip().upper().rstrip('*')
    return call[:-2] if call.endswith('-0') else call


def duplicate_digi(via_calls) -> str:
    """ the first digi that is in the path a second time, as norm_digi writes it; '' if every digi is there once """
    seen = set()
    for via in via_calls or ():
        call = norm_digi(via)
        if not call:
            continue
        if call in seen:
            return call
        seen.add(call)
    return ''
