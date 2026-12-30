"""
Routing stability: the PN to the own sysop (audit B15, doc/protokolle/ROUTING_STABILITAET.md 7.6, sketch F5).

Stability notes an event when a neighbour is demoted (7.1) or goes into quarantine (7.5) automatically, at most one
per neighbour call and day, only with the switch sysop_pn (off by default). The routing minute task takes them
(Stability.take_pn) and hands each to the BBS: popt.get_bbs().queue_system_pn(bbs.sysop_call(), topic, text)
(DEV-BBS, BBS>PRP-3: thread safe, local only, never forwarded). No BBS, no sysop call, a full queue or an error:
nothing is sent, one throttled INFO, the event is not kept.

Text in the station's language (cfg/string_tab_routing.py, 11 languages), lines of at most 79 characters; the topic
in English upper case for all (Latin-1, BBS). Only node calls and numbers - no user call, no address.

Tk-free, Python >= 3.8. message() is pure; send() does the hand-over.
"""
import logging
import textwrap

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.string_tab_routing import STR_TABLE_ROUTING

LINE_MAX = 79
LANG_EN = 1                     # cfg.constant.LANG_IND
TOPICS = {'demoted': 'DEMOTED', 'quarantine': 'QUARANTINE'}


def _tr(key: str, lang: int, **params) -> str:
    texts = STR_TABLE_ROUTING[key]
    raw = texts[lang] if isinstance(lang, int) and 0 <= lang < len(texts) else texts[LANG_EN]
    return raw.format(**params)


def message(event: dict, lang: int) -> tuple:
    """ (topic, text) of one event {'call', 'port', 'cause', 'hits', 'threshold', 'quiet'} """
    quar = event.get('cause') == 'quarantine'
    params = dict(call=event['call'], port=int(event.get('port', 0)), hits=int(event.get('hits', 0)),
                  threshold=int(event.get('threshold', 0)), quiet=int(event.get('quiet', 0)))
    keys = (('rt_stab_pn_head_quar', 'rt_stab_pn_hits', 'rt_stab_pn_what_quar') if quar else
            ('rt_stab_pn_head_dem', 'rt_stab_pn_hits', 'rt_stab_pn_what_dem', 'rt_stab_pn_dem_once'))
    keys += ('rt_stab_pn_look', 'rt_stab_pn_stop')
    lines = []
    for index, key in enumerate(keys):
        lines += textwrap.wrap(_tr(key, lang, **params), LINE_MAX) or ['']
        if index == 0:
            lines.append('')
    return f'ROUTING: {event["call"]} {TOPICS["quarantine" if quar else "demoted"]}', '\n'.join(lines) + '\n'


def station_lang() -> int:
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except Exception:       # noqa: BLE001  no settings (tests, start-up): English
        return LANG_EN


def send(popt, events, lang=None) -> int:
    """ hands the events to the BBS; the number queued. Never raises (7.6: nothing sent, one throttled INFO) """
    if not events:
        return 0
    try:
        bbs = popt.get_bbs() if popt is not None else None
        sysop = str(bbs.sysop_call() or '').strip() if bbs is not None else ''
    except Exception as ex:     # noqa: BLE001  no BBS: nothing sent
        bbs, sysop = None, ''
        log_throttled(logger, logging.INFO, 'stab_pn_bbs', f'Routing stability: no sysop PN, BBS: {ex!r}')
    if bbs is None or not sysop:
        log_throttled(logger, logging.INFO, 'stab_pn_none',
                      f'Routing stability: {len(events)} sysop PN(s) not sent: no BBS or no sysop call')
        return 0
    lang = station_lang() if lang is None else lang
    sent = 0
    for event in events:
        try:
            topic, text = message(event, lang)
            if bbs.queue_system_pn(sysop, topic, text):
                sent += 1
                logger.info(f'Routing stability: sysop PN about neighbour {event["call"]} ({event["cause"]})')
            else:
                log_throttled(logger, logging.INFO, 'stab_pn_refused', 'Routing stability: sysop PN refused by BBS')
        except Exception as ex:     # noqa: BLE001  one event lost, never the minute task
            log_throttled(logger, logging.INFO, 'stab_pn_err', f'Routing stability: sysop PN lost: {ex!r}')
    return sent
