""" The box mail switch of the GUI (Tk thread). Since R62b (BBS-146) the observer and the stores live in the core
(core/boxmail/hub.py, fed by the connections' RX/TX path); the page reads them over the facade (boxmail.*).

The switch is the GUI parameter 'gui_parm_boxmail_on' (missing = on, as the sketch says: on by default, passive
only); the core's hub follows it. feed and tick stay for the QSO window and the side frame, they do nothing. """
from cfg.popt_config import POPT_CFG

CFG_KEY = 'gui_parm_boxmail_on'


def is_enabled() -> bool:
    return POPT_CFG.get_guiPARM_main_param_by_key(CFG_KEY) is not False


def set_enabled(on: bool, owner=None):
    """ the switch on the Box mail page (KOORDINATION>GUI-107); takes effect at once, saved with the GUI config.
        Written through the config mirror of the main window (GUI area, never sent to the core; Fern-GUI S2) """
    from gui.guiMain import ui_access
    parm = POPT_CFG.load_guiPARM_main()
    parm[CFG_KEY] = bool(on)
    ui_access.gui_cfg_set(owner, 'gui_main_parm', parm)


def feed(gui_root, conn, kind: str, data):
    """ R62b: the core's hub is fed by the RX/TX path itself (boxmail_tap); the QSO window feeds nothing, so each
        mail lands in its box exactly once """
    return None


def tick(gui_root):
    """ R62b: settling the reads is the core's tick """
    return None
