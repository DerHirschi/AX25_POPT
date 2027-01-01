"""
PRIO 120 rest (KOORDINATION>PLAN-AUTOMATION-61, E4): the row menu of BBS window > Operation > Queue.
- 'Copy BID' / 'Copy sender address' as the message center's row menu (BBS-295 a): from the row's data, the
  clipboard of this computer, no query; greyed without a value
- 'Hold' (BBS-295 b): the core's bbs.hold_by_hand (C admin, audit) - no own hold logic here. The greying comes
  from the loaded rows of the BID (all its partners): an offer runs ('SW') -> grey 'forward running', no open row
  -> grey 'no open forward' (the labels of the message center, Tk shows no tooltip on a grey line). The core
  decides again; its refusal (bbs_hbh_*) shows in the note line under the buttons
- 'Fixed route ...' (B39): the dialog of the BBS window, its form preset with the target box of the row
The rows are FwdQPanel._data: [FWDID, BID, from, from_bbs, to, to_bbs, fwd_bbs, type, sub, size, flag, tx, note].
"""
import tkinter as tk
from tkinter import Menu

from gui.guiMain import ui_access
from gui.gui_classes.guiCL_popup import popup_menu
from gui.msgcenter.write_model import HOLD_OK, HOLD_RUNNING, HOLD_NO_OPEN, HOLD_QUEUE_OPEN, HOLD_QUEUE_RUNNING

HOLD_QUERY = 'bbs.hold_by_hand'
HOLD_LABEL = {HOLD_OK: 'mc_a_hold', HOLD_RUNNING: 'mc_rm_hold_running', HOLD_NO_OPEN: 'mc_rm_hold_no_fwd'}
REFUSE_PREFIX = 'bbs_hbh_'
I_FWDID, I_BID, I_FROM, I_FROM_BBS, I_TO, I_TO_BBS, I_FLAG = 0, 1, 2, 3, 4, 5, 10


def _text(value) -> str:
    return str(value if value is not None else '').strip()


def box_of(address) -> str:
    """ MD2XYZ.#BAY.DEU.EU -> MD2XYZ (the man_route value is the box call, B39 VALUE_MAX) """
    return _text(address).split('.')[0].split('-')[0].upper()


def refusal_key(error) -> str:
    """ the bbs_hbh_* key in a refusal of the core ('' when it has none) """
    text = _text(error)
    at = text.find(REFUSE_PREFIX)
    return text[at:].split()[0].strip("'\":,.") if at >= 0 else ''


class QueueMenu:
    """ mixin of FwdQPanel (needs self._tree, self._data, self._root_win, self._getTabStr, self._note_label) """

    def _init_queue_menu(self):
        self._q_menu = Menu(self, tearoff=False)
        self._hold_job = False

    # ---- the row under the mouse
    def queue_row(self, fwd_id) -> list:
        fwd_id = _text(fwd_id)
        return next((el for el in self._data if el and _text(el[I_FWDID]) == fwd_id), [])

    def _row_at(self, event) -> list:
        iid = self._tree.identify_row(event.y)
        if not iid:
            return []
        if iid not in self._tree.selection():
            self._tree.selection_set(iid)
            self._entry_selected()
        values = self._tree.item(iid).get('values') or ()
        return self.queue_row(values[0]) if values else []

    @staticmethod
    def row_bid(row) -> str:
        return _text(row[I_BID]) if len(row or ()) > I_BID else ''

    @staticmethod
    def row_sender(row) -> str:
        """ CALL@BBS (with the hierarchy the row has); a sender without box: the call alone """
        if len(row or ()) <= I_FROM_BBS or not _text(row[I_FROM]):
            return ''
        box = _text(row[I_FROM_BBS])
        return f'{_text(row[I_FROM])}@{box}' if box else _text(row[I_FROM])

    @staticmethod
    def row_route(row) -> tuple:
        """ (kind, value) for the man_route form: the target box, a mail without box the target call """
        if len(row or ()) <= I_TO_BBS:
            return '', ''
        box = box_of(row[I_TO_BBS])
        return ('bbs', box) if box else ('call', box_of(row[I_TO]))

    def hold_state(self, bid: str) -> str:
        """ from the loaded rows of the BID (every partner): HOLD_RUNNING when an offer runs, HOLD_OK with an open
            row, else HOLD_NO_OPEN - the order of the core's refusals (bbs_hold_hand) """
        bid = _text(bid)
        flags = [_text(el[I_FLAG]) for el in self._data if len(el) > I_FLAG and _text(el[I_BID]) == bid] if bid else []
        if HOLD_QUEUE_RUNNING in flags:
            return HOLD_RUNNING
        return HOLD_OK if any(f in HOLD_QUEUE_OPEN for f in flags) else HOLD_NO_OPEN

    # ---- the menu
    def queue_menu_items(self, row) -> list:
        """ [(label key, command or None, enabled)] - None: a separator """
        bid, sender = self.row_bid(row), self.row_sender(row)
        state = self.hold_state(bid)
        kind, value = self.row_route(row)
        return [('mc_rm_copy_bid', lambda: self.copy_text(bid), bool(bid)),
                ('mc_rm_copy_from', lambda: self.copy_text(sender), bool(sender)),
                None,
                (HOLD_LABEL[state], lambda: self.hold_bid(bid), state == HOLD_OK and not self._hold_job),
                None,
                ('pl120_route', lambda: self.open_route(kind, value), bool(value))]

    def _queue_menu_at(self, event):
        row = self._row_at(event)
        if not row:
            return
        menu = self._q_menu
        menu.delete(0, 'end')
        for item in self.queue_menu_items(row):
            if item is None:
                menu.add_separator()
                continue
            key, command, enabled = item
            menu.add_command(label=self._getTabStr(key), command=command,
                             state='normal' if enabled else 'disabled')
        popup_menu(menu, event.x_root, event.y_root)

    # ---- the actions
    def copy_text(self, text: str) -> bool:
        if not text:
            return False
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except tk.TclError:
            return False
        return True

    def hold_bid(self, bid: str) -> bool:
        """ bbs.hold_by_hand for the BID (reversible over Hold > Release: no question, as the message center) """
        if not bid or self._hold_job or self.hold_state(bid) != HOLD_OK:
            return False

        def done(ok, error=None):
            self._hold_job = False
            key = refusal_key(error)
            text = self._getTabStr('pl120_hold_ok').format(bid=bid) if ok else \
                self._getTabStr(key) if key else f"{self._getTabStr('pl120_hold_fail')} {_text(error)}".strip()
            self._say(text)
            if ok:
                self._update_fwdQ_tree(force_update=True)
        if not ui_access.core_call_then(self._root_win, HOLD_QUERY, done, bids=[bid]):
            self._say(self._getTabStr('pl120_hold_fail'))
            return False
        self._hold_job = True
        return True

    def _say(self, text: str):
        try:
            self._note_label.configure(text=text)
        except (AttributeError, tk.TclError):
            pass    # closed meanwhile: nothing to show

    def open_route(self, kind: str, value: str):
        """ B39: the BBS window's dialog 'Fixed routes ...' with its form preset (None outside the BBS window) """
        opener = getattr(self.master, 'open_man_route', None)
        return opener(kind, value) if callable(opener) and value else None
