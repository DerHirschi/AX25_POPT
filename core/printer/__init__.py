"""
Printer output for old dot matrix and line printers (DEV-TNC, R40 stage 1; sketch planung/DRUCKER/
SKIZZE_NADELDRUCKER.md). Tk-free. Settings: POPT_CFG.get_printer_cfg() (cfg/printer_cfg.py).

For the GUI (DEV-GUI, review GUI>TNC-4):
  printer_configured(cfg=None) -> bool         printer on and its target set (button 'Print' greyed out else)
  print_job(data, cfg=None) -> (ok, err_key)   bytes to the printer; BLOCKS up to ~30 s: worker thread only
  print_text(text, cfg=None, title=None)       text formatted with the settings, then print_job
  test_page(cfg=None) -> (ok, err_key)         a test page with the settings cfg (also not saved ones, also
                                               while 'on' is off: the sysop tries the target first)
err_key: '' on success, else a string table key 'prn_err_<key>' (core/printer/sinks.py: missing, denied, paper,
offline, timeout, lpr_missing, lpr_failed, error, and off, no_target, busy).

print_job puts the control codes of the settings around the data (reset, character set, condensed; core/
printer/escp.py); of the data itself only control bytes are removed (all but TAB, LF, CR, FF: the QSO export
holds received text, which must never drive the printer), the layout stays as it is. Jobs of several threads
do not interleave: one job at a time, a second waits at most BUSY_WAIT_S.
"""
import threading

from cfg.logger_config import logger
from cfg.printer_cfg import normalize_printer_cfg, target_ready
from core.printer import sinks, text as printer_text

BUSY_WAIT_S = sinks.WRITE_TIMEOUT_S + 5
_JOB_LOCK = threading.Lock()


def _cfg(cfg):
    if cfg is None:
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_printer_cfg()
    return normalize_printer_cfg(cfg)


def printer_configured(cfg=None) -> bool:
    cfg = _cfg(cfg)
    return bool(cfg['on']) and target_ready(cfg)


def _send(data: bytes, cfg: dict, what: str, need_on: bool = True):
    if need_on and not cfg['on']:
        return False, 'prn_err_off'
    if not target_ready(cfg):
        return False, 'prn_err_no_target'
    if not _JOB_LOCK.acquire(timeout=BUSY_WAIT_S):
        return False, 'prn_err_busy'
    try:
        sinks.write(cfg, data)
    except sinks.PrintError as ex:
        logger.warning(f"Printer: {what} to {cfg['target']} failed: {ex.key}{': ' + ex.detail if ex.detail else ''}")
        return False, 'prn_err_' + ex.key
    except Exception as ex:      # noqa: BLE001 - the worker thread must get an answer, never an exception
        logger.error(f"Printer: {what} to {cfg['target']} failed: {ex!r}", exc_info=True)
        return False, 'prn_err_error'
    finally:
        _JOB_LOCK.release()
    logger.info(f"Printer: {what} printed ({len(data)} bytes, {cfg['target']})")
    return True, ''


def print_job(data: bytes, cfg=None):
    cfg = _cfg(cfg)
    data = printer_text.clean_bytes(data or b'')
    return _send(printer_text.wrap_control(data, cfg), cfg, 'job')


def print_text(text: str, cfg=None, title=None):
    cfg = _cfg(cfg)
    return _send(printer_text.format_text(text, cfg, title), cfg, 'text')


def test_page(cfg=None):
    cfg = _cfg(cfg)
    data = printer_text.format_text(printer_text.test_page_text(cfg), cfg, title='PoPT')
    return _send(data, cfg, 'test page', need_on=False)     # also before the printer is switched on
