"""
First setup without GUI (console), counterpart of setup_wizard/wguiSetup_app.py.

Used when PoPT starts with --nogui and no setup was done yet. Values come from
the command line (--call, --name, --locator, --qth, --lang); missing values are
asked on the console if stdin is a terminal. Without a terminal (systemd) and
without --call the setup is not possible and run_console_setup() returns False.

The saving mirrors SetupWizardAPP._set_sysop_call()/_destroy_win().
No Tk dependency.
"""
import sys

from cfg.constant import CLI_TYP_BOX, CLI_TYP_NODE, CLI_TYP_SYSOP, LANG_IND
from cfg.default_config import getNew_station_cfg
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.ax25_fnc import validate_ax25Call


def _lang_from_str(lang):
    """ 'DE' / 'de' / '0' -> language index, None if unknown """
    if lang is None:
        return None
    lang = str(lang).strip().upper()
    if not lang:
        return None
    if lang.isdigit():
        ind = int(lang)
        return ind if ind in LANG_IND.values() else None
    return LANG_IND.get(lang, None)


def _clean_call(call):
    return str(call or '').upper().replace(' ', '').replace('\n', '')


def _ask(prompt, default='', input_fnc=input):
    try:
        ret = input_fnc(f"{prompt} [{default}]: " if default else f"{prompt}: ")
    except EOFError:
        return default
    ret = (ret or '').strip()
    return ret or default


# --setup --cli (H5): CLI of the first station, SYSOP as before; UserDB TYP of that entry
SETUP_CLI = {'SYSOP': (CLI_TYP_SYSOP, 'SYSOP'), 'NODE': (CLI_TYP_NODE, 'NODE'), 'BOX': (CLI_TYP_BOX, 'BBS')}


def save_setup(call: str, name='', locator='', qth='', lang=None, cli=None, regio=None, out=None):
    """ Writes the sysop station like the GUI wizard. Returns False on an invalid call, CLI or region.
        cli: 'SYSOP' (default), 'NODE' or 'BOX' (H5). GCV-106: with BOX the BBS call (= call, if none is set) and
        regio (--regio, hierarchical address) are set as well; out gets the note when the region is missing """
    from UserDB.UserDBmain import USER_DB
    cli_word = str(cli or 'SYSOP').strip().upper()
    if cli_word not in SETUP_CLI:
        logger.error(f"Console-Setup: unknown CLI '{cli_word}' (known: {', '.join(SETUP_CLI)})")
        return False
    cli_typ, db_typ = SETUP_CLI[cli_word]
    call = _clean_call(call)
    if not validate_ax25Call(call):
        logger.error(f"Console-Setup: invalid call '{call}'")
        return False
    from bbs import bbs_console_box as box
    regio, error = box.check(regio)
    if regio and cli_word != 'BOX':
        error = '--regio only goes with --cli BOX'
    if error:
        logger.error(f"Console-Setup: {error}")
        return False
    if lang is not None:
        POPT_CFG.set_guiCFG_language(int(lang))
    lang_ind = POPT_CFG.get_guiCFG_language()
    if locator:
        POPT_CFG.set_guiCFG_locator(str(locator))
    if qth:
        POPT_CFG.set_guiCFG_qth(str(qth))
    if POPT_CFG.get_stat_CFG_fm_call(call):
        logger.warning(f"Console-Setup: Sysop-Call({call}) already in CFG")
    else:
        name = str(name or '').replace(' ', '').replace('\n', '')
        stat_cfg = getNew_station_cfg()
        stat_cfg['stat_parm_Call'] = str(call)
        stat_cfg['stat_parm_Name'] = str(name)
        stat_cfg['stat_parm_cli']  = cli_typ
        POPT_CFG.set_stat_CFG_fm_conf(stat_cfg)
        user_db_ent = USER_DB.get_entry(call, add_new=True)
        if user_db_ent:
            user_db_ent.Name     = str(name)
            user_db_ent.TYP      = db_typ
            user_db_ent.QTH      = str(qth or '')
            user_db_ent.LOC      = str(locator or '')
            user_db_ent.Language = int(lang_ind)
            # CORE>CLI-11: with a console tool PoPT ends without its own UserDB save - save here (twice is harmless)
            USER_DB.save_data()
    notes = box.set_box(POPT_CFG, call, regio) if cli_word == 'BOX' else []     # GCV-106: bbs_main in the main cfg
    POPT_CFG.set_first_setup(True)
    POPT_CFG.save_MAIN_CFG_to_file()
    logger.info(f"Console-Setup: done, station {call} ({cli_word})")
    for note in notes:
        logger.warning(f"Console-Setup: {note}")
        if out is not None:
            print(f"Note: {note}", file=out)
    return True


def run_console_setup(args=None, interactive=None, input_fnc=input, out=None):
    """
    args: argparse.Namespace (call, name, locator, qth, lang) or None
    interactive: None = ask if stdin is a terminal
    Returns True if the setup is saved.
    """
    out = out or sys.stdout
    call    = getattr(args, 'call', None)
    name    = getattr(args, 'name', None)
    locator = getattr(args, 'locator', None)
    qth     = getattr(args, 'qth', None)
    lang    = _lang_from_str(getattr(args, 'lang', None))
    if interactive is None:
        interactive = bool(getattr(sys.stdin, 'isatty', lambda: False)())

    if interactive:
        print("PoPT first setup (no GUI). Empty input keeps the value in [].", file=out)
        while True:
            call = _clean_call(_ask("Sysop call (e.g. MD1ABC)", _clean_call(call), input_fnc))
            if validate_ax25Call(call):
                break
            print("Invalid call.", file=out)
            call = None
        name    = _ask("Name", name or '', input_fnc)
        locator = _ask("Locator", locator or POPT_CFG.get_guiCFG_locator() or '', input_fnc)
        qth     = _ask("QTH", qth or POPT_CFG.get_guiCFG_qth() or '', input_fnc)
        lang_keys = '/'.join(LANG_IND.keys())
        cur_lang  = lang if lang is not None else POPT_CFG.get_guiCFG_language()
        cur_key   = next((k for k, v in LANG_IND.items() if v == cur_lang), 'EN')
        while True:
            lang = _lang_from_str(_ask(f"Language ({lang_keys})", cur_key, input_fnc))
            if lang is not None:
                break
            print("Unknown language.", file=out)
    elif not call:
        logger.error("Console-Setup: no setup yet and no terminal. Start once with --call <CALL> "
                     "(optional --name --locator --qth --lang) or with the GUI.")
        return False

    return save_setup(call, name=name, locator=locator, qth=qth, lang=lang, cli=getattr(args, 'cli', None),
                      regio=getattr(args, 'regio', None), out=out)
