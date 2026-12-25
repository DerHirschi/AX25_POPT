"""
Mail footer config (PRIO 90, doc/protokolle/bbs_mail_fusszeile.md 6.1). Tk-free, built like pms_compose_cfg.
Key 'pms_footer' (section 'bbs'):

    on            the block at all                                       default on
    full_version  sw = full VER (2.127.80); off: main version (2.127)    default on (user decision E1)
    machine       the machine line                                       default on
    bl            also on bulletins                                      default on
    auto          also on automatic mails of the station                 default on
    extra         one sysop line, checked by bbs_mail_footer.check_extra default ''

Per station; users of the box or webmail cannot switch it off (E5). Older configs get the factory values.
"""
import logging

from cfg.log_helpers import Throttle, log_throttled

KEY = 'pms_footer'
BOOL_FIELDS = ('on', 'full_version', 'machine', 'bl', 'auto')
_log = logging.getLogger('PoPT')
THROTTLE = Throttle()


def default_config() -> dict:
    return {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}


def normalize(cfg) -> dict:
    """ a complete, valid copy; broken values give the factory values, a broken extra '' (one throttled log line,
        never with the text: spec 5.1 / 6.4) """
    from bbs.bbs_mail_footer import check_extra
    ret = default_config()
    if not isinstance(cfg, dict):
        if cfg is not None:
            log_throttled(_log, logging.WARNING, ('pms_footer_cfg', 'type'),
                          "Mail footer: config pms_footer unreadable - factory values", throttle=THROTTLE)
        return ret
    for key in BOOL_FIELDS:
        if isinstance(cfg.get(key), bool):
            ret[key] = cfg[key]
    extra = cfg.get('extra', '')
    if extra not in ('', None):
        ret['extra'] = check_extra(extra)
        if not ret['extra']:
            log_throttled(_log, logging.WARNING, ('pms_footer_cfg', 'extra'),
                          "Mail footer: the extra line of pms_footer is invalid and left out", throttle=THROTTLE)
    return ret
