"""
PRIO 67 stage 2: right-click actions of the security window tables (DEV-Security).

User rules: a menu copies, opens, filters or shows - never bans, deletes or sends (those stay buttons with a
question; 'Ban this IP …' only opens the bans form, filled in). A right click does not change the selection.
Masked hosts ('host-…', mask_host) and '–' are no address: the address actions are grey for them, copying
copies the shown text as it is (the base menu of guiCL_row_menu).

Entries for SortableTree.row_menu: ('action', label, callback(iid), enabled(values)); the callbacks read the
shown value of a column of that row (tree.set), never a hidden one. Tk-free helpers (is_address,
rule_of_kind_label) are tested without a display.
"""
import ipaddress

from core.security.rules import RULE_DEFS
from gui.security import model
from gui.security.model import tr


def is_address(text) -> bool:
    """ an IP address or network as shown (a masked host or '–' is not) """
    text = str(text or '').strip()
    if not text:
        return False
    try:
        ipaddress.ip_network(text, strict=False)
    except ValueError:
        return False
    return True


def host_of(text) -> str:
    """ the single address of a shown value ('192.0.2.7', '192.0.2.7/32'), '' for a wider net or no address:
        the events search compares addresses, a net would find nothing """
    text = str(text or '').strip()
    if model.is_token(text):
        return text     # R80: a masked address (remote admin without TLS) - the core resolves it in the command
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError:
        return ''
    return str(net.network_address) if net.num_addresses == 1 else ''


def is_call(text) -> bool:
    text = str(text or '').strip()
    return bool(text) and text not in ('–', '-', '*') and ' ' not in text


def rule_of_kind_label(label, s=tr) -> str:
    """ the rule an event kind belongs to, from the shown kind ('<symbol> <label>'), '' if none """
    label = str(label or '').strip()
    if not label:
        return ''
    for rule_id, rule in RULE_DEFS.items():
        for kind in rule.get('events', ()):
            name = model.kind_label(kind, s)
            if name and (label == name or label.endswith(' ' + name)):
                return rule_id
    return ''


def _value(tree, iid, column) -> str:
    try:
        return str(tree.tree.set(iid, column) or '').strip()
    except Exception:       # noqa: BLE001 - row gone between click and choice: nothing to do
        return ''


def _col(column, test):
    return lambda values: test(values.get(column, ''))


# ------------------------------------------------------------------ entries
def events_of_ip(win, tree, column='ip') -> tuple:
    return ('action', tr('sec_menu_filter_ip'),
            lambda iid: win.show('events', search=host_of(_value(tree, iid, column)), service=''),
            _col(column, lambda v: bool(host_of(v))))


def ban_form(win, tree, column='ip') -> tuple:
    """ 'Ban this IP …': only opens the bans form with the address filled in (the button there bans) """
    return ('action', tr('sec_menu_ban_ip'),
            lambda iid: win.show('bans', target=host_of(_value(tree, iid, column))),
            _col(column, lambda v: bool(host_of(v))))


def has_host(values, column='ip') -> bool:
    return bool(host_of(values.get(column, '')))


def ip_entries(win, tree, column='ip') -> list:
    return [events_of_ip(win, tree, column), show_ban(win, tree, column), ban_form(win, tree, column)]


def show_ban(win, tree, column='ip') -> tuple:
    """ 'Show the ban of this address' (bans tab, the row selected when it is banned) """
    return ('action', tr('sec_menu_show_ban'),
            lambda iid: win.show('bans', select=host_of(_value(tree, iid, column))), _col(column, lambda v: bool(host_of(v))))


def events_of_service(win, tree, column='service', of_iid=None) -> tuple:
    """ events tab filtered to the service of the row. of_iid(iid) -> service for rows whose column shows more """
    def service(iid):
        return of_iid(iid) if of_iid is not None else _value(tree, iid, column)
    return ('action', tr('sec_menu_events_service'),
            lambda iid: win.show('events', search='', service=service(iid)),
            _col(column, lambda v: bool(str(v or '').strip()) and str(v).strip() != '–'))


def rule_of_event(win, tree, column='kind') -> tuple:
    """ 'Show the rule of this event' (rules tab, the rule selected); grey for kinds without a rule """
    def show(iid):
        rule = rule_of_kind_label(_value(tree, iid, column))
        if rule:
            win.show('rules', select=rule, section='rules')
    return ('action', tr('sec_menu_rule_of_event'), show, _col(column, lambda v: bool(rule_of_kind_label(v))))


def open_userdb(win, tree, column='call') -> tuple:
    """ 'Open in user DB' on a call column (shared action of guiCL_row_menu) """
    def show(iid):
        from gui.gui_classes.guiCL_row_menu import open_userdb as _open
        root = getattr(win, '_gui_root', None)
        if root is not None:
            _open(root, _value(tree, iid, column).split('|')[-1])
    def known(value) -> bool:      # P149: greyed for a call without entry
        root = getattr(win, '_gui_root', None)
        call = str(value or '').split('|')[-1]
        if root is None or not is_call(value):
            return False
        from gui.gui_classes.guiCL_row_menu import userdb_known
        return userdb_known(root, call)
    return 'action', tr('rm_open_userdb'), show, _col(column, known)

