"""Autoscroll decision – Tk-free part of gui/gui_classes/guiCL_autoscroll.py (DEV-GUI G5)."""

END_EPS = 0.0005        # yview 'last' >= 1 - END_EPS counts as "end visible"


class AutoScrollState:
    """What to do after new lines arrived.

    ``following`` comes from the view reports (yscrollcommand), not from asking the widget during a tick:
    Tk updates yview() only when it redraws, so several inserts in one tick would look like "scrolled up".
    """

    def __init__(self):
        self.following = True      # end visible at the last view report
        self.pending = 0            # lines that arrived while the user was not at the end

    def after_insert(self, always: bool, new_lines: int) -> bool:
        """True: jump to the end. False: stay; ``pending`` counts the new lines."""
        if always or self.following:
            self.following = True   # we jump to the end now
            self.pending = 0
            return True
        self.pending += max(0, int(new_lines))
        return False

    def view_changed(self, end_visible: bool):
        """A view report: the user scrolled away from the end, or is back there."""
        self.following = bool(end_visible)
        if self.following:
            self.pending = 0

    def at_end(self):
        """Jumped to the end (button, channel switch)."""
        self.following = True
        self.pending = 0


def is_end(last) -> bool:
    """yview()[1] value: is the end of the text visible?"""
    try:
        return float(last) >= 1.0 - END_EPS
    except (TypeError, ValueError):
        return True


def count_lines(text: str) -> int:
    return text.count('\n') if text else 0
