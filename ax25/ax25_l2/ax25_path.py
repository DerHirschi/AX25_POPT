"""
Digipeater paths of AX.25 (layer 2, Tk-free).

duplicate_digi(via_calls) -> the first digi that occurs twice in a path ('' = none). The same station twice in one
path sends every frame twice over the same digi (live capture 22.12.: a 1200 Bd link over 'MD9DIG,MD9DIG', each
frame three times on the channel). Same station = same call and same SSID (SSID 0 is no SSID, case does not count,
a trailing '*' of a monitor string does not count). MD1ABC and MD1ABC-1 are two stations.
repeated_by_us(via_c_bits, call) -> the next digi to repeat is call and the entry right before it is call as well,
already repeated: our own transmission heard back (digi_check_and_encode sets H on such a pair at once).
collapse_adjacent(via_calls) -> the path without a digi repeated right after itself ('A,A,B' -> 'A,B').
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


def repeated_by_us(via_c_bits, call) -> bool:
    """ via_c_bits: [(call_str, h_bit)] (get_frame_conf()['via_calls_str_c_bit']). True if the first entry
        without H is call and the entry before it is call with H: we repeated this frame already. Repeating it
        again sends it twice (capture 22.12.: a node puts its call twice in a row) """
    own = norm_digi(call)
    prev = None
    for via, h_bit in via_c_bits or ():
        if not h_bit:
            return norm_digi(via) == own and prev is not None and norm_digi(prev[0]) == own and bool(prev[1])
        prev = (via, h_bit)
    return False


def collapse_adjacent(via_calls) -> list:
    """ the path without a digi that follows itself ('MD1NOD,MD1NOD,MD2XYZ' -> 'MD1NOD,MD2XYZ'), entries as
        given. A node that puts its call twice in a row (TNN, capture 22.12.) is reached over its call once """
    out = []
    for via in via_calls or ():
        if out and norm_digi(out[-1]) == norm_digi(via):
            continue
        out.append(via)
    return out
