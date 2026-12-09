import json
import copy
import tkinter as tk
from datetime import datetime, timedelta
from collections import OrderedDict
from tkinter import ttk, messagebox, simpledialog
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab, conv_timestamp_delta

logger = PRP_ADMIN_LOG


def _decode_response(data):
    try:
        return json.loads(data.decode('utf-8'))
    except Exception as e:
        logger.error(f"JSON decode error: {e} – raw: {data[:200]}")
        return None


_TT = "__t__"
_TV = "v"


def _decode_typed(obj):
    if isinstance(obj, dict) and _TT in obj:
        t = obj[_TT]
        v = obj[_TV]
        if t == 't':
            return tuple(_decode_typed(x) for x in v)
        if t == 's':
            return set(_decode_typed(x) for x in v)
        if t == 'od':
            return OrderedDict((_decode_typed(k), _decode_typed(x)) for k, x in v)
        if t == 'dt':
            return datetime.fromisoformat(v)
        if t == 'td':
            return timedelta(seconds=v)
        if t == 'b':
            return v.encode('utf-8') if isinstance(v, str) else v
        return v
    if isinstance(obj, dict):
        return {_decode_typed(k): _decode_typed(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decode_typed(x) for x in obj]
    return obj


def _encode_for_save(value):
    if isinstance(value, tuple):
        return {_TT: 't', _TV: list(value)}
    if isinstance(value, set):
        return {_TT: 's', _TV: sorted(value)}
    if isinstance(value, OrderedDict):
        return {_TT: 'od', _TV: list(value.items())}
    if isinstance(value, datetime):
        return {_TT: 'dt', _TV: value.isoformat()}
    if isinstance(value, timedelta):
        return {_TT: 'td', _TV: value.total_seconds()}
    if isinstance(value, bytes):
        return {_TT: 'b', _TV: value.decode('utf-8', errors='replace')}
    return value


def _nested_set(d, path, value):
    parts = path.split('.')
    for part in parts[:-1]:
        if part not in d or not isinstance(d[part], dict):
            d[part] = {}
        d = d[part]
    d[parts[-1]] = value


class PRPAdminEditor(tk.Toplevel):
    MODE_CONFIG = 'config'
    MODE_USERDB = 'userdb'

    def __init__(self, root_cl, mode, active_prp, user_cache=None, config_cache=None, admin_win=None):
        super().__init__(master=root_cl.main_win)
        self._gui_root = root_cl
        self._admin_win = admin_win
        self._get_str = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._prp = active_prp
        self._prp_admin = active_prp.prp_admin
        self.mode = mode
        self._changes = {}
        self._loaded_paths = set()
        self._form_widgets = {}  # path -> (var, type)
        self._alive = True
        self._user_cache = user_cache or {}
        self._config_cache = config_cache or {}

        if mode == self.MODE_CONFIG:
            self.title('PRP-Admin – Config-Editor')
            self._sub_op_get = 0   # GET_CONFIG
            self._sub_op_set = 1   # SET_CONFIG
            self._list_op_payload = json.dumps({"op": "list"}).encode('utf-8')
            self._get_payload_tpl = lambda key: json.dumps({"op": "get", "key": key}).encode('utf-8')
            self._set_payload_tpl = lambda path, value: json.dumps({"op": "set", "key": path, "value": value}).encode('utf-8')
        else:
            self.title('PRP-Admin – UserDB-Editor')
            self._sub_op_get = 2   # GET_USERDB
            self._sub_op_set = 3   # SET_USERDB (via op='set')
            self._list_op_payload = json.dumps({"op": "list"}).encode('utf-8')
            self._get_payload_tpl = lambda path: json.dumps({"op": "get", "call": path}).encode('utf-8')
            self._set_payload_tpl = lambda path, value: json.dumps({"op": "set", "call": path, "data": value, "merge": True}).encode('utf-8')

        self.geometry(f"1250x800+{self._gui_root.main_win.winfo_x() + 80}+{self._gui_root.main_win.winfo_y() + 80}")
        self.resizable(True, True)
        try:
            self.iconbitmap("favicon.ico")
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file='popt.png'))
            except tk.TclError:
                pass
        self.lift()

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._populate_tree()

    def destroy(self):
        self._alive = False
        tk.Toplevel.destroy(self)

    def _post(self, func, *args):
        """Antworten kommen im PRP-RX-Thread: via Admin-Fenster in den Main-Thread."""
        if self._admin_win is not None:
            self._admin_win._queue_response(func, *args)
        else:
            func(*args)

    def _build_ui(self):
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        left_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=1)

        title = "Config-Bereiche" if self.mode == self.MODE_CONFIG else "UserDB-Calls"
        ttk.Label(left_frame, text=title, font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=10, pady=8)

        self._tree = ttk.Treeview(left_frame, show="tree", selectmode="browse")
        self._tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        sb_tree = ttk.Scrollbar(left_frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb_tree.set)
        sb_tree.pack(side=tk.RIGHT, fill=tk.Y)

        right_frame = ttk.Frame(paned)
        paned.add(right_frame, weight=3)

        top_bar = ttk.Frame(right_frame)
        top_bar.pack(fill=tk.X, padx=15, pady=10)

        self._path_label = ttk.Label(top_bar, text="Pfad: -", font=("TkDefaultFont", 12, "bold"), foreground="#004488")
        self._path_label.pack(side=tk.LEFT)

        ttk.Button(top_bar, text="Änderungen senden", command=self._save_changes).pack(side=tk.RIGHT, padx=5)
        ttk.Button(top_bar, text="Aktualisieren", command=self._refresh_selected).pack(side=tk.RIGHT, padx=5)

        canvas = tk.Canvas(right_frame, background="#fdfdfd")
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        sb_form = ttk.Scrollbar(right_frame, orient=tk.VERTICAL, command=canvas.yview)
        sb_form.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.configure(yscrollcommand=sb_form.set)

        self._form_frame = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=self._form_frame, anchor="nw")
        self._form_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

        self._tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self._tree.bind("<<TreeviewOpen>>", self._on_tree_open)

    # ===================================================================
    # Data Fetching
    # ===================================================================
    def _populate_tree(self):
        self._tree.delete(*self._tree.get_children())

        if self.mode == self.MODE_USERDB and self._user_cache:
            for call in sorted(self._user_cache.keys()):
                node = self._tree.insert("", "end", iid=call, text=f"👤 {call}", open=False)
                self._tree.insert(node, "end", iid=f"{call}__dummy__", text="", open=False)
            self._path_label.config(text=f"UserDB ({len(self._user_cache)} User aus Cache)")
            return

        if self.mode == self.MODE_CONFIG and self._config_cache.get('__keys__'):
            for key in sorted(self._config_cache['__keys__']):
                self._tree.insert("", "end", iid=key, text=f"📁 {key}", open=False)
            self._path_label.config(text=f"Config ({len(self._config_cache['__keys__'])} Bereiche aus Cache)")
            return

        self._tree.insert("", "end", iid="__loading__", text="Lade...", open=False)
        self._prp_admin.send_admin_request(
            self._sub_op_get, self._list_op_payload,
            callback=lambda sid, data: self._post(self._on_list_response, data))

    def _on_list_response(self, data):
        if not self._alive:
            return
        self._tree.delete("__loading__")
        resp = _decode_response(data)
        if resp is None:
            self._tree.insert("", "end", iid="__error__", text="Fehler: Ungültige Response (kein JSON)")
            return
        if resp.get('status') != 'ok':
            self._tree.insert("", "end", iid="__error__", text=f"Fehler: {resp.get('reason', '?')}")
            return

        items = resp.get('keys') if self.mode == self.MODE_CONFIG else resp.get('calls', [])
        for key in items:
            icon = "📁" if self.mode == self.MODE_CONFIG else "👤"
            item_id = key
            self._tree.insert("", "end", iid=item_id, text=f"{icon} {key}", open=False)

    def _on_tree_select(self, event=None):
        sel = self._tree.selection()
        if not sel or sel[0] == "__loading__":
            return

        path = sel[0]

        if self.mode == self.MODE_CONFIG:
            self._load_config_section(path)
        else:
            self._load_user_entry(path)

    def _on_tree_open(self, event=None):
        item = self._tree.focus()
        if not item or item.startswith("__") or not self._tree.exists(item):
            return
        if self.mode == self.MODE_USERDB:
            self._load_user_entry(item)

    def _load_config_section(self, key):
        if key in self._loaded_paths:
            return

        cached_value = self._config_cache.get(key)
        if cached_value is not None:
            self._clear_form()
            self._on_config_loaded(key, cached_value, from_cache=True)
            return

        self._clear_form()
        self._path_label.config(text=f"Lade: {key} ...")
        self._prp_admin.send_admin_request(
            self._sub_op_get, self._get_payload_tpl(key),
            callback=lambda sid, data: self._post(self._on_config_loaded, key, data))

    def _on_config_loaded(self, key, data, from_cache=False):
        if not self._alive:
            return
        if from_cache:
            value = _decode_typed(data)
        else:
            resp = _decode_response(data)
            if resp is None:
                self._path_label.config(text="Fehler: Ungültige Response (kein JSON)")
                return
            if resp.get('status') != 'ok':
                self._path_label.config(text=f"Fehler: {resp.get('reason', '?')}")
                return
            value = _decode_typed(resp.get('value', {}))
        self._loaded_paths.add(key)
        self._path_label.config(text=f"Pfad: {key}")

        existing = self._tree.get_children(key)
        for child in existing:
            self._tree.delete(child)

        if isinstance(value, dict):
            self._add_dict_to_tree(value, key, key)
            self._tree.item(key, open=True)
            self._build_form(value, key, 0)
        else:
            self._build_leaf_form(key, value)

    def _load_user_entry(self, call):
        base_call = call.split('.')[0]
        if base_call in self._loaded_paths:
            self._path_label.config(text=f"User: {call}")
            return

        # Cache nutzen falls vorhanden
        cached = self._user_cache.get(base_call)
        if cached is not None:
            self._clear_form()
            self._on_user_loaded(base_call, cached, from_cache=True)
            return

        self._clear_form()
        self._path_label.config(text=f"Lade: {base_call} ...")
        self._prp_admin.send_admin_request(
            self._sub_op_get, self._get_payload_tpl(base_call),
            callback=lambda sid, data: self._post(self._on_user_loaded, base_call, data))

    def _on_user_loaded(self, call, data, from_cache=False):
        if not self._alive:
            return
        if from_cache:
            user = _decode_typed(data)
        else:
            resp = _decode_response(data)
            if resp is None:
                self._path_label.config(text="Fehler: Ungültige Response (kein JSON)")
                return
            if resp.get('status') != 'ok':
                self._path_label.config(text=f"Fehler: {resp.get('reason', '?')}")
                return
            user = _decode_typed(resp.get('user', {}))

        self._loaded_paths.add(call)
        self._path_label.config(text=f"User: {call}")

        existing = self._tree.get_children(call)
        for child in existing:
            self._tree.delete(child)

        self._add_dict_to_tree(user, call, call)
        self._tree.item(call, open=True)
        self._build_form(user, call, 0)

    # ===================================================================
    # Tree Population
    # ===================================================================
    def _add_dict_to_tree(self, data, parent_node, base_path):
        if not isinstance(data, dict):
            return
        try:
            keys = sorted(data.keys())
        except Exception:
            keys = list(data.keys())
        for key in keys:
            try:
                value = data[key]
                path = f"{base_path}.{key}" if base_path else key
                if isinstance(value, dict):
                    child = self._tree.insert(parent_node, "end", iid=path, text=f"📁 {key}", open=False)
                    self._add_dict_to_tree(value, child, path)
                elif isinstance(value, (list, tuple)):
                    count = len(value)
                    self._tree.insert(parent_node, "end", iid=path, text=f"📄 {key} [{count}]", open=False)
                else:
                    preview = str(value)[:60].replace("\n", " ")
                    if len(str(value)) > 60:
                        preview += "..."
                    self._tree.insert(parent_node, "end", iid=path, text=f"🔹 {key}: {preview}", open=False)
            except tk.TclError:
                pass

    # ===================================================================
    # Form Building (recursive, following user template)
    # ===================================================================
    def _clear_form(self):
        for widget in self._form_frame.winfo_children():
            widget.destroy()
        self._form_widgets.clear()

    def _build_form(self, data, base_path, depth=0):
        if not isinstance(data, dict):
            self._build_leaf_form(base_path, data)
            return
        row = self._form_frame.grid_size()[1]
        indent = "    " * depth

        try:
            keys = sorted(data.keys())
        except Exception:
            keys = list(data.keys())
        for key in keys:
            try:
                row = self._build_form_row(key, data[key], base_path, depth, row)
            except tk.TclError as e:
                logger.error(f"X/TclError beim Erstellen von Widget für '{base_path}.{key}': {e}")
                str_val = str(data[key])
                if len(str_val) > 200:
                    str_val = str_val[:200] + " …"
                ttk.Label(self._form_frame,
                          text=f"[Render-Fehler: {e}] {str_val}",
                          foreground="red").grid(row=row, column=1, sticky="w", padx=15, pady=6)
                self._form_widgets[f"{base_path}.{key}"] = None
                row += 1

        self._form_frame.grid_columnconfigure(1, weight=1)
        return row

    def _build_form_row(self, key, value, base_path, depth, row):
        full_key = f"{base_path}.{key}" if base_path else key
        display_key = f"{'    ' * depth}{key}"

        ttk.Label(self._form_frame, text=f"{display_key}:",
                  font=("TkDefaultFont", 10, "bold" if depth == 0 else "normal")).grid(
            row=row, column=0, sticky="w", padx=20 + depth * 25, pady=6)

        if isinstance(value, dict):
            ttk.Label(self._form_frame, text="(Unterbereich – Werte unten bearbeitbar)",
                      foreground="gray", font=("TkDefaultFont", 9, "italic")).grid(
                row=row, column=1, sticky="w", padx=15, pady=6)
            row += 1
            row = self._build_form(value, full_key, depth + 1)
            row += 1
            return row

        str_val = str(value)
        if len(str_val) > 5000:
            str_val = str_val[:5000] + " … [gekürzt]"

        if isinstance(value, bool):
            var = tk.BooleanVar(self._form_frame, value=value)
            cb = ttk.Checkbutton(self._form_frame, variable=var)
            cb.grid(row=row, column=1, sticky="w", padx=15, pady=6)

            def _on_bool_change(v=var, p=full_key):
                self._on_value_changed(p, v.get())
            var.trace_add('write', lambda *a, p=full_key, v=var: self._on_value_changed(p, v.get()))
            self._form_widgets[full_key] = (var, bool)

        elif isinstance(value, (int, float)):
            var = tk.StringVar(self._form_frame, value=str_val)
            entry = ttk.Entry(self._form_frame, textvariable=var, width=80)
            entry.grid(row=row, column=1, sticky="ew", padx=15, pady=6)
            var.trace_add('write', lambda *a, p=full_key, v=var, t=type(value): self._on_value_changed(p, v.get(), t))
            self._form_widgets[full_key] = (var, type(value))

        elif isinstance(value, (tuple, list)):
            if len(value) > 100:
                ttk.Label(self._form_frame, text=f"{'(' if isinstance(value, tuple) else '['}{len(value)} Einträge – zu groß zum Bearbeiten]",
                          foreground="gray").grid(row=row, column=1, sticky="w", padx=15, pady=6)
                self._form_widgets[full_key] = None
            else:
                joined = ", ".join(map(str, value))
                if len(joined) > 5000:
                    joined = joined[:5000] + " … [gekürzt]"
                var = tk.StringVar(self._form_frame, value=joined)
                entry = ttk.Entry(self._form_frame, textvariable=var, width=80)
                entry.grid(row=row, column=1, sticky="ew", padx=15, pady=6)
                typ = tuple if isinstance(value, tuple) else list
                var.trace_add('write', lambda *a, p=full_key, v=var, t=typ: self._on_value_changed(p, v.get(), t))
                self._form_widgets[full_key] = (var, typ)

        else:
            var = tk.StringVar(self._form_frame, value=str_val)
            entry = ttk.Entry(self._form_frame, textvariable=var, width=80)
            entry.grid(row=row, column=1, sticky="ew", padx=15, pady=6)
            var.trace_add('write', lambda *a, p=full_key, v=var: self._on_value_changed(p, v.get(), str))
            self._form_widgets[full_key] = (var, str)

        row += 1
        return row

    def _build_leaf_form(self, path, value):
        self._clear_form()
        ttk.Label(self._form_frame, text=f"{path}:",
                  font=("TkDefaultFont", 10, "bold")).grid(row=0, column=0, sticky="w", padx=20, pady=6)
        str_val = str(value)
        if len(str_val) > 5000:
            str_val = str_val[:5000] + " … [gekürzt]"
        try:
            var = tk.StringVar(self._form_frame, value=str_val)
            entry = ttk.Entry(self._form_frame, textvariable=var, width=80)
            entry.grid(row=0, column=1, sticky="ew", padx=15, pady=6)
            var.trace_add('write', lambda *a, p=path, v=var: self._on_value_changed(p, v.get(), type(value)))
            self._form_widgets[path] = (var, type(value))
        except tk.TclError as e:
            logger.error(f"X/TclError in leaf form '{path}': {e}")
            ttk.Label(self._form_frame, text=f"[Render-Fehler: {e}]",
                      foreground="red").grid(row=0, column=1, sticky="w", padx=15, pady=6)
            self._form_widgets[path] = None
        self._form_frame.grid_columnconfigure(1, weight=1)

    # ===================================================================
    # Change Tracking
    # ===================================================================
    def _on_value_changed(self, path, raw_value, expected_type=None):
        if expected_type == bool:
            self._changes[path] = raw_value
        elif expected_type == int:
            try:
                self._changes[path] = int(raw_value)
            except ValueError:
                return
        elif expected_type == float:
            try:
                self._changes[path] = float(raw_value)
            except ValueError:
                return
        elif expected_type == tuple:
            self._changes[path] = tuple(x.strip() for x in raw_value.split(",") if x.strip())
        elif expected_type == list:
            self._changes[path] = [x.strip() for x in raw_value.split(",") if x.strip()]
        else:
            self._changes[path] = raw_value

        # Mark changed nodes in tree
        self._mark_dirty(path)

    def _mark_dirty(self, path):
        parts = path.split('.')
        for i in range(len(parts), 0, -1):
            ancestor = '.'.join(parts[:i])
            try:
                if self._tree.exists(ancestor):
                    current_text = self._tree.item(ancestor, 'text')
                    if not current_text.startswith("✏️"):
                        self._tree.item(ancestor, text=f"✏️ {current_text}")
            except tk.TclError:
                pass

    # ===================================================================
    # Save (send only changes)
    # ===================================================================
    def _save_changes(self):
        if not self._changes:
            messagebox.showinfo("Info", "Keine Änderungen vorhanden.", parent=self)
            return

        if self.mode == self.MODE_CONFIG:
            self._save_config_changes()
        else:
            self._save_userdb_changes()

    def _save_config_changes(self):
        total = len(self._changes)
        sent = 0
        errors = []

        for path, value in sorted(self._changes.items()):
            payload = json.dumps({"op": "set", "key": path, "value": _encode_for_save(value)}).encode('utf-8')
            ok = self._prp_admin.send_admin_request(
                1, payload,
                callback=lambda sid, data, p=path: self._post(self._on_set_config_done, sid, data, p))
            if ok:
                sent += 1
            else:
                errors.append(path)

        if errors:
            messagebox.showerror("Fehler", f"{len(errors)}/{total} Änderungen konnten nicht gesendet werden:\n" + "\n".join(errors[:5]), parent=self)
        self._changes.clear()
        self._refresh_tree_marks()

    def _on_set_config_done(self, sub_op_id, data, path):
        resp = _decode_response(data)
        if resp is None:
            logger.error(f"Config-Response [{path}]: ungültiges JSON")
            return
        if resp.get('status') == 'ok':
            logger.info(f"Config gesetzt: {path}")
        else:
            logger.warning(f"Config-Fehler [{path}]: {resp.get('reason', '?')}")

    def _save_userdb_changes(self):
        changes_by_user = {}
        for path, value in self._changes.items():
            parts = path.split('.', 1)
            call = parts[0]
            if len(parts) > 1:
                field = parts[1]
                changes_by_user.setdefault(call, {})[field] = value
            else:
                changes_by_user.setdefault(call, {})['__full__'] = value

        total = len(changes_by_user)
        sent = 0
        errors = []

        for call, fields in sorted(changes_by_user.items()):
            encoded_fields = {k: _encode_for_save(v) for k, v in fields.items()}
            payload = json.dumps({"op": "set", "call": call, "data": encoded_fields, "merge": True}).encode('utf-8')
            ok = self._prp_admin.send_admin_request(
                3, payload,
                callback=lambda sid, data, c=call: self._post(self._on_set_userdb_done, sid, data, c))
            if ok:
                sent += 1
            else:
                errors.append(call)

        if errors:
            messagebox.showerror("Fehler", f"{len(errors)}/{total} User-Updates konnten nicht gesendet werden:\n" + "\n".join(errors[:5]), parent=self)
        self._changes.clear()
        self._refresh_tree_marks()

    def _on_set_userdb_done(self, sub_op_id, data, call):
        resp = _decode_response(data)
        if resp is None:
            logger.error(f"UserDB-Response [{call}]: ungültiges JSON")
            return
        if resp.get('status') == 'ok':
            logger.info(f"UserDB updated: {call}")
        else:
            logger.warning(f"UserDB-Fehler [{call}]: {resp.get('reason', '?')}")

    def _refresh_selected(self):
        sel = self._tree.selection()
        if not sel:
            return
        path = sel[0]
        base = path.split('.')[0]
        for loaded in list(self._loaded_paths):
            if loaded == base or loaded.startswith(base + '.'):
                self._loaded_paths.discard(loaded)
        self._config_cache.pop(base, None)
        self._on_tree_select()

    def _refresh_tree_marks(self):
        for item in self._tree.get_children(""):
            text = self._tree.item(item, 'text')
            if text.startswith("✏️"):
                self._tree.item(item, text=text[2:])
        for item in self._tree.get_children():
            self._clear_dirty_marks(item)

    def _clear_dirty_marks(self, item):
        text = self._tree.item(item, 'text')
        if text.startswith("✏️"):
            self._tree.item(item, text=text[2:])
        for child in self._tree.get_children(item):
            self._clear_dirty_marks(child)
