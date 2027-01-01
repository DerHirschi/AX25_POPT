"""
Mesh chat console window ('mesh_chat'): history of the mesh text bridge, send to the channel or to a node of
the port's table bridge_nodes. All logic is in the Tk free MeshChatModel (gui/mesh/chat_model.py, R63), which
reaches the core only through the facade meshchat.*; this window only polls it from the Tk main loop (thread rule
of gui/guiToplevelBase.py). No callback from another thread reaches it.
"""
import tkinter as tk
from tkinter import ttk
from tkinter import scrolledtext

from cfg.logger_config import logger
from gui.mesh.chat_model import GAP, MeshChatModel, SEND_OK
from gui.guiToplevelBase import PoPTToplevel, theme_scrolled_text
from gui.settings.port_settings.common import show_state, state_color, text_colors
from gui import fonts
from gui.gui_classes.guiCL_wrap import follow_wrap

POLL_MS = 250
ALL_PORTS = '*'


def _wrapping_label(parent, **kwargs) -> ttk.Label:
    """ ttk.Label that wraps its text at its own width (packed with fill='x'). """
    label = ttk.Label(parent, justify='left', **kwargs)
    follow_wrap(label, (label,), lambda w: max(80, w - 4), add=None)
    return label


class MeshChatWin(PoPTToplevel):
    def __init__(self, root_win, model: MeshChatModel = None):
        super().__init__(root_win, size=(720, 480), manager_attr='mesh_chat_win')
        self.title(self._getTabStr('mesh_chat'))
        self.minsize(420, 260)
        get_ui = getattr(root_win, 'get_ui_client', None)          # R63: the core only through meshchat.*
        self._model = model or MeshChatModel(get_ui() if callable(get_ui) else None)
        self._after_id = None
        self._closed = False
        self._port_ids = []
        self._build()
        self._refresh_ports()
        self._show(self._model.attach())
        self._after_id = self.after(POLL_MS, self._poll)

    # ------------------------------------------------------------------ widgets
    def _build(self):
        tab = self._getTabStr
        top = ttk.Frame(self)
        top.pack(fill='x', padx=6, pady=4)
        ttk.Label(top, text=tab('mesh_chat_port')).pack(side='left')
        self._port_var = tk.StringVar(self)
        self._port_box = ttk.Combobox(top, textvariable=self._port_var, state='readonly', width=24)
        self._port_box.pack(side='left', padx=4)
        self._port_box.bind('<<ComboboxSelected>>', lambda _e: self._on_filter())
        self._direct_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(top, text=tab('mesh_chat_direct_only'), variable=self._direct_var,
                        command=self._on_filter).pack(side='left', padx=(8, 0))
        # state in a row of its own, wrapped: the longest text (no port with bridge) never fits beside the
        # port box, and the built-in themes need more room (fit audit R42, GUI-2>MESHTASTIC-1)
        self._state_label = _wrapping_label(self)
        self._state_label.pack(fill='x', padx=6)

        self._text = scrolledtext.ScrolledText(self, wrap='word', height=12, state='disabled')
        theme_scrolled_text(self._text)
        fg, bg, _cursor = text_colors(self)
        self._text.configure(foreground=fg, background=bg)
        self._text.tag_configure('tx', foreground=state_color(self, 'off'))
        self._text.tag_configure('direct', foreground=state_color(self, 'wait'))
        self._text.tag_configure(GAP, foreground=state_color(self, 'down'))
        self._text.pack(fill='both', expand=True, padx=6)

        dest = ttk.Frame(self)
        dest.pack(fill='x', padx=6, pady=(4, 0))
        ttk.Label(dest, text=tab('mesh_chat_to')).pack(side='left')
        self._dest_mode = tk.StringVar(self, value='channel')
        ttk.Radiobutton(dest, text=tab('mesh_chat_channel'), value='channel', variable=self._dest_mode,
                        command=self._on_dest).pack(side='left', padx=4)
        ttk.Radiobutton(dest, text=tab('mesh_chat_node'), value='node', variable=self._dest_mode,
                        command=self._on_dest).pack(side='left')
        self._dest_var = tk.StringVar(self)
        self._dest_box = ttk.Combobox(dest, textvariable=self._dest_var, state='disabled', width=12)
        self._dest_box.pack(side='left', padx=4)

        entry = ttk.Frame(self)
        entry.pack(fill='x', padx=6, pady=4)
        self._entry_var = tk.StringVar(self)
        self._entry = ttk.Entry(entry, textvariable=self._entry_var, font=fonts.mono(entry))
        self._entry.pack(side='left', fill='x', expand=True)
        self._entry.bind('<Return>', lambda _e: self._on_send())
        self._entry_var.trace_add('write', lambda *_a: self._update_size())
        self._send_btn = ttk.Button(entry, text=tab('mesh_chat_send'), command=self._on_send)
        self._send_btn.pack(side='left', padx=(4, 0))

        status = ttk.Frame(self)
        status.pack(fill='x', padx=6, pady=(0, 6))
        self._size_label = ttk.Label(status)
        self._size_label.pack(side='left')
        self._result_label = ttk.Label(status)
        self._result_label.pack(side='right')
        _wrapping_label(self, text=tab('mesh_chat_hint')).pack(fill='x', padx=6, pady=(0, 4))

    # ------------------------------------------------------------------ ports and filter
    def _selected_port(self):
        index = self._port_box.current()
        if index <= 0 or index > len(self._port_ids):
            return None
        return self._port_ids[index - 1]

    def _send_port(self):
        """ Port for sending: the selected one, or the only one with a bridge. """
        port_id = self._selected_port()
        if port_id is not None:
            return port_id
        bridged = [row[0] for row in self._model.ports() if row[3]]
        return bridged[0] if len(bridged) == 1 else None

    def _refresh_ports(self):
        rows = self._model.ports()
        selected = self._selected_port()
        self._port_ids = [row[0] for row in rows]
        self._port_box.configure(values=[ALL_PORTS] + [f'{row[0]} {row[1]}' for row in rows])
        self._port_box.current(self._port_ids.index(selected) + 1 if selected in self._port_ids else 0)
        self._update_state(rows)
        self._update_dest_calls()

    def _update_state(self, rows=None):
        rows = rows if rows is not None else self._model.ports()
        port_id = self._send_port()
        row = next((r for r in rows if r[0] == port_id), None)
        if not any(r[3] for r in rows):
            show_state(self._state_label, 'off', self._getTabStr('mesh_chat_no_ports'))
        elif row is None:
            show_state(self._state_label, 'off', '')
        elif not row[3]:
            show_state(self._state_label, 'off', self._getTabStr('mesh_chat_bridge_off'))
        elif row[2]:
            show_state(self._state_label, 'up', self._getTabStr('mesh_chat_connected'))
        else:
            show_state(self._state_label, 'down', self._getTabStr('mesh_chat_disconnected'))
        self._send_btn.configure(state='normal' if row is not None and row[3] else 'disabled')

    def _update_dest_calls(self):
        port_id = self._send_port()
        calls = self._model.dest_calls(port_id) if port_id is not None else []
        self._dest_box.configure(values=calls)
        if self._dest_var.get() not in calls:
            self._dest_var.set(calls[0] if calls else '')

    def _on_filter(self):
        self._model.port_id = self._selected_port()
        self._model.direct_only = bool(self._direct_var.get())
        self._model.take_new()                     # already in the history below
        self._clear()
        self._show(self._model.history())
        self._update_state()
        self._update_dest_calls()
        self._update_size()

    def _on_dest(self):
        self._dest_box.configure(state='readonly' if self._dest_mode.get() == 'node' else 'disabled')

    # ------------------------------------------------------------------ text
    def _clear(self):
        self._text.configure(state='normal')
        self._text.delete('1.0', 'end')
        self._text.configure(state='disabled')

    def _show(self, entries):
        if not entries:
            return
        at_end = self._text.yview()[1] >= 0.999
        self._text.configure(state='normal')
        for entry in entries:
            _stamp, _who, _marker, _text, tag = self._model.format_entry(entry)
            line = self._model.format_line(entry, gap_text=self._getTabStr('mesh_chat_gap'))
            self._text.insert('end', line + '\n', (tag,))
        excess = int(self._text.index('end-1c').split('.')[0]) - 1000
        if excess > 0:
            self._text.delete('1.0', f'{excess + 1}.0')
        self._text.configure(state='disabled')
        if at_end:
            self._text.see('end')

    def _update_size(self):
        port_id = self._send_port()
        if port_id is None:
            self._size_label.configure(text='')
            return
        size, packets, chunk = self._model.chunk_info(port_id, self._entry_var.get())
        self._size_label.configure(text=self._getTabStr('mesh_chat_size').format(size, packets, chunk))

    # ------------------------------------------------------------------ actions
    def _on_send(self):
        port_id = self._send_port()
        dest = self._dest_var.get() if self._dest_mode.get() == 'node' else ''
        result = self._model.send(port_id, self._entry_var.get(), dest)
        if not result:                                  # queued: the core's answer comes with the poll
            show_state(self._result_label, 'wait', self._getTabStr('mesh_chat_send_queued'))
            self._entry_var.set('')
            return
        self._show_result(result)

    def _show_result(self, result: str):
        show_state(self._result_label, 'up' if result == SEND_OK else 'down',
                   self._getTabStr(f'mesh_chat_send_{result}'))

    def _poll(self):
        self._after_id = None
        if self._closed:
            return
        try:
            self._show(self._model.take_new())
            for result in self._model.take_results():
                self._show_result(result)
            self._update_state()
        except tk.TclError:
            return
        except Exception as ex:
            logger.error(f'Mesh chat window: {ex!r}', exc_info=True)
        self._after_id = self.after(POLL_MS, self._poll)

    def destroy_win(self):
        self._closed = True
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self._model.detach()
        super().destroy_win()
