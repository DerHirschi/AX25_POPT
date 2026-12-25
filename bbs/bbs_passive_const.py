"""
Settings keys of the passive forward and its call normalizer (R62 BBS-146): constants and pure helpers for the
settings GUI (S2). bbs.bbs_passive_fwd keeps the old names (the same objects).
"""
CFG_ON       = 'passive_fwd'            # main switch, off by default
CFG_CALLS    = 'passive_fwd_calls'      # listed stations (base calls), empty by default
CFG_HOLD_P   = 'passive_fwd_hold_p'     # hold private mail until the sysop releases it, on by default


def base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def norm_calls(calls) -> list:
    """ Settings text / list -> sorted base calls (letters and digits only) """
    if isinstance(calls, str):
        calls = calls.replace(',', ' ').split()
    out = set()
    for call in calls or []:
        call = base_call(call)
        if call and call.isalnum() and len(call) <= 6:
            out.add(call)
    return sorted(out)
