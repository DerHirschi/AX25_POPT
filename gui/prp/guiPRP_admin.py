import json
import queue
import time as _time
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from datetime import datetime, timedelta
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab, conv_timestamp_delta
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP, SUB_OP_NAME
from gui.prp.guiPRP_admin_editor import PRPAdminEditor
from prp.prp_remote import PRPremote

logger = PRP_ADMIN_LOG


class ConfigKeyDialog(tk.Toplevel):
    def __init__(self, parent, keys, title="Config Get", prompt="Config-Key auswählen:"):
        super().__init__(master=parent)
        self.title(title)
        self.geometry(f"+{parent.winfo_x() + 100}+{parent.winfo_y() + 100}")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.result = None

        ttk.Label(self, text=prompt, font=("TkDefaultFont", 10)).pack(padx=15, pady=(15, 5))

        choices = sorted(keys) + ["* (ALL)"]
        self._var = tk.StringVar()
        self._cb = ttk.Combobox(self, textvariable=self._var, values=choices, width=35, state="normal")
        self._cb.pack(padx=15, pady=5)
        self._cb.bind("<Return>", self._on_ok)

        btn_f = ttk.Frame(self)
        btn_f.pack(pady=(5, 15))
        ttk.Button(btn_f, text="OK", command=self._on_ok).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_f, text="Abbrechen", command=self.destroy).pack(side=tk.LEFT, padx=5)

        self._cb.focus_set()
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def _on_ok(self, event=None):
        val = self._var.get().strip()
        if val == "* (ALL)":
            self.result = "*"
        elif val:
            self.result = val
        self.destroy()


class PRP_AdminGUI(tk.Toplevel):
    def __init__(self, root_cl):
        super().__init__(master=root_cl.main_win)
        self._get_str = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._gui_root = root_cl
        self.style = self._gui_root.style
        self.guiIcon = self._gui_root.guiIcon

        self.title('PRP-Admin')
        self.geometry(f"900x550+{self._gui_root.main_win.winfo_x() + 50}+{self._gui_root.main_win.winfo_y() + 50}")
        self.protocol("WM_DELETE_WINDOW", self._destroy_win)
        self.resizable(True, True)
        try:
            self.iconbitmap("favicon.ico")
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file='popt.png'))
            except Exception:
                pass
        self.lift()

        self._active_conn = None
        self._active_prp = None
        # Admin-Recht der Gegenstelle ist lokal unbekannt; erst eine Antwort klärt es (B12)
        # uid -> True (OK erhalten) / False (NACK erhalten)
        self._admin_state = {}
        self._frame_start_time = 0.0
        self._prev_npm = None
        self._last_comp_time = 0.0
        self._config_editor = None
        self._userdb_editor = None
        self._userdb_cache = {}
        self._config_cache = {}
        # Admin-Antworten kommen im PRP-RX-Thread an. Tk darf nur im
        # Main-Thread angefasst werden -> thread-sichere Queue, Drain in tasker().
        self._response_queue = queue.Queue()

        self._build_ui()
        self._refresh_connections()

        self._gui_root.toplevel_manager.prp_admin_win = self

        # Tastaturkürzel
        self.bind('<Control-g>', lambda e: self._do_config_get())
        self.bind('<Control-s>', lambda e: self._do_config_set())
        self.bind('<Control-f>', lambda e: self._do_file_dl())
        self.bind('<Control-r>', lambda e: self._do_run_cmd())
        self.bind('<Control-p>', lambda e: self._do_ping())

    def _build_ui(self):
        main_f = ttk.Frame(self)
        main_f.pack(expand=True, fill='both')

        # === Connection selection
        top_f = ttk.Frame(main_f)
        top_f.pack(fill='x', pady=(0, 5))

        ttk.Label(top_f, text="Ziel-Call:").pack(side='left')
        self._conn_var = tk.StringVar()
        self._conn_cb = ttk.Combobox(top_f, textvariable=self._conn_var, width=25, state='readonly')
        self._conn_cb.pack(side='left', padx=5)
        self._conn_cb.bind('<<ComboboxSelected>>', self._on_conn_selected)
        ttk.Button(top_f, text="Aktualisieren", command=self._refresh_connections).pack(side='left', padx=2)

        # Status icons
        self._status_label = ttk.Label(top_f, text="[Keine Verbindung]")
        self._status_label.pack(side='left', padx=10)

        # === Log area
        log_f = ttk.LabelFrame(main_f, text="Aktions-Log")
        log_f.pack(expand=True, fill='both', pady=(0, 5))
        self._log_text = scrolledtext.ScrolledText(log_f, height=8, state='disabled', wrap='word')
        self._log_text.pack(expand=True, fill='both', padx=2, pady=2)

        # === PRP-Status (Metadaten)
        status_f = ttk.LabelFrame(main_f, text="PRP-Status")
        status_f.pack(fill='x', pady=(0, 5))

        rx_f = ttk.Frame(status_f)
        rx_f.pack(fill='x', padx=2, pady=1)
        ttk.Label(rx_f, text="RX:").pack(side='left')
        self._rx_progress = ttk.Progressbar(rx_f, length=200, mode='determinate')
        self._rx_progress.pack(side='left', padx=5)
        self._rx_status = ttk.Label(rx_f, text="-", width=55, anchor='w')
        self._rx_status.pack(side='left')

        meta_f = ttk.Frame(status_f)
        meta_f.pack(fill='x', padx=2, pady=1)
        self._tx_meta = ttk.Label(meta_f, text="TX: ---")
        self._tx_meta.pack(side='left', padx=(0, 15))
        self._rx_meta = ttk.Label(meta_f, text="RX: ---")
        self._rx_meta.pack(side='left')

        time_f = ttk.Frame(status_f)
        time_f.pack(fill='x', padx=2, pady=1)
        self._speed_label = ttk.Label(time_f, text="Geschw: ---")
        self._speed_label.pack(side='left', padx=(0, 15))
        self._eta_label = ttk.Label(time_f, text="ETA: ---")
        self._eta_label.pack(side='left')

        # === Button groups
        btn_f = ttk.Frame(main_f)
        btn_f.pack(fill='x')

        left_f = ttk.LabelFrame(btn_f, text="Konfiguration")
        left_f.pack(side='left', fill='both', expand=True, padx=(0, 2))

        ttk.Button(left_f, text="Config Get", command=self._do_config_get).pack(fill='x', padx=2, pady=1)
        ttk.Button(left_f, text="Config Set", command=self._do_config_set).pack(fill='x', padx=2, pady=1)
        ttk.Button(left_f, text="Config Editor", command=self._open_config_editor).pack(fill='x', padx=2, pady=1)
        log_sel_f = ttk.Frame(left_f)
        log_sel_f.pack(fill='x', padx=2, pady=1)
        ttk.Label(log_sel_f, text="Log:").pack(side='left')
        self._log_type_var = tk.StringVar(value='admin')
        log_choices = ['admin', 'popt', 'bbs']
        ttk.Combobox(log_sel_f, textvariable=self._log_type_var, values=log_choices, width=10, state='readonly').pack(side='left', padx=2)
        ttk.Button(log_sel_f, text="Anzeigen", command=self._do_show_log).pack(side='right')
        ttk.Button(log_sel_f, text="Löschen", command=self._do_clear_log).pack(side='right', padx=2)

        mid_f = ttk.LabelFrame(btn_f, text="System")
        mid_f.pack(side='left', fill='both', expand=True, padx=2)

        ttk.Button(mid_f, text="Sysinfo", command=lambda: self._send('SYS_INFO', {"op": "sysinfo"})).pack(fill='x', padx=2, pady=1)
        ttk.Button(mid_f, text="Ping", command=self._do_ping).pack(fill='x', padx=2, pady=1)
        ttk.Button(mid_f, text="Run Cmd", command=self._do_run_cmd).pack(fill='x', padx=2, pady=1)
        ttk.Button(mid_f, text="Restart", command=lambda: self._confirm_and_send("Restart", "PoPT wirklich neustarten?", 'RESTART_POPT', {"op": "restart"})).pack(fill='x', padx=2, pady=1)
        ttk.Button(mid_f, text="Reboot", command=lambda: self._confirm_and_send("Reboot", "System wirklich neu starten?", 'REBOOT', {"op": "reboot"})).pack(fill='x', padx=2, pady=1)
        ttk.Button(mid_f, text="Shutdown", command=lambda: self._confirm_and_send("Shutdown", "System wirklich herunterfahren?", 'SHUTDOWN', {"op": "shutdown"})).pack(fill='x', padx=2, pady=1)

        right_f = ttk.LabelFrame(btn_f, text="Daten / Benutzer")
        right_f.pack(side='left', fill='both', expand=True, padx=(2, 0))

        ttk.Button(right_f, text="UserDB get", command=lambda: self._send('GET_USERDB', {"op": "get"})).pack(fill='x', padx=2, pady=1)
        ttk.Button(right_f, text="UserDB Editor", command=self._open_userdb_editor).pack(fill='x', padx=2, pady=1)
        ttk.Button(right_f, text="Stats", command=lambda: self._send('GET_STATS', {"op": "get"})).pack(fill='x', padx=2, pady=1)
        ttk.Button(right_f, text="File Download", command=self._do_file_dl).pack(fill='x', padx=2, pady=1)
        ttk.Button(right_f, text="Disco All", command=lambda: self._confirm_and_send("Disconnect All", "Alle Verbindungen wirklich trennen?", 'DISCONNECT_ALL', {"op": "disconnect_all"})).pack(fill='x', padx=2, pady=1)

        # === CLI input
        cli_f = ttk.Frame(main_f)
        cli_f.pack(fill='x', pady=(5, 0))
        ttk.Label(cli_f, text="CLI:").pack(side='left')
        self._cli_var = tk.StringVar()
        self._cli_entry = ttk.Entry(cli_f, textvariable=self._cli_var)
        self._cli_entry.pack(side='left', fill='x', expand=True, padx=5)
        self._cli_entry.bind('<Return>', self._on_cli_send)
        ttk.Button(cli_f, text="Senden", command=self._on_cli_send).pack(side='left')

    def _refresh_connections(self):
        ph = self._gui_root.get_PH_mainGUI()
        if not hasattr(ph, 'connection_manager'):
            return
        conn_mgr = ph.connection_manager
        all_conns = conn_mgr.get_all_connections(with_null=True)
        prp_conns = []
        for ch_idx, conn in all_conns.items():
            # B6: Nur echte PRP-Instanzen (NetRom-L4 hat z.B. ein _DummyPRP ohne Admin)
            if isinstance(getattr(conn, 'prp', None), PRPremote):
                prp_conns.append(str(conn.uid))
        self._conn_cb['values'] = prp_conns
        if prp_conns and not self._conn_var.get():
            self._conn_cb.current(0)
            self._on_conn_selected()

    def _on_conn_selected(self, event=None):
        uid = self._conn_var.get()
        if not uid:
            self._active_conn = None
            self._active_prp = None
            self._status_label.config(text="[Keine Verbindung]")
            self._frame_start_time = 0.0
            self._prev_npm = None
            self._last_comp_time = 0.0
            return
        ph = self._gui_root.get_PH_mainGUI()
        if not hasattr(ph, 'connection_manager'):
            return
        conn = ph.connection_manager.get_connections_by_uid(uid)
        if conn and isinstance(getattr(conn, 'prp', None), PRPremote):
            self._active_conn = conn
            self._active_prp = conn.prp
            self._status_label.config(text=self._status_text(uid, self._active_prp))
        else:
            self._active_conn = None
            self._active_prp = None
            self._status_label.config(text="[Keine Verbindung]")

    def _status_text(self, uid, prp):
        hs = prp.is_handshake
        login_ok = bool(prp.get_rem_states.get('login_ok', False)) if hs else False
        if not login_ok:
            admin = 'nein'
        else:
            admin = {True: 'ja', False: 'nein (NACK)'}.get(self._admin_state.get(uid), '?')
        return (f"[{uid}] Handshake: {'ja' if hs else 'nein'} | "
                f"Login: {'ja' if login_ok else 'nein'} | Admin: {admin}")

    def _set_admin_state(self, resp: dict):
        uid = self._conn_var.get()
        if not uid or not isinstance(resp, dict):
            return
        if resp.get('nack'):
            self._admin_state[uid] = False
        elif resp.get('status') == 'ok':
            self._admin_state[uid] = True

    def _queue_response(self, func, *args):
        """Thread-safe: wird aus dem PRP-RX-Thread aufgerufen. Kein Tk-Zugriff."""
        self._response_queue.put((func, args))

    def _drain_responses(self):
        """Main-Thread: queued Antworten/Callbacks ausfuehren."""
        while True:
            try:
                func, args = self._response_queue.get_nowait()
            except queue.Empty:
                return
            try:
                func(*args)
            except tk.TclError:
                pass

    def _log(self, msg):
        ts = datetime.now().strftime('%H:%M:%S')
        self._log_text.configure(state='normal')
        self._log_text.insert('end', f"{ts}  {msg}\n")
        self._log_text.see('end')
        self._log_text.configure(state='disabled')

    def _send(self, sub_op_name, payload_dict):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        sub_op_id = ADMIN_SUB_OP.get(sub_op_name)
        if sub_op_id is None:
            self._log(f"FEHLER: Unbekannte Sub-OP {sub_op_name}")
            return
        payload = json.dumps(payload_dict).encode('utf-8')
        ok = self._active_prp.prp_admin.send_admin_request(
            sub_op_id, payload,
            callback=lambda sid, data: self._queue_response(self._on_response, sid, data))
        if ok:
            self._log(f"{sub_op_name} -> gesendet")
        else:
            self._log(f"FEHLER: {sub_op_name} konnte nicht gesendet werden")

    def _on_response(self, sub_op_id, data):
        try:
            resp = json.loads(data.decode('utf-8'))
            self._set_admin_state(resp)
            status = resp.get('status', '?')
            sub_op_name = SUB_OP_NAME.get(sub_op_id, sub_op_id)

            # Cache vollstaendige UserDB-Daten fuer Editor
            if (sub_op_name == 'GET_USERDB'
                    and resp.get('status') == 'ok'
                    and 'users' in resp
                    and 'call' not in resp.get('user', {})):
                self._userdb_cache.clear()
                for u in resp.get('users', []):
                    self._userdb_cache[u.get('Call', u.get('call_str', '?'))] = u

            # Cache Config-Daten fuer Editor + Combobox
            if (sub_op_name == 'GET_CONFIG'
                    and resp.get('status') == 'ok'):
                if 'keys' in resp:
                    self._config_cache['__keys__'] = resp['keys']
                elif 'value' in resp:
                    key = resp.get('key', '?')
                    val = resp['value']
                    if val is None:
                        pass
                    elif key == '*':
                        if isinstance(val, dict):
                            for section_key, section_value in val.items():
                                self._config_cache[section_key] = section_value
                    else:
                        self._config_cache[key] = val

            text = json.dumps(resp, ensure_ascii=False, indent=2)
            if status == 'ok':
                self._log(f"OK [{sub_op_name}]: {text}")
            else:
                reason = resp.get('reason', 'unbekannt')
                self._log(f"FEHLER [{sub_op_name}]: {reason}\n{text}")
        except Exception as e:
            self._log(f"Response [{sub_op_id}]: {len(data)} Bytes (binär) – {e}")

    def _do_ping(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        import time
        ts = time.time()
        payload = json.dumps({"op": "ping", "ts": ts}).encode('utf-8')
        ok = self._active_prp.prp_admin.send_admin_request(
            15, payload,
            callback=lambda sid, data: self._queue_response(self._on_ping_response, sid, data, ts))
        if ok:
            self._log(f"PING -> gesendet (ts={ts})")
        else:
            self._log("FEHLER: PING konnte nicht gesendet werden")

    def _on_ping_response(self, sub_op_id, data, ts_sent):
        try:
            resp = json.loads(data.decode('utf-8'))
            self._set_admin_state(resp)
            if resp.get('status') != 'ok':
                self._log(f"PING: {resp.get('reason', 'Fehler')}")
                return
            ts_server = resp.get('ts_server', 0)
            ts_client = resp.get('ts_client', 0)
            import time
            now = time.time()
            rtt = now - ts_sent
            server_delta = ts_server - ts_client
            self._log(f"PONG: RTT={rtt*1000:.0f}ms, Server-Delta={server_delta*1000:.0f}ms")
        except Exception as e:
            self._log(f"PING Response Fehler: {e}")

    def _do_show_log(self):
        log_type = self._log_type_var.get()
        self._send('GET_LOGS', {"op": "get", "log": log_type})

    def _do_clear_log(self):
        log_type = self._log_type_var.get()
        self._send('CLEAR_LOGS', {"op": "clear", "log": log_type})

    def _do_run_cmd(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        from tkinter import simpledialog
        cmd = simpledialog.askstring("Run Command", "CLI-Befehl:", parent=self)
        if cmd:
            payload = json.dumps({"op": "run", "cmd": cmd}).encode('utf-8')
            ok = self._active_prp.prp_admin.send_admin_request(
                16, payload,
                callback=lambda sid, data: self._queue_response(self._on_run_cmd_response, sid, data))
            if ok:
                self._log(f"RUN: {cmd}")
            else:
                self._log("FEHLER: CMD konnte nicht gesendet werden")

    def _on_run_cmd_response(self, sub_op_id, data):
        try:
            resp = json.loads(data.decode('utf-8'))
            output = resp.get('output', '')
            self._log(f"CMD Output: {output[:300]}")
        except Exception as e:
            self._log(f"CMD Response Fehler: {e}")

    def _do_file_dl(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        from tkinter import simpledialog
        path = simpledialog.askstring("File Download", "Dateipfad (relativ zu PoPT):", parent=self)
        if path:
            payload = json.dumps({"op": "info", "path": path}).encode('utf-8')
            ok = self._active_prp.prp_admin.send_admin_request(
                12, payload,
                callback=lambda sid, data: self._queue_response(self._on_file_info_response, sid, data))
            if ok:
                self._log(f"FILE INFO: {path}")
            else:
                self._log("FEHLER: FILE INFO konnte nicht gesendet werden")

    def _on_file_info_response(self, sub_op_id, data):
        try:
            resp = json.loads(data.decode('utf-8'))
            if resp.get('status') == 'ok':
                info = f"Datei: {resp['name']}, {resp['size']} Bytes, {resp['chunks']} Chunks"
                self._log(info)
            else:
                self._log(f"FILE INFO Fehler: {resp.get('reason', '')}")
        except Exception as e:
            self._log(f"FILE Response Fehler: {e}")

    def _confirm_and_send(self, title, msg, sub_op_name, payload):
        if not messagebox.askyesno(title, msg, parent=self):
            self._log(f"{sub_op_name} -> abgebrochen")
            return
        self._send(sub_op_name, payload)

    def _open_config_editor(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        if self._config_editor is not None:
            try:
                self._config_editor.lift()
                return
            except tk.TclError:
                self._config_editor = None
        self._config_editor = PRPAdminEditor(self._gui_root, PRPAdminEditor.MODE_CONFIG, self._active_prp,
                                             config_cache=self._config_cache, admin_win=self)

    def _open_userdb_editor(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        if self._userdb_editor is not None:
            try:
                self._userdb_editor.lift()
                return
            except tk.TclError:
                self._userdb_editor = None
        self._userdb_editor = PRPAdminEditor(self._gui_root, PRPAdminEditor.MODE_USERDB,
                                             self._active_prp, user_cache=self._userdb_cache,
                                             admin_win=self)

    def _do_config_get(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        keys = self._config_cache.get('__keys__', [])
        if keys:
            dlg = ConfigKeyDialog(self, keys, title="Config Get", prompt="Config-Key auswählen:")
            self.wait_window(dlg)
            key = dlg.result
        else:
            from tkinter import simpledialog
            key = simpledialog.askstring("Config Get", "Config-Key (z.B. bbs_main):\n(Keine Keys im Cache – Config-Editor öffnet Liste)", parent=self)
        if key:
            self._send('GET_CONFIG', {"op": "get", "key": key})

    def _do_config_set(self):
        if not self._active_prp:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")
            return
        from tkinter import simpledialog
        key = simpledialog.askstring("Config Set", "Config-Key (z.B. bbs_main):", parent=self)
        if key:
            value_str = simpledialog.askstring("Config Set", "Wert (JSON):", parent=self)
            if value_str:
                try:
                    import json as _json
                    value = _json.loads(value_str)
                    self._send('SET_CONFIG', {"op": "set", "key": key, "value": value})
                except Exception as e:
                    self._log(f"FEHLER: Ungültiger JSON-Wert: {e}")

    def _on_cli_send(self, event=None):
        txt = self._cli_var.get().strip()
        if not txt:
            return
        self._cli_var.set('')
        if self._active_prp:
            import json as _json
            parts = txt.split(None, 1)
            sub_op = parts[0].upper()
            args = {}
            if len(parts) > 1:
                try:
                    args = _json.loads(parts[1])
                except Exception:
                    for kv in parts[1].split():
                        if '=' in kv:
                            k, v = kv.split('=', 1)
                            args[k] = v
            payload = _json.dumps({"sub_op": sub_op, "args": args})
            result = self._active_prp.prp_admin.handle_cli_input(payload)
            self._log(f"CLI> {txt}")
            self._log(f"CLI< {result}")
        else:
            self._log("FEHLER: Keine PRP-Verbindung ausgewählt")

    def tasker(self):
        """Called from ToplevelManager every 250ms – live status"""
        self._drain_responses()
        if not self._active_prp:
            return True
        prp = self._active_prp
        now = _time.time()

        # Verbindungs-Status
        uid = self._conn_var.get()
        current_text = self._status_label.cget('text')
        expected = self._status_text(uid, prp)
        if current_text != expected:
            self._status_label.config(text=expected)

        # PRP-Packet-Metadaten
        rxp = prp.prp_rx_processor

        # RX-Progress (aktuell eingehender Frame) + Frame-Start-Timing
        npm = rxp.next_pack_meta
        if npm:
            opt_id, exp_len = npm
            buf = rxp.rest_buffer_len
            total = 7 + exp_len
            if npm != self._prev_npm:
                self._frame_start_time = now
                self._prev_npm = npm

            elapsed = now - self._frame_start_time
            bps = (buf / elapsed) if elapsed > 0 else 0
            if total > 0 and buf < total:
                pct = min(int(buf / total * 100), 99)
                self._rx_progress['value'] = pct
                rem_bytes = total - buf
                eta = rem_bytes / bps if bps > 0 else 0
                eta_str = str(timedelta(seconds=int(eta))) if bps > 0 else "-"
                self._rx_status.config(
                    text=f"OPT-{opt_id}  {buf}/{total} Bytes ({pct}%)")
                self._speed_label.config(
                    text=f"Geschw: {bps/1024*8:.1f} kBit/s")
                self._eta_label.config(
                    text=f"ETA: {eta_str}")
            else:
                self._rx_progress['value'] = 100
                self._rx_status.config(text="Frame komplett – warte auf Verarbeitung")
        else:
            self._rx_progress['value'] = 0
            self._rx_status.config(text="-")
            self._prev_npm = None
            self._frame_start_time = 0.0

        # Letzte TX-Metadaten
        if rxp.last_pack_meta:
            org, comp = rxp.last_pack_meta
            ratio = f"{round(comp / org * 100)}%" if org > 0 else "-"
            self._tx_meta.config(text=f"TX: {comp}/{org} Bytes ({ratio})")
            rxp.clear_last_pack_meta()

        # Letzte RX-Metadaten – FIX: prp_len/pay_len (richtige Kompressionsrate)
        if rxp.comp_pack_meta:
            opt_id, prp_len, pay_len = rxp.comp_pack_meta
            ratio = f"{round(prp_len / pay_len * 100)}%" if pay_len > 0 else "-"
            self._rx_meta.config(text=f"RX: OPT-{opt_id}  {prp_len}→{pay_len} Bytes ({ratio})")
            self._last_comp_time = now
            rxp.clear_comp_pack_meta()

        return True

    def _destroy_win(self):
        for editor in (self._config_editor, self._userdb_editor):
            if editor is not None:
                try:
                    editor.destroy()
                except tk.TclError:
                    pass
        self._config_editor = None
        self._userdb_editor = None
        self.destroy()
        self._gui_root.toplevel_manager.prp_admin_win = None

    def close(self):
        self._destroy_win()
