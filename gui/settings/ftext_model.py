"""
Tk-free model of the settings tab "F-Text" (K7, gui/settings/guiFTextSettings.py).

F-texts are stored per key F1..F12 as (bytes, encoding) in gui_main_parm['gui_f_text_tab']
(POPT_CFG.get_f_text_fm_id / set_f_text_f_id). The tab edits them as str.

    form = form_from_cfg(get_f_text)                 # {f_id: {'text': str, 'enc': str}}
    result, errors = collect(form)                   # {f_id: (bytes, enc)}
    changed_ids(result, get_f_text)                  # f_ids whose (bytes, enc) differ

Characters the chosen encoding cannot hold are an error (before: silently dropped).
errors: list of (field, string key, format args) like gui/settings/port_settings.
"""
from cfg.constant import ENCODINGS

F_IDS = tuple(range(1, 13))         # F1..F12 (the main menu offers all twelve on every OS)
DEFAULT_ENCODING = 'UTF-8'


def _stored(get_f_text, f_id: int):
    try:
        text, enc = get_f_text(f_id)
    except (TypeError, ValueError):
        return b'', DEFAULT_ENCODING
    if isinstance(text, str):
        text = text.encode(enc if enc in ENCODINGS else DEFAULT_ENCODING, 'ignore')
    return bytes(text or b''), enc if enc in ENCODINGS else DEFAULT_ENCODING


def form_from_cfg(get_f_text) -> dict:
    form = {}
    for f_id in F_IDS:
        text, enc = _stored(get_f_text, f_id)
        form[f_id] = dict(text=text.decode(enc, 'ignore'), enc=enc)
    return form


def bad_chars(text: str, enc: str) -> list:
    """ Characters of text the encoding cannot hold (each once, in order). """
    if enc not in ENCODINGS:
        return []
    bad = []
    for char in text:
        if char in bad:
            continue
        try:
            char.encode(enc)
        except UnicodeEncodeError:
            bad.append(char)
    return bad


def byte_count(text: str, enc: str) -> int:
    """ Size of the text in the encoding (characters it cannot hold count as one byte). """
    try:
        return len(text.encode(enc if enc in ENCODINGS else DEFAULT_ENCODING, 'replace'))
    except LookupError:
        return len(text)


def collect(form: dict):
    """ form -> ({f_id: (bytes, enc)}, errors) """
    result, errors = {}, []
    for f_id in F_IDS:
        entry = form.get(f_id, {})
        text = str(entry.get('text', ''))
        enc = entry.get('enc', DEFAULT_ENCODING)
        if enc not in ENCODINGS:
            errors.append(('ftext_%d' % f_id, 'cfg_ft_err_encoding', (f_id, enc)))
            continue
        bad = bad_chars(text, enc)
        if bad:
            errors.append(('ftext_%d' % f_id, 'cfg_ft_err_chars', (f_id, enc, ' '.join(bad[:10]))))
            continue
        result[f_id] = (text.encode(enc), enc)
    return result, errors


def changed_ids(result: dict, get_f_text) -> list:
    return [f_id for f_id, value in sorted(result.items()) if value != _stored(get_f_text, f_id)]
