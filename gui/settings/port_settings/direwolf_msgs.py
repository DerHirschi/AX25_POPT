"""
Dire Wolf page: the check texts of the core as string_tab keys (user 29.12., KOORDINATION>DIREWOLF-65: no English
text and no internal key such as 'exe:' or 'gen.mycall:' in the window). Tk-free.

The checks (direwolf_gen.check_instance_cfg, direwolf.py file checks, ext.dw_check, ext.dw_conf) write
'<field>: <reason>' in English for the log. check_msg() turns one into (label key, reason key, args): the window
shows '<label>: <reason>' in the language of the GUI. A text no rule knows shows 'invalid value' at its field;
the test of this module triggers every text the checks write, so a new one without a rule fails there.
"""
import re

from cfg.logger_config import logger

FALLBACK = 'dw_why_value'
# field of a check text -> label key (string_tab); 'gen.<key>' -> 'dw_g_<key>'
_FIELD_LABELS = {
    'direwolf.conf': 'dw_conf', 'gen': 'dw_grp_gen', 'check': 'dw_grp_prog', 'profile': 'dw_name',
}
# matched whole (fullmatch, KOORDINATION>DIREWOLF-69: no '$', it lets a trailing '\n' through); re.S: a reason may
# run over lines
_FIELD_RE = re.compile(r'(direwolf\.conf|[a-z_]+(?:\.[a-z_0-9]+)?)(?:\s*:\s*|\s+)(.*)', re.S)
# (reason pattern, reason key): first match wins, the groups are the format args
_REASONS = tuple((re.compile(p), k) for p, k in (
    (r'^path of the direwolf(?: program|\.conf) missing|^settings missing', 'dw_why_missing'),
    (r'^absolute path required', 'dw_why_abs'),
    (r"^'(.*)' not allowed", 'dw_why_forbidden'),
    (r'^(?:file )?not found', 'dw_why_not_found'),
    (r'^not executable', 'dw_why_not_exec'),
    (r'^anyone may change the program', 'dw_why_world_write'),
    (r'^anyone may write to the folder', 'dw_why_folder_write'),
    (r'^(?:a link, )?not a (?:plain )?file', 'dw_why_not_file'),
    (r'^too large', 'dw_why_too_large'),
    (r'^not readable|^\[Errno', 'dw_why_not_readable'),
    (r'^callsign of the port missing or invalid', 'dw_why_mycall'),
    (r'^TCP port of the PoPT port \((\d+)-(\d+)', 'dw_why_kiss_port'),
    (r'^0 \(from conf\) or 1-65535', 'dw_why_kiss_any'),
    (r'^line (\d+): ([A-Z]+) - ', 'dw_why_conf_tx'),
    (r'^KISSPORT 0 - ', 'dw_why_conf_kiss_off'),
    (r'^KISSPORT (\d+) - Dire Wolf takes only (\d+)-(\d+)', 'dw_why_conf_kiss_range'),
    (r'^(\d+) differs from KISSPORT (\d+)', 'dw_why_kiss_differs'),
    (r'^-1 \(off\) or GPIO number 0-999', 'dw_why_dcd_gpio'),
    (r'^GPIO number (\d+)-(\d+)\Z', 'dw_why_range'),
    (r'^GPIO only on Linux', 'dw_why_gpio_linux'),
    (r'^same GPIO as PTT', 'dw_why_same_gpio'),
    (r'^0 \(off\), 16, 32 or 64', 'dw_why_fx25'),
    (r'^-1 \(off\), 0 or 1', 'dw_why_il2p'),
    (r'^FX\.25 and IL2P together', 'dw_why_fec_both'),
    (r'^serial port like', 'dw_why_serial'),
    (r'^/dev/hidrawN or empty', 'dw_why_hidraw'),
    (r'^(?:receive )?audio device, e\.g\.', 'dw_why_adevice'),
    (r'^transmit audio device', 'dw_why_adevice_out'),
    (r"^only letters, digits, '_' and '-'", 'dw_why_name'),
    (r'^list of 1-8 waits', 'dw_why_backoff'),
    (r'^control characters not allowed', 'dw_why_ctrl'),
    (r"^'-c' is set by PoPT", 'dw_why_dash_c'),
    (r'^number required', 'dw_why_number'),
    (r'^(-?\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(?: s)?\Z', 'dw_why_range'),
    (r'^one of ([\d, ]+)\Z', 'dw_why_one_of'),
    (r'^(RTS) or (DTR)\Z', 'dw_why_either'),
    # wrong type or name in a stored config: only the field is worth telling
    (r'^one of [a-z0-9, ]+\Z|^\'.*\' is not |^list of strings required', FALLBACK),
))
# a whole text without a field (InstanceRefused.TEXT of direwolf_setup)
_WHOLE = ((re.compile(r'^Dire Wolf instance not stored: audio device refused'), 'dw_g_adevice', 'dw_why_adevice'),)
# 'check: <error>': the page's ext.dw_check query failed (direwolf_views), it is asked again
_CHECK_FAILED = 'dw_why_check_failed'


def label_key(field: str) -> str:
    """ string_tab key of the field name of a check text """
    if field in _FIELD_LABELS:
        return _FIELD_LABELS[field]
    if field.startswith('gen.'):
        return 'dw_g_' + field[4:]
    return 'dw_' + field


def check_msg(text) -> tuple:
    """ (label key, reason key, args) of a check text of the core; args are numbers and names only """
    text = str(text or '').strip()
    for pattern, label, key in _WHOLE:
        if pattern.search(text):
            return label, key, ()
    m = _FIELD_RE.fullmatch(text)
    if m is None:
        logger.debug(f"Direwolf check text without a field: {text[:120]!r}")
        return 'dw_grp_prog', FALLBACK, ()
    field, reason = m.group(1), m.group(2).strip()
    if field == 'check':
        return 'dw_grp_prog', _CHECK_FAILED, ()
    for pattern, key in _REASONS:
        found = pattern.search(reason)
        if found:
            return label_key(field), key, found.groups()
    logger.debug(f"Direwolf check text without a rule: {text[:120]!r}")
    return label_key(field), FALLBACK, ()


def check_line(get, text) -> str:
    """ '<label>: <reason>' of a check text in the language of get (string_tab lookup) """
    label, key, args = check_msg(text)
    return f"{get(label).rstrip(':')}: {get(key).format(*args)}"


RAW_KEY = 'dw_err_text'     # hint key whose one arg is a check text of the core (shown through check_line)


def hint_text(get, key: str, args) -> str:
    """ text of one hint (state tag, key, args) of the Dire Wolf page """
    if key == RAW_KEY and args:
        return check_line(get, args[0])
    return get(key).format(*args)
