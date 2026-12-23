"""
Settings page "DX mode" (R43, KOORDINATION>GUI-121, config gap L1 of PRIO 53): Tk-free part.

dx_mode_cfg (cfg/dx_mode_cfg.py, DEV-Config/DEV-Core) had no local way for tail_min, max_min, nodes_factor,
beacons_off, bbs_fwd_off, ft_pause, text_variant and port_params - only the DX mode window set the ports and the
automatic start. This page edits exactly those keys and writes them through the core (DxMode.set_cfg: logged,
normalized there); without a core straight into POPT_CFG.set_dx_mode_cfg. Local only (LOCAL_ONLY_SECTIONS).

    form = form_from_cfg(cfg)                       numbers as text, port values {port: {key: text}}
    changes, errors = collect(form)                 errors [(field, string key, args)] - nothing is clamped quietly
    variant_names(station_text_cfgs)                text variants of all stations, sorted
"""
from cfg.dx_mode_cfg import LIMITS, PORT_PARAM_LIMITS, getNew_dx_mode_cfg
from cfg.station_text_cfg import valid_variant

PAGE_KEYS = ('tail_min', 'max_min', 'nodes_factor', 'beacons_off', 'bbs_fwd_off', 'ft_pause', 'text_variant',
             'port_params')
SWITCHES = ('beacons_off', 'bbs_fwd_off', 'ft_pause')
NUMBERS = ('tail_min', 'max_min', 'nodes_factor')
PORT_KEYS = ('paclen', 'maxframe', 'eax_maxframe')


def form_from_cfg(cfg) -> dict:
    cfg = dict(getNew_dx_mode_cfg(), **(cfg if isinstance(cfg, dict) else {}))
    form = {key: bool(cfg.get(key)) for key in SWITCHES}
    form.update({key: str(cfg.get(key)) for key in NUMBERS})
    form['text_variant'] = cfg.get('text_variant') or ''
    params = cfg.get('port_params') if isinstance(cfg.get('port_params'), dict) else {}
    form['port_params'] = {int(port): {key: str(values[key]) for key in PORT_KEYS if key in values}
                           for port, values in params.items() if isinstance(values, dict)}
    return form


def _int_in(text, low, high):
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return value if low <= value <= high else None


def collect(form: dict):
    """ form -> (changes for DxMode.set_cfg, errors). Empty port value = the port keeps its own value. """
    errors, changes = [], {}
    for key in SWITCHES:
        changes[key] = bool(form.get(key))
    for key in NUMBERS:
        low, high = LIMITS[key]
        value = _int_in(form.get(key), low, high)
        if value is None:
            errors.append((key, 'dxs_err_int', (f'dxs_{key}', low, high)))
        else:
            changes[key] = value
    variant = str(form.get('text_variant') or '').strip()
    if variant and not valid_variant(variant):
        errors.append(('text_variant', 'dxs_err_variant', (variant,)))
    else:
        changes['text_variant'] = variant
    params = {}
    for port, values in sorted((form.get('port_params') or {}).items()):
        clean = {}
        for key in PORT_KEYS:
            text = str((values or {}).get(key, '')).strip()
            if not text:
                continue
            low, high = PORT_PARAM_LIMITS[key]
            value = _int_in(text, low, high)
            if value is None:
                errors.append((f'{port}.{key}', 'dxs_err_port', (port, key.upper(), low, high)))
            else:
                clean[key] = value
        if clean:
            params[int(port)] = clean
    changes['port_params'] = params
    return changes, errors


def variant_names(station_text_cfgs) -> list:
    """ the text variants the stations have ({call: station text cfg}), sorted, no doubles """
    names = set()
    for cfg in (station_text_cfgs or {}).values():
        for name in (cfg or {}).get('variants') or ():
            if valid_variant(name):
                names.add(name)
    return sorted(names)


def changed(before: dict, form: dict) -> bool:
    """ the form differs from the stored settings (Cancel asks) """
    now, errors = collect(form)
    if errors:
        return True
    old, _errors = collect(form_from_cfg(before))
    return now != old
