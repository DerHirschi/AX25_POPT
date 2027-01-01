"""
PRIO 76 U3c: settings section "PRP over UI" in the PRP tab - switch on, sending mode, pair keys.

Keys are entered here only (SECURITY>PRP-23 MUSS-1: never sent over the air). They go to the shared key store of
the core at once, through the facade (R61: gui/prp/ui_key_proxy.py -> prp.ui_key_set / prp.ui_key_remove); the
list shows the pairs, never a key. "New key" fills the field with 16 random bytes to read out / write down for the
other station. Switch and mode are written with the tab
(save_into), like the other PRP settings.
"""
import tkinter as tk
from tkinter import ttk

from fnc.ax25_fnc import validate_ax25Call
from gui.gui_classes.guiCL_tooltip import Tooltip
from prp.prp_ui.ui_const import (MODES, DEFAULT_MODE, BC_FROM_MAX, UI_AVAILABLE, UI_OBJ_AVAILABLE, format_key,
                                 new_key, parse_key, norm_call, FILE_NAME)

MODE_KEYS = tuple(MODES)                     # passive, normal, aggressive
# Gap audit A8-A11 (KOORDINATION>PRP-39/-40): no service uses PRP datagrams (OPT 40) yet and objects (OPT 41/42)
# stay off until R43. Until then the section only shows what is stored, greyed out with a hint, so nothing is
# switched on that would then drop every frame quietly. The core holds the switch (KOORDINATION>PRP-43: a value
# saved before r42 counts as off there too). R72: the datagrams are open (remote GPIO is their user); objects
# (A8-A10) stay greyed out with their own hint while ui_const.UI_OBJ_AVAILABLE is False.
AVAILABLE = UI_AVAILABLE
OBJ_AVAILABLE = UI_OBJ_AVAILABLE
# R72 fit (KOORDINATION, test_gui_settings_pages_fit_p5): wide wraps keep the hint and the closed-objects note
# at one or two lines, so the section fits 1280x720 with 10 % wider fonts in every theme without a scroll bar.
# The page is at least 1000 px wide there: hint (padx 30) and the box right of the mode (from ~270 px) fit.
HINT_WRAP = 800     # R83 F7: 860 made the page 18-22 px too wide on the Mac (aqua, two notebooks, PT/NL +10 %)
CLOSED_WRAP = 640
CLOSED_WRAP_MIN = 240     # px: a very narrow box (short texts) still leaves the note readable lines


def check_pair(own, peer, key_text):
    """ Tk-free: -> (own, peer, key bytes, None) or (None, None, None, string key of the error) """
    own, peer = norm_call(own), norm_call(peer)
    if not validate_ax25Call(own) or not validate_ax25Call(peer) or own == peer:
        return None, None, None, 'prp_ui_err_call'
    try:
        key = parse_key(key_text)
    except ValueError:
        return None, None, None, 'prp_ui_err_key'
    return own, peer, key, None


OBJ_DEFAULT_MODE = 'passive'                # prp/prp_ui/obj_cfg.py
NOT_READABLE = 'key file not readable'      # the facade's reason (prp/prp_ui_port_keys.py)


def parse_bc_from(text):
    """ Tk-free: 'MD1ABC, MD2XYZ' -> (['MD1ABC', 'MD2XYZ'], None) or (None, the bad entry); without SSID
        (obj_cfg cuts it), no doubles, at most BC_FROM_MAX (more: the first bad one is the BC_FROM_MAX+1st) """
    out = []
    for item in str(text or '').replace(';', ',').replace(' ', ',').split(','):
        call = item.strip().upper()
        if not call:
            continue
        if '-' in call or not validate_ax25Call(call):
            return None, call
        if call not in out:
            out.append(call)
        if len(out) > BC_FROM_MAX:
            return None, call
    return out, None


class PRPUISection(ttk.LabelFrame):
    def __init__(self, parent, get_str, own_calls=(), store=None):
        """ store: the key store - gui/prp/ui_key_proxy.UiKeyProxy (the settings page), a store of its own in tests;
        without one the section has no keys to show """
        ttk.LabelFrame.__init__(self, parent, text=get_str('prp_ui_title'))
        self._get = get_str
        self._store_obj = store
        self._own_calls = {norm_call(c) for c in own_calls}
        self.enabled_var = tk.BooleanVar(self)
        self.mode_var = tk.StringVar(self)
        self.own_var = tk.StringVar(self)
        self.peer_var = tk.StringVar(self)
        self.key_var = tk.StringVar(self)
        self._mode_texts = [get_str('prp_ui_mode_' + m) for m in MODE_KEYS]

        ttk.Checkbutton(self, text=get_str('prp_ui_enabled'), variable=self.enabled_var).grid(
            row=0, column=0, columnspan=4, sticky='w', padx=15, pady=(8, 2))
        # until R43 the hint row says why everything is greyed out (A8-A11)
        self.hint = ttk.Label(self, text=get_str('prp_ui_hint') if AVAILABLE else get_str('prp_ui_r43'),
                              wraplength=HINT_WRAP, foreground='' if AVAILABLE else '#b00020')
        self.hint.grid(row=1, column=0, columnspan=4, sticky='w', padx=30, pady=(0, 6))
        mode_lbl = ttk.Label(self, text=get_str('prp_ui_mode'))
        mode_lbl.grid(row=2, column=0, sticky='w', padx=15, pady=4)
        mode_box = ttk.Combobox(self, textvariable=self.mode_var, values=self._mode_texts, state='readonly',
                                width=max(len(t) for t in self._mode_texts) + 2)
        mode_box.grid(row=2, column=1, sticky='w', pady=4)
        self._col0 = [mode_lbl]             # R83 F7: the widths left of the objects box (its note's room)
        self._col1 = [mode_box]
        self._build_objects(row=2)          # gap audit r53: ui_obj_* (right of the mode, no extra row)

        ttk.Label(self, text=get_str('prp_ui_pairs')).grid(row=3, column=0, columnspan=2, sticky='w', padx=15,
                                                           pady=(8, 2))
        self.tree = ttk.Treeview(self, columns=('a', 'b'), show='headings', height=3, selectmode='browse')
        self.tree.heading('a', text=get_str('prp_ui_call'))
        self.tree.heading('b', text=get_str('prp_ui_call'))
        self.tree.grid(row=4, column=0, columnspan=4, sticky='we', padx=15)
        self.tree.bind('<<TreeviewSelect>>', lambda _e=None: self._on_select())

        own_lbl = ttk.Label(self, text=get_str('prp_ui_own'))
        own_lbl.grid(row=5, column=0, sticky='w', padx=15, pady=2)
        own_box = ttk.Combobox(self, textvariable=self.own_var, values=sorted(own_calls), width=10)
        own_box.grid(row=5, column=1, sticky='w', pady=2)
        ttk.Label(self, text=get_str('prp_ui_peer')).grid(row=5, column=2, sticky='w', padx=(10, 4), pady=2)
        ttk.Entry(self, textvariable=self.peer_var, width=10).grid(row=5, column=3, sticky='w', pady=2)
        key_lbl = ttk.Label(self, text=get_str('prp_ui_key'))
        key_lbl.grid(row=6, column=0, sticky='w', padx=15, pady=2)
        self._col0 += [own_lbl, key_lbl]
        self._col1.append(own_box)
        ttk.Entry(self, textvariable=self.key_var, width=44).grid(row=6, column=1, columnspan=3, sticky='w',
                                                                  pady=2)
        buttons = ttk.Frame(self)
        buttons.grid(row=7, column=0, columnspan=4, sticky='w', padx=15, pady=4)
        ttk.Button(buttons, text=get_str('prp_ui_key_new'), command=self.new_key).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(buttons, text=get_str('prp_ui_key_set'), command=self.save_key).grid(row=0, column=1, padx=(0, 6))
        ttk.Button(buttons, text=get_str('prp_ui_key_remove'), command=self.remove_key).grid(row=0, column=2)
        self.msg = ttk.Label(self, text='', wraplength=600)
        self.msg.grid(row=8, column=0, columnspan=4, sticky='w', padx=15, pady=(0, 8))
        self._wrap_closed_note()
        if not AVAILABLE:
            self._grey_out(self)
        self.refresh()

    def _wrap_closed_note(self):
        note = getattr(self, '_closed_note', None)
        if note is None:
            return
        note.grid_remove()
        self.update_idletasks()
        col0 = max(w.winfo_reqwidth() for w in self._col0) + 30
        col1 = max(w.winfo_reqwidth() for w in self._col1)
        room = HINT_WRAP + 30 - col0 - col1 - 10
        note.configure(wraplength=min(CLOSED_WRAP, max(self._closed_box.winfo_reqwidth(), room, CLOSED_WRAP_MIN)))
        note.grid()

    def _build_objects(self, row: int):
        """ objects over UI (spec appendix C): switch, passive, mode beside the datagram mode; broadcast senders
            in the row of the pair keys' title """
        self.obj_enabled_var = tk.BooleanVar(self)
        self.obj_passive_var = tk.BooleanVar(self)
        self.obj_mode_var = tk.StringVar(self)
        self.obj_bc_var = tk.StringVar(self)
        box = ttk.Frame(self)
        box.grid(row=row, column=2, columnspan=2, sticky='w', padx=(10, 0), pady=4)
        tips = []
        w = ttk.Checkbutton(box, text=self._get('prp_ui_obj_enabled'), variable=self.obj_enabled_var)
        w.grid(row=0, column=0, sticky='w')
        tips.append((w, 'prp_ui_obj_enabled_tip'))
        w = ttk.Checkbutton(box, text=self._get('prp_ui_obj_passive'), variable=self.obj_passive_var)
        w.grid(row=0, column=1, sticky='w', padx=(8, 0))
        tips.append((w, 'prp_ui_obj_passive_tip'))
        w = ttk.Label(box, text=self._get('prp_ui_obj_mode'))
        w.grid(row=1, column=0, sticky='w', pady=(2, 0))
        combo = ttk.Combobox(box, textvariable=self.obj_mode_var, values=self._mode_texts, state='readonly',
                             width=max(len(t) for t in self._mode_texts) + 2)
        combo.grid(row=1, column=1, sticky='w', padx=(8, 0), pady=(2, 0))
        tips += [(w, 'prp_ui_obj_mode_tip'), (combo, 'prp_ui_obj_mode_tip')]
        bc = ttk.Frame(self)
        bc.grid(row=3, column=2, columnspan=2, sticky='w', padx=(10, 0), pady=(8, 2))
        w = ttk.Label(bc, text=self._get('prp_ui_obj_bc_from'))
        w.grid(row=0, column=0, sticky='w')
        entry = ttk.Entry(bc, textvariable=self.obj_bc_var, width=24)
        entry.grid(row=0, column=1, sticky='w', padx=(6, 0))
        tips += [(w, 'prp_ui_obj_bc_from_tip'), (entry, 'prp_ui_obj_bc_from_tip')]
        for widget, key in tips:
            text = self._get(key)
            Tooltip(widget, text.format(BC_FROM_MAX) if '{}' in text else text)
        if not OBJ_AVAILABLE:
            # R83 F7 (Mac, aqua +10 %, PT/CS): the note wraps in the room the hint row leaves right of the mode
            # (columns 0 and 1), at least as wide as the switches and the mode above it: it never widens the box
            # and with it the page (one line it was 496 px in PT, the page 18 px too wide), and it takes no more
            # lines than it needs (RU clam/classic: the box width alone made the page 22 px too tall)
            # (set in _wrap_closed_note, when the rows below are there: tab order stays the order of the rows)
            self._closed_note = ttk.Label(box, text=self._get('prp_ui_obj_closed'), wraplength=CLOSED_WRAP_MIN,
                                          foreground='#b00020')
            self._closed_note.grid(row=2, column=0, columnspan=2, sticky='w', pady=(2, 0))
            self._closed_box = box
            self._grey_out(box)
            self._grey_out(bc)

    def _grey_out(self, parent):
        """ inputs of a part that is not open yet disabled (A8-A11); the list and the messages stay readable """
        for w in parent.winfo_children():
            if isinstance(w, (ttk.Checkbutton, ttk.Entry, ttk.Button)):     # ttk.Combobox is an Entry
                w.state(['disabled'])
            elif isinstance(w, ttk.Frame):
                self._grey_out(w)

    # ------------------------------------------------------------------ store
    def _store(self):
        if self._store_obj is None:
            raise LookupError('no key store')
        return self._store_obj

    def _run(self, method, args, on_ok) -> bool:
        """ a store call: at once for a store of its own, through done for the facade proxy (answered later) """
        def done(ok, error=''):
            if not ok:
                self._store_error(error)
                return
            on_ok()
        try:
            store = self._store()
            if getattr(store, 'asynchronous', False):
                getattr(store, method)(*args, done)
                return True
            getattr(store, method)(*args)
        except Exception as ex:
            self._say(self._get('prp_ui_err_store').format(type(ex).__name__), error=True)
            return False
        on_ok()
        return True

    def _store_error(self, error: str):
        if NOT_READABLE in str(error):
            self._say(self._get('prp_ui_keys_unreadable').format(FILE_NAME), error=True)
            return
        self._say(self._get('prp_ui_err_store').format(str(error)[:80]), error=True)

    def _say(self, text, error=False):
        self.msg.configure(text=text, foreground='#b00020' if error else '')

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        try:
            store = self._store()
            pairs = store.pairs()
            usable = store.usable
        except Exception as ex:
            self._say(self._get('prp_ui_err_store').format(type(ex).__name__), error=True)
            return
        if not usable:      # gap audit L7: unreadable key file, signed UI datagrams are off
            self._say(self._get('prp_ui_keys_unreadable').format(FILE_NAME), error=True)
        for a, b in pairs:
            self.tree.insert('', 'end', values=(a, b))

    def _on_select(self):
        sel = self.tree.selection()
        if not sel:
            return
        a, b = self.tree.item(sel[0], 'values')[:2]
        own = a if a in self._own_calls else b
        self.own_var.set(own)
        self.peer_var.set(b if own == a else a)
        self.key_var.set('')                    # never shown again

    # ------------------------------------------------------------------ buttons
    def new_key(self):
        self.key_var.set(format_key(new_key()))
        self._say(self._get('prp_ui_key_new_hint'))

    def save_key(self) -> bool:
        own, peer, key, err = check_pair(self.own_var.get(), self.peer_var.get(), self.key_var.get())
        if err:
            self._say(self._get(err), error=True)
            return False
        # KANN 2 (SECURITY>PRP-53): the field is cleared once the key goes to the store, set or not (a refused key
        # is entered again); a key that does not parse stays for the correction, it went nowhere
        self.key_var.set('')

        def saved():
            self._say(self._get('prp_ui_saved').format(f'{own} - {peer}'))
            self.refresh()
        return self._run('set_key', (own, peer, key), saved)

    def remove_key(self) -> bool:
        own, peer = norm_call(self.own_var.get()), norm_call(self.peer_var.get())
        if not own or not peer or own == peer:
            self._say(self._get('prp_ui_err_call'), error=True)
            return False
        def removed():
            self.key_var.set('')
            self._say(self._get('prp_ui_removed').format(f'{own} - {peer}'))
            self.refresh()
        return self._run('remove_key', (own, peer), removed)

    # ------------------------------------------------------------------ switch and mode (saved with the tab)
    def load(self, prp_cfg: dict):
        self.enabled_var.set(prp_cfg.get('ui_enabled', False) is True)
        mode = prp_cfg.get('ui_mode', DEFAULT_MODE)
        self.mode_var.set(self._mode_texts[MODE_KEYS.index(mode if mode in MODE_KEYS else DEFAULT_MODE)])
        self.obj_enabled_var.set(prp_cfg.get('ui_obj_enabled', False) is True)
        self.obj_passive_var.set(prp_cfg.get('ui_obj_passive', False) is True)
        mode = prp_cfg.get('ui_obj_mode', OBJ_DEFAULT_MODE)
        self.obj_mode_var.set(self._mode_texts[MODE_KEYS.index(mode if mode in MODE_KEYS else OBJ_DEFAULT_MODE)])
        calls = prp_cfg.get('ui_obj_bc_from', [])
        self.obj_bc_var.set(', '.join(str(c) for c in calls) if isinstance(calls, (list, tuple)) else '')
        self._obj_loaded = self._obj_values()

    def _obj_values(self) -> dict:
        text = self.obj_mode_var.get()
        calls, _bad = parse_bc_from(self.obj_bc_var.get())
        return {'ui_obj_enabled': bool(self.obj_enabled_var.get()),
                'ui_obj_passive': bool(self.obj_passive_var.get()),
                'ui_obj_mode': (MODE_KEYS[self._mode_texts.index(text)] if text in self._mode_texts
                                else OBJ_DEFAULT_MODE),
                'ui_obj_bc_from': calls}

    def check(self):
        """ None, or the message of the first bad field (shown in the section) """
        _calls, bad = parse_bc_from(self.obj_bc_var.get())
        if bad is not None:
            text = self._get('prp_ui_err_bc_from').format(bad)
            self._say(text, error=True)
            return text
        return None

    def save_into(self, cfg: dict):
        """ the fields into cfg; call check() first (a bad broadcast list keeps the stored one) """
        cfg['ui_enabled'] = bool(self.enabled_var.get())
        text = self.mode_var.get()
        cfg['ui_mode'] = MODE_KEYS[self._mode_texts.index(text)] if text in self._mode_texts else DEFAULT_MODE
        loaded = getattr(self, '_obj_loaded', {})
        for key, value in self._obj_values().items():
            if value is None:               # bad broadcast list: the stored one stays
                continue
            if key in cfg or value != loaded.get(key):  # a key the config never had is not added unchanged
                cfg[key] = value
