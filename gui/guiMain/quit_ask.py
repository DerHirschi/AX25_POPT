"""
R68 (user, KOORDINATION): "Really quit PoPT?" before the main window closes - on the window's X, the menu Quit
and every shortcut that calls quit_popt (gui/guiMain/guiMain.py). Never asked: a stop signal or a stop request
(check_stop_request, systemctl stop, reboot, Ctrl+C), a closing already under way (_quit), or the setting
gui_cfg_ask_quit off (Settings > General > Save & shutdown, default on).

    confirm_quit(main, ask=None) -> bool     # True: close now; ask(title, text, parent) -> bool (default askyesno)
    question(lang, n, local) -> (title, text)

The text names the active connections (n > 0) from the snapshot 'channels' as the main window read it last
(ui_access.held_snapshot) - no query, no wait in the Tk thread. A GUI over the network (client origin not
'local', Fern-GUI S4) closes only itself: its own title and text, the connections stay up.
"""
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain import ui_access

ASK_QUIT_KEY = 'gui_cfg_ask_quit'       # = gui/settings/general_model.ASK_QUIT_KEY


def ask_enabled() -> bool:
    try:
        value = POPT_CFG.load_guiPARM_main().get(ASK_QUIT_KEY)
    except Exception:       # noqa: BLE001 - no config readable: ask (the default)
        return True
    return True if value is None else bool(value)


def active_connections(main) -> int:
    rows = ui_access.held_snapshot(main, 'channels')
    try:
        return len(rows or {})
    except TypeError:
        return 0


def is_local(main) -> bool:
    client = ui_access.client_of(main)
    return client is None or getattr(client, 'origin', 'local') == 'local'


def question(lang, n: int, local: bool = True) -> tuple:
    def tr(key):
        return get_strTab(key, lang)
    if local:
        title, text, conns = tr('quit_ask_title'), tr('quit_ask_text'), 'quit_ask_conns'
    else:
        title, text, conns = tr('quit_ask_remote_title'), tr('quit_ask_remote_text'), 'quit_ask_remote_conns'
    if n > 0:
        text = text + '\n\n' + tr(conns).format(n=n)
    return title, text


def _askyesno(title, text, parent):
    from tkinter import messagebox
    return messagebox.askyesno(title=title, message=text, parent=parent)


def confirm_quit(main, ask=None) -> bool:
    """ True: close now (asked and Yes, or not to be asked); False: the user said No / closed the question """
    if getattr(main, '_quit', False) or not ask_enabled():
        return True
    title, text = question(POPT_CFG.get_guiCFG_language(), active_connections(main), is_local(main))
    try:
        return bool((ask or _askyesno)(title, text, getattr(main, 'main_win', None)))
    except Exception:       # noqa: BLE001 - no dialog possible (Tk going down): do not keep PoPT from closing
        return True


MAC_QUIT = '::tk::mac::Quit'


def bind_mac_quit(root, handler, aqua=None) -> bool:
    """ KOORDINATION>GUI-309 (Mac M3): Cmd-Q, Quit in the Dock and logging out call ::tk::mac::Quit; Tk defines none,
        so PoPT ended with Tk's exit, without its shutdown (config, ports, BBS, DB). Here it is the same routine as
        the window's X (quit_popt: asks first, a GUI over the network closes only itself), as IDLE does. Only on
        aqua (aqua=None: ask Tk). ::tk::mac::OnHide (Cmd-H) only hides the app: nothing to do. True: registered """
    if aqua is None:
        try:
            aqua = root.tk.call('tk', 'windowingsystem') == 'aqua'
        except Exception:   # noqa: BLE001 - no Tk to ask: not aqua
            aqua = False
    if not aqua:
        return False
    root.createcommand(MAC_QUIT, handler)
    return True
