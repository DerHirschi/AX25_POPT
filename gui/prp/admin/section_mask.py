"""
PRIO 17 P1b: local settings tabs for whole config sections in the PRP admin window (Digi, Baken, Allgemein).

Like port_mask.py: the tab runs against a snapshot of the other station (RemoteCfgSource with the section),
never the local config. "Take over" puts its remote_changes() into the editor's changes, all or nothing
(prpAdmin_fields.mask_check: locked, secret or invalid refuses the take-over). Sending, review and rights
stay with the editor and the other station.
"""
import copy
import importlib
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from gui.settings.cfg_source import RemoteCfgSource
import prp.prp_admin.prpAdmin_fields as fields

from .common import dialog_keys, first_field
from .theme import tr

_GENERAL = ('gui.settings.guiGeneralSettings', 'GeneralSettings',
            ('gui_main_parm', 'unit_cfg', 'log_cfg', 'shutdown_cfg', 'guestbook'))
# config section -> (module, settings tab class taking source=, sections the tab reads)
AREAS = {
    'digi_cfg': ('gui.settings.guiDigiSettings', 'DIGI_SettingsWin', ('digi_cfg',)),
    # the beacon tab places its widgets (no natural size): GEOMETRY
    'beacon_tasks': ('gui.settings.guiBeaconSettings', 'BeaconSettings', ('beacon_tasks',)),
}
GEOMETRY = {'beacon_tasks': '1090x640'}
AREAS.update({key: _GENERAL for key in _GENERAL[2]})


# GUI>PRP-7: list sections are changed by index. Before sending, the editor fetches the list again; an
# index whose entry no longer has these values (the other station deleted or added one) is not sent.
# Beacons: two of the same call and port differ by destination and kind (GUI>PRP-8 KANN). Compared is the
# list as loaded, without our pending changes: changing dest_call or typ ourselves is no move.
LIST_IDENTITY = {'beacon_tasks': ('own_call', 'port_id', 'dest_call', 'typ')}


def list_tops(changes) -> set:
    """ list sections (LIST_IDENTITY) the changes address by index """
    tops = set()
    for path in changes or {}:
        parts = path.split('.')
        if parts[0] in LIST_IDENTITY and len(parts) > 1 and parts[1].isdigit():
            tops.add(parts[0])
    return tops


def moved_paths(top, old, new, changes) -> list:
    """ paths of changes below top whose list entry is no longer the same one (or gone): never sent.
    Anything that cannot be compared counts as moved (fail closed). """
    keys = LIST_IDENTITY.get(top, ())
    moved = []
    for path in sorted(changes or {}):
        parts = path.split('.')
        if parts[0] != top or len(parts) < 2 or not parts[1].isdigit():
            continue
        index = int(parts[1])
        try:
            before, now = old[index], new[index]
            same = all(str(before.get(k)) == str(now.get(k)) for k in keys)
        except (IndexError, KeyError, TypeError, AttributeError):
            same = False
        if not same:
            moved.append(path)
    return moved


def area_of(path):
    """ the section of a path when a settings form exists for it, else None """
    top = str(path or '').split('.')[0]
    return top if top in AREAS else None


def sections_of(top) -> tuple:
    """ the sections the form of top needs loaded """
    return AREAS[top][2] if top in AREAS else ()


def apply_changes(top: str, value, changes: dict):
    """ a copy of the section value with the editor's pending changes below top (dicts, lists by index) """
    result = _lists(copy.deepcopy(value))
    for path, new in (changes or {}).items():
        parts = path.split('.')
        if parts[0] != top or len(parts) < 2 or not isinstance(result, (dict, list)):
            continue
        node = result
        for part in parts[1:-1]:
            node = _child(node, part)
            if not isinstance(node, (dict, list)):
                break
        else:
            last = parts[-1]
            if isinstance(node, dict):
                node[last] = copy.deepcopy(new)
            elif last.isdigit() and int(last) < len(node):
                node[int(last)] = copy.deepcopy(new)
    return result


def _lists(value):
    """ tuples -> lists (a pending change can then be put in), dicts keep their keys """
    if isinstance(value, dict):
        return {k: _lists(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)) and any(isinstance(v, (dict, list, tuple)) for v in value):
        return [_lists(v) for v in value]
    return value


def _child(node, part):
    if isinstance(node, dict):
        return node.get(part)
    if isinstance(node, list) and part.isdigit() and int(part) < len(node):
        return node[int(part)]
    return None


def reason_text(reason):
    key = {fields.LOCK_LOCAL: 'prpa_ed_lock_local', fields.LOCK_RUNTIME: 'prpa_ed_lock_runtime',
           fields.LOCK_ALLOW: 'prpa_ed_lock_allowlist', fields.LOCK_LIST: 'prpa_ed_lock_list'}.get(reason)
    return tr(key) if key else str(reason)


class SectionMaskDialog(tk.Toplevel):
    def __init__(self, editor, top: str, call: str, lang: int):
        super().__init__(editor)
        self._editor = editor
        self._top = top
        self._lang = lang
        self.title(tr('prpa_mask_section_title').format(fields.section_label(top, lang), call))
        self.transient(editor.winfo_toplevel())
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        pending = editor.pending_changes()
        module, cls, sections = AREAS[top]
        source = RemoteCfgSource(language=lang, sections={key: apply_changes(key, editor.remote_value(key), pending)
                                                          for key in sections})
        tab_cls = getattr(importlib.import_module(module), cls)
        frame = ttk.Frame(self, padding=8)
        frame.grid(row=0, column=0, sticky='nsew')
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        ttk.Label(frame, text=tr('prpa_mask_remote_state')).grid(row=0, column=0, sticky='w', pady=(0, 6))
        self.tab = tab_cls(frame, None, source=source)
        self.tab.grid(row=1, column=0, sticky='nsew')
        foot = ttk.Frame(self)
        foot.grid(row=1, column=0, sticky='ew', padx=8, pady=(0, 8))
        ttk.Button(foot, text=tr('prpa_cancel'), command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('prpa_mask_apply'), command=self.apply).pack(side=tk.RIGHT, padx=(0, 8))
        # R66: focus on the first field of the mask, Enter = apply (into the pending changes, nothing is sent), Esc
        dialog_keys(self, first_field(self), self.apply)
        self.geometry(GEOMETRY.get(top, '980x600'))

    def apply(self):
        """ -> True when taken over (the dialog closes) """
        changes, errors = self.tab.remote_changes()
        if errors:
            return False                                # the tab shows them
        paths, refused = fields.mask_check(changes, self._editor.remote_path_value, self._lang)
        if refused:
            lines = '\n'.join(f'{path}  ({reason_text(reason)})' for path, reason in refused)
            logger.info(f"PRP-Admin mask: {self._top}: refused {[p for p, _r in refused]}")
            messagebox.showerror(tr('prpa_ed_mask'), tr('prpa_mask_refused').format(lines), parent=self)
            return False
        taken = self._editor.take_mask_changes(paths, self._top)
        self._editor.win.set_status(tr('prpa_mask_taken').format(taken) if taken else tr('prpa_mask_no_change'),
                                    'air' if taken else 'quiet')
        self.destroy()
        return True
