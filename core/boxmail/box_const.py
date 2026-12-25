"""
Limits and the box key of the box mail (R62 BBS-146): constants and one pure helper for gui/boxmail (S2).
core.boxmail.store and core.boxmail.observer keep the old names (the same objects).
"""
MAX_MSG_BYTES = 64 * 1024  # one mail
MAX_BOXES = 50             # box folders per own call; only folders without stored mails go (security hunt r42)


def box_key(call: str) -> str:
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call
