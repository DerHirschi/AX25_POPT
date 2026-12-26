"""
The attachment line of the window 'New mail' (gui/bbs_gui/guiBBS_newMSG.py): PRIO 88 stage 5, KOORDINATION>GUI-200 /
GUI-202, sketch DEV-GUI/berichte/SKIZZE_GUI200_ANHAENGE.md (approved GUI-205).

Files of the PoPT computer go as 7PLUS mails over the facade of DEV-BBS (bbs/bbs_ui_port.py, R69 BBS-160):
    bbs.compose_cfg     attach_on, attach_types (['P'], ['P', 'B'] when the sysop allows bulletin files)
    bbs.attach_plan     the estimate for the chosen sizes: parts, too_big, minutes_1200, bytes (the 7PLUS formula
                        stays in the core; with several files or ZIP an upper bound)
    bbs.attach_send     slow command: the files as one 7PLUS sending, one mail per part (decision GUI-205 (2): the
                        text mail and the attachment go apart, the subject of the mail is the prefix of the parts)

Local only (the paths are on the PoPT computer): over a network the button is off with the reason. Tk-free, the
standard library only, Python >= 3.8.
"""
import os

from gui.msgcenter.attach_model import fmt_size

PLAN = 'bbs.attach_plan'
SEND = 'bbs.attach_send'
MAX_FILES = 32              # bbs_attach.MAX_FILES: the facade refuses more paths in one sending
PATH_MAX = 4096             # bbs_ui_port.PATH_MAX
PREFIX_MAX = 30             # bbs_attach.PREFIX_MAX: the core cuts there too
NAMES_SHOWN = 3             # names in the line, the rest as '+n'
NAME_SHOWN_MAX = 28

# states of the line
EMPTY, ASKING, OK, BAD, OFF = 'empty', 'asking', 'ok', 'bad', 'off'
# reasons the button is off
OFF_BBS, OFF_REMOTE = 'mc_att_off', 'mc_att_remote'
TOO_MANY = 'bbs_7p_too_many'
NO_FILE = 'bbs_7p_no_file'
TOO_BIG = 'bbs_7p_too_big'
BL_TOO_BIG = 'bbs_7p_bl_too_big'
BL_OFF = 'mc_att_bl_off'
PARTIAL = 'bbs_7p_partial'
FAILED = 'bbs_7p_failed'


def button_off(compose_cfg, local: bool) -> str:
    """ '' if files can be attached, else the text key of the reason (the button's tooltip) """
    if not local:
        return OFF_REMOTE
    if not isinstance(compose_cfg, dict) or compose_cfg.get('attach_on') is not True:
        return OFF_BBS
    return ''


def types_of(compose_cfg) -> tuple:
    """ the message types that may carry files (the facade's attach_types; PN only if it says nothing) """
    types = compose_cfg.get('attach_types') if isinstance(compose_cfg, dict) else None
    if not isinstance(types, (list, tuple)):
        return ('P',)
    return tuple(t for t in types if t in ('P', 'B'))


class AttachChoice:
    """ the chosen files: paths with their sizes, in the order chosen, each once """

    def __init__(self, size_of=os.path.getsize):
        self._size_of = size_of
        self.paths = []
        self.sizes = []

    def __bool__(self):
        return bool(self.paths)

    def add(self, paths) -> str:
        """ the files of the dialog; '' or the text key of what was refused (the rest is taken) """
        refused = ''
        for path in paths or ():
            path = str(path)
            if path in self.paths:
                continue
            if len(self.paths) >= MAX_FILES:
                return TOO_MANY
            try:
                size = int(self._size_of(path))
            except OSError:
                refused = NO_FILE
                continue
            if not 0 < len(path) <= PATH_MAX:
                refused = NO_FILE
                continue
            self.paths.append(path)
            self.sizes.append(size)
        return refused

    def clear(self):
        self.paths, self.sizes = [], []

    def names(self) -> list:
        return [os.path.basename(p) or p for p in self.paths]

    def total(self) -> int:
        return sum(self.sizes)


def names_text(names: list) -> str:
    """ 'a.jpg, b.txt, c.log +2', long names cut """
    shown = [n if len(n) <= NAME_SHOWN_MAX else n[:NAME_SHOWN_MAX - 1] + '…' for n in names[:NAMES_SHOWN]]
    rest = len(names) - len(shown)
    return ', '.join(shown) + (f' +{rest}' if rest > 0 else '')


def line(choice: AttachChoice, plan, typ: str, types: tuple, use_zip: bool, tr) -> tuple:
    """ (state, text, tip) of the line. plan: the answer of bbs.attach_plan for the current choice, None while
        it is asked, a str (text key) when refused. tr: the window's text lookup """
    if not choice:
        return EMPTY, '', ''
    head = f"{names_text(choice.names())} – {tr('mc_att_files').format(len(choice.paths))}, " \
           f"{fmt_size(choice.total())}"
    if typ not in types:
        return OFF, f"{head} – {tr(BL_OFF if typ == 'B' else 'bbs_7p_bulletin')}", ''
    if isinstance(plan, str):
        return BAD, f'{head} – {tr(plan)}', ''
    if not isinstance(plan, dict):
        return ASKING, f"{head} – {tr('mc_att_asking')}", ''
    if plan.get('too_big'):
        return BAD, f"{head} – {tr(BL_TOO_BIG if typ == 'B' else TOO_BIG)}", ''
    parts = int(plan.get('parts') or 0)
    upper = use_zip or len(choice.paths) > 1        # a ZIP's packed size is known only at sending
    count = tr('mc_att_parts_max' if upper else 'mc_att_parts').format(parts)
    return OK, f'{head} → {count}', tr('mc_att_tip').format(int(plan.get('minutes_1200') or 0))


def plan_args(choice: AttachChoice, typ: str, use_zip: bool) -> dict:
    return {'sizes': list(choice.sizes), 'zip': bool(use_zip), 'typ': typ}


def send_args(msg: dict, choice: AttachChoice, use_zip: bool, home_bbs: str) -> dict:
    """ bbs.attach_send for the mail just sent (msg: the window's bbs.msg_save message). A bulletin: to_call the
        topic, to_bbs the distributor - as the mail's receiver and recipient BBS """
    return {'from_call': str(msg.get('sender', '')), 'to_call': str(msg.get('receiver', '')),
            'to_bbs': str(msg.get('recipient_bbs', '')), 'paths': list(choice.paths), 'zip': bool(use_zip),
            'prefix': ' '.join(str(msg.get('subject', '')).split())[:PREFIX_MAX],
            'home_bbs': str(home_bbs or ''), 'typ': str(msg.get('message_type', 'P'))}


def result_key(error: str) -> tuple:
    """ (text key, detail) of a refused bbs.attach_send: 'bbs_7p_partial: <MIDs>' gives (PARTIAL, '<MIDs>'); an
        error that is no bbs_7p_* key (no core, a refused job) is FAILED with the error as detail """
    error = str(error or '')
    key, _sep, detail = error.partition(':')
    key = key.strip()
    if key.startswith('bbs_7p_') and key.replace('_', '').isalnum():
        return key, detail.strip()
    return FAILED, error


class PlanAsk:
    """ one bbs.attach_plan for the current choice: a later choice makes an earlier answer stale (dropped) """

    def __init__(self, ask):
        self._ask = ask             # ask(query, done, /, **args) -> ticket (attach_model._ask of the window)
        self._gen = 0
        self.plan = None

    def ask(self, args: dict, on_plan):
        self._gen += 1
        gen, self.plan = self._gen, None

        def done(ok, error, value):
            if gen != self._gen:
                return              # the choice changed meanwhile
            self.plan = dict(value) if ok and hasattr(value, 'get') else FAILED
            on_plan()
        if not self._ask(PLAN, done, **args):
            self.plan = FAILED
            on_plan()

    def drop(self):
        self._gen += 1
        self.plan = None
