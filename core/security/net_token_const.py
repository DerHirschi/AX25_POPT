"""
The form of an address token of the security area over the remote GUI (R80, net_mask): '***#' + 10 hex digits.
Constants only - the GUI (gui/security/model.py) tells a token from an address with them without loading
net_mask (module state: the key and the tokens handed out). Standard library only (Python >= 3.8).
"""
import re

TOKEN_HEAD = '***#'
TOKEN_RE = re.compile(r'\*\*\*#([0-9a-f]{10})')
