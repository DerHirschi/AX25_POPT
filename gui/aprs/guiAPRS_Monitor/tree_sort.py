"""
R47 A4: column sort for the plain Treeviews of the APRS monitor (IGate status, IGate monitor, Digi monitor).
Each tree has its own state, a click on a new column sorts it ascending, a second click on the same column
turns the order round. Numbers sort as numbers, '%d.%m.%y %H:%M:%S' as date and time, the rest as text;
empty cells go last.
"""
from datetime import datetime
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

DATE_FMT = '%d.%m.%y %H:%M:%S'


def sort_key(value):
    """ (group, value): empty cells last, inside a group dates, numbers and texts each in their order """
    text = str(value).strip()
    if not text:
        return 3, ''
    try:
        return 0, date_fmt.strptime(text, DATE_FMT).timestamp()
    except ValueError:
        pass
    try:
        return 1, float(text)
    except ValueError:
        return 2, text.casefold()


class TreeSorter:
    """ sort state of one Treeview """

    def __init__(self, tree):
        self._tree = tree
        self.column = None
        self.reverse = False

    def sort(self, col):
        self.reverse = (not self.reverse) if col == self.column else False
        self.column = col
        tree = self._tree
        rows = [(sort_key(tree.set(iid, col)), iid) for iid in tree.get_children('')]
        empty = [row for row in rows if row[0][0] == 3]
        rows = sorted((row for row in rows if row[0][0] != 3), reverse=self.reverse) + empty
        for index, (_key, iid) in enumerate(rows):
            tree.move(iid, '', index)
