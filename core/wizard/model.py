"""
Wizard framework, Tk-free model (DEV-Wizard S0, plan planung/WIZARD/PLAN_WIZARD.md §4).

A wizard is a description: steps with fields, checks and optional probes, a plan (the preview:
what will change) and an apply function. A WizardRun walks through it:

* next() checks the current step (required fields, field checks, step check) and moves on,
  steps whose visible(state) is False are skipped;
* back() keeps every input; cancel() drops everything;
* nothing is written before finish(): finish() checks all visible steps again, then calls
  wizard.apply(state, ctx) once. A cancelled run can not be finished.

Radio rule (§4.4): a field with sends=True is something that makes PoPT transmit (beacon on,
IGate IS->RF, forward connect ...). Its value is always False until the user ticks it, whatever
the default says, and the preview lists it in its own block. A tick belongs to the values it was
given for: when any other value changes afterwards (back, change, forward), every tick is dropped
and the user ticks again in the preview (hunt 22.12.: a tick for a modem port stayed on after the
port kind was changed to a serial TNC).

The state is a plain dict of the field values (str, bool, list), like the "form" of the port
settings model. Displays (Tk, console, later web) only read the description and call the run.
No Tk, no GUI import, no config write in here.
"""
from __future__ import annotations

# Field kinds; a display maps them to widgets/prompts. Unknown kinds are shown as 'text'.
KIND_TEXT = 'text'
KIND_CALL = 'call'
KIND_LOCATOR = 'locator'
KIND_INT = 'int'
KIND_CHOICE = 'choice'      # one of choices(state): [Choice]
KIND_BOOL = 'bool'
KIND_LIST = 'list'          # several of choices(state)
KIND_PASSWORD = 'password'
KIND_INFO = 'info'          # text only, no value
KIND_MEMO = 'memo'          # text over several lines (e.g. a beacon text)
KIND_FILE = 'file'          # path of a file to read; the display adds a 'choose file' button (dialog stays there)
KINDS = (KIND_TEXT, KIND_CALL, KIND_LOCATOR, KIND_INT, KIND_CHOICE, KIND_BOOL, KIND_LIST,
         KIND_PASSWORD, KIND_INFO, KIND_MEMO, KIND_FILE)

# Probe results
PROBE_OK = 'ok'
PROBE_WARN = 'warn'
PROBE_FAIL = 'fail'

# Error key for an empty required field (string table, cfg/string_tab_wizard.py)
ERR_REQUIRED = 'wz_err_required'


def _value(fnc_or_value, state):
    return fnc_or_value(state) if callable(fnc_or_value) else fnc_or_value


class Choice:
    """ One entry of a choice/list field. icon: image name for displays that show pictures. """
    __slots__ = ('value', 'label_key', 'help_key', 'icon')

    def __init__(self, value, label_key: str, help_key: str = '', icon: str = ''):
        self.value = value
        self.label_key = label_key
        self.help_key = help_key
        self.icon = icon


class Field:
    """
    key:      key in the state dict
    kind:     one of KINDS
    default:  value or fnc(state) -> value, used when the key is not yet in the state
    choices:  [Choice] or fnc(state) -> [Choice] (choice/list)
    check:    fnc(value, state) -> None or (error key, args tuple)
    visible:  fnc(state) -> bool (default: always)
    sends:    True = switches on something that transmits (radio rule)
    secret:   True = never shown in the preview or logged
    max_len:  text/memo: the display shows a counter 'n/max_len' (the check stays with check=)
    count:    fnc(value, state) -> int for that counter (default: UTF-8 bytes of the value)
    info_args: info fields: fnc(state) -> tuple for the {} in the text
    """

    def __init__(self, key: str, kind: str = KIND_TEXT, label_key: str = '', help_key: str = '',
                 default=None, choices=None, required: bool = False, check=None, visible=None,
                 sends: bool = False, secret: bool = False, icon: str = '', width: int = 0,
                 gui_only: bool = False, max_len: int = 0, count=None, info_args=None):
        """ text + choices: free input with suggestions (editable list in Tk).
        gui_only: the console display leaves the field out (e.g. the theme). """
        if kind not in KINDS:
            kind = KIND_TEXT
        self.key = key
        self.kind = kind
        self.label_key = label_key
        self.help_key = help_key
        self.default = default
        self.choices = choices
        self.required = required
        self.check = check
        self.visible = visible
        self.sends = sends
        self.secret = secret or kind == KIND_PASSWORD
        self.icon = icon
        self.width = width
        self.gui_only = gui_only
        self.max_len = max_len
        self.count = count
        self.info_args = info_args

    def is_visible(self, state: dict) -> bool:
        return True if self.visible is None else bool(self.visible(state))

    def text_args(self, state: dict) -> tuple:
        """ Arguments of an info text (empty when there are none or they fail). """
        if self.info_args is None:
            return ()
        try:
            return tuple(self.info_args(state) or ())
        except Exception:
            return ()

    def length(self, value, state: dict) -> int:
        """ Size for the max_len counter. """
        if self.count is not None:
            try:
                return int(self.count(value, state))
            except Exception:
                pass
        return len(str(value or '').encode('UTF-8', 'ignore'))

    def get_choices(self, state: dict) -> list:
        return list(_value(self.choices, state) or [])

    def initial(self, state: dict):
        if self.sends:
            return False    # radio rule: never on by default
        value = _value(self.default, state)
        if value is not None:
            return value
        if self.kind == KIND_BOOL:
            return False
        if self.kind == KIND_LIST:
            return []
        if self.kind == KIND_CHOICE:
            choices = self.get_choices(state)
            return choices[0].value if choices else ''
        return ''


class Probe:
    """ A local check without radio (port free, device present ...). run(state) -> ProbeResult.
    sends=True: the probe may key a transmitter (KISS init) -> displays must ask first.
    online=True: the probe goes to the internet (e.g. an APRS-IS server) -> displays never start it by
    themselves and ask first. """

    def __init__(self, probe_id: str, label_key: str, run, sends: bool = False, needs_ok: bool = False,
                 online: bool = False):
        self.id = probe_id
        self.label_key = label_key
        self.run = run
        self.sends = sends
        self.needs_ok = needs_ok   # True: 'fail' blocks next() unless the user overrides
        self.online = online

    @property
    def asks_first(self) -> bool:
        """ True: only on the user's click, after a question (transmits or goes to the internet). """
        return bool(self.sends or self.online)


class ProbeResult:
    __slots__ = ('status', 'text_key', 'args')

    def __init__(self, status: str, text_key: str = '', args: tuple = ()):
        self.status = status
        self.text_key = text_key
        self.args = tuple(args)

    def __repr__(self):
        return f'ProbeResult({self.status!r}, {self.text_key!r}, {self.args!r})'


class Step:
    """
    fields:  [Field]
    check:   fnc(state) -> [(field key or '', error key, args)] (checks over several fields)
    visible: fnc(state) -> bool
    image:   picture name shown big on the step (Tk display), icon: small picture in the step list
    """

    def __init__(self, step_id: str, title_key: str, fields=(), help_key: str = '', check=None,
                 visible=None, probes=(), icon: str = '', image: str = '', kind: str = ''):
        self.id = step_id
        self.title_key = title_key
        self.fields = list(fields)
        self.help_key = help_key
        self.check = check
        self.visible = visible
        self.probes = list(probes)
        self.icon = icon
        self.image = image
        self.kind = kind    # '' normal, 'preview', 'done' (filled by the run)

    def is_visible(self, state: dict) -> bool:
        return True if self.visible is None else bool(self.visible(state))


class Change:
    """ One line of the preview. old/new are display strings; secret values are masked. """
    __slots__ = ('area', 'text_key', 'args', 'old', 'new', 'sends', 'secret')

    def __init__(self, area: str, text_key: str, new='', old='', args: tuple = (), sends: bool = False,
                 secret: bool = False):
        self.area = area
        self.text_key = text_key
        self.args = tuple(args)
        self.old = old
        self.new = new
        self.sends = sends
        self.secret = secret

    def shown_new(self) -> str:
        return '••••' if self.secret and self.new else str(self.new)

    def shown_old(self) -> str:
        return '••••' if self.secret and self.old else str(self.old)


class Wizard:
    """
    plan:  fnc(state) -> [Change]          (preview, pure)
    apply: fnc(state, ctx) -> [ApplyResult] (the only place that writes)
    notes: fnc(state) -> [Note]            (preview hints, e.g. 'the TNC gets KISS init at start')
    report: fnc(state) -> str               (optional long plain text behind a 'show report' button in the
                                             preview, e.g. the line by line report of an import)
    checklist: fnc(state, results) -> [(heading, [item text])]  (optional: what the user still has to do by
                                             hand, shown on the done page to tick off and to save as text)
    """

    def __init__(self, wizard_id: str, title_key: str, steps, plan, apply, help_key: str = '',
                 icon: str = '', needs_core: bool = False, console: bool = True, notes=None, report=None,
                 checklist=None):
        self.id = wizard_id
        self.title_key = title_key
        self.steps = list(steps)
        self.plan = plan
        self.apply = apply
        self.help_key = help_key
        self.icon = icon
        self.needs_core = needs_core
        self.console = console
        self.notes = notes
        self.report = report
        self.checklist = checklist
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError(f'wizard {wizard_id}: step ids not unique')
        keys = [f.key for s in self.steps for f in s.fields if f.kind != KIND_INFO]
        if len(keys) != len(set(keys)):
            raise ValueError(f'wizard {wizard_id}: field keys not unique')

    def fields(self):
        for step in self.steps:
            for field in step.fields:
                yield field


class Note:
    """ A hint in the preview. icon: 'info' or 'warn'. radio=True: it is about transmitting
    (shown in the radio block, so the preview never claims 'nothing transmits' next to it). """
    __slots__ = ('icon', 'text_key', 'args', 'radio')

    def __init__(self, text_key: str, args: tuple = (), icon: str = 'info', radio: bool = False):
        self.text_key = text_key
        self.args = tuple(args)
        self.icon = icon
        self.radio = radio


class ApplyResult:
    """ poll: optional fnc() -> None (still running) or (ok, text key, args), e.g. 'port runs';
    displays ask it now and then and show the answer under the result. """
    __slots__ = ('ok', 'text_key', 'args', 'poll')

    def __init__(self, ok: bool, text_key: str, args: tuple = (), poll=None):
        self.ok = bool(ok)
        self.text_key = text_key
        self.args = tuple(args)
        self.poll = poll

    def __repr__(self):
        return f'ApplyResult({self.ok!r}, {self.text_key!r}, {self.args!r})'


class PendingResult(ApplyResult):
    """ The save runs elsewhere (the core, S2 core/wizard/remote.py): poll() -> None while it runs, then the list
    of ApplyResults that takes the place of this one (displays show them instead). """
    __slots__ = ()

    def __init__(self, text_key: str, poll):
        super().__init__(True, text_key, (), poll)


# Pseudo steps the run adds after the wizard's own steps
STEP_PREVIEW = '_preview'
STEP_DONE = '_done'


class WizardRun:
    """ One pass through a wizard. Displays call next()/back()/cancel()/finish() and read
    current_step(), errors, plan(). """

    def __init__(self, wizard: Wizard, state: dict = None, ctx=None):
        self.wizard = wizard
        self.ctx = ctx
        self.state = {}
        self.errors = {}          # field key ('' = step) -> (error key, args)
        self.probe_results = {}   # probe id -> ProbeResult
        self.probe_override = set()
        self.results = []         # [ApplyResult] after finish()
        self.cancelled = False
        self.finished = False
        self._preview = Step(STEP_PREVIEW, 'wz_step_preview', icon='preview', kind='preview')
        self._done = Step(STEP_DONE, 'wz_step_done', icon='done', kind='done')
        self._index = 0
        self._auto = {}           # key -> value a callable default gave (recomputed until the user types)
        self._gen = 0             # counts set(): a probe answer for older values is dropped
        for field in wizard.fields():
            if field.kind != KIND_INFO and field.key not in self.state:
                self.state[field.key] = field.initial(self.state)
                if callable(field.default) and not field.sends:
                    self._auto[field.key] = self.state[field.key]
        for key, value in (state or {}).items():
            self.set(key, value)
        self._index = self._first_visible(0, 1)

    # ------------------------------------------------------------ steps
    def all_steps(self) -> list:
        return self.wizard.steps + [self._preview, self._done]

    def visible_steps(self) -> list:
        return [s for s in self.wizard.steps if s.is_visible(self.state)] + [self._preview, self._done]

    def current_step(self) -> Step:
        return self.all_steps()[self._index]

    def position(self):
        """ (number of the current step, number of visible steps), both counted from 1 """
        steps = self.visible_steps()
        cur = self.current_step()
        return (steps.index(cur) + 1 if cur in steps else 1), len(steps)

    def _first_visible(self, start: int, direction: int) -> int:
        steps = self.all_steps()
        i = start
        while 0 <= i < len(steps):
            if steps[i].kind or steps[i].is_visible(self.state):
                return i
            i += direction
        return max(0, min(start, len(steps) - 1))

    def is_preview(self) -> bool:
        return self.current_step() is self._preview

    def is_done(self) -> bool:
        return self.current_step() is self._done

    def can_back(self) -> bool:
        return not self.finished and not self.cancelled and self._index > 0

    def can_next(self) -> bool:
        return not self.finished and not self.cancelled and self.current_step().kind == ''

    def can_finish(self) -> bool:
        return not self.finished and not self.cancelled and self.is_preview()

    # ------------------------------------------------------------ values
    def get(self, key: str, default=None):
        return self.state.get(key, default)

    def set(self, key: str, value):
        """ Sets a field value. A sends-field only takes True through set_sends() (explicit). """
        field = self._field(key)
        if field is not None and field.sends:
            value = False if not value else self.state.get(key, False)
        elif self.state.get(key) != value:
            self._drop_sends()        # radio rule: a tick was given for the old values
        self.state[key] = value
        self.errors.pop(key, None)
        self._auto.pop(key, None)
        self._gen += 1
        self.probe_results = {}       # values changed: old probe answers no longer apply
        self.probe_override = set()

    def _refresh_defaults(self):
        """ Callable defaults follow earlier answers (e.g. the port name follows the port kind)
        as long as the user did not type an own value. Runs when a step is entered. """
        for field in self.current_step().fields:
            if field.key in self._auto and self.state.get(field.key) == self._auto[field.key]:
                value = field.initial(self.state)
                self.state[field.key] = value
                self._auto[field.key] = value

    def _drop_sends(self):
        for field in self.wizard.fields():
            if field.sends and self.state.get(field.key):
                self.state[field.key] = False

    def set_sends(self, key: str, on: bool):
        """ The user ticked a 'transmit' switch (preview block 'radio'). """
        field = self._field(key)
        if field is None or not field.sends:
            raise KeyError(f'{key} is not a sends-field')
        self.state[key] = bool(on)

    def _field(self, key: str):
        for field in self.wizard.fields():
            if field.key == key:
                return field
        return None

    def sends_fields(self) -> list:
        """ Visible sends-fields of all visible steps (the radio block of the preview). """
        return [f for s in self.wizard.steps if s.is_visible(self.state)
                for f in s.fields if f.sends and f.is_visible(self.state)]

    # ------------------------------------------------------------ checks
    def check_step(self, step: Step) -> dict:
        errors = {}
        if step.kind or not step.is_visible(self.state):
            return errors
        for field in step.fields:
            if field.kind == KIND_INFO or not field.is_visible(self.state):
                continue
            value = self.state.get(field.key)
            empty = value is None or value == '' or value == [] or (
                isinstance(value, str) and not value.strip())
            if field.required and empty:
                errors[field.key] = (ERR_REQUIRED, ())
                continue
            if field.check is not None and not empty:
                res = field.check(value, self.state)
                if res:
                    errors[field.key] = (res[0], tuple(res[1]) if len(res) > 1 else ())
        if step.check is not None and not errors:
            for key, err_key, args in step.check(self.state) or ():
                errors.setdefault(key or '', (err_key, tuple(args)))
        for probe in step.probes:
            res = self.probe_results.get(probe.id)
            if probe.needs_ok and res is not None and res.status == PROBE_FAIL \
                    and probe.id not in self.probe_override:
                errors.setdefault('', (res.text_key or 'wz_err_probe', res.args))
        return errors

    def run_probe(self, probe: Probe) -> ProbeResult:
        """ Runs one probe (blocking; displays call it in a thread). Errors become 'fail'.
        The answer is kept only if no value changed meanwhile (a slow probe of old values must not
        overwrite a newer answer). """
        gen = self._gen
        try:
            res = probe.run(self.state)
        except Exception as ex:   # a probe must never break the wizard
            res = ProbeResult(PROBE_FAIL, 'wz_probe_error', (repr(ex),))
        if not isinstance(res, ProbeResult):
            res = ProbeResult(PROBE_FAIL, 'wz_probe_error', (repr(res),))
        if gen == self._gen:
            self.probe_results[probe.id] = res
        return res

    def override_probe(self, probe_id: str):
        """ 'Save anyway': a failed probe no longer blocks (device may come later). """
        self.probe_override.add(probe_id)

    # ------------------------------------------------------------ navigation
    def next(self) -> bool:
        """ Checks the current step; on success moves to the next visible step. """
        if not self.can_next():
            return False
        step = self.current_step()
        self.errors = self.check_step(step)
        if self.errors:
            return False
        self._index = self._first_visible(self._index + 1, 1)
        self._refresh_defaults()
        return True

    def back(self) -> bool:
        if not self.can_back():
            return False
        self.errors = {}
        self._index = self._first_visible(self._index - 1, -1)
        return True

    def goto(self, step_id: str) -> bool:
        """ Jump back to an earlier visible step (step list in the display). Never forward. """
        steps = self.all_steps()
        for i, step in enumerate(steps):
            if step.id == step_id and i < self._index and (step.kind or step.is_visible(self.state)):
                self.errors = {}
                self._index = i
                return True
        return False

    def cancel(self):
        """ Drops the run. Nothing was written, nothing will be. """
        if not self.finished:
            self.cancelled = True

    # ------------------------------------------------------------ preview / finish
    def plan(self) -> list:
        changes = list(self.wizard.plan(self.state) or [])
        return changes

    def notes(self) -> list:
        return list(self.wizard.notes(self.state) or []) if self.wizard.notes is not None else []

    def report(self) -> str:
        """ Long text of the preview ('' = no report button). """
        if self.wizard.report is None:
            return ''
        return str(self.wizard.report(self.state) or '')

    def checklist(self) -> list:
        """ Done page: [(heading, [item])] still to do by hand; only after finish(). """
        if self.wizard.checklist is None or not self.finished:
            return []
        return [(str(head), [str(i) for i in items]) for head, items in
                (self.wizard.checklist(self.state, self.results) or []) if items]

    def checklist_text(self) -> str:
        """ The checklist as plain text with boxes, for saving. """
        lines = []
        for head, items in self.checklist():
            lines.append(head)
            lines += [f'  [ ] {item}' for item in items]
            lines.append('')
        return '\n'.join(lines)

    def check_all(self) -> dict:
        """ All visible steps; first error per field. Returns {step id: errors}. """
        ret = {}
        for step in self.wizard.steps:
            errs = self.check_step(step)
            if errs:
                ret[step.id] = errs
        return ret

    def finish(self) -> bool:
        """ Writes (wizard.apply) after a last check. False: nothing written, see errors/results. """
        if not self.can_finish():
            return False
        bad = self.check_all()
        if bad:
            step_id = next(iter(bad))
            self.goto(step_id)
            self.errors = bad[step_id]
            return False
        try:
            results = list(self.wizard.apply(self.state, self.ctx) or [])
        except Exception as ex:
            results = [ApplyResult(False, 'wz_apply_error', (repr(ex),))]
        self.results = results
        self.finished = True
        self._index = len(self.all_steps()) - 1
        return all(r.ok for r in results)
