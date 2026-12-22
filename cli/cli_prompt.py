"""
Prompt template of an own station (U1 gap list, decision 2 of DEV-CLI/SKIZZE_TNN_BEFEHLE_U1.md).
Tk-free. Stored in the station config under PROMPT_KEY; '' (default) = the PoPT prompt as before:

    <own call> (HH:MM:SS)>

Variables (case matters, longest names first):
    $ownCall   own call of the station      $destCall  call of the connected user
    $time      local time HH:MM:SS          $hhmm      local time HH:MM
    $utc       UTC time HH:MM               $date      local date YYYY-MM-DD

Only these variables are replaced, never the $variables of the C-text (no user data, no files).
The BOX CLI keeps its own BBS prompt (cliBOX.get_ts_prompt).
"""
from datetime import datetime, timezone

PROMPT_KEY = 'stat_parm_prompt'
PROMPT_MAX = 60
PROMPT_POPT = '$ownCall ($time)>'                   # = the PoPT prompt ('' renders the same)
PROMPT_TNN = '$destCall de $ownCall ($hhmm)>'        # like TNN: user de node (time)>
PRESETS = (PROMPT_POPT, PROMPT_TNN)
VARIABLES = '$ownCall $destCall $time $hhmm $utc $date'
_VARS = ('$destCall', '$ownCall', '$time', '$hhmm', '$utc', '$date')


def normalize_prompt(raw) -> str:
    """ One printable line of at most PROMPT_MAX characters; '' for anything else (= PoPT prompt) """
    if not isinstance(raw, str):
        return ''
    text = raw.strip()
    if len(text) > PROMPT_MAX or any(ch < ' ' or ch == '\x7f' for ch in text):
        return ''
    return text


def valid_prompt(raw) -> bool:
    """ For the settings window: empty, or a template normalize_prompt() keeps """
    return not str(raw or '').strip() or bool(normalize_prompt(raw))


def render_prompt(template: str, own_call: str, dest_call: str, now: datetime = None) -> str:
    """ The prompt line with a leading CR, like DefaultCLI.get_ts_prompt() """
    now = now or datetime.now()
    template = normalize_prompt(template)
    if not template:
        return f"\r{own_call} ({now.strftime('%H:%M:%S')})>"
    utc = now.astimezone(timezone.utc) if now.tzinfo else datetime.now(timezone.utc)
    values = {
        '$destCall': dest_call, '$ownCall': own_call,
        '$time': now.strftime('%H:%M:%S'), '$hhmm': now.strftime('%H:%M'),
        '$utc': utc.strftime('%H:%M'), '$date': now.strftime('%Y-%m-%d'),
    }
    out, i = [], 0
    while i < len(template):        # one pass: a replaced value is never read again
        for var in _VARS:
            if template.startswith(var, i):
                out.append(str(values[var]))
                i += len(var)
                break
        else:
            out.append(template[i])
            i += 1
    return '\r' + ''.join(out)
