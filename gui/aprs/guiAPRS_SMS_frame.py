"""
Vorlage: ChatGPT
Fern-GUI S2 order 5: the chat tab of the APRS monitor reaches the core only over core/ui_port (aprs.msg_pool,
aprs.spooler, aprs.msg_for_call, aprs.msg_send - the core's send_pn_msg as before; ax25aprs/aprs_ui_port.py).
"""

import tkinter as tk
from datetime import datetime
from tkinter import ttk

from ax25aprs.aprs_constant import APRS_CQ_ADDRESSES
from gui.aprs import aprs_ui
from gui.gui_classes import guiCL_wheel
from ax25aprs.aprs_checks import is_cq_call
from ax25aprs.aprs_msg_store import MSG_STATE_SYMBOL, clean_tx_path, msg_status

TX_PATH_PRESETS = ('WIDE1-1>WIDE2-1', 'WIDE1-1', 'WIDE2-1', 'WIDE2-2')



class ChatBubbleCanvas(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, bg="#1e1e1e", highlightthickness=0)

        self.messages = []
        self.bind("<Configure>", lambda e: self.redraw())

    def add_message(self, msg):
        self.messages.append(msg)
        self.redraw()
        self.yview_moveto(1.0)

    def clear(self):
        self.messages.clear()
        self.delete("all")

    def redraw(self):
        self.delete("all")

        y = 10
        width = self.winfo_width()

        for msg in self.messages:
            bubble_w = min(400, width - 80)
            is_own = msg["own"]

            x = width - bubble_w - 20 if is_own else 20

            # -------- TEXT --------
            text_id = self.create_text(
                x + 10,
                y + 10,
                anchor="nw",
                text=msg["text"],
                width=bubble_w - 20,
                fill="white",
                font=("Segoe UI", 10)
            )

            bbox = self.bbox(text_id)

            # -------- META --------
            meta_y = bbox[3] + 5

            footer = f"{msg['time']} {msg['ack']}"
            footer_id = self.create_text(
                x + bubble_w - 10,
                meta_y,
                anchor="ne",
                text=footer,
                fill="#cccccc",
                font=("Segoe UI", 8)
            )

            path_id = self.create_text(
                x + 10,
                meta_y,
                anchor="nw",
                text=f"[{msg['path']}]",
                fill="#aaaaaa",
                font=("Segoe UI", 7),
                width=bubble_w - 20
            )

            # neue bbox inkl meta!
            full_bbox = self.bbox(text_id, footer_id, path_id)

            # -------- BUBBLE --------
            color = "#2ecc71" if is_own else "#3a3a3a"

            rect = self.create_rectangle(
                full_bbox[0] - 10,
                full_bbox[1] - 5,
                full_bbox[2] + 10,
                full_bbox[3] + 5,
                fill=color,
                outline=""
            )

            self.tag_lower(rect, text_id)

            # nächster Block
            y = full_bbox[3] + 15

        self.config(scrollregion=(0, 0, width, y))

class APRSChatFrame(ttk.Frame):
    def __init__(self, parent, aprs_win):
        """ aprs_win: the APRS monitor (its way to the main window and the UiClient) """
        super().__init__(parent)

        self._aprs_root    = aprs_win

        self._current_call = None

        self._build_ui()
        """"""
        manager = getattr(aprs_ui.main_gui(self), 'toplevel_manager', None)
        if manager is not None:
            manager.aprs_pn_msg_frame.append(self)
        """"""
        self.update_aprs_msg_frame()

    # =====================================================
    def _messages(self) -> list:
        """ query aprs.msg_pool (no answer: empty) """
        pool = aprs_ui.unpacked(aprs_ui.kept(self, 'aprs.msg_pool', None, self._came)) or {}    # R68: no waiting
        return list(pool.get('message') or [])

    def _spooled(self) -> set:
        """ query aprs.spooler: the msg numbers still in the outbox """
        return set((aprs_ui.kept(self, 'aprs.spooler', None, self._came) or {}).keys())

    def _came(self):
        """ R68: messages or the outbox came from the core (asked without waiting) """
        try:
            if self.winfo_exists():
                self.update_aprs_msg_frame()
        except tk.TclError:
            pass                        # the window closed meanwhile

    # =====================================================
    def _build_ui(self):
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # CALL LIST
        self.call_list = tk.Listbox(self, width=15)      # R66: a call with SSID is 9 characters; room for the bar
        self.call_list.grid(row=0, column=0, sticky="ns")
        self.call_list.bind("<<ListboxSelect>>", self._on_call)

        # RIGHT SIDE
        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        # CHAT + SCROLLBAR CONTAINER
        chat_frame = ttk.Frame(right)
        chat_frame.grid(row=0, column=0, sticky="nsew")
        chat_frame.rowconfigure(0, weight=1)
        chat_frame.columnconfigure(0, weight=1)

        self.canvas = ChatBubbleCanvas(chat_frame)
        self.canvas.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(chat_frame, orient="vertical", command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")

        self.canvas.configure(yscrollcommand=scrollbar.set)

        # Mousewheel Support
        # one wheel for all windows (gui/gui_classes/guiCL_wheel.py); bind_all replaced the wheel of every other
        # window and never went away (R38 user bug)
        guiCL_wheel.register(self.canvas, lambda step: (self.canvas.yview_scroll(step, "units"), True)[1])

        # INPUT FRAME - R66 (GUI-2 fit check): two rows. In one row sender, port, path, ACK, entry and Send asked
        # 200-280 px more than the monitor's right half has at 1280x720 (69-150 px at 1536x810): sender, port
        # and path on top (the path takes what is left), the text with ACK and Send below
        bottom = ttk.Frame(right)
        bottom.grid(row=1, column=0, sticky="ew")
        bottom.columnconfigure(2, weight=1)       # the path on top, the entry below

        # MyCall
        self.mycall_var = tk.StringVar(value=self._get_my_call())
        ttk.Combobox(
            bottom,
            textvariable=self.mycall_var,
            values=aprs_ui.cfg(self).get_stat_CFG_keys(),
            width=8
        ).grid(row=0, column=0, sticky="w")

        # Port
        ports = aprs_ui.radio_port_ids(self)        # snapshot 'ports'
        self.port_var = tk.StringVar(value=str(ports[0] if ports else 0))
        ttk.Combobox(bottom, textvariable=self.port_var, values=ports, width=3).grid(row=0, column=1, sticky="w",
                                                                                     padx=(3, 0))

        # Path
        self.path_var = tk.StringVar(value=TX_PATH_PRESETS[0])
        self.path_combo = ttk.Combobox(bottom, textvariable=self.path_var, width=6)     # grows with the room
        self.path_combo.grid(row=0, column=2, columnspan=3, sticky="ew", padx=(3, 0))

        # ACK
        self.ack_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bottom, text="ACK", variable=self.ack_var).grid(row=1, column=3, sticky="w", padx=(3, 0),
                                                                   pady=(2, 0))

        # Entry
        self.entry = ttk.Entry(bottom, width=1)     # width 1: it asks for nothing, the grid gives it the room
        self.entry.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(2, 0))
        self.entry.bind("<Return>", self._send)

        # GUI-2-101: width 6, not the theme's button minimum (about 11 characters in clam/alt): 15 px cut (vps)
        ttk.Button(bottom, text="Send", width=6, command=self._send).grid(row=1, column=4, sticky="e", padx=(3, 0),
                                                                  pady=(2, 0))

    # =====================================================
    def _get_my_call(self):
        calls = aprs_ui.cfg(self).get_stat_CFG_keys()
        return calls[0] if calls else ""

    # =====================================================
    def _on_call(self, event):
        sel = self.call_list.curselection()
        if not sel:
            return

        self._current_call = self.call_list.get(sel[0])
        self._reload_chat()
        self._update_paths()

    # =====================================================
    def _get_ack(self, msg):
        msg_no = msg.get("msgNo")
        if not msg_no:
            return ""
        # PRIO 32 E2/M2: status per message from the core (ack, rej, sent, timeout, resent ...)
        spool = getattr(self, '_spool_now', None)       # read once per reload (_reload_chat)
        state = msg_status(msg, in_spooler=str(msg_no) in (self._spooled() if spool is None else spool))
        return MSG_STATE_SYMBOL.get(state, "")

    # =====================================================
    def _reload_chat(self):
        self.canvas.clear()

        msgs = self._messages()
        self._spool_now = self._spooled()

        for m in msgs:
            if not self._filter(m):
                continue

            self.canvas.add_message({
                "text": m.get("message_text", ""),
                "time": m.get("rx_time", datetime.now()).strftime("%H:%M"),
                "ack": self._get_ack(m),
                "path": ">".join(m.get("path", [])),
                "from": m.get("from"),
                "own": m.get("from") == self.mycall_var.get()
            })
        self._spool_now = None

    # =====================================================
    def _filter(self, m):
        if self._current_call in APRS_CQ_ADDRESSES:
            return is_cq_call(m.get("addresse", ""))

        return (
            m.get("from") == self._current_call
            or m.get("addresse") == self._current_call
        )

    # =====================================================
    def _send(self, event=None):
        if not self._current_call:
            return

        msg = self.entry.get().strip()
        if not msg:
            return

        path = self.path_var.get().split(">") if self.path_var.get() else []

        pack = {
            "from": self.mycall_var.get(),
            "addresse": self._current_call,
            "port_id": self.port_var.get(),
            "path": path,
        }

        # command aprs.msg_send: the core's send_pn_msg as before (its result was not looked at before either)
        aprs_ui.call(self, "aprs.msg_send", pack=aprs_ui.packed(pack), text=msg, ack=bool(self.ack_var.get()))

        self.entry.delete(0, tk.END)

    # =====================================================
    def _update_paths(self):
        # PRIO 32 S1: fixed, ordered choice - the usual paths first (no WIDE3-3 ... WIDE7-7, no random
        # preselection); paths of earlier messages follow without '*' and APRS-IS parts (S3)
        paths = list(TX_PATH_PRESETS)
        for m in aprs_ui.unpacked(aprs_ui.query(self, "aprs.msg_for_call", call=str(self._current_call))) or []:
            p = ">".join(clean_tx_path(m.get("path", [])))
            if p and p not in paths:
                paths.append(p)
        self.path_combo["values"] = paths
        if self.path_var.get() not in paths:
            self.path_var.set(paths[0])

    def _update_call_list(self):
        msgs = self._messages()

        calls = set()

        my_call = self._get_my_call()

        for m in msgs:
            frm = m.get("from", "")
            to = m.get("addresse", "")

            if frm and frm != my_call:
                calls.add(frm)

            if to and to != my_call:
                calls.add(to)

        # CQ / ALL / QST immer hinzufügen
        for cq in APRS_CQ_ADDRESSES:
            calls.add(cq)

        calls = sorted(calls)

        # aktuelle Auswahl merken
        current = self._current_call

        self.call_list.delete(0, tk.END)

        for c in calls:
            self.call_list.insert(tk.END, c)

        # Auswahl wieder setzen wenn möglich
        if current in calls:
            idx = calls.index(current)
            self.call_list.selection_set(idx)
        elif calls:
            self.call_list.selection_set(0)
            self._current_call = calls[0]
    # =====================================================

    def update_aprs_msg_frame(self):
        #if self._current_call:
        self._reload_chat()
        self._update_call_list()


    # =====================================================
    """
    def tasker(self):
        self._reload_chat()
    """
