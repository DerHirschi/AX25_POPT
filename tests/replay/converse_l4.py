"""
PRIO 178 (KOORDINATION>TESTWACHE-144): converse host links of the replay corpus back to host lines.

converse.jsonl (AGENTS/tools/replay_anon.py --converse-calls): the converse host link inside NET/ROM L4, one line per
host line, svc "converse_l4":
    {"t", "dir", "svc", "peer", "frame": {"l4": [ci, cid], "origin": "MD5AAA", "dest": "MD5AAB",
                                          "cmd": "host_<name>" | "host_?" | "<user word>" | "?", "args": [...]}}
    or "text": form (a line that is no host line), or "gap_frames": n (L4 frames missing: the parser started anew)
Argument kinds as the tool writes them (replay_anon.HOST_ARGS): a name (pseudonym, [pseudonym, ssid] or
[name, host] for name@host), a number (exact), flags (list of single characters), a form {len, cls, ...} (text).

    circuit(rec)        the key of one L4 circuit direction (origin, dest, ci, cid)
    wire(frame)         the host line as bytes (without CR) or None (no host line: text, user word, gap)
    filler(form)        a made-up text of the form's length and classes (never the original)

The made-up text only keeps the length and the blanks of a form: what the engine parses (name, number, flags) stays
exact, a text is filler. Tk-free, standard library only (Python >= 3.8).
"""
PREFIX = b'/\xff\x80'
CLS_CHAR = (('lower', 'x'), ('upper', 'X'), ('digit', '7'), ('punct', '.'), ('hi', '\xe4'))


def circuit(rec: dict) -> tuple:
    f = rec.get('frame') or {}
    l4 = f.get('l4') or [0, 0]
    return str(f.get('origin', '')), str(f.get('dest', '')), int(l4[0]), int(l4[1])


def filler(form, word: bool = False) -> str:
    """ length and character classes of the form; blanks spread over the text (none for a word) """
    if not isinstance(form, dict):
        return ''
    n = max(0, int(form.get('len', 0)))
    cls = dict(form.get('cls') or {})
    spaces = 0 if word else int(cls.pop('space', 0))
    chars = []
    for key, ch in CLS_CHAR:
        chars += [ch] * int(cls.get(key, 0))
    chars = (chars or ['x']) * (n // max(len(chars), 1) + 1)
    body = chars[:max(n - spaces, 0)]
    if spaces and body:
        step = max(len(body) // (spaces + 1), 1)
        for k in range(spaces, 0, -1):
            body.insert(min(k * step, len(body)), ' ')
    text = ''.join(body)[:n] if n else ''
    return text.strip() if not word else text.replace(' ', 'x')


def _name(value) -> str:
    if isinstance(value, str):
        return value.lower()
    if isinstance(value, list) and len(value) == 2:
        if isinstance(value[1], int):
            return f'{str(value[0]).lower()}-{value[1]}' if value[1] else str(value[0]).lower()
        return f'{_name(value[0])}@{_name(value[1])}'
    if isinstance(value, dict):
        return filler(value, word=True).lower()
    return str(value)


def _arg(value, last: bool) -> str:
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dict):
        return filler(value, word=not last)
    if isinstance(value, list) and value and all(isinstance(c, str) and len(c) == 1 for c in value):
        return ''.join(value)                       # flags (HOST features, MODE)
    return _name(value)


NAME_KINDS = {'away': 'nn', 'cmsg': 'n', 'dest': 'n', 'host': 'n', 'invi': 'nn', 'link': 'nn', 'oper': 'n.n',
              'rout': 'nn', 'topi': 'nn', 'uadd': 'nnn', 'udat': 'nn', 'umsg': 'nn', 'user': 'nn'}


def wire(frame: dict):
    cmd = str(frame.get('cmd', ''))
    if not cmd.startswith('host_'):
        return None
    name = cmd[5:]
    args = list(frame.get('args') or [])
    if name == '?':
        # the tool writes the unknown word's form ('word', since 29.12.); a made-up word never matches a command
        word = 'zq' + (filler(frame['word'], word=True) if isinstance(frame.get('word'), dict) else '')[:13]
        rest = filler(args[0]) if args else ''
        return PREFIX + (word.upper() + (' ' + rest if rest else '')).encode('latin-1', 'replace')
    kinds = NAME_KINDS.get(name, '')
    parts = []
    for k, value in enumerate(args):
        if k < len(kinds) and kinds[k] == 'n':
            parts.append(_name(value))
        else:
            parts.append(_arg(value, k == len(args) - 1))
    line = name.upper() + (' ' + ' '.join(parts) if parts else '')
    return PREFIX + line.encode('latin-1', 'replace')
