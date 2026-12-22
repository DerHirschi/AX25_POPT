"""
Text of a stored mail for the reading pane (U5 (a), BBS>WEB-11), display only - the DB stays as it is.

Mails stored before F1 (3b290bd8) without a blank line after the R: lines have their whole text in the
'header' column and an empty 'msg'. The rule lives in the BBS: bbs.bbs_fnc.display_body (DEV-BBS, d4fdf0cd);
this module only re-exports it, so box and web can never drift apart.
"""
from bbs.bbs_fnc import display_body

__all__ = ['display_body']
