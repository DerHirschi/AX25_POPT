"""Dialog 'Neuer Link' / 'Link bearbeiten' (TNN: LINKS + TYP [P] Port ALIAS:CALL Digis)."""
import tkinter as tk
from tkinter import ttk, messagebox

from ax25.ax25_netrom.codec import is_valid_call, norm_call
from core.routing.config import getNew_link_cfg, normalize_link, norm_alias, LOCAL_LINK_TYPES

TYPE_CHOICES = [
    ('L', 'L  – Lokal (ohne Messung)'),
    ('L+', 'L+ – Lokal mit Messung'),
    ('N-', 'N- – NetRom- (TheNet, nur UI-Broadcast)'),
    ('N', 'N  – NetRom (Autoerkennung N+/I)'),
    ('N+', 'N+ – NetRom+ (TNN, L3RTT/BROAD)'),
    ('I', 'I  – INP (Internode-Protokoll)'),
    ('F', 'F  – FlexNet'),
]


class LinkDialog(tk.Toplevel):
    def __init__(self, master, ports: dict, link: dict | None, on_save, existing: list, add_win_gc=None,
                 local_only=False):
        """local_only: dialog for a local station without NET/ROM (TNN: LINKS + L/L+),
        only the types L and L+ are offered."""
        super().__init__(master)
        self._choices = [t for t in TYPE_CHOICES if t[0] in LOCAL_LINK_TYPES] if local_only else \
            [t for t in TYPE_CHOICES if t[0] not in LOCAL_LINK_TYPES]
        self._add_win_gc = add_win_gc
        self.is_destroyed = False
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        if local_only:
            self.title('Lokale Station bearbeiten' if link else 'Neue lokale Station')
        else:
            self.title('Link bearbeiten' if link else 'Neuer Link')
        self.resizable(False, False)
        self.transient(master)
        self._ports = ports                 # {port_id: (name, typ)}
        self._on_save = on_save
        self._existing = existing
        self._orig = dict(link) if link else None
        data = dict(getNew_link_cfg(), **(link or {}))
        if not link and local_only:
            data['typ'] = 'L'
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill=tk.BOTH, expand=True)
        row = 0

        def label(text):
            nonlocal row
            ttk.Label(frm, text=text).grid(row=row, column=0, sticky='w', pady=2)

        label('Rufzeichen:')
        self._call = tk.StringVar(value=data['call'])
        ttk.Entry(frm, textvariable=self._call, width=12).grid(row=row, column=1, sticky='w')
        row += 1
        label('Alias:')
        self._alias = tk.StringVar(value=data['alias'])
        ttk.Entry(frm, textvariable=self._alias, width=8).grid(row=row, column=1, sticky='w')
        row += 1
        label('Typ:')
        self._typ = ttk.Combobox(frm, state='readonly', width=40, values=[t[1] for t in self._choices])
        codes = [t[0] for t in self._choices]
        default = codes.index('N') if 'N' in codes else 0
        self._typ.current(codes.index(data['typ']) if data['typ'] in codes else default)
        self._typ.grid(row=row, column=1, columnspan=3, sticky='w')
        row += 1
        label('Port:')
        port_values = [f'{pid}: {name} ({typ})' for pid, (name, typ) in sorted(ports.items())]
        self._port = ttk.Combobox(frm, state='readonly', width=30, values=port_values)
        ids = sorted(ports)
        if data['port_id'] in ids:
            self._port.current(ids.index(data['port_id']))
        elif ids:
            self._port.current(0)
        self._port.grid(row=row, column=1, columnspan=3, sticky='w')
        self._port.bind('<<ComboboxSelected>>', lambda _e: self._update_axip_state())
        row += 1
        label('Digis (max. 2):')
        self._digis = tk.StringVar(value=' '.join(data['digis']))
        ttk.Entry(frm, textvariable=self._digis, width=20).grid(row=row, column=1, columnspan=2, sticky='w')
        row += 1
        self._axip_frame = ttk.LabelFrame(frm, text='AXIP-Adresse (nur AXIP-Ports)')
        self._axip_frame.grid(row=row, column=0, columnspan=4, sticky='ew', pady=4)
        ttk.Label(self._axip_frame, text='IP/Host:').grid(row=0, column=0, padx=2)
        self._axip_ip = tk.StringVar(value=data['axip_ip'])
        self._axip_ip_entry = ttk.Entry(self._axip_frame, textvariable=self._axip_ip, width=22)
        self._axip_ip_entry.grid(row=0, column=1, padx=2)
        ttk.Label(self._axip_frame, text='UDP-Port:').grid(row=0, column=2, padx=2)
        self._axip_port = tk.StringVar(value=str(data['axip_port'] or ''))
        self._axip_port_entry = ttk.Entry(self._axip_frame, textvariable=self._axip_port, width=7)
        self._axip_port_entry.grid(row=0, column=3, padx=2)
        ttk.Label(self._axip_frame, text='leer = aus MH-Liste, sonst UserDB',
                  foreground='#606060').grid(row=1, column=0, columnspan=4, sticky='w', padx=2)
        row += 1
        self._hidden = tk.BooleanVar(value=data['hidden'])
        ttk.Checkbutton(frm, text='Geheim (Ziel wird nicht weitergemeldet)',
                        variable=self._hidden).grid(row=row, column=0, columnspan=3, sticky='w')
        row += 1
        self._constatus = tk.BooleanVar(value=data.get('constatus', True))
        ttk.Checkbutton(frm, text='N-: Link nur bei Bedarf (ConStatus 1, Abbau nach L4-Timeout)',
                        variable=self._constatus).grid(row=row, column=0, columnspan=4, sticky='w')
        row += 1
        self._enabled = tk.BooleanVar(value=data['enabled'])
        ttk.Checkbutton(frm, text='Aktiv', variable=self._enabled).grid(row=row, column=0, sticky='w')
        row += 1
        label('Info:')
        self._info = tk.StringVar(value=data['info'])
        ttk.Entry(frm, textvariable=self._info, width=40).grid(row=row, column=1, columnspan=3, sticky='w')
        row += 1
        btn = ttk.Frame(frm)
        btn.grid(row=row, column=0, columnspan=4, sticky='e', pady=(8, 0))
        ttk.Button(btn, text='Übernehmen', command=self._save).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn, text='Abbrechen', command=self.destroy).pack(side=tk.LEFT, padx=2)
        self._update_axip_state()
        self.grab_set()

    def _selected_port(self) -> int:
        ids = sorted(self._ports)
        index = self._port.current()
        return ids[index] if 0 <= index < len(ids) else 0

    def _update_axip_state(self):
        is_axip = self._ports.get(self._selected_port(), ('', ''))[1] == 'AXIP'
        state = tk.NORMAL if is_axip else tk.DISABLED
        self._axip_ip_entry.configure(state=state)
        self._axip_port_entry.configure(state=state)

    def _save(self):
        call = norm_call(self._call.get())
        if not is_valid_call(call):
            messagebox.showerror('Link', f'Ungültiges Rufzeichen: {call}', parent=self)
            return
        digis = [norm_call(c) for c in self._digis.get().replace(',', ' ').split() if c.strip()]
        if len(digis) > 2 or not all(is_valid_call(d) for d in digis):
            messagebox.showerror('Link', 'Maximal 2 gültige Digis', parent=self)
            return
        port_id = self._selected_port()
        is_axip = self._ports.get(port_id, ('', ''))[1] == 'AXIP'
        try:
            axip_port = int(self._axip_port.get() or 0) if is_axip else 0
        except ValueError:
            messagebox.showerror('Link', 'UDP-Port muss eine Zahl sein', parent=self)
            return
        if is_axip and self._axip_ip.get().strip() and not 0 < axip_port < 65536:
            messagebox.showerror('Link', 'Bitte UDP-Port zur AXIP-Adresse angeben', parent=self)
            return
        orig_key = (self._orig['call'], self._orig['port_id']) if self._orig else None
        for item in self._existing:
            if (item['call'], item['port_id']) == (call, port_id) and (call, port_id) != orig_key:
                messagebox.showerror('Link', f'{call} auf Port {port_id} existiert bereits', parent=self)
                return
        alias = self._alias.get().strip().upper()
        if alias and norm_alias(alias) != alias.lstrip('#'):
            messagebox.showerror('Link', 'Alias: max. 6 Zeichen, nur A-Z, 0-9, - und _', parent=self)
            return
        link = normalize_link(dict(
            call=call, alias=alias, typ=self._choices[self._typ.current()][0], port_id=port_id,
            digis=digis, hidden=self._hidden.get(), enabled=self._enabled.get(),
            axip_ip=self._axip_ip.get().strip() if is_axip else '', axip_port=axip_port, info=self._info.get(),
            constatus=self._constatus.get(),
        ))
        if link is None:
            messagebox.showerror('Link', 'Ungültige Link-Daten', parent=self)
            return
        self._on_save(self._orig, link)
        self.destroy()

    def destroy(self):
        if self.is_destroyed:
            return
        self.is_destroyed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        super().destroy()
        if self._add_win_gc is not None:
            self._add_win_gc(self)      # released by guiMain's win_gc in the Tk thread

    @staticmethod
    def all_dead() -> bool:
        return True
