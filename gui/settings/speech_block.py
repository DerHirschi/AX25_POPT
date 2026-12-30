"""
PRIO 193 (user 29.12., KOORDINATION>GUI-2-146): Settings > General, block "Speech output" - on/off, local voice or
Google voice (online, with the Google note), the installed system voice of the computer's speech program (query
sound.voices, slow: the core asks espeak-ng / espeak / spd-say / say / SAPI), variant (espeak), tempo in percent,
"Test" (sound.voice_test: a sample sentence, not saved) and "Default" (system default, the language follows the
GUI). Saved with the settings window (sound.set + sound.voice_set). Everything over the core facade; the core checks
every name against its own list (no free input reaches a program). The quick switch of the side frame
(gear > Global > "Read aloud") stays; its menu "Voice ..." opens this place (open_speech_settings).

    voice_choices(info, get) / variant_choices(info, get)   [(text, id)] for the combo boxes, the default first
    args_of(voice_id, variant_id, rate_text)                -> (args for sound.voice_*, error key or None)
    SpeechBlock(parent, owner, get)                         the block; changes() / save() / has_changes()
    open_speech_settings(main)                              settings window > General > this block

Remote GUI (PRIO 193 follow-up, KOORDINATION): the settings are the core's. A remote admin reads and sets them like a
local one - net_admin.refusal opens local_only names to an admin; every network command has its security audit line
(core/ui_port/commands.py net_command). "Test" plays at the core's computer: the status line says so (vc_test_core).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from gui.gui_classes.guiCL_info import info_icon
from gui.guiMain.ask_again import AskAgain, after_again
from gui.settings import core_link

RATE_RANGE = (50, 200)          # as sound.speech.RATE_RANGE (the core answers its own, the block takes that one)
RATE_DEFAULT = 100
WRAP = 420
COMBO_W = 34
ENGINE_LOCAL, ENGINE_GTTS = 'local', 'gtts'     # as sound.sound_const (the GUI imports no sound module)
PAGE_KEY = 'gen_tab_speech'     # the inner tab of Settings > General (its title: this string key)


def remote_gui(owner) -> bool:
    """ the GUI is a network client of the core (its config mirror is remote, PRIO 172) """
    try:
        from gui.guiMain.ui_access import mirror_of
        return getattr(mirror_of(owner), 'remote', False) is True
    except Exception:           # noqa: BLE001  no main window / mirror (tests): this computer
        return False


def voice_choices(info, get) -> list:
    """ [(shown text, voice id)]: the system default first, then the program's voices by name """
    out = [(get('vc_default'), '')]
    voices = (info or {}).get('voices') or ()
    for v in sorted(voices, key=lambda v: (str(v.get('name', '')).casefold(), str(v.get('id', '')))):
        name, vid, lang = str(v.get('name', '')), str(v.get('id', '')), str(v.get('lang', '') or '')
        text = f'{name} ({lang})' if lang and lang != name else name
        if any(t == text for t, _i in out):
            text = f'{text} [{vid}]'
        out.append((text, vid))
    return out


def variant_choices(info, get) -> list:
    out = [(get('vc_variant_none'), '')]
    for v in sorted((info or {}).get('variants') or (), key=lambda v: str(v.get('name', '')).casefold()):
        text = str(v.get('name', '')) or str(v.get('id', ''))
        if any(t == text for t, _i in out):
            text = f"{text} [{v.get('id')}]"
        out.append((text, str(v.get('id', ''))))
    return out


def args_of(voice_id, variant_id, rate_text, rate_range=RATE_RANGE):
    """ the arguments of sound.voice_set / voice_test; (None, 'vc_rate') for a tempo that is no number or outside """
    try:
        rate = int(str(rate_text).strip())
    except ValueError:
        return None, 'vc_rate'
    if not rate_range[0] <= rate <= rate_range[1]:
        return None, 'vc_rate'
    return {'voice': voice_id or '', 'variant': variant_id or '', 'rate': rate}, None


def _main_of(owner):
    """ the main window: the settings window's root GUI, or owner itself """
    get = getattr(owner, 'get_root_gui', None)
    return get() if callable(get) else owner


def _sound_state(owner) -> dict:
    from gui.guiMain import sound_access
    return sound_access.state(_main_of(owner))


def open_speech_settings(main):
    """ the side frame's menu "Voice ...": settings window > General > inner tab "Speech output" """
    manager = getattr(main, '_toplevel_manager', None) or getattr(main, 'toplevel_manager', None)
    if manager is None:
        return None
    manager.open_settings_window('all_sett')
    for win in manager.get_settings_windows():
        if hasattr(win, 'show_tab') and win.show_tab('general_settings'):
            page = win.page('general_settings')
            show = getattr(page, 'show_speech', None)
            return show() if callable(show) else page
    return None


class SpeechBlock(ttk.LabelFrame):
    """ the block on its page; owner: what core_link takes (the settings window); get: key -> text """

    def __init__(self, parent, owner, get, head=None):
        ttk.LabelFrame.__init__(self, parent, text=get('sprech'), padding=(10, 4),
                                **({'labelwidget': head} if head is not None else {}))
        self._owner = owner
        self._get = get
        self._closed = False
        self._again = AskAgain()                # sound.voices without answer: asked again (R73)
        self._info = None
        self._voices = [(get('vc_default'), '')]
        self._variants = [(get('vc_variant_none'), '')]
        self._rate_range = RATE_RANGE
        state = _sound_state(owner)
        self._gtts_ok = bool(state.get('gtts_ok'))
        self.columnconfigure(1, weight=1)
        self.bind('<Destroy>', self._on_destroy, add='+')

        self._on_var = tk.BooleanVar(self, value=bool(state.get('speech_on')))
        self._engine_var = tk.StringVar(self, value=state.get('engine') or ENGINE_LOCAL)
        ttk.Checkbutton(self, text=get('gtab_glb_speech'), variable=self._on_var).grid(
            row=0, column=0, columnspan=3, sticky='w', pady=2)
        engines = ttk.Frame(self)
        engines.grid(row=1, column=0, columnspan=3, sticky='w', pady=2)
        ttk.Radiobutton(engines, text=get('gtab_glb_voice_local'), value=ENGINE_LOCAL,
                        variable=self._engine_var).pack(side='left')
        self._gtts_radio = ttk.Radiobutton(engines, text=get('sprech_gtts'), value=ENGINE_GTTS,
                                           variable=self._engine_var,
                                           state='normal' if self._gtts_ok else 'disabled')
        self._gtts_radio.pack(side='left', padx=(12, 0))
        note = get('gtab_glb_voice_google') if self._gtts_ok else \
            f"{get('gtab_glb_voice_google')}\n{get('sprech_gtts_missing')}"
        info_icon(engines, note).pack(side='left', padx=(6, 0))

        prog = ttk.Frame(self)
        prog.grid(row=2, column=0, columnspan=3, sticky='we', pady=(6, 2))
        self._program = ttk.Label(prog, text=get('vc_loading'), wraplength=WRAP, justify='left')
        self._program.pack(side='left')
        info_icon(prog, f"{get('vc_tip')}\n{get('vc_google')}").pack(side='left', padx=(6, 0))

        self._voice_var = tk.StringVar(self, self._voices[0][0])
        self._variant_var = tk.StringVar(self, self._variants[0][0])
        self._rate_var = tk.StringVar(self, str(RATE_DEFAULT))
        ttk.Label(self, text=get('vc_voice') + ':').grid(row=3, column=0, sticky='w', pady=2)
        self._voice_box = ttk.Combobox(self, textvariable=self._voice_var, state='disabled', width=COMBO_W,
                                       values=[t for t, _i in self._voices])
        self._voice_box.grid(row=3, column=1, columnspan=2, sticky='w', pady=2, padx=(6, 0))
        ttk.Label(self, text=get('vc_variant') + ':').grid(row=4, column=0, sticky='w', pady=2)
        self._variant_box = ttk.Combobox(self, textvariable=self._variant_var, state='disabled', width=COMBO_W,
                                         values=[t for t, _i in self._variants])
        self._variant_box.grid(row=4, column=1, columnspan=2, sticky='w', pady=2, padx=(6, 0))
        ttk.Label(self, text=get('vc_rate') + ':').grid(row=5, column=0, sticky='w', pady=2)
        row = ttk.Frame(self)
        row.grid(row=5, column=1, columnspan=2, sticky='w', pady=2, padx=(6, 0))
        self._rate_box = ttk.Spinbox(row, textvariable=self._rate_var, from_=RATE_RANGE[0], to=RATE_RANGE[1],
                                     increment=10, width=6, state='disabled')
        self._rate_box.pack(side='left')
        self._test_btn = ttk.Button(row, text=get('vc_test'), command=self._test, state='disabled')
        self._test_btn.pack(side='left', padx=(12, 0))
        self._factory_btn = ttk.Button(row, text=get('vc_factory'), command=self._factory, state='disabled')
        self._factory_btn.pack(side='left', padx=(6, 0))
        self._status = ttk.Label(self, text='', wraplength=WRAP, justify='left')
        self._status.grid(row=6, column=0, columnspan=3, sticky='w', pady=(2, 0))
        self._start = self.changes_base()
        self._ask()

    # ------------------------------------------------------------------ core
    def _ask(self):
        """ sound.voices is slow (one program call): asked with query_then, its answer comes with job_done (R82
            integration: query_async gave only the job id). No answer is 'unknown': asked again with a growing
            wait (NETMAP-LEER R73, gui/guiMain/ask_again) until a real answer comes """
        if not core_link.query_then(self._owner, 'sound.voices', self._got):
            self._no_answer('')

    def _no_answer(self, error):
        self._show(self._program, 'vc_no_answer')
        if error:
            self._status.configure(text=str(error))
        after_again(self, self._again, self._ask)

    def _got(self, ok, error, value):
        if self._closed:
            return
        if not ok or not isinstance(value, dict):
            self._no_answer(error)
            return
        self._again.answered()
        self._info = value
        rng = value.get('rate_range')
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            self._rate_range = (int(rng[0]), int(rng[1]))
            self._rate_box.configure(from_=self._rate_range[0], to=self._rate_range[1])
        self._voices = voice_choices(value, self._get)
        self._variants = variant_choices(value, self._get)
        self._select(value.get('voice', ''), value.get('variant', ''), value.get('rate', RATE_DEFAULT))
        self._start = self.changes_base()
        if not value.get('program'):
            self._show(self._program, 'vc_none')
            return
        self._program.configure(text=self._get('vc_program').format(prog=value['program']))
        self._voice_box.configure(values=[t for t, _i in self._voices], state='readonly')
        self._variant_box.configure(values=[t for t, _i in self._variants],
                                    state='readonly' if len(self._variants) > 1 else 'disabled')
        self._rate_box.configure(state='normal')
        for btn in (self._test_btn, self._factory_btn):
            btn.configure(state='normal')

    def _select(self, voice, variant, rate):
        self._voice_var.set(next((t for t, i in self._voices if i == voice), self._voices[0][0]))
        self._variant_var.set(next((t for t, i in self._variants if i == variant), self._variants[0][0]))
        self._rate_var.set(str(rate))

    def _ids(self):
        voice = next((i for t, i in self._voices if t == self._voice_var.get()), '')
        variant = next((i for t, i in self._variants if t == self._variant_var.get()), '')
        return voice, variant

    def _args(self):
        args, error = args_of(*self._ids(), self._rate_var.get(), self._rate_range)
        if error:
            self._status.configure(text=self._get('vc_failed').format(
                err=f"{self._get('vc_rate')} {self._rate_range[0]}–{self._rate_range[1]}"))
        return args

    def _test(self):
        args = self._args()
        if args is not None:
            # a remote GUI: the sample sounds at the core's computer, not here (sound.voice_test is the core's)
            self._status.configure(text=self._get('vc_test_core') if remote_gui(self._owner) else '')
            self._send('sound.voice_test', args)

    def _factory(self):
        self._select('', '', RATE_DEFAULT)
        self._status.configure(text='')

    def _send(self, name, args, then=None):
        def done(ok, error, result=None):
            if self._closed:
                return
            if not ok:
                self._status.configure(text=self._get('vc_failed').format(err=error or self._get('vc_no_answer')))
            elif then is not None:
                then(result)
        job, why = core_link.call_result(self._owner, name, done, **args)
        if not job:
            self._status.configure(text=self._get('vc_failed').format(err=why or self._get('vc_no_answer')))
        return bool(job)

    # ------------------------------------------------------------------ the settings window
    def changes_base(self) -> dict:
        """ the values shown: speech_on, engine, and (when the list came) voice, variant, rate text """
        voice, variant = self._ids()
        return {'speech_on': bool(self._on_var.get()), 'engine': self._engine_var.get(), 'voice': voice,
                'variant': variant, 'rate': str(self._rate_var.get()).strip()}

    def has_changes(self) -> bool:
        return self.changes_base() != self._start

    def errors(self) -> list:
        """ the settings window's errors (field, key, args): a tempo that is no number or outside the range """
        if self._info is None or self.changes_base()['rate'] == self._start['rate']:
            return []
        _args, error = args_of('', '', self._rate_var.get(), self._rate_range)
        return [('sprech_rate', 'cfg_err_number', (self._get('vc_rate'), *self._rate_range))] if error else []

    def save(self) -> bool:
        """ sends what changed: sound.set (on/off, engine; the Google voice asks first) and sound.voice_set """
        now, sent = self.changes_base(), False
        flags = {k: now[k] for k in ('speech_on', 'engine') if now[k] != self._start[k]}
        if flags.get('engine') == ENGINE_GTTS and not messagebox.askyesno(
                self._get('sprech_gtts'), self._get('sprech_gtts_hint'), default='no', parent=self):
            self._engine_var.set(self._start['engine'])
            flags.pop('engine')
        if flags:
            from gui.guiMain import sound_access
            sent = sound_access.set_flags(_main_of(self._owner), self._took, **flags) or sent
        voice_keys = ('voice', 'variant', 'rate')
        if self._info is not None and any(now[k] != self._start[k] for k in voice_keys):
            args = self._args()
            if args is not None:
                sent = self._send('sound.voice_set', args) or sent
        self._start = self.changes_base()
        return sent

    def _took(self, state, error):
        """ answer of sound.set: the quick switches of the main window follow the state in force """
        if self._closed:
            return
        if state is None:
            self._status.configure(text=self._get('vc_failed').format(err=error))
            return
        main = _main_of(self._owner)
        for var, value in (('setting_sprech', state['speech_on']), ('setting_sprech_gtts',
                                                                    state['engine'] == ENGINE_GTTS)):
            target = getattr(main, var, None)
            if target is not None:
                try:
                    target.set(value)
                except tk.TclError:
                    pass

    # ------------------------------------------------------------------ helpers
    def _show(self, label, key):
        try:
            label.configure(text=self._get(key))
        except tk.TclError:
            pass

    def _on_destroy(self, event):
        if event.widget is self:
            self._closed = True
