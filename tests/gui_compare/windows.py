"""
The windows of the comparison (PRIO 176) and how to open them - the register is gui/gui_modules.OWNER
(GUI-2>TESTWACHE-4). FRAME: the first five (KOORDINATION>TESTWACHE-125). Each entry:

    key: (open(gui) -> settings window or None, page key or None)

The window itself is the Toplevel that is new after open (or the settings window open_settings_window returns);
with a page key only that page of the settings window is taken.
"""


def _tm(gui):
    return gui.toplevel_manager


def _bbs_themes(gui):
    """ PRIO 163: BBS settings > General > 'Themes ...' - the dialog Bulletin themes (the settings window stays, the
        driver closes only the dialog; the next open lifts it) """
    win = _tm(gui).open_settings_window('pms_all_sett')
    return win._tab_list['general_settings'].open_themes()


WINDOWS = {
    'converse': (lambda gui: _tm(gui).open_converse_win(), None),
    'settings:port': (lambda gui: _tm(gui).open_settings_window('all_sett'), 'port'),
    'window:PortStat': (lambda gui: _tm(gui).open_window('PortStat'), None),
    'routing': (lambda gui: _tm(gui).open_RoutingTab_win(), None),
    'mh': (lambda gui: _tm(gui).open_MH_win(), None),
    'bbs:themes': (_bbs_themes, None),
}
FRAME = ('converse', 'settings:port', 'window:PortStat', 'routing', 'mh', 'bbs:themes')

# live values that change between the two takes without a fault (path fragments of snap.snapshot)
VOLATILE = {
    'window:PortStat': ('.!eventspanel.', '.!kpitiles.!labelframe'),     # event list, system tiles (CPU, log counts)
}
