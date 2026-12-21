"""
Profiles of managed programs and loading of instances from the config
(list of dicts, key 'ext_process' - schema owned by DEV-Config).

Invalid instances are skipped with a report; nothing raises into the core start.
No Tk dependency, stdlib only (Python >= 3.8).
"""
from typing import Dict, List

from cfg.logger_config import logger
from core.ext_process import direwolf

PROFILES = {
    direwolf.PROFILE: direwolf,
}


def check_cfg(cfg: dict, check_files: bool = True):
    """ (errors, warnings, info) for one instance config """
    prof = PROFILES.get(cfg.get('profile', ''))
    if prof is None:
        return [f"profile: unknown '{cfg.get('profile', '')}'"], [], None
    return prof.check_instance_cfg(cfg, check_files=check_files)


def prepare_cfg(cfg: dict, port_cfg=None):
    """ (cfg to build the spec from, errors): profile step after the check, e.g. write a
        generated conf (Dire Wolf conf_mode 'popt'). port_cfg: the port being initialised. """
    prep = getattr(PROFILES.get(cfg.get('profile', '')), 'prepare_instance', None)
    if prep is None:
        return cfg, []
    try:
        return prep(cfg, port_cfg=port_cfg) if port_cfg is not None else prep(cfg)
    except Exception as ex:
        return cfg, [f"prepare failed: {ex!r}"]


def load_instances(manager, cfg_list: List[dict], check_files: bool = True) -> Dict[str, dict]:
    """ Add all valid instances to the manager. Returns {name: {errors, warnings, loaded}} """
    report = {}
    for i, cfg in enumerate(cfg_list or []):
        if not isinstance(cfg, dict):
            report[f'#{i}'] = dict(errors=['not a dict'], warnings=[], loaded=False)
            continue
        name = cfg.get('name', f'#{i}')
        if not isinstance(name, str):
            name = f'#{i}'
        errors, warnings, info = check_cfg(cfg, check_files=check_files)
        if not errors and manager.get_instance(name) is not None:
            errors.append('name: used twice')
        loaded = False
        if not errors and check_files:
            cfg, prep_errors = prepare_cfg(cfg)
            errors.extend(prep_errors)
        if not errors:
            spec = PROFILES[cfg['profile']].build_spec(cfg, info)
            manager.add_instance(spec)
            loaded = True
        for w in warnings:
            logger.warning(f"ExtProc {name}: {w}")
        for e in errors:
            logger.error(f"ExtProc {name}: {e} - instance not loaded")
        key = name if name not in report else f'{name}#{i}'
        report[key] = dict(errors=errors, warnings=warnings, loaded=loaded)
    return report
