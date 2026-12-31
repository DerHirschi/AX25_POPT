"""
GCV-106 (Lücken-Audit L83-3, Blackbox E18.35): a box set up only at the console (--setup --cli BOX,
--add-station CALL --cli BOX) got no BBS call and no region (bbs_main.user / regio) and answered
"BBS not set up yet". Both ways now set the BBS call to the station's call (when no BBS call is set yet: one box
per PoPT) and the region given with --regio (checked like the BBS settings, bbs_cfg_check.check_regio). Without a
region the closing line says that it is missing and how to set it.
Only the config dict is changed here; the console tools write the main config themselves.
"""
from bbs.bbs_cfg_check import check_regio
from fnc.str_fnc import get_strTab

REGIO_EXAMPLE = '#HH.DEU.EU'
EN = 1                  # string table index: console texts are English
UNSET_CALLS = ('', 'NOCALL')   # bbs_main.user of a new config (getNew_BBS_cfg) = no BBS call yet


def check(regio) -> tuple:
    """ --regio -> (normalized, error text); '' / None: ('', '') - no region given """
    norm, key = check_regio(regio)
    if not key:
        return norm, ''
    return norm, f"--regio: {get_strTab(key, EN).format(norm)}"


def missing_hint(call: str) -> str:
    return (f"The box answers only once its region is set (hierarchical address, e.g. {REGIO_EXAMPLE}): "
            f"python3 PoPT.py --setup --call {call} --cli BOX --regio '{REGIO_EXAMPLE}' "
            f"(or BBS settings > General in the GUI / Fern-GUI)")


def box_cfg(bbs_cfg: dict, call: str, regio: str = '') -> tuple:
    """ -> (new bbs_main dict, notes): user = call if no BBS call is set, regio if given (already checked) """
    new = dict(bbs_cfg or {})
    notes = []
    call = str(call or '').strip().upper()
    user = str(new.get('user', '') or '').strip().upper()
    if user in UNSET_CALLS:
        new['user'] = call
    elif user != call:
        notes.append(f"The BBS call stays {user} (one box per PoPT); {call} is a box station of it")
    if regio:
        new['regio'] = regio
    if not str(new.get('regio', '') or '').strip():
        notes.append(missing_hint(call))
    return new, notes


def set_box(cfg, call: str, regio: str = '') -> list:
    """ the BBS call / region into the config of cfg (POPT_CFG); the notes for the closing line. Not saved. """
    new, notes = box_cfg(cfg.get_BBS_cfg(), call, regio)
    cfg.set_BBS_cfg(new)
    return notes
