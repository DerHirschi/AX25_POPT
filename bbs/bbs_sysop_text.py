"""
KOORDINATION>BBS-151 (2): texts of the sysop PNs of the box in the language of the station (gui_lang), from
cfg/string_tab_bbs_spn.py. Never raises: a missing key or a translation that does not take the fields falls back
to English (logged once by the string table, here at WARNING), so a note to the sysop is never lost for a text.
"""
import logging

from cfg.logger_config import logger

LANG_EN = 1


LANGS = 11                  # DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_BAD_LANG_LOGGED = set()


def station_lang() -> int:
    """ the language of the station (index of the string table); English on any error and for a value outside
        0..LANGS-1 (GUI-2>KOORDINATION-186 NIT 2: else the key itself was sent), logged once per value """
    try:
        from cfg.popt_config import POPT_CFG
        lang = int(POPT_CFG.get_guiCFG_language())
    except Exception:       # noqa: BLE001  a sysop note must not fail for the language
        return LANG_EN
    if 0 <= lang < LANGS:
        return lang
    if lang not in _BAD_LANG_LOGGED and len(_BAD_LANG_LOGGED) < 20:
        _BAD_LANG_LOGGED.add(lang)
        logger.warning(f"BBS sysop text: station language {lang} unknown, English taken")
    return LANG_EN


LINE_MAX = 79


def wrap_lines(text: str, width: int = LINE_MAX) -> str:
    """ GUI-2>KOORDINATION-186 NIT 1: every CR line of a sysop PN at most `width` characters (at a blank if there is
        one); LF / CR LF count as CR """
    from fnc.str_fnc import zeilenumbruch
    text = str(text or '').replace('\r\n', '\r').replace('\n', '\r')
    return '\r'.join(zeilenumbruch(line, width, '\r') for line in text.split('\r'))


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
