"""
Port settings, dialog "Automatic..." of the timing automatic (P99 (2) step 2): the Tk-free part (B-0049) - the
dialog's fields from the port config and back, with the checks. Only the constants of
core/ext_process/timing_auto_const.py; nothing of the core is loaded (S2).
"""
from typing import List, Tuple

from core.ext_process.timing_auto_const import AUTO_KEY, AUTO_KEYS, HARD, LIMIT_PREFIX


def form_from_cfg(port_cfg: dict) -> dict:
    """ the dialog's fields: {'on': bool, '<key>_min': text, '<key>_max': text}; -1 / missing shows as '' """
    cfg = port_cfg if isinstance(port_cfg, dict) else {}
    form = {'on': cfg.get(AUTO_KEY) is True}
    for key in AUTO_KEYS:
        for end in ('min', 'max'):
            value = cfg.get(f'{LIMIT_PREFIX}{key}_{end}', -1)
            form[f'{key}_{end}'] = str(value) if type(value) is int and value >= 0 else ''
    return form


def collect_form(form: dict) -> Tuple[dict, List[Tuple[str, tuple]]]:
    """ dialog fields -> ({port config key: value}, errors [(row key, (low, high))]). Empty = -1 (no limit); a row
        needs both limits or none, each an int in HARD, lowest <= highest. With errors nothing may be stored """
    values = {AUTO_KEY: form.get('on') is True}
    errors = []
    for key in AUTO_KEYS:
        texts = [str(form.get(f'{key}_{end}', '') or '').strip() for end in ('min', 'max')]
        if texts == ['', '']:
            pair = (-1, -1)
        else:
            try:
                pair = tuple(int(t, 10) for t in texts)
            except ValueError:
                pair = None
            hard_low, hard_high = HARD[key]
            if pair is None or not all(hard_low <= v <= hard_high for v in pair) or pair[0] > pair[1]:
                errors.append((key, HARD[key]))
                continue
        values[f'{LIMIT_PREFIX}{key}_min'], values[f'{LIMIT_PREFIX}{key}_max'] = pair
    return values, errors
