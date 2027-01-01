"""
PRIO 86 (user N150): the message center - one window with a folder tree on the left, the list on the right at
the top and the preview below it; a toolbar with the actions of the chosen folder, a search line, a status line.
It replaces the old MSG center with its two levels of tabs (F1, F6).

Data: over the core facade DEV-BBS' slow queries (port_model.PortRead, R55 KOORDINATION>GUI-174), asked from the
Tk thread, the answer comes with job_done.result; a failed read shows its reason in the window. Without that module
(no client) the window stays empty with the hint 'no answer from the core' (R62b: no import of the BBS here); the
old helper thread path of a HoldRunner stays as the seam FALLBACK of the tests (R65 B2).
Writing (delete, hold, star, archive ...) comes with the write
facade of DEV-BBS; until it is there those buttons stay grey and say so in their tooltip.
Composing stays in the compose window BBS_newMSG: reply, forward, drafts and templates open it filled in, with
the trimmed quote and the signature (gui/msgcenter/compose_model).
No window scroll: tree, list and preview scroll in themselves (user rule 1280x720).
"""
import time
import tkinter as tk
from tkinter import ttk

import cfg.pms_compose_cfg as pcc            # pure (IMPORT_PURE, R62)
from cfg.constant import DEF_TEXTSIZE
from cfg.schema.gui import MSGC_TEXT_SIZE_RANGE
from cfg.popt_config import POPT_CFG
from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import HoldRunner, POLL_MS, reason_help, reason_text
from gui.aprs.guiAPRS_SMS.route_schema import RouteSchema
from gui.bbs_gui.bbs_MSGcenter_gui.msg_charset import decode_body, is_auto, mail_charset, writable
from gui.gui_classes.guiCL_popup import popup_menu
from gui.gui_classes.guiCL_row_menu import RowMenu, mouse_buttons
from gui.gui_classes.guiCL_tooltip import CellTip, Tooltip
from gui.guiMain.ui_access import core_call, core_call_then, core_query_then, has_query, mirror_of, remote
from gui.guiToplevelBase import PoPTToplevel
from gui.msgcenter import compose_model as cm
from gui.msgcenter import data_model as dm
from gui.msgcenter import port_model as pm
from gui.msgcenter import folder_model as fm
from gui.msgcenter import route_model as rm
from gui.msgcenter import way_model as wy
from gui.msgcenter import write_model as wm
from gui.settings.port_settings.common import text_colors
from gui import fonts
from gui.gui_classes.guiCL_wrap import follow_wrap
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

WIN_SIZE = (1220, 660)          # fits 1280x720 with the window frame (user rule: no window scroll)
TREE_WIDTH = 230
TREE_MAX = 340                  # the tree grows with its longest folder name up to this (then the user drags)
# px beside the text in a tree row (B12: 14 cut 3 px in classic - its open/close sign is wider)
TREE_PAD = 18
MIN_W, MIN_H = 1040, 500       # minimum size of the window
SEARCH_W = 16                   # chars of the search field at the minimum size, it grows with the window
QUICK_W = 14                    # chars of the quick filter
ROUTE_H = 64                    # E8: the way of the mail under its head (APRS route drawing)
SEARCH_WINDOWS = 20            # word search: at most so many windows by itself, then the 'more' button
AUTO_MORE_AT = 0.9              # GUI-168: the lower end of the list's view from here on loads the next page
REFRESH_MS = 5000               # tree counts and status line; the facade caches its counts 5 s
# KOORDINATION>GUI-163 (user): an unread mail selected alone this long is marked read, as in Thunderbird.
# Seconds; 0 = at once, READ_NEVER = never. GUI config area (gui_main_parm), no core command.
READ_DELAY_KEY = 'guiMsgC_parm_read_delay'
TEXT_SIZE_KEY = 'guiMsgC_parm_text_size'     # gap audit r53: font size of the mail text (A- / A+)
READ_NEVER = -1.0
READ_DELAY_DEF = 1.5
READ_DELAYS = (READ_NEVER, 0.0, 1.0, READ_DELAY_DEF, 2.0, 3.0, 5.0)
READ_FOLDERS = ('pms_in', 'pms_bl')


def read_delay_cfg() -> float:
    """ the stored delay (seconds), READ_NEVER for 'never'; anything unknown -> the default """
    try:
        value = float(POPT_CFG.load_guiPARM_main().get(READ_DELAY_KEY, READ_DELAY_DEF))
    except (TypeError, ValueError):
        return READ_DELAY_DEF
    return READ_NEVER if value < 0 else value


def read_delay_text(value: float, tr) -> str:
    if value < 0:
        return tr('mc_read_never')
    if value == 0:
        return tr('mc_read_now')
    return f"{value:g} s".replace('.', tr('mc_dec_sep'))
TIME_FMT = '%d.%m.%y %H:%M'
STAR, NEW_MARK = '★', '●'
# toolbar: action -> string key; the order is the order of the buttons
# Only the buttons of the chosen folder are shown (all 15 at once were 26 px too wide at 1280x720), as a mail
# program does; a folder has at most 7 (inbox).
TOOLBAR = ((fm.A_NEW, 'mc_a_new'), (fm.A_REPLY, 'mc_a_reply'), (fm.A_FORWARD, 'mc_a_forward'),
           (fm.A_EDIT, 'mc_a_edit'), (fm.A_FROM_TEMPLATE, 'mc_a_from_template'), (fm.A_DELETE, 'mc_a_delete'),
           (fm.A_RESTORE, 'mc_a_restore'),
           (fm.A_STAR, 'mc_a_star'), (fm.A_UNREAD, 'mc_a_unread'), (fm.A_ARCHIVE, 'mc_a_archive'),
           (fm.A_HOLD, 'mc_a_hold'), (fm.A_RELEASE, 'mc_a_release'), (fm.A_REROUTE, 'mc_a_reroute'),
           (fm.A_DEQUEUE, 'mc_a_dequeue'),
           (fm.A_SEND_NOW, 'mc_a_send_now'))
# GUI-179 (U9 of R42): right click on an incoming folder - every mail of it read (DEV-BBS' bbs.msg_all_read: pms_in
# only the PNs to the sysop calls, as the old center's PMS tab)
ALL_READ_FOLDERS = fm.NEW_COUNTS
ALL_READ_COMMAND = 'bbs.msg_all_read'
WHY_FOLDERS = ('fwd_q', 'bbs_pn', 'bbs_bl')     # stage B: route_why for a mail on its way (not a held one)
COMPOSE_ACTIONS = (fm.A_NEW, fm.A_REPLY, fm.A_FORWARD, fm.A_EDIT, fm.A_FROM_TEMPLATE)
# these change data: they need DEV-BBS' write facade (gui/msgcenter/write_model)
WRITE_ACTIONS = frozenset(wm.METHOD)
COLUMNS = (('star', '', 26, 'center'), ('new', '', 26, 'center'), ('bid', 'mc_c_bid', 130, 'w'),
           ('from', 'mc_c_from', 200, 'w'), ('to', 'mc_c_to', 160, 'w'), ('typ', 'mc_c_typ', 45, 'center'),
           ('subject', 'mc_c_subject', 330, 'w'), ('time', 'mc_c_date', 110, 'w'), ('size', 'mc_c_size', 60, 'e'))
# forward queue (sketch 2.3): other headings and the address column takes the free width
QUEUE_HEADINGS = {'to': 'mc_c_to_bbs', 'time': 'mc_c_waiting'}


def hold_help(folder: str, row: dict, mail: dict, get) -> str:
    """ PRIO 119 (a): the tooltip text of a held mail's way line (hold_view.reason_help), '' in other folders """
    if folder != 'hold':
        return ''
    key = str(mail.get('reason') or row.get('reason') or 'old')
    return reason_help(get, key, str(mail.get('reason_arg') or row.get('reason_arg') or ''))


def fmt_time(row: dict) -> str:
    if row.get('time') is None:
        return row.get('time_text', '')
    return date_fmt.strftime(TIME_FMT, time.localtime(row['time']))


def fmt_size(size) -> str:
    if not isinstance(size, int):
        return ''
    return str(size) if size < 1000 else f'{size / 1000:.1f}k'


def row_values(row: dict, no_time: str = '') -> tuple:
    """ values in the order of COLUMNS; which of them show is the folder's choice (displaycolumns).
        no_time: text for a row without any time (forward queue: tx_time NULL after a reroute) """
    return (STAR if row.get('important') else '', NEW_MARK if row.get('new') else '', row.get('bid', ''),
            row.get('from', ''), row.get('to', ''), row.get('typ', ''), row.get('subject', ''),
            fmt_time(row) or no_time, fmt_size(row.get('size')))


def mail_file_text(mail: dict, tr, folder: str = '') -> str:
    """ PRIO 114: a mail as a text file - its head (from, to, date, subject, BID), an empty line, the text as the
        preview shows it. tr: string key -> text """
    row = dm.row_of(mail, folder)
    head = [f"{tr('mc_c_from')}: {row['from']}", f"{tr('mc_c_to')}: {row['to']}",
            f"{tr('mc_c_date')}: {fmt_time(row)}", f"{tr('mc_c_subject')}: {row['subject']}"]
    if row.get('bid'):
        head.append(f"{tr('mc_c_bid')}: {row['bid']}")
    return '\n'.join(head) + '\n\n' + MessageCenter.preview_text(mail)


TEMPLATE_OWN_FOLDERS = ('sent', 'outbox')      # own mails: a PN template keeps its receiver


def template_from_mail(mail: dict, own_call: str, folder: str = '') -> dict:
    """ PRIO 114: the row of bbs.template_save for a mail of the list - sender the own PMS call, subject and text
        as they are (without the box's footer); a bulletin keeps its address (rubric@distribution). A PN needs a
        receiver (DEV-BBS' save refuses none: 'no receiver'): an own PN (sent, outbox) keeps its receiver, a
        received one goes back to its sender, as an answer would """
    msg = compose_msg(fm.A_FROM_TEMPLATE, mail)
    if msg['typ'] == 'B' or fm.folder_of(folder) in TEMPLATE_OWN_FOLDERS:
        call, box = msg['to_call'], msg['to_bbs']
    else:
        call, box = str(mail.get('from_call') or ''), str(mail.get('from_bbs') or '')
    to_field = call + (f'@{box}' if call and box else '')
    return cm.template_row(own_call, to_field, msg['typ'], msg['subject'], msg['msg'])


def quote_cfg(owner=None) -> dict:
    """ pms_quote of DEV-Config (N150 F4): {on, max_lines, cut_old}, normalised (defaults on, 20, True); over the
        config mirror of owner's main window (R65 S2; without owner: the local mirror) """
    return pcc.normalize_pms_quote_cfg(mirror_of(owner).get_CFG_by_key(pcc.QUOTE_KEY))


def signature_cfg(owner=None) -> dict:
    """ pms_signatures of DEV-Config: {sigs: [{name, text}], default: {CALL: {PN: name, BL: name}}}; as quote_cfg """
    return pcc.normalize_pms_signatures_cfg(mirror_of(owner).get_CFG_by_key(pcc.SIG_KEY))


def compose_msg(action: str, mail: dict, own_call: str = '', folder: str = '', owner=None) -> dict:
    """ the dict BBS_newMSG opens as a draft (flag E): to, subject and the body ready - reply with the trimmed
        quote, forward with the head, drafts and templates as they are. Tk-free.
        KOORDINATION>GUI-210: no signature in the body (the window shows it grey and adds it when sending) and
        no BBS call as sender - from_call is only the call the mail itself names (the addressee of a PN that is
        answered, the sender of a draft or template); the window takes it if it is an own station and no BBS call,
        else its own choice. own_call and owner stay for the callers (the quote config is the owner's). """
    mail = dict(mail or {})
    mail['subject'] = dm.row_of(mail)['subject']           # bytes of the DB -> text
    typ = str(mail.get('typ') or 'P').upper()[:1] or 'P'
    body = decode_body(mail.get('msg', b''), mail.get('enc', 'Auto')).replace('\r\n', '\n').replace('\r', '\n')
    base = {'flag': 'E', 'typ': typ, 'from_call': '', 'to_call': '', 'to_bbs': '', 'subject': '',
            'enc': mail.get('enc', 'Auto')}
    if action == fm.A_REPLY:
        # PRIO 211: what the mail answered was read in - the compose window's Auto follows it (rule 2 b)
        enc = mail.get('enc', 'Auto')
        base['answered_charset'] = writable(mail_charset(mail.get('msg', b'')) if is_auto(enc) else enc)
        quote = quote_cfg(owner)
        msg = {'from': mail.get('from_call', ''), 'body': body}
        to_call, to_bbs = (mail.get('to_call', ''), mail.get('to_bbs', '')) if typ == 'B' else \
            (mail.get('from_call', ''), mail.get('from_bbs', ''))
        base.update(to_call=to_call or '', to_bbs=to_bbs or '', subject=cm.reply_subject(mail.get('subject', '')),
                    msg=cm.reply_body(msg, '', quote=quote['on'], max_lines=quote['max_lines'],
                                      cut_old=quote['cut_old']),
                    from_call='' if typ == 'B' else str(mail.get('to_call') or ''))
    elif action == fm.A_FORWARD:
        head = {'from': dm.row_of(mail)['from'], 'to': dm.row_of(mail)['to'], 'time': mail.get('time', ''),
                'subject': mail.get('subject', ''), 'body': body}
        base.update(typ='P', subject=cm.forward_subject(mail.get('subject', '')), msg='\n' + cm.forward_body(head))
    elif action in (fm.A_EDIT, fm.A_FROM_TEMPLATE):
        base.update(to_call=mail.get('to_call', '') or '', to_bbs=mail.get('to_bbs', '') or '',
                    subject=mail.get('subject', '') or '', msg=cm.without_footer(body),     # BBS hunt R65
                    from_call=str(mail.get('from_call') or ''))
        is_template = fm.folder_of(folder) == 'templates'
        base['sig_of'] = cm.sig_memo_key('T' if is_template else 'D', mail.get('mid'))   # GUI-210: the chosen sig
        if action == fm.A_EDIT and mail.get('mid'):
            if is_template:
                # editing a template: 'save as template' overwrites it; 'save draft' makes a new draft and
                # never turns the template into a draft
                base['template_mid'] = mail['mid']
            else:
                base['mid'] = mail['mid']       # the draft itself is saved again, not a copy
    else:
        base['msg'] = ''
    return base


class MailRouteSchema(RouteSchema):
    """ the APRS drawing; a mail hop has two label lines (call, time): the column width follows the longest line,
        not both lines read as one """
    def _label_width(self, texts) -> int:
        return super()._label_width([line for text in texts for line in str(text).split('\n')])


def clamp_text_size(value, default=DEF_TEXTSIZE) -> int:
    """ gap audit r53: a font size inside MSGC_TEXT_SIZE_RANGE (the schema's limits); a bad value: default """
    low, high = MSGC_TEXT_SIZE_RANGE
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = int(default)
    return max(low, min(high, value))


def text_size_cfg(default=DEF_TEXTSIZE) -> int:
    """ gui_main_parm.guiMsgC_parm_text_size, clamped """
    return clamp_text_size(POPT_CFG.load_guiPARM_main().get(TEXT_SIZE_KEY, default), default)


class NoClient(Exception):
    """ no connection to the core: the window has nothing to show """


class NoClientRead:
    """ the read facade without a client (R62b BBS-146): every read fails with NoClient, the window says so """

    def __init__(self):
        pass

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        def no_client(*_args, **_kwargs):
            raise NoClient(name)
        return no_client


class MessageCenter(PoPTToplevel):
    # without bbs.msg_list (no client): f(root_win) -> (read facade, write facade or None). None: NoClientRead and
    # no writer (the window says 'no connection', the write buttons stay grey). Only tests set the old facades of
    # DEV-BBS here; the window itself never reaches the BBS object (R65 S2 rest B2)
    FALLBACK = None

    def __init__(self, root_win, folder: str = 'pms_in'):
        super().__init__(root_win, size=WIN_SIZE, offset=(20, 20), manager_attr='MSG_Center_win')
        self.title(self._getTabStr('mc_title'))
        # R49 fit: the longest folder toolbar (PL, +10 %) needs ~1010 px (vps, DejaVu); 900 cut its last button
        self.minsize(MIN_W, MIN_H)
        # what the compose window BBS_newMSG takes from its parent window
        self.main_win = root_win.main_win
        self.style_name = getattr(root_win, 'style_name', '')
        self.text_size = text_size_cfg(getattr(root_win, 'text_size', DEF_TEXTSIZE))
        self.toplevel_manager = root_win.toplevel_manager
        core_call(root_win, 'alarm.reset', name='pms_mail')     # S2: the mail alarm goes off (no client: nothing)
        # S2 (order 8): DEV-BBS' names over the facade; without the module the old facades on the BBS object
        self._port = has_query('bbs.msg_list')
        if self._port:
            self._facade = pm.PortRead(root_win, self)
            self._write_facade = pm.PortWriter(root_win, self.after)
        else:
            make = type(self).FALLBACK
            self._facade, self._write_facade = make(root_win) if callable(make) else (NoClientRead(), None)
        self._runner = HoldRunner(name='MsgCenterGui')
        self._poll_id = self._refresh_id = None
        self._read_timer = None             # GUI-163: the pending 'mark read' of the selected mail
        self._closing = False
        self._item = folder if folder in fm.FOLDER_IDS else 'pms_in'
        self._page = dm.ListPage()
        self._rows = []                     # shown rows, in the order of the list
        self._mail = None                   # the read mail of the preview
        self.why, self._why_key = {}, None  # stage B: route_why of the read mail (key of its row)
        self._sort = ('time', True)
        self._bbs_on = True
        self._tips = []
        self._write_error = ''
        self._write_note = ''                # GCV-105: shown once beside the counts of the next tree read
        self._windows = 0
        self._loading = None                # GUI-168: token of the list query on its way
        self._list_error = None             # why the last list read failed (shown with 'no data')
        self._build()
        self._bind_keys()
        # R78 TB-FG-1: the reads come later (query_async, never a wait in the Tk thread) - 'loading ...' till then
        self._status.configure(text=self._getTabStr('mc_loading'))
        self._refresh_tree()
        self._load_list()
        self._refresh_id = self.after(REFRESH_MS, self._tick)
        self.bind('<Destroy>', self._on_destroy, add='+')

    # ------------------------------------------------------------------ BBS_newMSG parent API
    @property
    def newPMS_MSG_win(self):
        return getattr(self.toplevel_manager, 'newPMS_MSG_win', None)

    def on_bbsTab_select(self, event=None):
        """ the compose window was closed: a new draft or sent mail shows in the counts and the list - not when the
        center is closed itself (GUI-210 (a): its tree is gone, the compose window must still close) """
        if self._closing or not self.winfo_exists():
            return
        self._refresh_tree()
        self._load_list()

    def tree_update_task(self):
        """ main window: the forward alarm was reset (as the old center had it) """
        if not self._closing:
            self._refresh_tree()

    def _writer(self):
        """ the write facade of DEV-BBS, None until it is there """
        return self._write_facade

    def _run_write(self, plan, on_done):
        """ a write plan; on_done((all ok, first error text), error) in the Tk thread. Over the facade the commands
        go out from here (Tk thread), else the old facade runs in the helper thread """
        if self._port:
            self._write_facade.run(plan, on_done)
        else:
            self._submit(wm.run_plan, self._writer(), plan, on_done=on_done)

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=(6, 4))
        page.pack(fill=tk.BOTH, expand=True)
        bar = ttk.Frame(page)
        bar.pack(fill=tk.X)
        self._buttons = {}
        self._shown_buttons = ()
        for action, key in TOOLBAR:
            btn = ttk.Button(bar, text=self._getTabStr(key), command=lambda a=action: self._do(a))
            self._buttons[action] = btn
            self._tips.append(Tooltip(btn, lambda a=action, k=key: self._button_tip(a, k)))
        find = ttk.Frame(page)
        find.pack(fill=tk.X, pady=(4, 4))
        ttk.Label(find, text=self._getTabStr('mc_search')).pack(side=tk.LEFT)
        self._search_var = tk.StringVar(self)
        # R49 fit: a small fixed width that grows with the window (width 36 cut the row at the minimum size)
        self._search = ttk.Entry(find, textvariable=self._search_var, width=SEARCH_W)
        self._search.pack(side=tk.LEFT, padx=(4, 8), fill=tk.X, expand=True)
        self._search.bind('<Return>', lambda _e: self._load_list())
        self._tips.append(Tooltip(self._search, self._getTabStr('mc_tip_search')))
        self._quick_names = {q: self._getTabStr(f'mc_q_{q}') for q in fm.QUICK_FILTERS}
        self._body_var = tk.BooleanVar(self, False)
        body = ttk.Checkbutton(find, text=self._getTabStr('mc_search_body'), variable=self._body_var,
                               command=self._load_list)
        body.pack(side=tk.LEFT, padx=(0, 8))
        self._tips.append(Tooltip(body, self._getTabStr('mc_tip_search_body')))
        self._quick_var = tk.StringVar(self, self._quick_names['all'])
        quick = ttk.Combobox(find, textvariable=self._quick_var, state='readonly', width=QUICK_W,
                             values=list(self._quick_names.values()))
        quick.pack(side=tk.LEFT)
        quick.bind('<<ComboboxSelected>>', lambda _e: self._show_rows())
        self._more = ttk.Button(find, text=self._getTabStr('mc_more'), command=self._load_more)
        self._more.pack(side=tk.LEFT, padx=(8, 0))
        # R70 fit (vps 1040x500, FR/PT/ES): a short button text, the full name in its tip
        book = ttk.Button(find, text=self._getTabStr('mc_ab_btn'), command=self.open_address_book)
        book.pack(side=tk.RIGHT)
        self._tips.append(Tooltip(book, self._getTabStr('mc_ab_title')))
        # PRIO 88 stage 5 (GUI-201): the received 7plus files in their own window
        files = ttk.Button(find, text=self._getTabStr('mc_files_open_btn'), command=self.open_received_files)
        files.pack(side=tk.RIGHT, padx=(0, 6))
        self._tips.append(Tooltip(files, self._getTabStr('mc_files_title')))
        self._count_label = ttk.Label(find)
        self._count_label.pack(side=tk.RIGHT, padx=(0, 8))
        # GUI-176: the search row has no room for a long reason - the count says 'no data', the tip says why
        self._count_tip = ''
        self._tips.append(Tooltip(self._count_label, lambda: self._count_tip))

        # GUI-176: width 1 - the line asks for no width of its own (a long reason must not widen the window, the
        # fonts of vps are wider); it takes the page's width and wraps a longer text
        self._status = ttk.Label(page, anchor='w', width=1)
        self._status.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0))
        follow_wrap(self._status, (self._status,), lambda w: max(w - 4, 50))
        split = self._split = ttk.PanedWindow(page, orient=tk.HORIZONTAL)
        split.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(split, width=TREE_WIDTH)
        self._tree = ttk.Treeview(left, show='tree', selectmode='browse')
        self._tree.column('#0', width=TREE_WIDTH - 20, stretch=True)
        tree_sb = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=tree_sb.set)
        tree_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.bind('<<TreeviewSelect>>', self._tree_selected)
        self._new_counts = {}               # folder -> new mails, as the tree shows them (GUI-179)
        self._tree_menu = tk.Menu(self._tree, tearoff=0)
        for seq in mouse_buttons(self._tree):
            self._tree.bind(seq, self._tree_popup, add='+')
        split.add(left, weight=0)
        right = self._right = ttk.PanedWindow(split, orient=tk.VERTICAL)
        split.add(right, weight=1)
        # GUI-193: the sash between tree and list is set at the first layout and kept left of where the list's
        # fixed columns stop fitting - on a resize and on a drag alike (no timing decides where it lands);
        # _sash_layout runs on the list's <Configure>
        self._sash_placed = False
        top = ttk.Frame(right)
        cols = [c[0] for c in COLUMNS]
        self._list = ttk.Treeview(top, columns=cols, show='headings', selectmode='extended', height=9)
        for col, key, width, anchor in COLUMNS:
            self._list.heading(col, text=self._getTabStr(key) if key else (STAR if col == 'star' else NEW_MARK),
                               command=lambda c=col: self._sort_by(c))
            self._list.column(col, width=width, anchor=anchor, stretch=col == 'subject', minwidth=20)
        list_sb = ttk.Scrollbar(top, orient=tk.VERTICAL, command=self._list.yview)
        self._list.configure(yscrollcommand=lambda first, last: self._list_scrolled(list_sb, first, last))
        list_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._list.pack(fill=tk.BOTH, expand=True)
        self._list.bind('<<TreeviewSelect>>', self._list_selected)
        # GUI-193: the list is laid out last, after the split and its panes - so the widths are fresh here
        self._list.bind('<Configure>', self._sash_layout, add='+')
        self._list.bind('<Double-1>', lambda _e: self._do(self._default_action()))
        # N5: the row menu only opens or files away, it never sends or deletes
        # PRIO 114 (user): save the mail as file or template, all read - open or file away only (N5)
        # BBS-295 (user): copy the BID and the full sender address - from the row's data, not the shown text (the
        # mail list has no BID column); local and remote alike, the clipboard is this computer's
        RowMenu(self._list, [('action', 'mc_rm_copy_bid', self.copy_bid, '#iid',
                              lambda v: bool(self.row_value(v.get('#iid'), 'bid'))),
                             ('action', 'mc_rm_copy_from', self.copy_sender, '#iid',
                              lambda v: bool(self.row_value(v.get('#iid'), 'from'))), ('sep',),
                             ('action', 'mc_ab_add_sender', self._add_sender, 'from'), ('sep',),
                             ('action', 'mc_rm_save_file', self.save_mail_file, '#iid'),
                             ('action', 'mc_rm_save_template', self.save_as_template, '#iid',
                              lambda _v: self.can_save_template(), lambda _v: self.can_save_template(True)),
                             ('sep',),
                             ('action', 'mc_all_read', lambda _v: self.mark_all_read(fm.folder_of(self._item)),
                              '#iid', lambda _v: self.can_all_read(fm.folder_of(self._item)),
                              lambda _v: fm.folder_of(self._item) in ALL_READ_FOLDERS),
                             # BBS-295 (b, user): 'Hold' in the BBS admin area - the reason in the label when it
                             # cannot (Tk shows no tooltip on a grey menu line, GUI-2-350)
                             ('sep',),
                             ('action', 'mc_a_hold', self.hold_row, '#iid', lambda v: self.can_hold_row(v),
                              lambda v: self.row_hold_state(v) == wm.HOLD_OK),
                             ('action', 'mc_rm_hold_running', self.hold_row, '#iid', lambda _v: False,
                              lambda v: self.row_hold_state(v) == wm.HOLD_RUNNING),
                             ('action', 'mc_rm_hold_no_fwd', self.hold_row, '#iid', lambda _v: False,
                              lambda v: self.row_hold_state(v) == wm.HOLD_NO_OPEN
                              and fm.folder_of(self._item) in wm.HOLD_FOLDERS)],
                self._getTabStr)
        self._tips.append(CellTip(self._list, self.cell_tip))
        right.add(top, weight=2)
        bottom = ttk.Frame(right)
        # E8: the mail head (from -> to, date / subject, BID), the way of the mail under it over the full width
        # (beside the head a forward chain with times did not fit at 1280x720)
        head = ttk.Frame(bottom)
        head.pack(side=tk.TOP, fill=tk.X)
        self._head_from = ttk.Label(head, anchor='w', width=1)          # width 1: the column decides, no push
        self._head_from.grid(row=0, column=0, sticky='ew')
        self._head_subj = ttk.Label(head, anchor='w', width=1)
        self._head_subj.grid(row=1, column=0, sticky='ew')
        self._route_var = tk.BooleanVar(self, True)
        route_chk = ttk.Checkbutton(head, text=self._getTabStr('mc_route'), variable=self._route_var,
                                    command=self._toggle_route)
        route_chk.grid(row=0, column=1, sticky='ne', padx=(8, 0))
        self._tips.append(Tooltip(route_chk, self._getTabStr('mc_tip_route')))
        # GUI-163: 'mark read after' beside the subject (no row of its own: no scroll at 1280x720)
        read_f = ttk.Frame(head)
        read_f.grid(row=1, column=1, sticky='ne', padx=(8, 0))
        ttk.Label(read_f, text=self._getTabStr('mc_read_after')).pack(side=tk.LEFT)
        self._read_names = {d: read_delay_text(d, self._getTabStr) for d in READ_DELAYS}
        delay = read_delay_cfg()
        if delay not in self._read_names:
            self._read_names[delay] = read_delay_text(delay, self._getTabStr)
        self._read_delay_var = tk.StringVar(self, self._read_names[delay])
        read_box = ttk.Combobox(read_f, textvariable=self._read_delay_var, state='readonly', width=7,
                                values=list(self._read_names.values()))
        read_box.pack(side=tk.LEFT, padx=(4, 0))
        read_box.bind('<<ComboboxSelected>>', lambda _e: self._read_delay_chosen())
        self._tips.append(Tooltip(read_f, self._getTabStr('mc_tip_read_after')))
        # gap audit r53 (KOORDINATION>GUI-2-66 point 7): font size of the mail text, beside 'mark read after'
        self._font_btns = {}
        for step, key, text in ((-1, 'mc_tip_font_smaller', 'A−'), (1, 'mc_tip_font_bigger', 'A+')):
            btn = ttk.Button(read_f, text=text, width=3, command=lambda d=step: self.change_text_size(d))
            btn.pack(side=tk.LEFT, padx=(6 if step < 0 else 2, 0))
            self._font_btns[step] = btn
            self._tips.append(Tooltip(btn, lambda k=key: self._getTabStr(k).format(self.text_size,
                                                                                  *MSGC_TEXT_SIZE_RANGE)))
        self._route = MailRouteSchema(head, width=1, height=ROUTE_H)
        self._route.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(2, 0))
        # R50 sketch 2.3a stage A: 'way of this mail' in the BBS folders, one line (the full text as tooltip);
        # 'reroute...' stays out until DEV-BBS' stage B (coordinator: no dead button)
        self._way = ttk.Label(head, anchor='w', width=1)
        self._way.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(2, 0))
        self._way.grid_remove()
        self.way_text = ''
        self.way_help = ''          # PRIO 119 (a): a held mail - the reason in plain text and the way to release it
        self._tips.append(Tooltip(self._way, lambda: '\n'.join(t for t in (self.way_text, self.way_help,
                                                                         self._getTabStr('mc_tip_way')) if t)))
        # B9 (R83): a mail the BBS repair B0.17 could not restore in full (BbsCenterRead.read / bbs.msg_read give
        # text_incomplete) - one red line under the head, hidden as the way line when there is nothing to say
        self._incomplete = ttk.Label(head, anchor='w', width=1, foreground='#b00020',
                                     text=self._getTabStr('mc_text_incomplete'))
        self._incomplete.grid(row=4, column=0, columnspan=2, sticky='ew', pady=(2, 0))
        self._incomplete.grid_remove()
        self._tips.append(Tooltip(self._incomplete, self._getTabStr('mc_tip_text_incomplete')))
        head.columnconfigure(0, weight=1)
        ttk.Separator(bottom, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, pady=(2, 2))
        fg, bg, cursor = text_colors(self)
        # GUI-2-69 (user): mail text in the Unicode monospace font of packet text - ASCII art keeps its columns
        self._text_font = fonts.mono_font(self, self.text_size)
        self._preview = tk.Text(bottom, wrap='word', height=12, state='disabled', foreground=fg, background=bg,
                                insertbackground=cursor, borderwidth=0, highlightthickness=0, font=self._text_font)
        self._update_font_btns()
        pre_sb = ttk.Scrollbar(bottom, orient=tk.VERTICAL, command=self._preview.yview)
        self._preview.configure(yscrollcommand=pre_sb.set)
        pre_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._preview.pack(fill=tk.BOTH, expand=True)
        right.add(bottom, weight=3)
        self._update_buttons()

    def _bind_keys(self):
        """ keys as in a mail program; the dangerous ones only in the list (N5 asks before deleting) """
        self.bind('<Control-n>', lambda _e: self._do(fm.A_NEW))
        self.bind('<Control-f>', lambda _e: self._search.focus_set())
        for key, action in (('<Delete>', fm.A_DELETE), ('r', fm.A_REPLY), ('f', fm.A_FORWARD), ('s', fm.A_STAR),
                            ('u', fm.A_UNREAD), ('a', fm.A_ARCHIVE)):
            self._list.bind(key, lambda _e, a=action: self._do(a))

    def _button_tip(self, action: str, key: str) -> str:
        text = self._getTabStr(key)
        if action == fm.A_REROUTE:
            text = f"{text}\n{self._getTabStr('mc_tip_reroute')}"
        if action in WRITE_ACTIONS and not wm.can(self._writer(), action):
            return f"{text}\n{self._getTabStr('mc_not_yet')}"
        return text

    # ------------------------------------------------------------------ reads
    @property
    def busy(self) -> bool:
        """ a read is on its way (the helper thread, or a slow query of the facade) """
        return self._runner.busy or (self._port and self._facade.busy)

    def _read(self, method: str, *args, on_done, **kwargs):
        """ one read of the facade, on_done(answer, error) in the Tk thread: over the core facade a slow query
        (error: its reason text), else the old facade in the helper thread (error: the exception) """
        if self._closing:
            return
        if self._port:
            getattr(self._facade, method)(on_done, *args, **kwargs)
        else:
            fnc = getattr(self._facade, method)
            self._submit(lambda: fnc(*args, **kwargs), on_done=on_done)

    def _no_data(self, error) -> str:
        """ 'no data' and why: the BBS off or not there says the text itself, no answer (or the client busy all
        the wait) has its own; another reason of the facade (a refused argument) comes in brackets """
        if isinstance(error, NoClient):
            return self._getTabStr('mc_no_answer')
        if not isinstance(error, str) or not error or error in pm.NO_BBS:
            return self._getTabStr('mc_no_data')
        if error == pm.NO_ANSWER:
            return self._getTabStr('mc_no_answer')
        return f"{self._getTabStr('mc_no_data')} ({error})"

    # ------------------------------------------------------------------ helper thread
    def _submit(self, fnc, *args, on_done=None):
        if self._closing:
            return
        self._runner.submit(fnc, *args, on_done=on_done)
        if self._poll_id is None:
            self._poll_id = self.after(POLL_MS, self._poll)

    def _poll(self):
        self._poll_id = None
        if self._closing:
            return
        self._runner.poll()
        if self._runner.busy:
            self._poll_id = self.after(POLL_MS, self._poll)

    def _tick(self):
        self._refresh_id = None
        if self._closing:
            return
        self._refresh_tree()
        self._refresh_id = self.after(REFRESH_MS, self._tick)

    # ------------------------------------------------------------------ tree
    def _fetch_tree(self) -> dict:
        f = self._facade
        return {'folders': f.folders(), 'rubrics': f.rubrics(), 'partners': f.queue_partners(),
                'status': f.status()}

    def _refresh_tree(self):
        if self._closing:
            return
        if self._port:
            self._facade.tree(self._tree_done)
        else:
            self._submit(self._fetch_tree, on_done=self._tree_done)

    def _tree_done(self, answers, error):
        if self._closing or not self.winfo_exists():
            return
        answers = answers or {}
        status = answers.get('status') or {}
        if 'fwd_on' in status:
            self._bbs_on = bool(status.get('fwd_on'))
        items = dm.tree_from(answers, bbs_on=self._bbs_on)
        self.show_tree(items)
        if error is not None or answers.get('folders') is None:
            text = self._no_data(error)
        else:
            text = self._getTabStr('mc_status').format(
                *(status.get(k) if status.get(k) is not None else '–' for k in ('new', 'queue', 'active', 'hold')))
        extra = self._write_error or self._write_note
        self._write_note = ''
        self._status.configure(text=f'{text}    {extra}' if extra else text)

    def show_tree(self, items):
        """ the tree from folder_model items; open branches and the selection stay """
        known = set()
        self._new_counts = {item.id: item.new for item in items}
        places = {}                     # parent -> next place among its known children
        for item in items:
            text = item.text or self._getTabStr(item.key)
            count = item.count
            label = f'{text} ({count})' if count else text
            known.add(item.id)
            parent = item.parent if item.parent and self._tree.exists(item.parent) else ''
            place = places.get(parent, 0)
            places[parent] = place + 1
            if self._tree.exists(item.id):
                self._tree.item(item.id, text=label, tags=('new',) if item.new else ())
                # PRIO 130: a rubric moves between the bulletins and 'more ...' when another one comes or goes
                if self._tree.parent(item.id) != parent or self._tree.index(item.id) != place:
                    self._tree.move(item.id, parent, place)
            else:
                self._tree.insert(parent, place, iid=item.id, text=label, open=not item.parent,
                                  tags=('new',) if item.new else ())
        for iid in self._all_tree_ids():
            if iid not in known and self._tree.exists(iid):
                self._tree.delete(iid)
        if self._item in known and tuple(self._tree.selection()) != (self._item,):
            self._tree.selection_set(self._item)
            self._tree.see(self._item)
        self._fit_tree()

    def tree_need(self) -> int:
        """ px the tree column needs for its longest row (text, indent per level, the open/close sign) """
        import tkinter.font as tkfont
        style = ttk.Style(self)
        try:
            font = tkfont.nametofont(style.lookup('Treeview', 'font') or 'TkDefaultFont')
        except tk.TclError:
            font = tkfont.nametofont('TkDefaultFont')
        try:
            indent = int(float(style.lookup('Treeview', 'indent') or 20))
        except (TypeError, ValueError):
            indent = 20
        need = 0
        for iid in self._all_tree_ids():
            depth, up = 1, self._tree.parent(iid)
            while up:                   # PRIO 130: the rubrics under 'more ...' are one level deeper
                depth, up = depth + 1, self._tree.parent(up)
            need = max(need, font.measure(self._tree.item(iid, 'text')) + indent * depth + TREE_PAD)
        return need

    def tree_width(self) -> int:
        """ the tree column's width for its longest row, between the start width and TREE_MAX """
        return min(max(self.tree_need(), TREE_WIDTH - 20), TREE_MAX)

    def _fit_tree(self):
        """ widen the tree (not narrower than the user made it) so no folder name is cut, up to TREE_MAX """
        width = self.tree_width()
        if width > int(self._tree.column('#0', 'width')):
            self._tree.column('#0', width=width)
        if self._sash_placed:
            self._place_sash(max(self._sash_now(), self.sash_want()))
        # not laid out yet: the first layout places the sash (_sash_layout)

    # ------------------------------------------------------------------ sash (GUI-193)
    def list_need(self) -> int:
        """ px the list's shown columns need at least: the fixed ones in full, the wide one at its minimum """
        need = 0
        for col in self._list['displaycolumns']:
            col = str(col)
            stretch = str(self._list.column(col, 'stretch')).lower() in ('1', 'true', 'yes')
            need += int(self._list.column(col, 'minwidth' if stretch else 'width'))
        return need

    def sash_max(self) -> int:
        """ the rightmost sash position at which the list's columns still fit; 0 while not laid out """
        total, right, listed = self._split.winfo_width(), self._right.winfo_width(), self._list.winfo_width()
        if total <= 1 or right <= 1 or listed <= 1:
            return 0
        sash = total - self._sash_now() - right         # the sash itself
        around = right - listed                         # scrollbar, padding beside the list
        return total - sash - around - self.list_need() - 2

    def sash_want(self) -> int:
        """ where the sash goes at the first layout: the tree column + its scrollbar (from the names, not from the
        column's width - that one stretches with the pane) """
        return self.tree_width() + 20

    def _sash_now(self) -> int:
        try:
            return int(self._split.sashpos(0))
        except tk.TclError:
            return 0

    def _place_sash(self, pos: int):
        hi = self.sash_max()
        if hi <= 0:
            return
        pos = max(1, min(pos, hi))
        if pos != self._sash_now():
            try:
                self._split.sashpos(0, pos)
            except tk.TclError:
                pass                                      # closed meanwhile

    def _sash_layout(self, _event=None):
        if self._closing or self.sash_max() <= 0:
            return
        if not self._sash_placed:
            self._sash_placed = True
            self._place_sash(self.sash_want())
        elif self._sash_now() > self.sash_max():
            self._place_sash(self._sash_now())            # clamp: a smaller window or a drag to the right

    # ------------------------------------------------------------------ all read (GUI-179)
    def can_all_read(self, folder: str) -> bool:
        """ 'mark all as read' for this folder: an incoming one with new mail, and DEV-BBS' command is there """
        from core.ui_port.commands import COMMANDS
        # PRIO 114: the remote GUI's process has no BBS module, its own table lacks the command - the login's
        # bbs.msg_list (self._port) says the box is there; the core decides anyway
        known = ALL_READ_COMMAND in COMMANDS or remote(self._root_win)
        return bool(self._port and folder in ALL_READ_FOLDERS and known and self._new_counts.get(folder))

    def _tree_popup(self, event):
        folder = self._tree.identify_row(event.y)
        if folder not in ALL_READ_FOLDERS:
            return None
        menu = self._tree_menu
        menu.delete(0, 'end')
        menu.add_command(label=self._getTabStr('mc_all_read'), command=lambda: self.mark_all_read(folder),
                         state='normal' if self.can_all_read(folder) else 'disabled')
        popup_menu(menu, event.x_root, event.y_root)
        return 'break'

    def mark_all_read(self, folder: str, ask: bool = True) -> int:
        """ every mail of the folder read, after a question (it cannot be undone at once); the job id, 0 if not
            sent. The tree and list follow when the core ran it; a failure stays in the status line """
        if not self.can_all_read(folder):
            return 0
        if ask:
            from tkinter import messagebox
            name = self._getTabStr(dict((f[0], f[2]) for f in fm.FOLDERS).get(folder, folder))
            if not messagebox.askyesno(self._getTabStr('mc_title'), self._getTabStr('mc_all_read_ask').format(
                    name, self._new_counts.get(folder, 0)), parent=self):
                return 0
        return core_call_then(self._root_win, ALL_READ_COMMAND,
                              lambda ok, error: self._write_done((ok, error or ''), None), folder=folder)

    # ------------------------------------------------------------------ PRIO 114: save as file / template
    def _row_of_iid(self, iid):
        try:
            return self._rows[int(iid)]
        except (TypeError, ValueError, IndexError):
            return None

    def _read_row(self, iid, then):
        """ the mail of a list row (the right click does not change the selection): then(mail) in the Tk thread;
            no mail: the reason in the status line """
        row = self._row_of_iid(iid)
        if row is None:
            return False

        def done(mail, error):
            if self._closing or not self.winfo_exists():
                return
            if error is not None or not isinstance(mail, dict):
                self._status.configure(text=self._no_data(error))
                return
            then(mail)
        self._read('read', fm.folder_of(self._item), dm.key_of(self._item, row), on_done=done)
        return True

    def row_value(self, iid, key: str) -> str:
        """ a field of the list row iid ('' without one): bid, from (CALL@BBS.#HIER.ARCHIE as the row has it) """
        iid = str(iid or '')
        if not iid.isdigit() or int(iid) >= len(self._rows):
            return ''
        return str(self._rows[int(iid)].get(key) or '').strip()

    def _to_clipboard(self, text: str) -> bool:
        if not text:
            return False
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except tk.TclError:
            return False
        return True

    def copy_bid(self, iid) -> bool:
        """ row menu 'Copy BID' (BBS-295) """
        return self._to_clipboard(self.row_value(iid, 'bid'))

    def copy_sender(self, iid) -> bool:
        """ row menu 'Copy sender address' (BBS-295): CALL@BBS.#HIER.ARCHIE; an own mail of the out folders
            with its from_bbs (bbs_web_out_page wide), a local one without a box: the call alone """
        return self._to_clipboard(self.row_value(iid, 'from'))

    def _menu_row(self, values) -> dict:
        iid = str((values or {}).get('#iid', '') if isinstance(values, dict) else values or '')
        return self._rows[int(iid)] if iid.isdigit() and int(iid) < len(self._rows) else {}

    def row_hold_state(self, values) -> str:
        """ BBS-295 (b): wm.hold_state of the row under the mouse (loaded data, no query) """
        row = self._menu_row(values)
        return wm.hold_state(self._item, [row] if row else [])

    def can_hold_row(self, values) -> bool:
        return self.row_hold_state(values) == wm.HOLD_OK and wm.can(self._writer(), fm.A_HOLD)

    def hold_row(self, iid) -> bool:
        """ row menu 'Hold' (BBS-295 b): this row's mail by hand, as the toolbar button does (bbs.hold_by_hand;
            reversible over Hold > Release, so no question); the status line says why when the core refuses """
        row = self._menu_row({'#iid': iid})
        plan = wm.write_plan(fm.A_HOLD, self._item, [row] if row else [])
        if not plan or not self.can_hold_row({'#iid': iid}):
            return False
        self._run_write(plan, on_done=self._write_done)
        return True

    def save_mail_file(self, iid) -> bool:
        """ row menu 'save mail': the mail as text file on this computer (the remote GUI's: where its user sits) """
        from gui.guiMsgBoxes import save_file_dialog
        folder = self._item
        return self._read_row(iid, lambda mail: save_file_dialog(mail_file_text(mail, self._getTabStr, folder), self))

    def can_save_template(self, shown_only: bool = False) -> bool:
        """ 'save as template': not in the templates themselves; greyed without bbs.template_save for this login """
        if fm.folder_of(self._item) == 'templates':
            return False
        return shown_only or has_query('bbs.template_save')

    def save_as_template(self, iid) -> bool:
        """ row menu 'save as template': DEV-BBS' bbs.template_save (as the compose window's button), sender the
            own PMS call; the status line says how it went """
        if not self.can_save_template():
            return False

        def saved(ok, error='', _result=None):
            if self._closing or not self.winfo_exists():
                return
            if ok:
                # GCV-105: the templates folder with its new count; the note stays beside the counts of that read
                self._write_note = self._getTabStr('mc_template_saved')
                self.on_bbsTab_select()
            self._status.configure(text=self._getTabStr('mc_template_saved') if ok else
                                   f"{self._getTabStr('mc_rm_template_failed')} {error or ''}".strip())

        folder = self._item

        def save(mail):
            own = self._own_call()
            if not own:
                self._status.configure(text=self._getTabStr('mc_rm_template_no_call'))
                return
            if not core_query_then(self._root_win, 'bbs.template_save', saved, row=template_from_mail(mail, own, folder),
                                   mid=0):
                saved(False, self._getTabStr('mc_no_answer'))
        return self._read_row(iid, save)

    def _all_tree_ids(self, parent=''):
        out = []
        for iid in self._tree.get_children(parent):
            out.append(iid)
            out += self._all_tree_ids(iid)
        return out

    def _tree_selected(self, _event=None):
        sel = self._tree.selection()
        if not sel or sel[0] == self._item:
            return
        if sel[0] in (fm.PMS_ROOT, fm.BBS_ROOT):        # a branch head is no folder
            return
        self._item = sel[0]
        self._load_list()

    # ------------------------------------------------------------------ list
    def _query(self) -> dict:
        return dm.search_query(self._search_var.get(), body=bool(self._body_var.get()), item_id=self._item)

    def _load_list(self):
        if self._item in (fm.PMS_ROOT, fm.BBS_ROOT):
            return
        self._set_columns()
        item, query = self._item, self._query()
        args = self._page.first_args(item, query)
        self._windows = 0
        token = self._loading_now()
        self._show_rows()
        self._count_label.configure(text=self._getTabStr('mc_loading'))
        self._read('list', on_done=lambda a, e: self._list_done(a, e, item, query, token), **args)

    def _set_columns(self):
        """ the folder decides the columns (sketch 2.3: the forward queue shows BID, type, waiting since) """
        shown = fm.list_columns(self._item)
        if tuple(self._list['displaycolumns']) == shown:
            return
        queue = shown == fm.QUEUE_COLUMNS
        wide = 'to' if queue else 'subject'
        for col, key, width, _anchor in COLUMNS:
            if key:
                self._list.heading(col, text=self._getTabStr(QUEUE_HEADINGS.get(col, key) if queue else key))
            self._list.column(col, stretch=col == wide, width=width)
        self._list.configure(displaycolumns=shown)
        # stretch only acts on a resize: the wide column takes the free width now
        have = self._list.winfo_width()
        rest = have - sum(width for col, _k, width, _a in COLUMNS if col in shown and col != wide) - 4
        base = next(width for col, _k, width, _a in COLUMNS if col == wide)
        if have > 1 and rest > base:
            self._list.column(wide, width=rest)
        elif have > 1 and rest < base:
            # GUI-193: the other way round too - the fixed widths of the new folder must not cut the list
            self._list.column(wide, width=max(rest, int(self._list.column(wide, 'minwidth'))))
        if self._sash_placed and self._sash_now() > self.sash_max() > 0:
            self._place_sash(self._sash_now())            # GUI-193: the new columns need more room

    def cell_tip(self, iid: str, col: str) -> str:
        """ 'rerouted' in the waiting column says why there is no time """
        if col == 'time' and iid and self._list.exists(iid) and \
                self._list.set(iid, 'time') == self._getTabStr('mc_rerouted'):
            return self._getTabStr('mc_tip_rerouted')
        return ''

    def _loading_now(self) -> object:
        """ GUI-168: a list query is on its way - no second one (scrolling, the button); its token, so that a late
        answer of an older list does not end the wait of the new one """
        self._loading = object()
        self._more.configure(text=self._getTabStr('mc_loading'))
        self._more.state(['disabled'])
        return self._loading

    def _load_more(self):
        if self._loading is not None:
            return                  # one list query at a time (GUI-168)
        args = self._page.more_args()
        if args is None:
            return
        item, query = self._page.item_id, self._page.query
        token = self._loading_now()
        self._read('list', on_done=lambda a, e: self._list_done(a, e, item, query, token, more=True), **args)

    def _update_more(self):
        """ the button 'load more' (the fallback for keys and screen readers): 'loading …' while a query is on its
        way, else usable when there is more """
        if self._loading is not None:
            return
        self._more.configure(text=self._getTabStr('mc_more'))
        self._more.state(['!disabled'] if self._page.more_args() is not None else ['disabled'])

    def _list_scrolled(self, bar, first, last):
        """ yscrollcommand of the list: the scrollbar, and near the end the next page by itself (GUI-168) - the
        wheel, the scrollbar and the keys all move the view. A list that fits (no scrolling) loads nothing """
        bar.set(first, last)
        try:
            first, last = float(first), float(last)
        except (TypeError, ValueError):
            return
        if first <= 0.0 and last >= 1.0:
            return                  # it all fits: the button loads more
        if last >= AUTO_MORE_AT and self._loading is None and self._page.more_args() is not None:
            self.after_idle(self._load_more)

    def _list_done(self, answer, error, item, query, token=None, more=False):
        if self._closing or not self.winfo_exists():
            return
        if token is not None and token is self._loading:
            self._loading = None
            self._update_more()
        self._page.own = self._own_for_times()
        self._list_error = error
        if self._page.take(None if error is not None else answer, item, query):
            top = self._list.yview()[0] * len(self._rows) if more else 0
            self._show_rows()
            if more and self._rows:
                self._list.yview_moveto(top / len(self._rows))     # the view stays where it was
            # a word search reads bounded windows (DEV-DB): go on by itself until a page is full, then by 'more'
            if self._page.searching and len(self._page.rows) < dm.PAGE and self._windows < SEARCH_WINDOWS:
                self._windows += 1
                self._count_label.configure(text=self._getTabStr('mc_loading'))
                self._load_more()

    def _quick(self) -> str:
        name = self._quick_var.get()
        return next((q for q, n in self._quick_names.items() if n == name), 'all')

    def _show_rows(self):
        rows = fm.sort_rows(fm.filter_rows(self._page.rows, quick=self._quick()), *self._sort)
        self._rows = rows
        self._list.delete(*self._list.get_children())
        # the forward queue: tx_time NULL means rerouted, waiting for its new queue entry (KOORDINATION 24.12.)
        no_time = self._getTabStr('mc_rerouted') if fm.list_columns(self._item) == fm.QUEUE_COLUMNS else ''
        for i, row in enumerate(rows):
            self._list.insert('', 'end', iid=str(i), values=row_values(row, no_time))
        total = self._page.total if self._page.total is not None else len(self._page.rows)
        if self._page.failed:
            self._count_tip = self._no_data(self._list_error)
            short = self._getTabStr('mc_no_answer' if self._list_error == pm.NO_ANSWER else 'mc_no_data')
            self._count_label.configure(text=short)
        else:
            self._count_tip = ''
            self._count_label.configure(text=self._getTabStr('mc_count').format(len(rows), total))
        self._update_more()
        self._set_preview('')
        self._mail = None
        self._show_head(None)
        self._update_buttons()

    def _sort_by(self, col: str):
        key = 'important' if col == 'star' else col
        self._sort = (key, not self._sort[1] if self._sort[0] == key else key == 'time')
        self._show_rows()

    def selected_rows(self) -> list:
        return [self._rows[int(i)] for i in self._list.selection() if i.isdigit() and int(i) < len(self._rows)]

    def _list_selected(self, _event=None):
        self._update_buttons()
        self._cancel_read_timer()               # GUI-163: the selection moved on before the delay ran out
        rows = self.selected_rows()
        if len(rows) != 1:
            return                              # several selected: nothing is marked
        folder, key = fm.folder_of(self._item), dm.key_of(self._item, rows[0])
        self._read('read', folder, key, on_done=lambda mail, err: self._read_done(mail, err, key))
        if rows[0].get('new') and folder in READ_FOLDERS:
            self._arm_read(key)

    # ------------------------------------------------------------------ GUI-163: mark read after a delay
    def read_delay(self) -> float:
        """ the chosen delay in seconds, READ_NEVER for never """
        name = self._read_delay_var.get()
        return next((d for d, n in self._read_names.items() if n == name), READ_DELAY_DEF)

    def _read_delay_chosen(self):
        """ stored in the GUI config area at once (gui_main_parm), never through the core """
        from gui.guiMain.ui_access import gui_cfg_set
        cfg = dict(POPT_CFG.load_guiPARM_main())        # the whole area: the key may be new to the stored one
        cfg[READ_DELAY_KEY] = float(self.read_delay())
        gui_cfg_set(self._root_win, 'gui_main_parm', cfg)

    # ------------------------------------------------------------------ gap audit r53: font size of the mail text
    def change_text_size(self, step: int):
        """ A- / A+: one point smaller or bigger, inside MSGC_TEXT_SIZE_RANGE; stored at once in the GUI config
        area (gui_main_parm), never through the core """
        size = clamp_text_size(self.text_size + step)
        if size == self.text_size:
            return
        self.text_size = size
        self._text_font.configure(size=size)
        self._update_font_btns()
        from gui.guiMain.ui_access import gui_cfg_set
        cfg = dict(POPT_CFG.load_guiPARM_main())        # the whole area: the key may be new to the stored one
        cfg[TEXT_SIZE_KEY] = size
        gui_cfg_set(self._root_win, 'gui_main_parm', cfg)

    def _update_font_btns(self):
        low, high = MSGC_TEXT_SIZE_RANGE
        for step, btn in getattr(self, '_font_btns', {}).items():
            at_end = self.text_size <= low if step < 0 else self.text_size >= high
            btn.configure(state='disabled' if at_end else 'normal')

    def _cancel_read_timer(self):
        if self._read_timer is not None:
            try:
                self.after_cancel(self._read_timer)
            except tk.TclError:
                pass                            # window closing: the timer is gone with it
            self._read_timer = None

    def _arm_read(self, key):
        delay = self.read_delay()
        if delay < 0:
            return                              # never
        if delay == 0:
            self._read_due(key)
            return
        self._read_timer = self.after(int(delay * 1000), lambda: self._read_due(key))

    def _read_due(self, key):
        """ Tk thread: the delay ran out - still the same unread mail alone selected? Then mark it read """
        self._read_timer = None
        if self._closing or not self.winfo_exists():
            return
        rows = self.selected_rows()
        if len(rows) != 1 or dm.key_of(self._item, rows[0]) != key or not rows[0].get('new'):
            return
        if fm.folder_of(self._item) not in READ_FOLDERS:
            return
        row = rows[0]
        writer = self._writer()
        if wm.can(writer, fm.A_UNREAD):
            # the way of the button 'read/unread' (write facade set_new); the counts follow in _marked_read
            self._run_write([('set_new', (row['bid'], False))],
                            on_done=lambda res, err: self._marked_read(row, res, err))
        # without a write facade (no client) the mail keeps its dot: the window never sets it on the BBS itself

    def _marked_read(self, row: dict, result, error):
        """ Tk thread: the dot of the row goes, the counts of the tree and the status line follow """
        if self._closing or not self.winfo_exists():
            return
        ok = error is None and bool(result) and bool(result[0] if isinstance(result, tuple) else result)
        if not ok:
            return
        row['new'] = False
        for iid in self._list.get_children():
            if iid.isdigit() and int(iid) < len(self._rows) and self._rows[int(iid)] is row:
                self._list.set(iid, 'new', '')
        self._refresh_tree()

    def _read_done(self, mail, error, key):
        if self._closing or not self.winfo_exists():
            return
        rows = self.selected_rows()
        if len(rows) != 1 or dm.key_of(self._item, rows[0]) != key:
            return                                  # the selection moved on meanwhile
        self._mail = mail if error is None else None
        self.why, self._why_key = {}, None
        if self._mail and fm.folder_of(self._item) in WHY_FOLDERS and callable(getattr(self._facade, 'route_why',
                                                                                       None)):
            row = rows[0]
            partner = row.get('partner', '') if fm.folder_of(self._item) == 'fwd_q' else ''
            self._read('route_why', row.get('bid', ''), partner, on_done=lambda why, err: self._why_done(why, err, key))
        self._set_preview(self.preview_text(mail) if self._mail else self._no_data(error))
        self._show_head(self._mail, rows[0])
        self._update_buttons()

    def _own_for_times(self) -> str:
        """ the own BBS call for the time texts of the old path; the S2 facade gives epochs, nothing to ask """
        return '' if self._port else self._own_call()

    @staticmethod
    def head_texts(mail: dict, folder: str = '', own: str = '') -> tuple:
        """ (from -> to    date, subject    BID) of the head above the preview """
        row = dm.row_of(mail, folder, own)
        subject = row['subject'] + (f"    BID: {row['bid']}" if row.get('bid') else '')
        return f"{row['from']}  →  {row['to']}    {fmt_time(row)}", subject

    @staticmethod
    def preview_text(mail: dict) -> str:
        return decode_body(mail.get('msg', b''), mail.get('enc', 'Auto')).replace('\r\n', '\n').replace('\r', '\n')

    def _show_head(self, mail, row=None):
        first, second = self.head_texts(mail, self._item, self._own_for_times()) if mail else ('', '')
        self._head_from.configure(text=first)
        self._head_subj.configure(text=second)
        self.routes = rm.mail_route(mail, self._own_call(), (row or {}).get('partner', '')) if mail else []
        self._route.set_routes(self.routes)
        self._show_way(mail, row)
        self._show_incomplete(mail)

    def _show_incomplete(self, mail):
        """ B9: the red line when the core says the text is incomplete (an older core: no field, no line) """
        if mail and mail.get('text_incomplete') is True:
            self._incomplete.grid()
        else:
            self._incomplete.grid_remove()

    def _why_done(self, why, error, key):
        """ stage B: route_why came back - the way line gets the 'why' (still the same mail) """
        if self._closing or not self.winfo_exists():
            return
        rows = self.selected_rows()
        if len(rows) != 1 or dm.key_of(self._item, rows[0]) != key or error is not None:
            return
        self.why, self._why_key = (why if isinstance(why, dict) else {}), key
        self._show_way(self._mail, rows[0])

    def _show_way(self, mail, row=None):
        """ R50 stage A: the way line in the BBS folders, hidden elsewhere and without a mail """
        folder = fm.folder_of(self._item)
        parts = wy.way_parts(folder, row or {}, mail or {}, self._getTabStr,
                             lambda k, a: reason_text(self._getTabStr, k, a), fmt_time(row or {})) if mail else []
        # stage B: the why on a line of its own (at the end of the way line it was cut at 1280x720)
        why = wy.SEP.join(wy.why_parts(getattr(self, 'why', None), self._getTabStr)) if parts else ''
        self.way_help = hold_help(folder, row or {}, mail or {}, self._getTabStr) if parts else ''
        self.way_text = wy.SEP.join(parts) + (f"\n{self._getTabStr('mc_w_why_title')} {why}" if why else '')
        if parts:
            self._way.configure(text=f"{self._getTabStr('mc_w_title')} {self.way_text}")
            self._way.grid()
        else:
            self._way.configure(text='')
            self._way.grid_remove()

    def _toggle_route(self):
        """ E8: the way can be switched off when it is too tight """
        if self._route_var.get():
            self._route.grid()
        else:
            self._route.grid_remove()

    def _set_preview(self, text: str):
        self._preview.configure(state='normal')
        self._preview.delete('1.0', tk.END)
        if text:
            self._preview.insert('1.0', text)
        self._preview.configure(state='disabled')

    # ------------------------------------------------------------------ actions
    def _default_action(self) -> str:
        folder = fm.folder_of(self._item)
        return fm.A_EDIT if folder in ('drafts', 'templates') else fm.A_REPLY

    def usable_actions(self) -> frozenset:
        acts = set(fm.actions_for(self._item, len(self.selected_rows())))
        writer = self._writer()
        acts -= {a for a in WRITE_ACTIONS if not wm.can(writer, a)}
        if self._mail is None:                       # reply/forward/edit need the read mail
            acts -= {fm.A_REPLY, fm.A_FORWARD, fm.A_EDIT, fm.A_FROM_TEMPLATE}
        rows = self.selected_rows()
        if len(rows) != 1 or not wy.can_reroute(rows[0]):     # stage B: only a waiting entry moves
            acts.discard(fm.A_REROUTE)
        if wm.hold_state(self._item, rows) != wm.HOLD_OK:      # BBS-295 (b): only a mail with an open forward
            acts.discard(fm.A_HOLD)
        return frozenset(acts)

    def folder_buttons(self) -> tuple:
        """ the actions with a button in the chosen folder, in toolbar order """
        own = set(fm.FOLDER_ACTIONS.get(fm.folder_of(self._item), ())) | {fm.A_NEW}
        if not wm.can(self._writer(), fm.A_REROUTE):    # coordinator: no dead button before DEV-BBS' reroute
            own.discard(fm.A_REROUTE)
        return tuple(a for a, _k in TOOLBAR if a in own)

    def _update_buttons(self):
        shown = self.folder_buttons()
        if shown != self._shown_buttons:
            for btn in self._buttons.values():
                btn.pack_forget()
            for action in shown:
                self._buttons[action].pack(side=tk.LEFT, padx=(0, 2))
            self._shown_buttons = shown
        acts = self.usable_actions()
        for action, btn in self._buttons.items():
            btn.state(['!disabled'] if action in acts else ['disabled'])

    def _do(self, action: str):
        if action not in self.usable_actions():
            return
        if action in COMPOSE_ACTIONS:
            self._compose(action)
            return
        if action == fm.A_REROUTE:
            self.open_reroute()
            return
        self._write(action)

    def open_reroute(self):
        """ stage B: the one-time reroute dialog for the selected waiting entry """
        rows = self.selected_rows()
        if len(rows) != 1 or not wy.can_reroute(rows[0]):
            return None
        old = getattr(self, 'reroute_win', None)
        if old is not None and old.winfo_exists():
            old.destroy()
        from gui.msgcenter.reroute_win import RerouteDialog
        self.reroute_win = RerouteDialog(self, rows[0], self.why if self._why_key == dm.key_of(self._item, rows[0])
                                         else {})
        return self.reroute_win

    def _own_call(self) -> str:
        if self._port:
            return self._facade.own_call()      # bbs.compose_cfg (user), asked again every few seconds
        try:
            return str(self._facade.own_call() or '')       # the old facade of a test; NoClientRead: no client
        except (NoClient, AttributeError, TypeError):
            return ''

    def _compose(self, action: str):
        if self.newPMS_MSG_win is not None:
            try:
                self.newPMS_MSG_win.lift()
            except (AttributeError, tk.TclError):
                pass                        # closed meanwhile: nothing to bring up
            return
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        msg = compose_msg(action, self._mail or {}, self._own_call(), self._item, owner=self._root_win)
        BBS_newMSG(self, msg)

    def _write(self, action: str):
        from tkinter import messagebox
        writer = self._writer()
        plan = wm.write_plan(action, self._item, self.selected_rows())
        if not plan or not wm.can(writer, action):
            return
        if action in wm.ASK_FIRST and not messagebox.askyesno(
                self._getTabStr('mc_title'),
                f"{self._getTabStr(dict(TOOLBAR)[action])}: {len(self.selected_rows())}?", parent=self):
            return
        self._run_write(plan, on_done=self._write_done)

    def _write_done(self, result, error):
        if self._closing or not self.winfo_exists():
            return
        ok, text = result if error is None and result else (False, '')
        # the status line keeps the error until the next write (the 5 s refresh would wipe it)
        if not ok and str(text or '').startswith('bbs_hbh_'):
            text = self._getTabStr(text)                # BBS-295 (b): why the hold by hand was refused
        self._write_error = '' if ok else (text or self._getTabStr('mc_no_data'))
        self.on_bbsTab_select()

    # ------------------------------------------------------------------ address book (E7)
    def open_received_files(self):
        manager = getattr(self, 'toplevel_manager', None) or getattr(self._root_win, 'toplevel_manager', None)
        if manager is not None and hasattr(manager, 'open_window'):
            manager.open_window('pms_files')

    def open_address_book(self):
        win = getattr(self.toplevel_manager, 'addressbook_win', None)
        if win is not None:
            try:
                win.lift()
                return
            except tk.TclError:
                pass                                # closed meanwhile: open a new one
        from gui.msgcenter.addressbook_win import AddressBookWin
        AddressBookWin(self._root_win, on_mail_to=self.mail_to)

    def _add_sender(self, shown_from: str):
        """ row menu: the sender into the address book (facade addressbook.add_sender, R62b USERDB-80); the
            status line and an open address book window follow its job_done """
        from UserDB.addressbook_fields import split_address
        if not shown_from:
            return

        def done(ok, _error):
            if not ok or not self.winfo_exists():
                return
            self._status.configure(text=self._getTabStr('mc_ab_added').format(split_address(shown_from)[0]))
            win = getattr(self.toplevel_manager, 'addressbook_win', None)
            if win is not None and hasattr(win, 'refresh'):
                win.refresh()
        core_call_then(self._root_win, 'addressbook.add_sender', done, from_address=shown_from)

    def mail_to(self, address: str):
        """ address book 'mail to ...': a new mail with the To field filled in """
        if self.newPMS_MSG_win is not None:
            self._compose(fm.A_NEW)                 # brings the open one up
            return
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        alive = not self._closing and self.winfo_exists()
        msg = compose_msg(fm.A_NEW, {}, self._own_call() if alive else '', owner=self._root_win)
        call, _sep, route = str(address or '').partition('@')
        msg.update(to_call=call, to_bbs=route)
        # GUI-210 (a): the address book outlives the center - then the main window is the compose window's parent
        BBS_newMSG(self if alive else self._root_win, msg)

    # ------------------------------------------------------------------ close
    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self:
            return
        self._stop()

    def _stop(self):
        self._closing = True
        for attr in ('_poll_id', '_refresh_id', '_read_timer'):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass                    # already ran or window gone
                setattr(self, attr, None)
        self._runner.stop(self)             # jobs on their way are dropped in the Tk thread
        close = getattr(getattr(self, '_write_facade', None), 'close', None)
        if callable(close):
            close()                         # TW-158: the write time-outs go with the window
        if self._port:
            self._facade.close()            # a slow answer after this calls nothing

    def destroy_win(self):
        self._stop()
        super().destroy_win()

    def show(self, folder: str):
        """ open at a folder (menu 'open at ...', side panel) """
        if folder in fm.FOLDER_IDS or folder.startswith((fm.RUBRIC_PREFIX, fm.PARTNER_PREFIX, fm.THEME_PREFIX)):
            self._item = folder
            if self._tree.exists(folder):
                self._tree.selection_set(folder)
                self._tree.see(folder)              # opens a closed parent: the chosen folder is visible
            self._load_list()
