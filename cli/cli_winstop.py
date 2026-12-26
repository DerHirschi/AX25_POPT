"""
Name exchange with WinSTOP stations (planung/WINSTOP_ANALYSE.md 3.2, coordinator R39/R40).

WinSTOP has no #NAM#-style lines; it works with plain remote commands:
    '?' in its station ID     it does not know our name -> we send //N (as before), //QTH, //LOC
    //SI (//PERSONAL)         request; the answer is lines //NAME, //CITY or //QTH, //LOCATOR or //LOC
    //CITY, //LOCATOR         long forms of QTH and LOC (hidden commands in cli_cmd_userDB)
    //TEL, //BIRTHDAY, //GEB  private data: ignored without a word, nothing stored

Switches per station: key 'stat_parm_winstop' (optional, a dict), see DEFAULTS.
Only the own name, QTH and locator are ever sent; incoming lines only fill the sender's own entry.
"""

WINSTOP_KEY = 'stat_parm_winstop'

DEFAULTS = {
    'qth':       True,      # with '?': send //QTH <qth>
    'loc':       True,      # with '?': send //LOC <locator>
    'si_ask':    True,      # WinSTOP peer, User-DB lacks its name/QTH/locator: send //SI once
    'si_answer': True,      # answer an incoming //SI
    'all_sysop': False,     # //QTH and //LOC to every SYSOP ID (PoPT, TOP ...), not only WinSTOP
}

LOC_LEN = 6                 # locator length for non-PoPT stations (as with #LOC#)


def winstop_cfg(stat_cfg) -> dict:
    """ The switches of a station; unknown keys and non-bool values fall back to DEFAULTS. """
    out = dict(DEFAULTS)
    raw = (stat_cfg or {}).get(WINSTOP_KEY) if hasattr(stat_cfg, 'get') else None
    if isinstance(raw, dict):
        for k in DEFAULTS:
            if isinstance(raw.get(k), bool):
                out[k] = raw[k]
    return out


def normalize_winstop_cfg(raw) -> dict:
    """ For saving: only the known keys, bool values """
    return winstop_cfg({WINSTOP_KEY: raw})


def is_winstop(ident) -> bool:
    """ A WinSTOP user terminal ({WinSTOP-..}); not its node, box or converse """
    return (getattr(ident, 'typ', '') == 'SYSOP'
            and str(getattr(ident, 'software', '')).startswith('WinSTOP'))


def _loc_for(ident, loc: str) -> str:
    if getattr(ident, 'software', None) == 'PoPT':
        return loc
    return loc[:LOC_LEN]


# node software that takes a bare 'N <name>' as the name of the calling station (B-0564: empty until confirmed by
# its handbook or a capture; PoPTNode reads N as NODES)
NODE_NAME_SW = ()


def name_lines(ident, name: str, qth: str, loc: str, cfg: dict) -> str:
    """ What to send when a SYSOP/NODE ID says '?' (our name unknown). '' = nothing.
        NODE: 'N <name>' as before. SYSOP: '//N <name>' as before, plus //QTH and //LOC
        to WinSTOP (or to every SYSOP ID with all_sysop). CONVERS, BBS: never anything. """
    typ = getattr(ident, 'typ', '')
    name, qth, loc = (str(v or '').strip() for v in (name, qth, loc))
    if typ == 'NODE':
        # B-0564 (KOORDINATION>CORE-127): a bare 'N <name>' only to node software known to read it as its name.
        # A node CLI without prefix reads 'N' as NODES (PoPT's own: 'No entry for', two nodes then flooded each
        # other); none is confirmed yet, so nothing goes out
        if getattr(ident, 'software', '') in NODE_NAME_SW:
            return f'\rN {name}\r' if name else ''
        return ''
    if typ != 'SYSOP':
        return ''
    lines = []
    if name:
        lines.append(f'//N {name}')
    if is_winstop(ident) or cfg.get('all_sysop'):
        if qth and cfg.get('qth'):
            lines.append(f'//QTH {qth}')
        if loc and cfg.get('loc'):
            lines.append(f'//LOC {_loc_for(ident, loc)}')
    if not lines:
        return ''
    return '\r' + '\r'.join(lines) + '\r'


def needs_si(ident, user_db_ent, cfg: dict) -> bool:
    """ Ask a WinSTOP peer with //SI: only if switched on and its name, QTH or locator is missing """
    if not cfg.get('si_ask') or not is_winstop(ident) or user_db_ent is None:
        return False
    return not all(str(getattr(user_db_ent, f, '') or '').strip() for f in ('Name', 'QTH', 'LOC'))


def si_answer(ident, name: str, qth: str, loc: str, cfg: dict) -> str:
    """ Answer to //SI: the lines the asking station can run itself. '' if switched off or nothing set. """
    if not cfg.get('si_answer'):
        return ''
    lines = []
    name, qth, loc = (str(v or '').strip() for v in (name, qth, loc))
    if name:
        lines.append(f'//NAME {name}')
    if qth:
        lines.append(f'//QTH {qth}')
    if loc:
        lines.append(f'//LOC {_loc_for(ident, loc)}')
    if not lines:
        return ''
    return '\r' + '\r'.join(lines) + '\r'
