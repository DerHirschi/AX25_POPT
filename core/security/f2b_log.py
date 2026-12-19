"""
PoPT security: optional fail2ban compatible log (user decision 8, default off).

PoPT cannot change the firewall of the host (no root). With this log the administrator can let a
real fail2ban block attackers in the kernel as well. One line per event / ban, e.g.

    2026-12-18 14:20:01 PoPT-Security: FAIL ip=203.0.113.7 service=axip kind=crc_error port=3
    2026-12-18 14:20:05 PoPT-Security: BAN ip=203.0.113.7 until=2026-12-18 14:30:05 rule=axip_garbage

fail2ban filter (doc/specs/security_api.txt):
    failregex = ^.* PoPT-Security: (FAIL|BAN) ip=<HOST> .*$
    datepattern = ^%%Y-%%m-%%d %%H:%%M:%%S

File: data/logs/security.log, rotated 5 MB x 3, written by its own logging handler (the logging
module serializes the writes; called from the security worker only).
"""
import logging
import os
import time
from logging.handlers import RotatingFileHandler

from cfg.constant import CFG_logging_path

LOG_NAME = 'PoPT.security.f2b'


class F2BLog:
    def __init__(self, path: str = ''):
        self._path = path or os.path.join(CFG_logging_path, 'security.log')
        self._logger = None

    @property
    def enabled(self) -> bool:
        return self._logger is not None

    def set_enabled(self, enabled: bool):
        if enabled and self._logger is None:
            try:
                os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
                handler = RotatingFileHandler(self._path, maxBytes=5 * 1024 * 1024, backupCount=3,
                                              encoding='utf-8')
            except OSError:
                return
            handler.setFormatter(logging.Formatter('%(asctime)s PoPT-Security: %(message)s',
                                                   datefmt='%Y-%m-%d %H:%M:%S'))
            log = logging.getLogger(LOG_NAME)
            log.handlers = [handler]
            log.setLevel(logging.INFO)
            log.propagate = False
            self._logger = log
        elif not enabled and self._logger is not None:
            for handler in list(self._logger.handlers):
                handler.close()
                self._logger.removeHandler(handler)
            self._logger = None

    def fail(self, ip: str, service: str, kind: str, port_id=-1):
        if self._logger is not None:
            self._logger.info(f'FAIL ip={ip} service={service} kind={kind} port={port_id}')

    def ban(self, ip: str, until: float, rule: str):
        if self._logger is not None:
            end = 'permanent' if not until else time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(until))
            self._logger.info(f'BAN ip={ip} until={end} rule={rule or "manual"}')

    def unban(self, ip: str):
        if self._logger is not None:
            self._logger.info(f'UNBAN ip={ip}')
