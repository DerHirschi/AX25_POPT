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
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog

from cfg.bundled import bundled
from cfg.logger_config import logger
from core.wizard.model import (KIND_BOOL, KIND_CHOICE, KIND_FILE, KIND_INFO, KIND_LIST, KIND_MEMO, KIND_PASSWORD,
                               PROBE_FAIL, PROBE_OK, PROBE_WARN, ApplyResult, PendingResult)
from fnc.str_fnc import get_strTab
from gui.wizard.icons import ACCENT, ERROR, WARN, draw_icon, step_marker
from gui.xft_emoji_guard import apply as xft_guard

WIN_W, WIN_H = 820, 580
STOP_POLL_MS = 200     # ms: check for Ctrl+C / SIGTERM (own root only)
SIDE_W = 230
TEXT_W = 430      # wrap width of help/error lines in the body
LIST_SHORT = 30     # check box lists: three per line only while every text is shorter
PIC = 84          # picture of the step
TILE_PIC = 52     # picture of a choice tile


class WizardWindow:

    def __init__(self, run, master=None, lang_key='lang', lang=1, on_close=None, title_key='',
                 theme_fnc=None, cancel_text_key='wz_cancel_ask', before_show=None, followups=(),
                 stop_request=None):
        """
        run:      core.wizard.model.WizardRun
        lang_key: state key of a language field (texts switch at once), '' = fixed lang
        theme_fnc(name): applies a ttk theme live (preview only; saving is the wizard's job)
        on_close(run): called once when the window closes (finished or cancelled)
        before_show(window): called after the Tk window exists, before the content is built (theme)
        followups: [(text_key, fnc)] buttons on the done page when everything went well (e.g. 'add a
                   NET/ROM link' after the node setup); the button closes this window, then calls fnc()
        stop_request: core.headless.ShutdownRequest (own root only): Ctrl+C / SIGTERM close the window like
                   cancel, without the question (R53; Tk's mainloop alone never runs the Python handler)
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
        self._stop_request = stop_request if self._own_root else None
        if self._own_root:
            xft_guard()             # R53: old libXft and colour emoji
            self.win = tk.Tk()
            if self._stop_request is not None and hasattr(self._stop_request, 'install_signals'):
                self._stop_request.install_signals()        # R83 Mac-C: aqua's Tk took the signals over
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
                if self._own_root:
                    # R83 Mac segfault: a root destroyed before its first idle round leaves Tk 9 aqua's showRootWindow
                    # behind - the caller's next window (the old setup) ran it on NULL in its first update()
                    self.win.update_idletasks()
                self.win.destroy()
            except tk.TclError:
                pass
            raise
        if self._own_root:
            if self._stop_request is not None:
                self.win.after(STOP_POLL_MS, self._poll_stop)
            self.win.mainloop()

    def _poll_stop(self):
        """ Tk thread: a stop signal arrived -> cancel (nothing saved) and close, no question. The poll also
            gives Python the chance to run its signal handler while Tk waits for events. """
        if self._closed:
            return
        req = self._stop_request
        if not req.is_set():
            try:
                self.win.after(STOP_POLL_MS, self._poll_stop)
            except tk.TclError:
                pass
            return
        logger.info(f'Wizard: stop requested ({req.reason}), closing without saving')
        if not self.run.finished:
            self.run.cancel()
        self.close()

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
            set_popt_icon(self.win, default=self._own_root)     # B30: an own root gives it to its dialogs
        except Exception as ex:
            logger.debug(f'Wizard: no window icon ({ex})')

    def _font(self, size: int, bold: bool = False) -> tuple:
        """ A font of `size` points as drawn with a 10 point default font: it follows the size of the default
        font (fit hunt 22.12.: fixed points did not grow with 10 % wider fonts, the measure missed them). """
        weight = 'bold' if bold else 'normal'
        try:
            base = tkfont.Font(root=self.win, name='TkDefaultFont', exists=True)
            cur = int(base.cget('size'))
            if cur:
                size = int(round(size * abs(cur) / 10.0)) or size
                if cur < 0:
                    size = -size            # the default font is given in pixels
        except (tk.TclError, ValueError):
            pass
        return 'TkDefaultFont', size, weight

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
            img = get_image(bundled('popt.png'), (size, size), master=canvas)    # the image belongs to this window's Tk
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
        self._head.pack(fill='x', padx=18, pady=(12, 4))
        ttk.Separator(right, orient='horizontal').pack(fill='x', padx=18)
        # buttons first (bottom): a long body is cut, the buttons always stay visible
        self._buttons = ttk.Frame(right)
        self._buttons.pack(side='bottom', fill='x', padx=12, pady=10)
        ttk.Separator(right, orient='horizontal').pack(side='bottom', fill='x')
        self._body = ttk.Frame(right)
        self._body.pack(fill='both', expand=True, padx=18, pady=(8, 6))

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
        # room: side bar minus paddings 2 x 12, logo 56, label paddings 2 x 8 (fit hunt: 'Port hinzufügen' +7 px)
        ttk.Label(top, text=self._t(self.run.wizard.title_key), font=self._font(11, True),
                  wraplength=SIDE_W - 24 - 56 - 16 - 4).pack(side='left', padx=8)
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
            pic = 'later' if any(isinstance(r, PendingResult) for r in self.run.results) else \
                'done' if all(r.ok for r in self.run.results) else 'fail'
        if pic:
            self._icon(self._head, pic, PIC).pack(side='left', padx=(0, 14))
        text = ttk.Frame(self._head)
        text.pack(side='left', fill='x', expand=True)
        num, total = self.run.position()
        ttk.Label(text, text=self._t('wz_step_x_of_y', num, total)).pack(anchor='w')
        # the whole width right of the picture (fit hunt 22.12.: 28 px less made one line more)
        wrap = self._room() - (PIC + 14 if pic else 0) - 4
        ttk.Label(text, text=self._t(step.title_key), font=self._font(15, True),
                  wraplength=wrap, justify='left').pack(anchor='w')
        if step.help_key:
            ttk.Label(text, text=self._t(step.help_key), wraplength=wrap,
                      justify='left').pack(anchor='w', pady=(4, 0))
        if '' in self.run.errors:
            key, args = self.run.errors['']
            ttk.Label(text, text='✖ ' + self._t(key, *args), foreground=ERROR).pack(anchor='w', pady=(4, 0))

    def _render_body(self):
        self._clear(self._body)
        self._vars = {}
        self._err_labels = {}
        self._probe_labels = {}
        self._col0 = []           # field names in column 0
        self._col1_texts = []     # hints and errors in column 1: wrapped to the room the names leave
        self._shrink = []         # entries, combo boxes, text fields that may get narrower to fit
        self._lists = []          # [box, buttons, columns] of check box lists that may take fewer columns
        self._list_texts = []     # texts beside check boxes of long lists (wrapped like the hints)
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
            row += 3        # field, hint under it, error (rows without content take no room)
        for probe in step.probes:
            self._probe_row(grid, probe, row)
            row += 1
            if probe.id not in self.run.probe_results and not probe.asks_first:
                self._start_probe(probe)     # local and silent: run it at once, the user sees the answer
        self._wrap_col1()
        self._fit_width(grid)
        if first_entry is not None:
            first_entry.focus_set()

    def _room(self) -> int:
        """ px of the body (window minus side bar, separator and paddings) """
        width = self._body.winfo_width()
        if width <= 1:
            width = max(self.win.winfo_width(), WIN_W) - SIDE_W - 2 - 36
        return width

    def _fit_width(self, grid):
        """ The fields of a step narrower when the step is wider than the room: check box lists take fewer
        columns first, then the widest entry, combo box or text field gets fewer characters (fit hunt 22.12.:
        long names, wide hints and 10 % wider fonts pushed fields out of the window) """
        room = self._room()
        for _ in range(8):
            grid.update_idletasks()
            over = grid.winfo_reqwidth() - room
            if over <= 0:
                return
            wide = [entry for entry in self._lists if entry[2] > 1]
            if wide:
                entry = max(wide, key=lambda e: e[0].winfo_reqwidth())
                entry[2] -= 1
                for i, button in enumerate(entry[1]):
                    button.grid(row=i // entry[2], column=i % entry[2])
                continue
            fields = [w for w in self._shrink if int(w.cget('width')) > 10]
            if not fields:
                return
            widget = max(fields, key=lambda w: w.winfo_reqwidth())
            chars = int(widget.cget('width'))
            per_char = max(1.0, widget.winfo_reqwidth() / float(chars))
            widget.configure(width=max(10, chars - int(over / per_char) - 1))

    def _wrap_col1(self):
        """ Hints and errors under a field wrap at the room right of the longest field name (fit hunt 22.12.: a
        fixed wrap width ran out of the window next to long names) """
        if not self._col1_texts and not self._list_texts:
            return
        self._body.update_idletasks()
        col0 = max([w.winfo_reqwidth() for w in self._col0] or [0]) + 12
        wrap = max(140, min(TEXT_W, self._room() - col0 - 8))
        for lbl in self._col1_texts:
            try:
                lbl.configure(wraplength=wrap)
            except tk.TclError:
                pass
        for lbl in self._list_texts:
            try:
                lbl.configure(wraplength=max(120, wrap - 30))       # the check box takes the first 30 px
            except tk.TclError:
                pass

    def _field_widget(self, grid, field, row):
        label = self._t(field.label_key, *field.text_args(self.run.state))
        err = ttk.Label(grid, text='', foreground=ERROR, wraplength=TEXT_W, justify='left')
        self._col1_texts.append(err)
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
        name = ttk.Label(grid, text=label + ':')
        name.grid(row=row, column=0, sticky='w', padx=(0, 12), pady=(6, 0))
        self._col0.append(name)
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
        widget.grid(row=row, column=1, sticky='w', pady=(6, 0))
        if isinstance(widget, (ttk.Entry, ttk.Combobox)):
            self._shrink.append(widget)
        self._vars[field.key] = var
        hint = self._t(field.help_key) if field.help_key else ''
        if hint:
            # under the field, not beside it: beside it took the width the field needs (fit hunt 22.12.)
            below = ttk.Label(grid, text=hint, foreground=self._muted(), wraplength=TEXT_W, justify='left')
            below.grid(row=row + 1, column=1, columnspan=2, sticky='w', pady=(2, 0))
            self._col1_texts.append(below)
        err.grid(row=row + 2, column=1, columnspan=2, sticky='w')
        self._err_labels[field.key] = err
        self._show_error(field.key)
        return widget

    def _list_widget(self, grid, field, choices, row, err):
        """ Several choices: one check box each. """
        box = ttk.Frame(grid)
        box.grid(row=row, column=1, columnspan=2, sticky='w', pady=(6, 0))
        cur = list(self.run.get(field.key) or [])
        labels = [self._t(choice.label_key) for choice in choices]
        cols = self._list_cols(labels, field)
        buttons = []
        for i, choice in enumerate(choices):
            var = tk.BooleanVar(self.win, value=choice.value in cur)
            command = lambda k=field.key, v=choice.value, b=var: self._list_set(k, v, b.get())
            if cols > 1:
                button = ttk.Checkbutton(box, text=labels[i], variable=var, command=command)
                button.grid(row=i // cols, column=i % cols, sticky='w', padx=(0, 14), pady=1)
                buttons.append(button)
                continue
            # long texts, one per line: the box and the text as a wrapping label (a check box does not wrap)
            button = ttk.Checkbutton(box, variable=var, command=command)
            button.grid(row=i, column=0, sticky='nw', pady=1)
            text = ttk.Label(box, text=labels[i], wraplength=TEXT_W - 30, justify='left')
            text.grid(row=i, column=1, sticky='w', pady=1)
            text.bind('<Button-1>', lambda e, b=button: b.invoke())
            self._list_texts.append(text)
        if cols > 1:
            self._lists.append([box, buttons, cols])
        err.grid(row=row + 1, column=1, columnspan=2, sticky='w')
        self._err_labels[field.key] = err
        self._show_error(field.key)
        return box

    def _list_cols(self, labels, field) -> int:
        """ 3, 2 or 1 check boxes per line: as many as fit right of the field name (fit hunt 22.12.: three
        short texts per line ran out of the window with wider fonts) """
        if not labels or any(len(text) > LIST_SHORT for text in labels):
            return 1
        try:
            font = tkfont.Font(root=self.win, name='TkDefaultFont', exists=True)
            widest = max(font.measure(text) for text in labels) + 40      # box, gap, padx 14
            name = font.measure(self._t(field.label_key) + ':') + 12
        except tk.TclError:
            return 3
        room = self._room() - name
        for cols in (3, 2):
            if cols * widest <= room:
                return cols
        return 1

    def _file_widget(self, grid, field, value, row, err):
        """ Path of a file: entry plus 'choose file ...' (Tk dialog); the wizard reads and checks the file. """
        box = ttk.Frame(grid)
        box.grid(row=row, column=1, columnspan=2, sticky='w', pady=(6, 0))
        line = ttk.Frame(box)
        line.pack(anchor='w')
        var = tk.StringVar(self.win, value='' if value is None else str(value))
        entry = ttk.Entry(line, textvariable=var, width=min(max(field.width, 20), 26))
        entry.pack(side='left')
        self._shrink.append(entry)
        var.trace_add('write', lambda *a, k=field.key, v=var: self._set(k, v.get()))
        entry.bind('<Return>', lambda e: self._next())

        def browse():
            path = filedialog.askopenfilename(parent=self.win, title=self._t(field.label_key))
            if path:
                var.set(path)
        ttk.Button(line, text=self._t('wz_btn_browse'), command=browse).pack(side='left', padx=(8, 0))
        hint = self._t(field.help_key) if field.help_key else ''
        if hint:
            below = ttk.Label(box, text=hint, foreground=self._muted(), wraplength=TEXT_W, justify='left')
            below.pack(anchor='w', pady=(2, 0))
            self._col1_texts.append(below)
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
        box.grid(row=row, column=1, columnspan=2, sticky='w', pady=(6, 0))
        bg, fg = self._colors()
        text = tk.Text(box, width=max(field.width, 30), height=6, wrap='word', undo=True,
                       background=bg, foreground=fg, insertbackground=fg, relief='solid', borderwidth=1)
        text.insert('1.0', '' if value is None else str(value))
        text.edit_modified(False)
        text.grid(row=0, column=0, columnspan=2, sticky='w')
        self._shrink.append(text)
        count = None
        if field.max_len:
            count = ttk.Label(box, text='', foreground=self._muted())
            count.grid(row=1, column=1, sticky='e')
        hint = self._t(field.help_key) if field.help_key else ''
        if hint:
            below = ttk.Label(box, text=hint, foreground=self._muted(), wraplength=TEXT_W, justify='left')
            below.grid(row=2, column=0, columnspan=2, sticky='w')
            self._col1_texts.append(below)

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
        # more than the tiles on this step (password fields, a file): smaller picture, the step must fit
        others = [f for f in self.run.current_step().fields if f is not field and not f.sends
                  and f.kind != KIND_INFO and f.is_visible(self.run.state)]
        # up to 4 choices: 2 columns, picture left; more: 3 columns, picture on top (fits the window).
        # Three tiles above other fields: one row of 3 (2 + 1 left the TNC2 emulator's link page 15 px too high
        # in classic, R43 E6)
        wide = len(choices) <= 4 and not (len(choices) == 3 and others)
        cols = 2 if wide else 3
        pic_size = TILE_PIC - 16 if (others and wide) else (TILE_PIC if wide else TILE_PIC - 12)
        # the text column of a tile: its share of the room minus picture and paddings (fit hunt 22.12.: a
        # fixed 170 px left the help three lines high in a tile 266 px wide)
        # tile: padx 2 x 5 (4), border 2 x 2; wide: picture with padx 2 x 8 beside the texts, padx 8 right
        share = self._room() // cols - (10 if wide else 8) - 4
        wrap = max(120, share - pic_size - 24 if wide else share - 12)
        # more than 6 choices (port kinds with mesh and TNC2 emulator): the tiles only show picture and title, the
        # help of the chosen one stands once below them (7 tiles with help were up to 146 px too high)
        brief = len(choices) > 6
        if brief:
            current = next((c for c in choices if c.value == cur), None)
            ttk.Label(box, text=self._t(current.help_key) if current else '', justify='left',
                      wraplength=max(120, self._room() - 20)).grid(
                row=(len(choices) - 1) // cols + 1, column=0, columnspan=cols, sticky='nw', padx=6, pady=(2, 0))
        for i, choice in enumerate(choices):
            selected = choice.value == cur
            tile = tk.Frame(box, background=bg, highlightthickness=2, cursor='hand2',
                            highlightbackground=ACCENT if selected else self._muted(),
                            highlightcolor=ACCENT)
            tile.grid(row=i // cols, column=i % cols, sticky='nsew', padx=5 if wide else 4, pady=3)
            box.columnconfigure(i % cols, weight=1, uniform='tiles')
            pic = self._canvas(tile, pic_size)
            draw_icon(pic, choice.icon, 0, 0, pic_size, fg=fg, accent=ACCENT if selected else fg)
            title = ttk.Label(tile, text=('● ' if selected else '○ ') + self._t(choice.label_key),
                              font=self._font(11 if wide else 10, selected),
                              wraplength=wrap)
            helptext = None if brief else ttk.Label(tile, text=self._t(choice.help_key), wraplength=wrap,
                                                    justify='left')
            if brief:
                pic.grid(row=0, column=0, padx=(6, 4), pady=4, sticky='w')
                title.configure(wraplength=max(80, wrap - pic_size - 10))
                title.grid(row=0, column=1, sticky='w', padx=(0, 6), pady=4)
            elif wide:
                pic.grid(row=0, column=0, rowspan=2, padx=8, pady=4)
                title.grid(row=0, column=1, sticky='sw', padx=(0, 8), pady=(4, 0))
                helptext.grid(row=1, column=1, sticky='nw', padx=(0, 8), pady=(0, 4))
            else:
                # picture beside the title, not above it (fit hunt 22.12.: five port kinds were too high)
                pic.grid(row=0, column=0, padx=(6, 4), pady=(6, 2), sticky='w')
                title.configure(wraplength=max(80, wrap - pic_size - 10))
                title.grid(row=0, column=1, sticky='w', padx=(0, 6), pady=(6, 2))
                helptext.grid(row=1, column=0, columnspan=2, sticky='nw', padx=6, pady=(0, 6))
            for widget in (tile, pic, title) + ((helptext,) if helptext is not None else ()):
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
        """ Intro, the notes and the table of changes (one area that scrolls when long) and the radio block. The
        radio block is packed from the bottom first: a long table never pushes the radio tick out of sight. """
        changes = self.run.plan()
        head = ttk.Frame(self._body)
        head.pack(fill='x', anchor='w')
        ttk.Label(head, text=self._t('wz_preview_intro'), font=self._font(11, True)).pack(side='left')
        report = self.run.report()
        if report:
            ttk.Button(head, text=self._t('wz_btn_report'),
                       command=lambda r=report: self._show_text(self._t('wz_btn_report'), r)).pack(side='right')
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
                # the box without text and the text as a wrapping label: a long text ran out of the window
                line = ttk.Frame(inner)
                line.pack(anchor='w', fill='x')
                var = tk.BooleanVar(self.win, value=bool(self.run.get(field.key)))
                box = ttk.Checkbutton(line, variable=var,
                                      command=lambda k=field.key, v=var: self.run.set_sends(k, v.get()))
                box.pack(side='left', anchor='n')
                text = ttk.Label(line, text=self._t(field.label_key), wraplength=TEXT_W + 40, justify='left')
                text.pack(side='left', anchor='w')
                text.bind('<Button-1>', lambda e, b=box: b.invoke())
        self._preview_text(changes)

    def _preview_text(self, changes):
        """ Notes and the table of changes in one read only text field: it wraps long lines and scrolls by
        itself when long (fit hunt 22.12.: a frame in a canvas let the TNN import run out of the window) """
        bg, fg = self._colors()
        box = ttk.Frame(self._body)
        box.pack(fill='both', expand=True, anchor='w', pady=(6, 4))
        bar = ttk.Scrollbar(box, orient='vertical')
        text = tk.Text(box, wrap='word', height=4, width=40, background=bg, foreground=fg, relief='flat',
                       borderwidth=0, highlightthickness=0, cursor='arrow', font='TkDefaultFont',
                       spacing1=1, spacing3=1)

        def scrolled(first, last):
            bar.set(first, last)
            if float(first) <= 0.0 and float(last) >= 1.0:
                bar.pack_forget()
            elif not bar.winfo_ismapped():
                bar.pack(side='right', fill='y', before=text)
        text.configure(yscrollcommand=scrolled)
        bar.configure(command=text.yview)
        text.pack(side='left', fill='both', expand=True)
        value_x = 260
        text.tag_configure('head', font=self._font(10, True), spacing1=6)
        text.tag_configure('row', lmargin1=12, lmargin2=value_x, tabs=(value_x,))
        text.tag_configure('value', font=self._font(10, True))
        text.tag_configure('note', lmargin1=0, lmargin2=30, spacing3=4)
        for note in self.run.notes():
            text.window_create('end', window=self._icon(text, note.icon, 22), padx=4, align='top')
            text.insert('end', ' ' + self._t(note.text_key, *note.args) + '\n', 'note')
        last_area = None
        for change in changes:
            if change.area != last_area:
                text.insert('end', self._t(f'wz_area_{change.area}') + '\n', 'head')
                last_area = change.area
            new = change.shown_new()
            if change.old not in ('', None):
                new = f'{change.shown_old()}  →  {new}'
            text.insert('end', self._t(change.text_key, *change.args) + '\t', 'row')
            text.insert('end', f'{new}\n', ('row', 'value'))
        text.configure(state='disabled')
        self._preview = text
        return text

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
        # the save still runs in the core (S2, core/wizard/remote.py): no 'done' yet, no follow-ups
        waiting = any(isinstance(r, PendingResult) for r in self.run.results)
        ttk.Label(self._body, text=self._t('wz_done_wait' if waiting else 'wz_done_ok' if ok else 'wz_done_fail'),
                  font=self._font(12, True)).pack(anchor='w', pady=(0, 8))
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
        if waiting:
            return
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
        ttk.Label(head, text=self._t('wz_done_checklist'), font=self._font(10, True)).pack(side='left')
        ttk.Button(head, text=self._t('wz_btn_save_list'), command=self._save_checklist).pack(side='right')
        area = self._scroll_area(self._body)
        self._check_vars = []                   # keep the variables: a collected one clears its box
        row = 0
        for heading, items in todo:
            ttk.Label(area, text=heading, wraplength=TEXT_W + 40, justify='left',
                      font=self._font(10, True)).grid(row=row, column=0, sticky='w', pady=(6, 0))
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
        if isinstance(res, PendingResult):
            # the rows of the core take the place of 'saving ...' (the done page as without the facade)
            self.run.results = list(answer) if isinstance(answer, list) else [ApplyResult(*answer)]
            self.render()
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
            lbl.grid_remove()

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
        """ The error line of a field; an empty one takes no room (grid_remove keeps its place) """
        lbl = self._err_labels.get(key)
        if lbl is None:
            return
        if key in self.run.errors:
            err_key, args = self.run.errors[key]
            lbl.configure(text='✖ ' + self._t(err_key, *args))
            lbl.grid()
        else:
            lbl.configure(text='')
            lbl.grid_remove()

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
