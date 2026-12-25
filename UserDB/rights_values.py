"""
Values of the rights tab, pure (split from UserDB/rights_manager.py, KOORDINATION>USERDB-72 R58, no change of
logic): the User-DB window imports them without the core. UserDB.rights_manager imports every name back.
No import, no state (tests/test_import_allowed_pure.py).
"""
CUSTOM_CLI_RIGHTS = 2      # version of the routing/IP commands merged into custom rights
# N54: PRP admin only for the level 'admin' (or custom rights per call that name it / 'all'), never through
# with_login or 'all' of another level, never automatically with the PRP login.
PRP_ADMIN_LEVEL = 'admin'
# U17: levels the rights editor must not delete or rename (every fallback ends there); moved from
# UserDB/rights_manager.py (R62b), which imports them back.
# R-M2: the anonymous telnet guest has a fixed level of its own (cliMain._fixed_rights_level)
TELNET_GUEST_LEVEL = 'telnet_guest'
# N54: 'minimal' holds stations the sysop restricted (old 'guest'); 'telnet_guest' is the fixed level above
PROTECTED_LEVELS = ('guest', 'minimal', TELNET_GUEST_LEVEL)
_PROTECTED_ERROR = {'minimal': 'error_level_minimal_protected',
                    TELNET_GUEST_LEVEL: 'error_level_telnet_guest_protected'}


def level_edit_error(level: str, default_level: str, delete: bool) -> str:
    """ Why a level must not be renamed/deleted in the rights editor: string-tab key, '' = allowed. """
    if level in PROTECTED_LEVELS:
        return _PROTECTED_ERROR.get(level, 'error_level_guest_protected')
    if delete and level == default_level:
        return 'error_delete_standard_level'
    return ''


def rights_to_store(chosen, shown_inherited=None):
    """ What the rights tab stores. shown_inherited: the inherited rights the tab showed for an entry without
    own rights (level name or custom dict), else None. Saved unchanged -> None ('not set', follows the base
    call / default level). R17b U-S1: any choice the sysop made is stored explicitly - also a level equal to
    the inherited one, so a later raise of the base call does not raise the SSID silently. """
    if shown_inherited is None:
        return chosen
    if isinstance(chosen, str) and isinstance(shown_inherited, str):
        return None if chosen == shown_inherited else chosen
    if isinstance(chosen, dict) and isinstance(shown_inherited, dict):
        same = all(set(chosen.get(k, [])) == set(shown_inherited.get(k, [])) for k in ('no_login', 'with_login'))
        return None if same else chosen
    return chosen
