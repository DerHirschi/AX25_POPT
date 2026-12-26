"""
KOORDINATION>BBS-151 (2): texts of the sysop PNs of the box in the language of the station (gui_lang), from
cfg/string_tab_bbs_spn.py. Never raises: a missing key or a translation that does not take the fields falls back
to English (logged once by the string table, here at WARNING), so a note to the sysop is never lost for a text.
"""
import logging

from cfg.logger_config import logger

LANG_EN = 1


def station_lang() -> int:
    """ the language of the station (index of the string table); English on any error """
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except Exception:       # noqa: BLE001  a sysop note must not fail for the language
        return LANG_EN


def spn(key: str, *fields, lang=None) -> str:
    """ the text `key` in the station language (or `lang`), its numbered fields filled """
    from fnc.str_fnc import get_strTab
    lang = station_lang() if lang is None else lang
    try:
        return get_strTab(key, lang).format(*fields)
    except (IndexError, KeyError, ValueError) as ex:
        logger.log(logging.WARNING, f"BBS sysop text {key!r} language {lang}: {ex!r}, English taken")
    try:
        return get_strTab(key, LANG_EN).format(*fields)
    except (IndexError, KeyError, ValueError):
        return ' '.join([str(key)] + [str(f) for f in fields])


def label(key: str) -> str:
    """ a GUI text (e.g. a checkbox label the note names) in the same language as the note """
    from fnc.str_fnc import get_strTab
    return get_strTab(key, station_lang())
