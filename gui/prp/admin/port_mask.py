"""
PRIO 17 P1b: the local port settings form (gui/settings/port_settings/tab.py) in the PRP admin window.

The form runs against a snapshot of the other station (RemoteCfgSource): nothing is read from or written to
the local config. "Take over" puts the changed fields into the editor's changes; sending, the review list
(before -> after) and the access port rollback (P3) stay as they are. All or nothing: when one changed field
is locked, secret or invalid, nothing is taken over.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from gui.settings.cfg_source import RemoteCfgSource
import prp.prp_admin.prpAdmin_fields as fields

from .common import dialog_keys, first_field
from .theme import tr

TOP_KEY = 'port_cfgs'


def port_item_of(path):
    """ 'port_cfgs.3' or 'port_cfgs.3.parm_T2' -> '3', else None """
    parts = str(path or '').split('.')
    if len(parts) >= 2 and parts[0] == TOP_KEY and parts[1].lstrip('-').isdigit():
        return parts[1]
    return None


def snapshot_with_changes(port_cfgs: dict, changes: dict) -> dict:
    """ the other station's port configs with the editor's pending changes of port_cfgs.<id>.<key> on top
    (a second opening of the form shows what is already pending) """
    import copy
    result = copy.deepcopy(port_cfgs or {})
    for path, value in (changes or {}).items():
        parts = path.split('.')
        if len(parts) == 3 and parts[0] == TOP_KEY and isinstance(result.get(parts[1]), dict):
            result[parts[1]][parts[2]] = copy.deepcopy(value)
    return result


class PortMaskDialog(tk.Toplevel):
    def __init__(self, editor, item: str, call: str, lang: int):
        super().__init__(editor)
        self._editor = editor
        self._item = item
        self._lang = lang
        self.title(tr('prpa_mask_title').format(item, call))
        self.transient(editor.winfo_toplevel())
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        ports = snapshot_with_changes(editor.remote_value(TOP_KEY) or {}, editor.pending_changes())
        stations = editor.remote_value('stat_cfgs')
        source = RemoteCfgSource(ports, stations if isinstance(stations, dict) else {}, lang)
        cfg = source.port_cfg(item)
        notebook = ttk.Notebook(self)
        notebook.grid(row=0, column=0, sticky='nsew', padx=8, pady=8)
        from gui.settings.port_settings.tab import PortSetTab
        self.port_tab = PortSetTab(self, cfg, notebook, int(item), source=source)
        notebook.add(self.port_tab.tab, text=f"Port {item}")

        foot = ttk.Frame(self)
        foot.grid(row=1, column=0, sticky='ew', padx=8, pady=(0, 8))
        ttk.Button(foot, text=tr('prpa_cancel'), command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('prpa_mask_apply'), command=self.apply).pack(side=tk.RIGHT, padx=(0, 8))
        # R66: focus on the first field of the mask, Enter = apply (into the pending changes, nothing is sent), Esc
        dialog_keys(self, first_field(self), self.apply)
        self.geometry('980x640')

    def apply(self):
        """ -> True when taken over (the dialog closes) """
        changes, errors = self.port_tab.remote_changes()
        if errors:
            return False                                # the form shows them
        paths, refused = fields.mask_paths(TOP_KEY, self._item, changes, self._editor.remote_path_value,
                                           self._lang, deny=self.port_tab.remote_denied_keys())
        if refused:
            lines = '\n'.join(f'{path}  ({self._reason_text(reason)})' for path, reason in refused)
            logger.info(f"PRP-Admin mask: port {self._item}: refused {[p for p, _r in refused]}")
            messagebox.showerror(tr('prpa_ed_mask'), tr('prpa_mask_refused').format(lines), parent=self)
            return False
        taken = self._editor.take_mask_changes(paths, f'{TOP_KEY}.{self._item}')
        self._editor.win.set_status(tr('prpa_mask_taken').format(taken) if taken else tr('prpa_mask_no_change'),
                                    'air' if taken else 'quiet')
        self.destroy()
        return True

    @staticmethod
    def _reason_text(reason):
        key = {fields.LOCK_LOCAL: 'prpa_ed_lock_local', fields.LOCK_RUNTIME: 'prpa_ed_lock_runtime',
               fields.LOCK_ALLOW: 'prpa_ed_lock_allowlist', fields.LOCK_LIST: 'prpa_ed_lock_list'}.get(reason)
        return tr(key) if key else str(reason)

    def destroy(self):
        try:
            self.port_tab.destroy_win()
        except Exception as ex:          # the form's views stop; closing goes on anyway
            logger.debug(f"PRP-Admin mask: closing the form: {ex!r}")
        super().destroy()
