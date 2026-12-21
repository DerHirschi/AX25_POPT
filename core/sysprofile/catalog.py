"""
Catalogs of the system profiles (PRIO 62, owner DEV-CLI; sketch planung/SYSTEMPROFILE/SKIZZE.md §2.1, §10.2a,
§10.3a, inventory §13.2/§13.4). Shared by the profiles (cfg/sysprofile/*.ini), the network inventory and the
recognisers in the code. New values only through DEV-CLI, so that recognition and answer fit together.

A value that is not in its catalog is dropped by the loader (logged once per file): the profile then has
no value for it, and the code keeps its safe default. For the login that means: no answer (§10.2a).
"""

FORMAT_VERSION = 1              # [profile] format: a higher number is refused (sketch §11.2)

# [profile] family: software family (inventory net_node_profile.sw_family)
SW_FAMILIES = frozenset((
    'BPQ', 'XROUTER', 'TNN-CB', 'TNN-BCM', 'TNN', 'FBB', 'OPENBCM', 'BAYCOM', 'POPT', 'FLEXNET', 'JNOS',
    'XNET', 'URONODE', 'OTHER',
))

# [profile] role
ROLES = frozenset(('NODE', 'BBS', 'SYSOP', 'CONV', 'DIGI'))

# [prompt] style: form of the prompt of the remote station (inventory §13.4; 'bbs' split, sketch §10.3a)
PROMPT_STYLES = frozenset((
    'gt',           # CALL>
    'alias_gt',     # ALIAS:CALL> or CALL:ALIAS>
    'tnn_de',       # USER de NODE (HH:MM)>
    'two_line',     # a line with date, time and USER@NODE, then a line with only '>'
    'brace',        # ALIAS:CALL} at the start of every answer, no prompt at the end
    'tnn_mod',      # *** USER de NODE ==>
    'xnet',         # (NEIGHBOUR) USER de NODE>> or =>
    'arrow',        # =>
    'bcm',          # mailbox prompt ending in -->
    'fbb',          # mailbox prompt with a list of choices before >
    'bpq_bbs',      # de BBSCALL> (the call may differ from the called station)
    'unknown',
))

# [prompt] reply_prefix: prefix of every answer
REPLY_PREFIXES = frozenset(('none', 'alias_gt', 'alias_brace'))
LINE_ENDS = frozenset(('CR', 'CRLF', 'LF'))
CHARSETS = frozenset(('ascii', 'cp437', 'latin1', 'utf8'))

# [login] style: what the login challenge looks like (CLI>USERDB-5). The answer stays code (login_pw).
LOGIN_STYLES = frozenset((
    'tnn_pos', 'fbb_pos_md5', 'bpq_password', 'bpq_sysoph', 'xrouter_matrix', 'popt_legacy', 'none',
))

# [login] keys besides style (CLI>USERDB-5, sketch §10.2a); the procedure itself stays code (login_pw)
ANSWER_FORMS = frozenset(('chars',          # only the characters (TNN, OpenBCM, PoPT)
                          'cmd_chars'))     # login command, blank, characters (BPQ 'PASSWORD <5 chars>')
PROMPT_ENDS = frozenset(('>', '}'))
YES_NO = frozenset(('yes', 'no'))

# [detect]: keys and comparisons (no regex in profiles, sketch §2.1)
DETECT_KEYS = ('banner', 'ident', 'sid', 'nr_type', 'version')
DETECT_OPS = frozenset(('startswith', 'contains', 'endswith', 'equals'))
VERSION_OPS = frozenset(('after',))

# (section, key) -> catalog; checked by the loader
CATALOG_KEYS = {
    ('profile', 'family'): SW_FAMILIES,
    ('profile', 'role'): ROLES,
    ('prompt', 'style'): PROMPT_STYLES,
    ('prompt', 'reply_prefix'): REPLY_PREFIXES,
    ('prompt', 'line_end'): LINE_ENDS,
    ('prompt', 'charset'): CHARSETS,
    ('login', 'style'): LOGIN_STYLES,
    ('login', 'answer_form'): ANSWER_FORMS,
    ('login', 'prompt_end'): PROMPT_ENDS,
    ('login', 'fill_ok'): YES_NO,
    ('login', 'fake_answers_ok'): YES_NO,
    ('login', 'leading_zero'): YES_NO,
    ('login', 'md5'): YES_NO,
}

# sections a profile may have (sketch §2.1); others are dropped
SECTIONS = frozenset((
    'profile', 'detect', 'prompt', 'connect', 'login', 'commands', 'forward', 'converse', 'features', 'quirks',
))
