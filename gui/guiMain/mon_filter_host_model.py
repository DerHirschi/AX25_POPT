"""Where the quick filter bar of the text monitor lives (GUI-78/79), Tk-free.

The filter logic is in MonFilterBar + mon_filter_model.py and does not know where it is shown. The placement is a
host (gui/guiMain/frames/guiMain_MonFilterHost.py):

    MODE_FLOAT  'float'  variant B (user decision GUI-79): a small symbol top right in the monitor opens a
                         floating field over the first text line; the monitor never gets smaller.
    MODE_PANE   'pane'   variant A (sketch SKIZZE_GUI78): a pane above the text with a sash. Not built yet; a
                         second host class with the same interface (open/close/toggle/update_view/destroy).

Saved in gui_main_parm: open/closed (CFG_OPEN). Default closed: the monitor has its full height.
"""

MODE_FLOAT = 'float'
MODE_PANE = 'pane'
MODES = (MODE_FLOAT, MODE_PANE)
DEFAULT_MODE = MODE_FLOAT

CFG_OPEN = 'gui_cfg_mon_fbar_open'
# Ctrl+Shift+F, with and without Caps Lock
KEYS = ('<Control-Key-F>', '<Control-Shift-Key-f>')

OPENER_TEXT = '⏷'      # ⏷ symbol of the closed bar


def opener_state(filter_active: bool) -> str:
    """State colour of the symbol (gui/settings/port_settings/common.show_state): 'up' = a filter is active."""
    return 'up' if filter_active else 'off'


class FbarState:
    """Open/closed of the bar, loaded from and saved to the GUI config dict."""

    def __init__(self, is_open: bool = False):
        self.is_open = bool(is_open)

    @classmethod
    def from_cfg(cls, gui_cfg: dict) -> 'FbarState':
        return cls(bool((gui_cfg or {}).get(CFG_OPEN, False)))

    def save(self, gui_cfg: dict):
        gui_cfg[CFG_OPEN] = bool(self.is_open)

    def toggle(self) -> bool:
        self.is_open = not self.is_open
        return self.is_open
