"""
Rule editor: the tab 'Rules' of the planner window (gap audit R42 B2 / A19, DEV-Scheduler).

List of the automation rules (own, imported, rejected at load) with New / Edit / On / Off / Delete. Everything
goes through automation/rule_api.py (DEV-Plan-Automation); the forms are built from rule_api.fields(kind), the
rows and form values come from schedule/rule_view.py (Tk-free, tested without Tk). An imported rule shows
rule_api.confirm_info() (trigger, source, ports, targets, texts, brake) before it is switched on (Security
SOLL-1). Without rule_api the tab says so.
Tk only in the Tk thread; the table has its own scroll bar, the frame never scrolls (GUI rule).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
import schedule.rule_view as rv

COLS = ('name', 'state', 'what')
WIDTHS = (170, 110, 560)


def _label(field: dict) -> str:
    """ the form label of a field: rule_api's label (per language or one text), else rf_<key>, else the key """
    label = field.get('label')
    lang = POPT_CFG.get_guiCFG_language()
    if isinstance(label, (list, tuple)) and label:
        return str(label[lang] if lang < len(label) else label[0])
    if isinstance(label, dict):
        return str(label.get(lang, label.get(0, field.get('key'))))
    if label:
        return str(label)
    key = f"rf_{field.get('key')}"
    text = get_strTab(key, lang, warning=False)
    return str(field.get('key')) if text == key else text


class PartBox(ttk.Frame):
    """ one part of a rule (trigger, condition or action): type combobox, below it the fields of the type """

    def __init__(self, master, tr, api, part: str, value=None):
        super().__init__(master)
        self._tr, self._api, self._part = tr, api, part
        kinds = list((api.kinds() or {}).get(part, ())) if api is not None else []
        self._kinds = kinds
        self._type = tk.StringVar(self, value=(value or {}).get('type') or (kinds[0] if kinds else ''))
        head = ttk.Frame(self)
        head.pack(fill=tk.X)
        ttk.Label(head, text=tr('rl_type')).pack(side=tk.LEFT)
        self.type_box = ttk.Combobox(head, values=kinds, textvariable=self._type, state='readonly', width=18)
        self.type_box.pack(side=tk.LEFT, padx=(6, 0))
        self.type_box.bind('<<ComboboxSelected>>', lambda _e: self._build(None))
        self._form = ttk.Frame(self)
        self._form.pack(fill=tk.X, pady=(4, 0))
        self._vars = {}
        self._fields = []
        self._build(value)

    def _build(self, value):
        for child in self._form.winfo_children():
            child.destroy()
        kind = self._type.get()
        self._fields = self._api.fields(kind, self._part) if self._api is not None and kind else []
        texts = rv.form_from_part(self._fields, value if value and value.get('type') == kind else None)
        self._vars = {}
        for row, field in enumerate(self._fields):
            key = field.get('key')
            var = tk.StringVar(self, value=texts.get(key, ''))
            self._vars[key] = var
            mark = ' *' if field.get('required') else ''
            unit = f" ({field['unit']})" if field.get('unit') else ''
            ttk.Label(self._form, text=_label(field) + unit + mark).grid(row=row, column=0, sticky=tk.W, pady=1)
            if field.get('typ') == 'bool':
                widget = ttk.Checkbutton(self._form, variable=var, onvalue='1', offvalue='')
            elif field.get('typ') == 'choice':
                widget = ttk.Combobox(self._form, values=[str(c) for c in field.get('choices') or ()],
                                      textvariable=var, state='readonly', width=24)
            else:
                widget = ttk.Entry(self._form, textvariable=var, width=36 if field.get('typ') == 'text' else 24)
            widget.grid(row=row, column=1, sticky=tk.W, padx=(8, 0), pady=1)

    def first_field(self):
        """ the first input of the form, the type box without fields """
        fields = sorted(self._form.grid_slaves(column=1), key=lambda w: int(w.grid_info()['row']))
        return fields[0] if fields else self.type_box

    def get(self):
        """ -> (part dict, [(key, problem)]) """
        texts = {key: var.get() for key, var in self._vars.items()}
        return rv.part_from_form(self._type.get(), self._fields, texts)


def dialog_keys(dialog, first, ok):
    """ R65 GUI-2 (bug hunt 155): keyboard of a rule dialog. The first field takes the focus when the dialog opens,
    Enter is OK, Esc is Cancel. Enter on a button presses that button, in a multi-line field it stays a new line. """
    def on_return(event):
        widget = event.widget
        if isinstance(widget, tk.Text):
            return None                 # a new line in the field
        if isinstance(widget, (ttk.Button, tk.Button)):
            widget.invoke()
            return 'break'
        ok()
        return 'break'
    dialog.bind('<Return>', on_return)
    dialog.bind('<KP_Enter>', on_return)
    dialog.bind('<Escape>', lambda _e: dialog.destroy())
    if first is not None:
        dialog.after_idle(lambda: _focus(first))


def _focus(widget):
    try:
        if widget.winfo_exists():
            widget.focus_set()
    except tk.TclError:
        pass                            # closed before it was idle


class _PartDialog(tk.Toplevel):
    """ one action (new or changed) """

    def __init__(self, master, tr, api, value=None):
        super().__init__(master)
        self.transient(master)
        self.title(tr('rl_action'))
        self.resizable(False, False)
        self.result = None
        self._tr = tr
        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        self.box = PartBox(body, tr, api, 'action', value)
        self.box.pack(fill=tk.X)
        self._note = tk.StringVar(self)
        ttk.Label(body, textvariable=self._note, wraplength=420).pack(anchor=tk.W, pady=(6, 0))
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(foot, text=tr('OK'), command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        dialog_keys(self, self.box.first_field(), lambda: self._ok())

    def ask(self):
        return _ask(self)

    def _ok(self):
        part, problems = self.box.get()
        if problems:
            self._note.set('⚠ ' + ', '.join(f'{k}: {self._tr("rl_bad_" + p)}' for k, p in problems))
            return
        self.result = part
        self.destroy()


class RuleDialog(tk.Toplevel):
    """ a rule: name, trigger, optional condition, actions; check() before OK. Result: the rule dict or None """

    def __init__(self, master, tr, api, rule=None):
        super().__init__(master)
        self.transient(master)
        self.title(tr('rl_edit_title'))
        self.resizable(False, False)
        self.result = None
        self._tr, self._api = tr, api
        self._rule = dict(rule or {})
        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        top = ttk.Frame(body)
        top.pack(fill=tk.X)
        ttk.Label(top, text=tr('rl_id')).grid(row=0, column=0, sticky=tk.W)
        self._id_var = tk.StringVar(self, value=str(self._rule.get('id') or ''))
        id_entry = ttk.Entry(top, textvariable=self._id_var, width=20)
        id_entry.grid(row=0, column=1, sticky=tk.W, padx=(8, 16))
        if self._rule.get('id'):
            id_entry.configure(state='disabled')       # the id is the key of the rule (audit, history)
        ttk.Label(top, text=tr('rl_name')).grid(row=0, column=2, sticky=tk.W)
        self._name_var = tk.StringVar(self, value=str(self._rule.get('name') or ''))
        name_entry = ttk.Entry(top, textvariable=self._name_var, width=30)
        name_entry.grid(row=0, column=3, sticky=tk.W, padx=(8, 0))

        parts = ttk.Frame(body)
        parts.pack(fill=tk.X, pady=(8, 0))
        trig = ttk.LabelFrame(parts, text=tr('rl_trigger'), padding=6)
        trig.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.trigger = PartBox(trig, tr, api, 'trigger', self._rule.get('trigger'))
        self.trigger.pack(fill=tk.X)
        cond = ttk.LabelFrame(parts, text=tr('rl_condition'), padding=6)
        cond.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))
        self._with_cond = tk.BooleanVar(self, value=bool(self._rule.get('condition')))
        ttk.Checkbutton(cond, text=tr('rl_with_condition'), variable=self._with_cond).pack(anchor=tk.W)
        self.condition = PartBox(cond, tr, api, 'condition', self._rule.get('condition'))
        self.condition.pack(fill=tk.X)

        acts = ttk.LabelFrame(body, text=tr('rl_actions'), padding=6)
        acts.pack(fill=tk.X, pady=(8, 0))
        self._actions = [dict(a) for a in self._rule.get('actions') or []]
        self.act_list = tk.Listbox(acts, height=4, width=70, exportselection=False)
        self.act_list.pack(side=tk.LEFT, fill=tk.X, expand=True)
        abtn = ttk.Frame(acts)
        abtn.pack(side=tk.LEFT, padx=(6, 0))
        for text, cmd in (('rl_btn_add', self._add_action), ('rl_btn_edit', self._edit_action),
                          ('rl_btn_remove', self._remove_action)):
            ttk.Button(abtn, text=tr(text), command=cmd).pack(fill=tk.X, pady=1)
        self._fill_actions()

        brake = ttk.LabelFrame(body, text=tr('rl_brake'), padding=6)      # send brake (PLAN-AUTOMATION>SCHEDULER-19)
        brake.pack(fill=tk.X, pady=(8, 0))
        min_t, hour_t = rv.brake_texts(self._rule)
        self._brake_min = tk.StringVar(self, value=min_t or '600')
        self._brake_hour = tk.StringVar(self, value=hour_t or '6')
        ttk.Label(brake, text=tr('rl_brake_min')).pack(side=tk.LEFT)
        ttk.Spinbox(brake, from_=rv.BRAKE_MIN_S, to=86400, increment=10, width=7,
                    textvariable=self._brake_min).pack(side=tk.LEFT, padx=(6, 16))
        ttk.Label(brake, text=tr('rl_brake_hour')).pack(side=tk.LEFT)
        ttk.Spinbox(brake, from_=rv.BRAKE_HOUR[0], to=rv.BRAKE_HOUR[1], width=4,
                    textvariable=self._brake_hour).pack(side=tk.LEFT, padx=(6, 0))
        # R43: 'MQTT may transmit' (F13), only for an MQTT trigger; local only (the GUI), with a warning
        self._mqtt_radio = tk.BooleanVar(self, value=bool(self._rule.get('mqtt_radio_ok')))
        self.mqtt_box = ttk.Checkbutton(brake, text='⚠ ' + tr('rl_mqtt_radio'), variable=self._mqtt_radio,
                                        command=self._on_mqtt_radio)
        self.mqtt_box.pack(side=tk.RIGHT)
        self.trigger._type.trace_add('write', lambda *_a: self._update_mqtt())
        self._update_mqtt()

        self._note = tk.StringVar(self)
        ttk.Label(body, textvariable=self._note, wraplength=640, justify=tk.LEFT).pack(anchor=tk.W, pady=(8, 0))
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(foot, text=tr('OK'), command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(foot, text=tr('rl_btn_check'), command=self.check).pack(side=tk.LEFT)
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        dialog_keys(self, name_entry if self._rule.get('id') else id_entry, lambda: self._ok())

    # ------------------------------------------------------------ actions list
    def _fill_actions(self):
        self.act_list.delete(0, tk.END)
        for act in self._actions:
            self.act_list.insert(tk.END, rv.part_text(act))

    def _sel(self):
        sel = self.act_list.curselection()
        return sel[0] if sel else None

    def _add_action(self):
        act = _PartDialog(self, self._tr, self._api).ask()
        if act:
            self._actions.append(act)
            self._fill_actions()

    def _edit_action(self):
        idx = self._sel()
        if idx is None:
            return
        act = _PartDialog(self, self._tr, self._api, self._actions[idx]).ask()
        if act:
            self._actions[idx] = act
            self._fill_actions()

    def _remove_action(self):
        idx = self._sel()
        if idx is not None:
            del self._actions[idx]
            self._fill_actions()

    # ------------------------------------------------------------ result
    def collect(self):
        """ -> (rule dict, [problem texts]) from the form """
        problems = []
        rule = dict(self._rule)
        rule['id'] = self._id_var.get().strip()
        rule['name'] = self._name_var.get().strip() or rule['id']
        trigger, bad = self.trigger.get()
        problems += [f"{self._tr('rl_trigger')} {k}: {self._tr('rl_bad_' + p)}" for k, p in bad]
        rule['trigger'] = trigger
        if self._with_cond.get():
            cond, bad = self.condition.get()
            problems += [f"{self._tr('rl_condition')} {k}: {self._tr('rl_bad_' + p)}" for k, p in bad]
            rule['condition'] = cond
        else:
            rule['condition'] = None
        rule['actions'] = [dict(a) for a in self._actions]
        rule['mqtt_radio_ok'] = bool(self._mqtt_radio.get()) and rv.mqtt_trigger(rule)
        brake, bad = rv.brake_from_form(self._brake_min.get(), self._brake_hour.get())
        if brake is not None:
            rule['brake'] = dict(rule.get('brake') or {}, **brake)
        problems += [self._tr('rl_bad_' + p) for p in bad]
        if not rule['id']:
            problems.append(self._tr('rl_need_id'))
        if not rule['actions']:
            problems.append(self._tr('rl_need_action'))
        return rule, problems

    def _update_mqtt(self):
        on = rv.mqtt_trigger({'trigger': {'type': self.trigger._type.get()}})
        self.mqtt_box.configure(state='normal' if on else 'disabled')

    def _on_mqtt_radio(self):
        if self._mqtt_radio.get():          # warn when it is switched on (shows only, sends nothing)
            messagebox.showwarning(self._tr('rl_mqtt_radio'), self._tr('rl_mqtt_radio_warn'), parent=self)

    def check(self) -> bool:
        rule, problems = self.collect()
        warnings = []
        if not problems and self._api is not None:
            res = self._api.check(rule) or {}
            problems += [str(e) for e in res.get('errors') or []]
            warnings = res.get('warnings') or []
        lines = ['⚠ ' + p for p in problems] + ['ℹ ' + str(w) for w in warnings or []]
        self._note.set('\n'.join(lines) if lines else '✔ ' + self._tr('rl_check_ok'))
        return not problems

    def _ok(self):
        if not self.check():
            return
        self.result, _problems = self.collect()
        self.destroy()

    def ask(self):
        return _ask(self)


def _ask(dialog):
    try:
        dialog.grab_set()
    except tk.TclError:         # not viewable yet (window manager): modal without grab
        pass
    dialog.wait_window(dialog)
    return dialog.result


class RulesTab(ttk.Frame):
    """ the tab: rule list with its own scroll bar and the buttons below """

    def __init__(self, master, tr, api_getter=lambda: None):
        super().__init__(master, padding=(0, 4))
        self._tr = tr
        self._api_getter = api_getter
        self._api = None
        self._states = {}
        self.note = tk.StringVar(self)
        frame = ttk.Frame(self)
        frame.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(frame, columns=COLS, show='headings', height=12, selectmode='browse')
        for col, width in zip(COLS, WIDTHS):
            self.tree.heading(col, text=tr(f'rl_col_{col}'))
            self.tree.column(col, width=width, minwidth=60, stretch=col == 'what')
        scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())
        self.tree.bind('<Double-1>', lambda _e: self.on_edit())
        btns = ttk.Frame(self)
        btns.pack(fill=tk.X, pady=(4, 0))
        self.btn_new = ttk.Button(btns, text=tr('rl_btn_new'), command=self.on_new)
        self.btn_edit = ttk.Button(btns, text=tr('rl_btn_edit'), command=self.on_edit)
        self.btn_on = ttk.Button(btns, text=tr('rl_btn_on'), command=self.on_switch_on)
        self.btn_off = ttk.Button(btns, text=tr('rl_btn_off'), command=self.on_switch_off)
        self.btn_delete = ttk.Button(btns, text=tr('rl_btn_delete'), command=self.on_delete)
        for btn in (self.btn_new, self.btn_edit, self.btn_on, self.btn_off, self.btn_delete):
            btn.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(btns, textvariable=self.note).pack(side=tk.LEFT, padx=(8, 0))
        self.refresh()

    def api(self):
        """ built once (rule_api reads the config itself on every call); None until it exists """
        if self._api is None:
            self._api = self._api_getter()
        return self._api

    def refresh(self):
        api = self.api()
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self._states = {}
        if api is None:
            self.note.set('⚠ ' + self._tr('rl_no_api'))
            self._update_buttons()
            return
        lang = 'de' if POPT_CFG.get_guiCFG_language() == 0 else 'en'
        rows = rv.rule_rows(api.list_rules(), api.rejected(),
                            lambda r: r.get('describe') or api.describe(api.get_rule(r.get('id')) or r, lang),
                            self._tr)                  # remote: the core's text in the row (automation.rules.list)
        for row in rows:
            self.tree.insert('', tk.END, iid=row['iid'], values=row['values'], tags=row['tags'])
            self._states[row['iid']] = row['tags'][0]
        keep = [iid for iid in keep if iid in self._states]
        if keep:
            self.tree.selection_set(keep)
        self._update_buttons()

    def selected(self):
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _update_buttons(self):
        api, rid = self.api(), self.selected()
        state = self._states.get(rid)
        own = rv.can_edit(state, rid or '')
        for btn, ok in ((self.btn_new, api is not None),
                        (self.btn_edit, api is not None and own),
                        (self.btn_on, api is not None and rv.can_switch_on(state)),
                        (self.btn_off, api is not None and state == rv.STATE_ON),
                        (self.btn_delete, api is not None and own)):
            btn.configure(state='normal' if ok else 'disabled')

    def _done(self, res):
        ok, text = rv.result(res)
        self.note.set(('✔ ' if ok else '⚠ ') + (text or self._tr('rl_done' if ok else 'rl_failed')))
        self.refresh()
        return ok

    # ------------------------------------------------------------ commands
    def on_new(self):
        api = self.api()
        if api is None:
            return
        rule = RuleDialog(self, self._tr, api, rv.template(api)).ask()
        if rule:
            api.add(rule, rv.WHO, done=self._done)

    def on_edit(self):
        api, rid = self.api(), self.selected()
        if api is None or rid is None or not rv.can_edit(self._states.get(rid), rid):
            return
        rule = RuleDialog(self, self._tr, api, api.get_rule(rid)).ask()
        if rule:
            api.update(rid, rule, rv.WHO, done=self._done)

    def on_switch_on(self):
        api, rid = self.api(), self.selected()
        if api is None or rid is None:
            return
        info = api.confirm_info(rid) or {}
        confirmed = False
        if info.get('needed'):              # Security SOLL-1: what the imported rule does, before it runs
            lang = 'de' if POPT_CFG.get_guiCFG_language() == 0 else 'en'
            text = '\n'.join(rv.confirm_lines(info, self._tr,
                                               lambda t: api.describe({'trigger': t, 'actions': []}, lang)))
            if not messagebox.askyesno(self._tr('rl_confirm_title'), text, parent=self):
                return
            confirmed = True
        api.switch_on(rid, rv.WHO, confirmed=confirmed, done=self._done)

    def on_switch_off(self):
        api, rid = self.api(), self.selected()
        if api is not None and rid is not None:
            api.switch_off(rid, rv.WHO, done=self._done)

    def on_delete(self):
        api, rid = self.api(), self.selected()
        if api is None or rid is None or not rv.can_edit(self._states.get(rid), rid):
            return
        if messagebox.askyesno(self._tr('rl_delete_title'), self._tr('rl_delete_q').format(name=rid), parent=self):
            api.delete(rid, rv.WHO, done=self._done)
