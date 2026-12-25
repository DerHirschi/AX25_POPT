"""
Station texts of the remote config (prpAdminMod_config): the fields, limits and the check of a text, without
the config module (R62). Standard library only; prpAdminMod_config keeps every name as the same object.
"""
from collections import OrderedDict

STAT_TEXT_SUFFIX = OrderedDict([
    ('stat_parm_ctext',  '.ctx'),
    ('stat_parm_btext',  '.btx'),
    ('stat_parm_itext',  '.itx'),
    ('stat_parm_litext', '.litx'),
    ('stat_parm_atext',  '.atx'),
])
STAT_TEXT_MAX_CHARS = 4096
STAT_TEXT_MAX_BYTES = 8192


def clean_stat_text(value):
    """ -> (text, None) or (None, reason). CRLF becomes LF first, then every control character except CR,
    LF and TAB is refused (ESC, BEL, C1, DEL); limits on characters and UTF-8 bytes. """
    if not isinstance(value, str):
        return None, 'station text: expects a string'
    text = value.replace('\r\n', '\n')
    for ch in text:
        code = ord(ch)
        if (code < 32 and ch not in '\r\n\t') or 127 <= code < 160:
            return None, 'station text: control characters are not allowed'
    if len(text) > STAT_TEXT_MAX_CHARS:
        return None, f'station text: at most {STAT_TEXT_MAX_CHARS} characters'
    if len(text.encode('utf-8')) > STAT_TEXT_MAX_BYTES:
        return None, f'station text: at most {STAT_TEXT_MAX_BYTES} bytes'
    return text, None
