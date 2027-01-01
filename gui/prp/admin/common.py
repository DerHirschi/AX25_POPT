"""
Gemeinsame Bausteine der PRP-Admin-Tabs:
    TabBase           - Station wechseln, Tick, Auftrag mit Kostenprüfung starten
    CallConfirmDialog - folgenreiche Aktionen durch Eintippen des Ziel-Rufzeichens bestätigen
    KeyValueGrid      - Werte als ruhige Zweispalten-Tabelle
"""
import time
import tkinter as tk
from tkinter import ttk, messagebox

from .theme import tr, theme_bg, fmt_duration, fmt_bytes, fmt_age
from gui.gui_classes.guiCL_wrap import follow_wrap

# Ab dieser geschätzten Dauer wird vor dem Senden nachgefragt
ASK_ABOVE_SECONDS = 120


def wrap_to_width(label):
    """ ttk.Label bricht auf seine tatsächliche Breite um (statt fester wraplength) """
    follow_wrap(label, (label,), lambda w: max(80, w))


class TabBase(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=(14, 12))
        self.win = win
        self.fonts = win.fonts
        self.prp = None
        self.client = None

    @property
    def call(self):
        return self.prp.to_call_str if self.prp is not None else ''

    def set_station(self, prp, client):
        self.prp, self.client = prp, client
        self.on_station()

    def on_station(self):
        """ Station gewechselt (prp/client können None sein) """

    def tick(self, now):
        """ Alle 250 ms im Tk-Thread """

    # ------------------------------------------------------------------
    def request(self, sub_op, args=None, label='', cache_key=None, on_done=None, expect_bytes=None, ask_cost=True):
        """
        Auftrag starten. Ist die Größe bekannt (expect_bytes oder Cache) und dauert der Abruf
        länger als ASK_ABOVE_SECONDS, wird vorher mit Größe und Zeit nachgefragt (nicht mit ask_cost=False:
        Teile eines Ablaufs, der als Ganzes gestartet wurde).
        """
        if self.client is None:
            return None
        if not self.prp.get_rem_state_by_key('login_ok'):
            # Ohne Anmeldung lehnt die Station jede Verwaltungsanfrage ab: nicht senden (Sendezeit)
            self.win.set_status(tr('prpa_need_login'), 'danger')
            return None
        if callable(on_done):
            # Antworten können eintreffen, wenn dieses Fenster schon geschlossen ist (der Client
            # lebt mit der Verbindung): dann nichts mehr anzeigen
            user_cb = on_done

            def on_done(job, _cb=user_cb):
                try:
                    alive = bool(self.winfo_exists())
                except tk.TclError:
                    alive = False
                if alive:
                    _cb(job)
        if expect_bytes is None and cache_key is not None:
            entry = self.client.cached(cache_key)
            expect_bytes = entry.get('wire_bytes') if entry else None
        if expect_bytes and ask_cost:
            seconds = self.client.seconds_for(expect_bytes)
            if seconds > ASK_ABOVE_SECONDS:
                msg = tr('prpa_ask_cost').format(label, fmt_bytes(expect_bytes), fmt_duration(seconds))
                if not messagebox.askokcancel(tr('prpa_ask_cost_title'), msg, parent=self):
                    return None
        job = self.client.request(sub_op, args or {}, label=label, cache_key=cache_key, on_done=on_done,
                                  expect_bytes=expect_bytes)
        if job.error and job.is_final:
            self.win.set_status(tr('prpa_send_failed').format(label, job.error), 'danger')
        return job

    def cost_text(self, cache_key):
        """ '≈ 25 s' aus der Größe der letzten Antwort, sonst '' """
        if self.client is None:
            return ''
        entry = self.client.cached(cache_key)
        if not entry or not entry.get('wire_bytes'):
            return ''
        return tr('prpa_cost').format(fmt_duration(self.client.seconds_for(entry['wire_bytes'])))

    def age_text(self, cache_key):
        if self.client is None:
            return ''
        entry = self.client.cached(cache_key)
        if not entry:
            return tr('prpa_not_loaded')
        return tr('prpa_loaded_age').format(fmt_age(entry['ts'], time.time()), fmt_bytes(entry['wire_bytes']))


def dialog_keys(dialog, first, ok, cancel=None):
    """ R66 (keyboard sweep, like the planner dialogs 4c383301c): the first field takes the focus when the dialog
    opens, Enter / KP_Enter is OK (on a button: that button; in a multi-line field a new line), Esc is cancel
    (cancel, else destroy). ok() decides itself whether it may act (a disabled OK stays disabled). """
    def on_return(event):
        widget = event.widget
        if isinstance(widget, tk.Text):
            return None                 # a new line in the field
        if isinstance(widget, (ttk.Button, tk.Button)):
            if str(widget.cget('state')) != 'disabled':
                widget.invoke()
            return 'break'
        ok()
        return 'break'

    def on_escape(_event):
        (cancel or dialog.destroy)()
        return 'break'
    dialog.bind('<Return>', on_return)
    dialog.bind('<KP_Enter>', on_return)
    dialog.bind('<Escape>', on_escape)
    if first is not None:
        dialog.after_idle(lambda: _focus(first))


_FIELDS = (ttk.Entry, ttk.Combobox, ttk.Spinbox, ttk.Checkbutton, ttk.Radiobutton, tk.Entry, tk.Spinbox,
           tk.Checkbutton, tk.Radiobutton, tk.Text)


def first_field(root):
    """ the first input field in the widget tree (creation order, depth first) that is shown and not disabled;
    None if there is none (then the focus stays where Tk puts it) """
    for child in root.winfo_children():
        if isinstance(child, _FIELDS):
            try:
                if str(child.cget('state')) != 'disabled' and str(child.cget('takefocus')) != '0':
                    return child
            except tk.TclError:
                pass                    # a widget without these options: not a field to start in
        found = first_field(child)
        if found is not None:
            return found
    return None


def _focus(widget):
    try:
        if widget.winfo_exists():
            widget.focus_set()
    except tk.TclError:
        pass                            # closed before it was idle


class CallConfirmDialog(tk.Toplevel):
    """ Bestätigung durch Eintippen des Ziel-Rufzeichens (mit oder ohne SSID) """

    def __init__(self, parent, fonts, call: str, action: str, consequence: str):
        super().__init__(parent)
        self.configure(background=theme_bg(self))
        self.result = False
        self._call = call.upper()
        self._base = self._call.split('-')[0]
        self.title(action)
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        body = ttk.Frame(self, padding=18)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=action, style='PRPTitle.TLabel').pack(anchor='w')
        ttk.Label(body, text=consequence, wraplength=420, justify='left').pack(anchor='w', pady=(6, 14))
        ttk.Label(body, text=tr('prpa_confirm_type_call').format(self._call)).pack(anchor='w')
        self._var = tk.StringVar(self)
        entry = ttk.Entry(body, textvariable=self._var, font=fonts.mono, width=14)
        entry.pack(anchor='w', pady=(4, 14))
        btns = ttk.Frame(body)
        btns.pack(fill=tk.X)
        self._ok = ttk.Button(btns, text=action, style='PRPDanger.TButton', command=self._on_ok, state='disabled')
        self._ok.pack(side=tk.RIGHT)
        ttk.Button(btns, text=tr('prpa_cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 8))
        self._var.trace_add('write', lambda *_: self._check())
        dialog_keys(self, entry, self._on_ok)        # R66: Enter only acts once the call matches
        entry.focus_set()
        self.update_idletasks()
        top = parent.winfo_toplevel()
        self.geometry(f'+{top.winfo_rootx() + 120}+{top.winfo_rooty() + 120}')
        self.grab_set()

    def _matches(self):
        typed = self._var.get().strip().upper()
        return typed in (self._call, self._base)

    def _check(self):
        self._ok.configure(state='normal' if self._matches() else 'disabled')

    def _on_ok(self):
        if self._matches():
            self.result = True
            self.destroy()


def confirm_by_call(parent, fonts, call, action, consequence) -> bool:
    dlg = CallConfirmDialog(parent, fonts, call, action, consequence)
    parent.wait_window(dlg)
    return dlg.result


class KeyValueGrid(ttk.Frame):
    """ Zweispaltige Werte-Tabelle: Bezeichnung links (ruhig), Wert rechts daneben """

    def __init__(self, master, fonts, rows: list, wrap=280):
        super().__init__(master)
        self._labels = {}
        for i, (key, text) in enumerate(rows):
            ttk.Label(self, text=text, style='PRPQuiet.TLabel').grid(row=i, column=0, sticky='nw', padx=(0, 18), pady=2)
            val = ttk.Label(self, text='–', anchor='w', wraplength=wrap, justify='left')
            val.grid(row=i, column=1, sticky='nw', pady=2)
            self._labels[key] = val
        self.columnconfigure(1, weight=1)

    def set(self, key, value):
        lbl = self._labels.get(key)
        if lbl is not None:
            lbl.configure(text=value if value not in (None, '') else '–')

    def clear(self):
        for lbl in self._labels.values():
            lbl.configure(text='–')
