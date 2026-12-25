"""
R58 (KOORDINATION>CONFIG-80/82): facade area printer - what the printer settings page has the core do.

    printer.test_page(cfg)   command, slow (the printer may block up to ~30 s), result: '' printed, else the
                             string table key 'prn_err_<key>' (core/printer/sinks.py). cfg: the settings of the
                             form, also not saved ones (the sysop tries the target first); the core normalizes
                             them (cfg/printer_cfg.normalize_printer_cfg: unknown keys dropped, ranges).

admin, local only. Fail-closed for the target of a test page from the caller: a raw device must be a device
path (POSIX: below /dev/, never a regular file - the device write opens without truncating and would overwrite
the start of a file); a file target appends only. Owner: DEV-Config (DEV-TNC owns core/printer).
Tk-free (Python >= 3.8).
"""
import os

from cfg.printer_cfg import normalize_printer_cfg
from core.ui_port.commands import command

DEV_PREFIX = '/dev/'


def checked_cfg(cfg: dict, is_posix=None, isfile=os.path.isfile) -> dict:
    """ the normalized printer config of a test page, or ValueError when its target may not be written """
    if not isinstance(cfg, dict):
        raise ValueError('cfg: dict')
    conf = normalize_printer_cfg(cfg)
    posix = (os.name != 'nt') if is_posix is None else is_posix
    if conf['target'] == 'device' and posix and conf['device']:        # empty: test_page says no target
        path = os.path.normpath(conf['device'] or '')
        if not path.startswith(DEV_PREFIX) or isfile(path):
            raise ValueError(f'device: a device below {DEV_PREFIX}')
        conf['device'] = path
    return conf


@command('printer.test_page', role='admin', slow=True, local_only=True, result=True, args={'cfg': dict}, key='')
def _test_page(core, cfg):
    """ a test page with the settings cfg (also not saved ones): '' printed, else the error key prn_err_* """
    from core.printer import test_page
    ok, err_key = test_page(checked_cfg(cfg))
    return '' if ok else str(err_key or 'prn_err_error')
