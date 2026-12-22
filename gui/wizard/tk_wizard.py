"""
Generic Tk display of a wizard (DEV-Wizard S1, plan §4.5a).

Builds the window from the description (core/wizard/model.py): step list with markers on the left,
picture + title + help on top, the fields below, buttons at the bottom. Choice fields whose
choices have icons are shown as big tiles (picture, text, one line of help) – easier for new users
than a drop-down list. Errors are shown at the field, not in message boxes.

The window only calls the run (next/back/cancel/finish, set/set_sends); it never writes the config.
master=None: own tk.Tk (first start, before the main window exists) with its own mainloop.
"""
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from cfg.logger_config import logger
from core.wizard.model import (KIND_BOOL, KIND_CHOICE, KIND_FILE, KIND_INFO, KIND_LIST, KIND_MEMO, KIND_PASSWORD,
                               PROBE_FAIL, PROBE_OK, PROBE_WARN)
from fnc.str_fnc import get_strTab
from gui.wizard.icons import ACCENT, ERROR, WARN, draw_icon, step_marker

WIN_W, WIN_H = 820, 580
SIDE_W = 230
TEXT_W = 430      # wrap width of help/error lines in the body
LIST_SHORT = 30     # check box lists: three per line only while every text is shorter
PIC = 84          # picture of the step
TILE_PIC = 52     # picture of a choice tile


class WizardWindow:

    def __init__(self, run, master=None, lang_key='lang', lang=1, on_close=None, title_key='',
                 theme_fnc=None, cancel_text_key='wz_cancel_ask', before_show=None, followups=()):
        """
        run:      core.wizard.model.WizardRun
        lang_key: state key of a language field (texts switch at once), '' = fixed lang
        theme_fnc(name): applies a ttk theme live (preview only; saving is the wizard's job)
        on_close(run): called once when the window closes (finished or cancelled)
        before_show(window): called after the Tk window exists, before the content is built (theme)
        followups: [(text_key, fnc)] buttons on the done page when everything went well (e.g. 'add a
                   NET/ROM link' after the node setup); the button closes this window, then calls fnc()
        """
        self.run = run
        self._lang_key = lang_key
        self._lang = lang
        self._on_close = on_close
        self._theme_fnc = theme_fnc
        self._cancel_text_key = cancel_text_key
        self._closed = False
        self._followups = list(followups or ())
        self._vars = {}
        self._err_labels = {}
        self._probe_labels = {}
        self._probe_threads = {}
        self._poll_labels = {}
        self._own_root = master is None
        if self._own_root:
            self.win = tk.Tk()
        else:
            self.win = tk.Toplevel(master)
        try:
            if before_show is not None:
                before_show(self)
            self.win.title(self._t(title_key or run.wizard.title_key))
            self._center()
            self.win.protocol('WM_DELETE_WINDOW', self._ask_cancel)
            self.win.bind('<Escape>', lambda e: self._ask_cancel())
            self._set_icon()
            self._build_frame()
            self.render()
        except Exception:
            # review R17b S2: no empty window may stay (the caller falls back to the old setup)
            self._closed = True
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            raise
        if self._own_root:
            self.win.mainloop()

    # ------------------------------------------------------------ helpers
    def _t(self, key, *args):
        if not key:
            return ''
        text = get_strTab(key, self._cur_lang(), warning=False)
        if args:
            try:
                return text.format(*args)
            except (IndexError, KeyError, ValueError):
                return text
        return text

    def _cur_lang(self):
        if self._lang_key:
            try:
                return int(self.run.get(self._lang_key, self._lang))
            except (TypeError, ValueError):
                pass
        return self._lang

    def _colors(self):
        style = ttk.Style(self.win)
        bg = style.lookup('TFrame', 'background') or self.win.cget('background')
        fg = style.lookup('TLabel', 'foreground') or 'black'
        return bg, fg

    def _center(self):
        try:
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            self.win.geometry(f'{WIN_W}x{WIN_H}+{max(0, (sw - WIN_W) // 2)}+{max(0, (sh - WIN_H) // 2)}')
        except tk.TclError:
            pass
        self.win.minsize(700, 500)

    def _set_icon(self):
        try:
            from gui.guiToplevelBase import set_popt_icon
            set_popt_icon(self.win)
        except Exception as ex:
            logger.debug(f'Wizard: no window icon ({ex})')

    def _canvas(self, parent, size):
        bg, _fg = self._colors()
        return tk.Canvas(parent, width=size, height=size, highlightthickness=0, borderwidth=0, background=bg)

    def _icon(self, parent, name, size):
        bg, fg = self._colors()
        canvas = self._canvas(parent, size)
        if name == 'logo' and self._logo(canvas, size):
            return canvas
        draw_icon(canvas, 'station' if name == 'logo' else name, 0, 0, size, fg=fg, accent=ACCENT)
        return canvas

    def _logo(self, canvas, size):
        """ popt.png from the program folder (part of the repo), scaled; False if not there. """
        try:
            from fnc.gui_fnc import get_image
            img = get_image('popt.png', (size, size), master=canvas)    # the image belongs to this window's Tk
        except Exception:
            img = None
        if img is None:
            return False
        try:
            canvas.create_image(0, 0, anchor='nw', image=img)
        except tk.TclError:
            return False                        # drawn icon instead
        canvas.image = img
        return True

    # ------------------------------------------------------------ layout
    def _build_frame(self):
        bg, _fg = self._colors()
        try:
            self.win.configure(background=bg)
        except tk.TclError:
            pass
        outer = ttk.Frame(self.win)
        outer.pack(fill='both', expand=True)
        self._side = ttk.Frame(outer, width=SIDE_W)
        self._side.pack(side='left', fill='y')
        self._side.pack_propagate(False)
        ttk.Separator(outer, orient='vertical').pack(side='left', fill='y')
        right = ttk.Frame(outer)
        right.pack(side='left', fill='both', expand=True)
        self._head = ttk.Frame(right)
        self._head.pack(fill='x', padx=18, pady=(16, 6))
        ttk.Separator(right, orient='horizontal').pack(fill='x', padx=18)
        # buttons first (bottom): a long body is cut, the buttons always stay visible
        self._buttons = ttk.Frame(right)
        self._buttons.pack(side='bottom', fill='x', padx=12, pady=10)
        ttk.Separator(right, orient='horizontal').pack(side='bottom', fill='x')
        self._body = ttk.Frame(right)
        self._body.pack(fill='both', expand=True, padx=18, pady=10)

    def _clear(self, frame):
        for child in frame.winfo_children():
            child.destroy()

    def render(self):
        """ Rebuilds the window for the current step (also after a language change). """
        if self._closed:
            return
        self.win.title(self._t(self.run.wizard.title_key))
        self._render_side()
        self._render_head()
        self._render_body()
        self._render_buttons()

    def _render_side(self):
        self._clear(self._side)
        bg, fg = self._colors()
        top = ttk.Frame(self._side)
        top.pack(fill='x', pady=(16, 12), padx=12)
        self._icon(top, 'logo', 56).pack(side='left')
        ttk.Label(top, text=self._t(self.run.wizard.title_key), font=('TkDefaultFont', 11, 'bold'),
                  wraplength=SIDE_W - 90).pack(side='left', padx=8)
        steps = self.run.visible_steps()
        current = self.run.current_step()
        cur_i = steps.index(current) if current in steps else 0
        for i, step in enumerate(steps):
            state = 'done' if i < cur_i or self.run.finished else ('current' if i == cur_i else 'todo')
            row = ttk.Frame(self._side)
            row.pack(fill='x', padx=14, pady=3)
            marker = self._canvas(row, 24)
            step_marker(marker, state, 0, 0, 24, i + 1, fg, ACCENT)
            marker.pack(side='left')
            font = ('TkDefaultFont', 10, 'bold') if state == 'current' else ('TkDefaultFont', 10)
            lbl = ttk.Label(row, text=self._t(step.title_key), font=font, wraplength=SIDE_W - 75)
            lbl.pack(side='left', padx=8)
            if state == 'done' and not self.run.finished:
                for widget in (marker, lbl):
                    widget.bind('<Button-1>', lambda e, sid=step.id: self._goto(sid))
                    widget.configure(cursor='hand2')

    def _render_head(self):
        self._clear(self._head)
        step = self.run.current_step()
        pic = step.image or step.icon or ('preview' if self.run.is_preview() else '')
        if self.run.is_done():
            pic = 'done' if all(r.ok for r in self.run.results) else 'fail'
        if pic:
            self._icon(self._head, pic, PIC).pack(side='left', padx=(0, 14))
        text = ttk.Frame(self._head)
        text.pack(side='left', fill='x', expand=True)
        num, total = self.run.position()
        ttk.Label(text, text=self._t('wz_step_x_of_y', num, total)).pack(anchor='w')
        ttk.Label(text, text=self._t(step.title_key), font=('TkDefaultFont', 15, 'bold'),
                  wraplength=WIN_W - SIDE_W - PIC - 80, justify='left').pack(anchor='w')
        if step.help_key:
            ttk.Label(text, text=self._t(step.help_key), wraplength=WIN_W - SIDE_W - PIC - 80,
                      justify='left').pack(anchor='w', pady=(4, 0))
        if '' in self.run.errors:
            key, args = self.run.errors['']
            ttk.Label(text, text='✖ ' + self._t(key, *args), foreground=ERROR).pack(anchor='w', pady=(4, 0))

    def _render_body(self):
        self._clear(self._body)
        self._vars = {}
        self._err_labels = {}
        self._probe_labels = {}
        if self.run.is_preview():
            self._render_preview()
            return
        if self.run.is_done():
            self._render_done()
            return
        step = self.run.current_step()
        grid = ttk.Frame(self._body)
        grid.pack(fill='both', expand=True, anchor='n')
        grid.columnconfigure(1, weight=1)
        row = 0
        first_entry = None
        for field in step.fields:
            if field.sends or not field.is_visible(self.run.state):
                continue    # sends-fields: only in the radio block of the preview
            widget = self._field_widget(grid, field, row)
            if first_entry is None and isinstance(widget, (ttk.Entry, ttk.Combobox, tk.Text)):
                first_entry = widget
            row += 2
        for probe in step.probes:
            self._probe_row(grid, probe, row)
            row += 1
            if probe.id not in self.run.probe_results and not probe.asks_first:
                self._start_probe(probe)     # local and silent: run it at once, the user sees the answer
        if first_entry is not None:
            first_entry.focus_set()

    def _field_widget(self, grid, field, row):
        label = self._t(field.label_key, *field.text_args(self.run.state))
        err = ttk.Label(grid, text='', foreground=ERROR, wraplength=TEXT_W, justify='left')
        if field.kind == KIND_INFO:
            box = ttk.Frame(grid)
            box.grid(row=row, column=0, columnspan=3, sticky='w', pady=(8, 2))
            self._icon(box, 'info', 20).pack(side='left', padx=(0, 8))
            ttk.Label(box, text=label, wraplength=TEXT_W, justify='left').pack(side='left')
            return box
        choices = field.get_choices(self.run.state)
        if field.kind == KIND_CHOICE and choices and any(c.icon for c in choices):
            widget = self._tiles(grid, field, choices, row)
            err.grid(row=row + 1, column=0, columnspan=2, sticky='w')
            self._err_labels[field.key] = err
            self._show_error(field.key)
            return widget
        ttk.Label(grid, text=label + ':').grid(row=row, column=0, sticky='w', padx=(0, 12), pady=(8, 0))
        value = self.run.get(field.key)
        if field.kind == KIND_LIST:
            return self._list_widget(grid, field, choices, row, err)
        if field.kind == KIND_MEMO:
            return self._memo_widget(grid, field, value, row, err)
        if field.kind == KIND_FILE:
            return self._file_widget(grid, field, value, row, err)
        if field.kind == KIND_BOOL:
            var = tk.BooleanVar(self.win, value=bool(value))
            widget = ttk.Checkbutton(grid, variable=var,
                                     command=lambda k=field.key, v=var: self._set(k, v.get()))
        elif field.kind == KIND_CHOICE:
            labels = [self._t(c.label_key) for c in choices]   # unknown key = plain text (language names)
            values = [c.value for c in choices]
            cur = labels[values.index(value)] if value in values else (labels[0] if labels else '')
            var = tk.StringVar(self.win, value=cur)
            widget = ttk.Combobox(grid, textvariable=var, values=labels, state='readonly',
                                  width=max(field.width, 20))
            widget.bind('<<ComboboxSelected>>',
                        lambda e, k=field.key, v=var, ls=labels, vs=values: self._choice_set(k, vs[ls.index(v.get())]))
        else:
            var = tk.StringVar(self.win, value='' if value is None else str(value))
            if choices and field.kind not in (KIND_PASSWORD, KIND_LIST):
                widget = ttk.Combobox(grid, textvariable=var, values=[c.value for c in choices],
                                      width=max(field.width, 12))
            else:
                widget = ttk.Entry(grid, textvariable=var, width=max(field.width, 12),
                                   show='•' if field.kind == KIND_PASSWORD else '')
            var.trace_add('write', lambda *a, k=field.key, v=var: self._set(k, v.get()))
            widget.bind('<Return>', lambda e: self._next())
        widget.grid(row=row, column=1, sticky='w', pady=(8, 0))
        self._vars[field.key] = var
        hint = self._t(field.help_key) if field.help_key else ''
        if hint:
            ttk.Label(grid, text=hint, foreground=self._muted(), wraplength=200,
                      justify='left').grid(row=row, column=2, sticky='w', padx=10, pady=(8, 0))
        err.grid(row=row + 1, column=1, columnspan=2, sticky='w')
        self._err_labels[field.key] = err
        self._show_error(field.key)
        return widget

    def _list_widget(self, grid, field, choices, row, err):
        """ Several choices: one check box each. """
        box = ttk.Frame(grid)
        box.grid(row=row, column=1, columnspan=2, sticky='w', pady=(8, 0))
        cur = list(self.run.get(field.key) or [])
        labels = [self._t(choice.label_key) for choice in choices]
        cols = 1 if any(len(text) > LIST_SHORT for text in labels) else 3    # long texts: one per line
        for i, choice in enumerate(choices):
            var = tk.BooleanVar(self.win, value=choice.value in cur)
            ttk.Checkbutton(box, text=labels[i], variable=var,
                            command=lambda k=field.key, v=choice.value, b=var: self._list_set(k, v, b.get())
                            ).grid(row=i // cols, column=i % cols, sticky='w', padx=(0, 14), pady=1)
        err.grid(row=row + 1, column=1, columnspan=2, sticky='w')
        self._err_labels[field.key] = err
        self._show_error(field.key)
        return box

    def _file_widget(self, grid, field, value, row, err):
        """ Path of a file: entry plus 'choose file ...' (Tk dialog); the wizard reads and checks the file. """
        box = ttk.Frame(grid)
        box.grid(row=row, column=1, columnspan=2, sticky='w', pady=(8, 0))
        line = ttk.Frame(box)
        line.pack(anchor='w')
        var = tk.StringVar(self.win, value='' if value is None else str(value))
        entry = ttk.Entry(line, textvariable=var, width=max(field.width, 36))
        entry.pack(side='left')
        var.trace_add('write', lambda *a, k=field.key, v=var: self._set(k, v.get()))
        entry.bind('<Return>', lambda e: self._next())

        def browse():
            path = filedialog.askopenfilename(parent=self.win, title=self._t(field.label_key))
            if path:
                var.set(path)
        ttk.Button(line, text=self._t('wz_btn_browse'), command=browse).pack(side='left', padx=(8, 0))
        hint = self._t(field.help_key) if field.help_key else ''
        if hint:
            ttk.Label(box, text=hint, foreground=self._muted(), wraplength=TEXT_W,
                      justify='left').pack(anchor='w', pady=(2, 0))
        err.grid(row=row + 1, column=1, columnspan=2, sticky='w')
        self._vars[field.key] = var
        self._err_labels[field.key] = err
        self._show_error(field.key)
        return entry

    def _show_text(self, title: str, text: str):
        """ A long plain text (report) in its own window, read only. """
        top = tk.Toplevel(self.win)
        top.title(title)
        top.geometry('760x480')
        bg, fg = self._colors()
        frame = ttk.Frame(top)
        frame.pack(fill='both', expand=True)
        bar = ttk.Scrollbar(frame, orient='vertical')
        box = tk.Text(frame, wrap='none', background=bg, foreground=fg, font=('TkFixedFont', 9),
                      yscrollcommand=bar.set)
        bar.configure(command=box.yview)
        bar.pack(side='right', fill='y')
        box.pack(side='left', fill='both', expand=True)
        box.insert('1.0', text)
        box.configure(state='disabled')
        ttk.Button(top, text=self._t('wz_btn_close'), command=top.destroy).pack(side='right', padx=8, pady=6)
        return top

    def _save_checklist(self):
        """ Done page: the checklist as a text file where the user wants it. """
        path = filedialog.asksaveasfilename(parent=self.win, title=self._t('wz_btn_save_list'),
                                            defaultextension='.txt', initialfile=f'{self.run.wizard.id}_todo.txt')
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(self.run.checklist_text())
        except OSError as ex:
            logger.warning(f'Wizard checklist not saved: {ex!r}')
            messagebox.showerror(self._t('wz_btn_save_list'), self._t('wz_save_list_fail', str(ex)), parent=self.win)

    def _memo_widget(self, grid, field, value, row, err):
        """ Text over several lines (beacon text); with max_len a counter 'n/max' under it.
        The counter uses field.length (the wizard can count like its check). """
        box = ttk.Frame(grid)
        box.grid(row=row, column=1, columnspan=2, sticky='w', pady=(8, 0))
        bg, fg = self._colors()
        text = tk.Text(box, width=max(field.width, 30), height=6, wrap='word', undo=True,
                       background=bg, foreground=fg, insertbackground=fg, relief='solid', borderwidth=1)
        text.insert('1.0', '' if value is None else str(value))
        text.edit_modified(False)
        text.grid(row=0, column=0, columnspan=2, sticky='w')
        count = None
        if field.max_len:
            count = ttk.Label(box, text='', foreground=self._muted())
            count.grid(row=1, column=1, sticky='e')
        hint = self._t(field.help_key) if field.help_key else ''
        if hint:
            ttk.Label(box, text=hint, foreground=self._muted(), wraplength=TEXT_W,
                      justify='left').grid(row=1, column=0, sticky='w')

        def show_count():
            if count is not None:
                n = field.length(self.run.get(field.key), self.run.state)
                count.configure(text=f'{n}/{field.max_len}', foreground=ERROR if n > field.max_len else self._muted())

        def changed(_event=None):
            if not text.edit_modified():
                return
            text.edit_modified(False)
            self._set(field.key, text.get('1.0', 'end-1c'))
            show_count()

        text.bind('<<Modified>>', changed)
        show_count()
        err.grid(row=row + 1, column=1, columnspan=2, sticky='w')
        self._err_labels[field.key] = err
        self._show_error(field.key)
        return text

    def _list_set(self, key, value, on):
        cur = [v for v in (self.run.get(key) or []) if v != value]
        field = next((f for f in self.run.wizard.fields() if f.key == key), None)
        if on:
            cur.append(value)
        if field is not None:       # keep the order of the choices
            order = [c.value for c in field.get_choices(self.run.state)]
            cur.sort(key=lambda v: order.index(v) if v in order else len(order))
        self._set(key, cur)

    def _muted(self):
        """ Colour of hint texts: the theme's disabled text colour, grey if it has none. """
        try:
            return ttk.Style(self.win).lookup('TLabel', 'foreground', ['disabled']) or '#888888'
        except tk.TclError:
            return '#888888'

    def _tiles(self, grid, field, choices, row):
        """ Big selectable tiles with picture for choice fields with icons. """
        box = ttk.Frame(grid)
        box.grid(row=row, column=0, columnspan=3, sticky='nsew', pady=(4, 0))
        bg, fg = self._colors()
        cur = self.run.get(field.key)
        # up to 4 choices: 2 columns, picture left; more: 3 columns, picture on top (fits the window)
        wide = len(choices) <= 4
        cols = 2 if wide else 3
        wrap = 170 if wide else 150
        for i, choice in enumerate(choices):
            selected = choice.value == cur
            tile = tk.Frame(box, background=bg, highlightthickness=2, cursor='hand2',
                            highlightbackground=ACCENT if selected else self._muted(),
                            highlightcolor=ACCENT)
            tile.grid(row=i // cols, column=i % cols, sticky='nsew', padx=5 if wide else 4, pady=5 if wide else 4)
            box.columnconfigure(i % cols, weight=1, uniform='tiles')
            pic = self._canvas(tile, TILE_PIC if wide else TILE_PIC - 12)
            draw_icon(pic, choice.icon, 0, 0, TILE_PIC if wide else TILE_PIC - 12, fg=fg,
                      accent=ACCENT if selected else fg)
            title = ttk.Label(tile, text=('● ' if selected else '○ ') + self._t(choice.label_key),
                              font=('TkDefaultFont', 11 if wide else 10, 'bold' if selected else 'normal'),
                              wraplength=wrap)
            helptext = ttk.Label(tile, text=self._t(choice.help_key), wraplength=wrap, justify='left')
            if wide:
                pic.grid(row=0, column=0, rowspan=2, padx=10, pady=10)
                title.grid(row=0, column=1, sticky='sw', padx=(0, 10), pady=(10, 0))
                helptext.grid(row=1, column=1, sticky='nw', padx=(0, 10), pady=(0, 10))
            else:
                pic.grid(row=0, column=0, padx=8, pady=(8, 2), sticky='w')
                title.grid(row=1, column=0, sticky='w', padx=8)
                helptext.grid(row=2, column=0, sticky='nw', padx=8, pady=(0, 8))
            for widget in (tile, pic, title, helptext):
                widget.bind('<Button-1>', lambda e, k=field.key, v=choice.value: self._choice_set(k, v, rerender=True))
                widget.bind('<Double-Button-1>', lambda e: self._next())
        return box

    def _probe_row(self, grid, probe, row):
        box = ttk.Frame(grid)
        box.grid(row=row, column=0, columnspan=3, sticky='w', pady=(12, 0))
        ttk.Button(box, text=self._t(probe.label_key), command=lambda p=probe: self._start_probe(p)).pack(side='left')
        lbl = ttk.Label(box, text='', wraplength=TEXT_W - 60, justify='left')
        lbl.pack(side='left', padx=10)
        self._probe_labels[probe.id] = lbl
        if probe.needs_ok:
            over = ttk.Button(box, text=self._t('wz_btn_anyway'), command=lambda p=probe: self._override(p))
            self._probe_labels[probe.id + '#over'] = over
        res = self.run.probe_results.get(probe.id)
        if res is not None:
            self._show_probe(probe, res)

    def _start_probe(self, probe):
        if probe.asks_first and not messagebox.askyesno(
                self._t(probe.label_key), self._t('wz_probe_sends_ask' if probe.sends else 'wz_probe_online_ask'),
                parent=self.win, default='no'):
            return
        lbl = self._probe_labels.get(probe.id)
        if lbl is not None:
            lbl.configure(text=self._t('wz_probe_running'), foreground='')
        result = {}

        def work():
            result['res'] = self.run.run_probe(probe)

        th = threading.Thread(target=work, name=f'wizard-probe-{probe.id}', daemon=True)
        self._probe_threads[probe.id] = th     # the newest one: an older one finishing must not clear its label
        th.start()
        self._poll_probe(probe, th, result)

    def _poll_probe(self, probe, th, result):
        if self._closed:
            return
        if th.is_alive():
            self.win.after(100, lambda: self._poll_probe(probe, th, result))
            return
        if 'res' in result and self.run.probe_results.get(probe.id) is result['res']:
            self._show_probe(probe, result['res'])      # an answer for old values is not shown
        elif self._probe_threads.get(probe.id) is th:
            self._stale_probes()                        # ... and 'checking' does not stay forever

    def _show_probe(self, probe, res):
        lbl = self._probe_labels.get(probe.id)
        if lbl is None:
            return
        sign, col = {PROBE_OK: ('✔', ACCENT), PROBE_WARN: ('⚠', WARN)}.get(res.status, ('✖', ERROR))
        lbl.configure(text=f'{sign} {self._t(res.text_key, *res.args)}', foreground=col)
        over = self._probe_labels.get(probe.id + '#over')
        if over is not None:
            if res.status == PROBE_FAIL and probe.id not in self.run.probe_override:
                over.pack(side='left', padx=(4, 0))
            else:
                over.pack_forget()

    def _stale_probes(self):
        """ A value changed: the run dropped all probe answers. Clear the answers still shown, they were
        for the old values (hunt 22.12.: '✔ port 10093 free' stayed after typing 10094). """
        for probe in self.run.current_step().probes:
            if probe.id in self.run.probe_results:
                continue
            lbl = self._probe_labels.get(probe.id)
            over = self._probe_labels.get(probe.id + '#over')
            try:
                if lbl is not None:
                    lbl.configure(text='')
                if over is not None:
                    over.pack_forget()
            except tk.TclError:
                pass

    def _override(self, probe):
        """ 'Go on anyway': the failed probe no longer blocks (e.g. the port is freed later). """
        self.run.override_probe(probe.id)
        self.run.errors.pop('', None)
        over = self._probe_labels.get(probe.id + '#over')
        if over is not None:
            over.pack_forget()
        self._render_head()

    def _render_preview(self):
        """ Intro, the table of changes (scrolls when long), the radio block and the notes. Radio block and
        notes are packed from the bottom first: a long table never pushes the radio tick out of sight. """
        changes = self.run.plan()
        head = ttk.Frame(self._body)
        head.pack(fill='x', anchor='w')
        ttk.Label(head, text=self._t('wz_preview_intro'), font=('TkDefaultFont', 11, 'bold')).pack(side='left')
        report = self.run.report()
        if report:
            ttk.Button(head, text=self._t('wz_btn_report'),
                       command=lambda r=report: self._show_text(self._t('wz_btn_report'), r)).pack(side='right')
        for note in reversed(self.run.notes()):
            line = ttk.Frame(self._body)
            line.pack(side='bottom', fill='x', anchor='w', pady=(4, 0))
            self._icon(line, note.icon, 22).pack(side='left', anchor='n', padx=(0, 8))
            ttk.Label(line, text=self._t(note.text_key, *note.args), wraplength=TEXT_W + 60,
                      justify='left').pack(side='left', anchor='w')
        radio = ttk.Frame(self._body)
        radio.pack(side='bottom', fill='x', anchor='w', pady=(6, 2))
        sends = self.run.sends_fields()
        self._icon(radio, 'warn' if sends else 'info', 22).pack(side='left', anchor='n', padx=(0, 8))
        inner = ttk.Frame(radio)
        inner.pack(side='left', fill='x')
        if not sends:
            ttk.Label(inner, text=self._t('wz_preview_no_radio'), wraplength=TEXT_W + 60,
                      justify='left').pack(anchor='w')
        else:
            ttk.Label(inner, text=self._t('wz_preview_radio')).pack(anchor='w')
            for field in sends:
                var = tk.BooleanVar(self.win, value=bool(self.run.get(field.key)))
                ttk.Checkbutton(inner, text=self._t(field.label_key), variable=var,
                                command=lambda k=field.key, v=var: self.run.set_sends(k, v.get())).pack(anchor='w')
        table = self._scroll_area(self._body)
        last_area = None
        row = 0
        for change in changes:
            if change.area != last_area:
                ttk.Label(table, text=self._t(f'wz_area_{change.area}'),
                          font=('TkDefaultFont', 10, 'bold')).grid(row=row, column=0, sticky='w', pady=(6, 0))
                last_area = change.area
                row += 1
            ttk.Label(table, text='  ' + self._t(change.text_key, *change.args)).grid(row=row, column=0, sticky='w')
            new = change.shown_new()
            if change.old not in ('', None):
                new = f'{change.shown_old()}  →  {new}'
            ttk.Label(table, text=new, font=('TkDefaultFont', 10, 'bold')).grid(row=row, column=1, sticky='w',
                                                                                padx=14)
            row += 1
        self._bind_wheel(table)

    def _scroll_area(self, parent):
        """ Frame in a canvas that fills the free space; a scroll bar and the mouse wheel appear only when
        the content is higher than the space. Returns the inner frame. """
        bg, _fg = self._colors()
        box = ttk.Frame(parent)
        box.pack(fill='both', expand=True, anchor='w', pady=(6, 4))
        canvas = tk.Canvas(box, highlightthickness=0, borderwidth=0, background=bg)
        bar = ttk.Scrollbar(box, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side='left', fill='both', expand=True)
        inner = ttk.Frame(canvas)
        canvas.create_window(0, 0, window=inner, anchor='nw')

        def wheel(event):
            if bar.winfo_ismapped():
                step = -1 if (getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0) else 1
                canvas.yview_scroll(step, 'units')

        def update(_event=None):
            canvas.configure(scrollregion=canvas.bbox('all') or (0, 0, 0, 0))
            if inner.winfo_reqheight() > canvas.winfo_height() > 1:
                if not bar.winfo_ismapped():
                    bar.pack(side='right', fill='y')
            elif bar.winfo_ismapped():
                bar.pack_forget()
                canvas.yview_moveto(0)
        inner.bind('<Configure>', update)
        canvas.bind('<Configure>', update)
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            canvas.bind(seq, wheel)
            inner.bind(seq, wheel)
        self._scroll_canvas = canvas
        self._scroll_wheel = wheel
        return inner

    def _bind_wheel(self, frame):
        """ The mouse wheel also scrolls over the labels in a scroll area. """
        for child in frame.winfo_children():
            for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                child.bind(seq, self._scroll_wheel)

    def _render_done(self):
        ok = all(r.ok for r in self.run.results)
        ttk.Label(self._body, text=self._t('wz_done_ok' if ok else 'wz_done_fail'),
                  font=('TkDefaultFont', 12, 'bold')).pack(anchor='w', pady=(0, 8))
        self._poll_labels = {}
        for i, res in enumerate(self.run.results):
            line = ttk.Frame(self._body)
            line.pack(anchor='w', pady=2)
            self._icon(line, 'done' if res.ok else 'fail', 18).pack(side='left', padx=(0, 8))
            ttk.Label(line, text=self._t(res.text_key, *res.args), wraplength=TEXT_W + 60,
                      justify='left').pack(side='left')
            if getattr(res, 'poll', None) is not None:
                lbl = ttk.Label(self._body, text='   ' + self._t('wz_probe_running'))
                lbl.pack(anchor='w', padx=(26, 0))
                self._poll_labels[i] = lbl
                self.win.after(300, lambda n=i, r=res: self._poll_result(n, r))
        todo = self.run.checklist()
        if todo:
            self._render_checklist(todo)
        else:
            ttk.Label(self._body, text=self._t('wz_done_next'), wraplength=WIN_W - SIDE_W - 60,
                      justify='left').pack(anchor='w', pady=(16, 0))
        if ok and self._followups:
            box = ttk.Frame(self._body)
            box.pack(anchor='w', pady=(12, 0))
            for text_key, fnc in self._followups:
                ttk.Button(box, text=self._t(text_key), command=lambda f=fnc: self._follow(f)).pack(side='left',
                                                                                              padx=(0, 8))

    def _render_checklist(self, todo):
        """ What is left to do by hand: boxes to tick (not stored), 'save list ...' as a text file. """
        head = ttk.Frame(self._body)
        head.pack(fill='x', anchor='w', pady=(12, 0))
        ttk.Label(head, text=self._t('wz_done_checklist'), font=('TkDefaultFont', 10, 'bold')).pack(side='left')
        ttk.Button(head, text=self._t('wz_btn_save_list'), command=self._save_checklist).pack(side='right')
        area = self._scroll_area(self._body)
        self._check_vars = []                   # keep the variables: a collected one clears its box
        row = 0
        for heading, items in todo:
            ttk.Label(area, text=heading, wraplength=TEXT_W + 40, justify='left',
                      font=('TkDefaultFont', 10, 'bold')).grid(row=row, column=0, sticky='w', pady=(6, 0))
            row += 1
            for item in items:
                var = tk.BooleanVar(self.win, value=False)
                self._check_vars.append(var)
                ttk.Checkbutton(area, text=item, variable=var).grid(row=row, column=0, sticky='w', padx=(12, 0))
                row += 1
        self._bind_wheel(area)

    def _follow(self, fnc):
        """ Done page: close this wizard, then open the next one. """
        self.close()
        try:
            fnc()
        except Exception as ex:
            logger.error(f'Wizard follow-up failed: {ex!r}', exc_info=True)

    def _poll_result(self, i, res):
        """ Asks ApplyResult.poll until it answers (e.g. 'port runs'), shows the answer under the result. """
        if self._closed:
            return
        try:
            answer = res.poll()
        except Exception as ex:
            answer = (False, 'wz_apply_error', (repr(ex),))
        lbl = self._poll_labels.get(i)
        if answer is None:
            if lbl is not None:
                self.win.after(500, lambda: self._poll_result(i, res))
            return
        ok, key, args = answer
        if lbl is not None:
            try:
                lbl.configure(text=('✔ ' if ok else '⚠ ') + self._t(key, *args), foreground=ACCENT if ok else WARN)
            except tk.TclError:
                pass

    def _render_buttons(self):
        self._clear(self._buttons)
        if self.run.is_done():
            ttk.Button(self._buttons, text=self._t('wz_btn_close'), command=self.close).pack(side='right')
            return
        back = ttk.Button(self._buttons, text=self._t('wz_btn_back'), command=self._back)
        back.pack(side='left')
        if not self.run.can_back():
            back.state(['disabled'])
        ttk.Button(self._buttons, text=self._t('wz_btn_cancel'), command=self._ask_cancel).pack(side='left', padx=8)
        if self.run.is_preview():
            ttk.Button(self._buttons, text=self._t('wz_btn_finish'), command=self._finish).pack(side='right')
        else:
            ttk.Button(self._buttons, text=self._t('wz_btn_next'), command=self._next).pack(side='right')

    # ------------------------------------------------------------ actions
    def _set(self, key, value):
        self.run.set(key, value)
        self._stale_probes()
        lbl = self._err_labels.get(key)
        if lbl is not None:
            lbl.configure(text='')

    def _choice_set(self, key, value, rerender=False):
        old_lang = self._cur_lang()
        self.run.set(key, value)
        self._stale_probes()
        if key == 'theme' and self._theme_fnc is not None:
            try:
                self._theme_fnc(value)
            except Exception as ex:
                logger.warning(f'Wizard: theme {value}: {ex}')
            rerender = True
        if rerender or self._cur_lang() != old_lang:
            self.render()

    def _show_error(self, key):
        lbl = self._err_labels.get(key)
        if lbl is not None and key in self.run.errors:
            err_key, args = self.run.errors[key]
            lbl.configure(text='✖ ' + self._t(err_key, *args))

    def _next(self):
        if not self.run.can_next():
            return
        if not self.run.is_preview():
            for probe in self.run.current_step().probes:
                if probe.needs_ok and not probe.asks_first and probe.id not in self.run.probe_results:
                    self.run.run_probe(probe)
        self.run.next()
        self.render()

    def _back(self):
        self.run.back()
        self.render()

    def _goto(self, step_id):
        self.run.goto(step_id)
        self.render()

    def _finish(self):
        self.run.finish()
        self.render()

    def _ask_cancel(self):
        if self.run.finished:
            self.close()
            return
        if messagebox.askyesno(self._t('wz_cancel_ask_title'), self._t(self._cancel_text_key),
                               parent=self.win, default='no'):
            self.run.cancel()
            self.close()

    def close(self):
        if self._closed:
            return
        self._closed = True
        cb, self._on_close = self._on_close, None
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        if cb is not None:
            cb(self.run)
