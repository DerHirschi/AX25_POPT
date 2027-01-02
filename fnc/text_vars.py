"""
The one '$name' replacement of PoPT's texts (beacons, station texts, rule texts), moved here from
automation/sensors.py for R83-2 (S2 guard, KOORDINATION nach1): the station settings preview (gui/settings/
station_text_model.example_text) replaces like the CLI without importing the sensor store. automation.sensors and
cli/StringVARS keep using it (automation.sensors.replace_vars is this function).
Standard library only (Python >= 3.8), no state, no Tk.
"""
import re

# a variable is the WHOLE name after '$' (review R19 S-A2): '$gpio1' must not eat '$gpio17'
_VAR_TOKEN = re.compile(r'\$([A-Za-z0-9_][A-Za-z0-9_.\-]*)')


def _cuts(token: str):
    """ the whole token first, then shorter only at '.' or '-' ('$cpuTemp.' at the end of a sentence,
    '$ver-1'); never inside a word ('$loadavg' is not '$load' + 'avg') """
    yield len(token)
    for idx in range(len(token) - 1, 0, -1):
        if token[idx] in '.-':
            yield idx


def replace_vars(text: str, lookup) -> str:
    """ ONE regex pass over the text: '$name' -> lookup(name) (str, None = not a variable, stays).
    Replaced values are not scanned again (a value with '$' cannot pull in another variable). """
    if '$' not in text:
        return text

    def _sub(match):
        token = match.group(1)
        for cut in _cuts(token):
            val = lookup(token[:cut])
            if val is not None:
                return str(val) + token[cut:]
        return match.group(0)
    return _VAR_TOKEN.sub(_sub, text)
