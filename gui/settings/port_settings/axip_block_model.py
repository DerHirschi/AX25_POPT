"""
Port settings, AXIP block (R46, KOORDINATION>GUI-2-34; send path DEV-AX25 26b3b2e1b, schema cfg/schema/ax25.py):
* parm_axip_watch_block: drop unsolicited frames to a peer that is reachable only shortly after its own transmission
  (finding C of the AXIP watch), off by default;
* parm_axip_block_after / _for (min) and parm_axip_block_answer_s (s): its times, limits from port_limits.
Only sending into the void is held back: answers within the window and all incoming frames go through.
Tk-free; the widgets sit in the AXIP connection row of tab.py (_build_link), second line. Like link_model, a value
the user did not change is not written back, so an unchanged port saves byte-identical.
"""
from ax25.ax25_ports.port_limits import PORT_LIMITS

GROUP = 'axip_link'         # the AXIP group of link_model: the fields show for AXIP ports only
BOOL_FIELD = ('axip_block', 'parm_axip_watch_block')
INT_FIELDS = (('axip_block_after', 'parm_axip_block_after', 'min'),
              ('axip_block_for', 'parm_axip_block_for', 'min'),
              ('axip_block_answer', 'parm_axip_block_answer_s', 's'))
DEFAULTS = dict(parm_axip_watch_block=False, parm_axip_block_after=30, parm_axip_block_for=60,
                parm_axip_block_answer_s=30)
# text keys (cfg/string_tab_pipe.py, DEV-GUI-2)
FIELD_LABELS = dict(axip_block='psb_axip_block', axip_block_after='psb_axip_block_after',
                    axip_block_for='psb_axip_block_for', axip_block_answer='psb_axip_block_answer')


def _stored(cfg: dict, key: str):
    return cfg.get(key, DEFAULTS[key])


def form_of(cfg: dict) -> dict:
    form = {BOOL_FIELD[0]: bool(_stored(cfg, BOOL_FIELD[1]))}
    for field, key, _unit in INT_FIELDS:
        form[field] = str(_stored(cfg, key))
    return form


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def apply_to_cfg(new: dict, cfg: dict, form: dict, groups: set, errors: list = None):
    """ form -> new (port config, a copy of cfg), only for an AXIP port (groups of the type choice);
        errors: [(field, text key, format args)] like model.collect """
    if GROUP not in groups:
        return
    errors = [] if errors is None else errors
    field, key = BOOL_FIELD
    value = bool(form.get(field, _stored(cfg, key)))
    if value != bool(_stored(cfg, key)):
        new[key] = value
    for field, key, _unit in INT_FIELDS:
        text = str(form.get(field, _stored(cfg, key))).strip()
        if text == str(_stored(cfg, key)).strip():      # unchanged: the stored value stays as it is
            continue
        value = _int(text)
        low, high = PORT_LIMITS[key]
        if value is None:
            errors.append((field, 'tn_err_number', ()))
        elif not low <= value <= high:
            errors.append((field, 'tn_err_range', (low, high)))
        else:
            new[key] = value
