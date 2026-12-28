#!/usr/bin/env python3
"""
Language pack tool, PRIO 134 (doc/specs/sprachpakete_skizze.md). Stage S0: checks only, independent of the
later layout of the packs. The string tables are not touched.

The checks work on a plain form: {code: {key: text or None}} with code = LANG_IND key in lower case ('de',
'en', ..., 'esp'). load_current() builds that form from today's STR_TABLE (tuples by position); the later
packs (cfg/lang) give the same form, so the checks stay.

  key_diff(langs)       keys a language has more or less than EN
  check(langs)          per language: missing, None or empty texts, placeholders that differ from EN
  resolve(langs, key, code)
                        the text a user of 'code' sees: chosen language -> EN -> DE -> the key itself
                        (decision of the coordination R75, as get_strTab today: EN first)

Usage (in the PoPT folder):
    python tools/lang_gen.py check          report of today's tables, exit 1 on key or DE/EN gaps
    python tools/lang_gen.py check --all    also list every key with a placeholder difference
"""
import re
import sys

FALLBACK = ('en', 'de')         # after the chosen language, in this order
REQUIRED = ('de', 'en')         # must be complete: they are the fallback
# '{}', '{0}', '{name}', '{name:>5}' - not '{{' / '}}' (literal braces)
_FIELD = re.compile(r'(?<!\{)\{([A-Za-z_0-9]*)(?:[:!][^{}]*)?\}(?!\})')
_VAR = re.compile(r'\$[A-Za-z][A-Za-z0-9_]*')


def load_current() -> dict:
    """ today's STR_TABLE as {code: {key: text}}; the position in the tuple is LANG_IND """
    from cfg.constant import LANG_IND
    from cfg.string_tab import STR_TABLE
    langs = {}
    for name, idx in LANG_IND.items():
        code = name.lower()
        langs[code] = {key: (row[idx] if idx < len(row) else None) for key, row in STR_TABLE.items()}
    return langs


def placeholders(text) -> tuple:
    """ (sorted fields, sorted $vars) of a text; positional '{}' count as '' each """
    if not isinstance(text, str):
        return (), ()
    return tuple(sorted(_FIELD.findall(text))), tuple(sorted(_VAR.findall(text)))


def key_diff(langs: dict, ref: str = 'en') -> dict:
    """ {code: {'missing': [...], 'extra': [...]}} for every language whose keys differ from ref """
    base = set(langs.get(ref, {}))
    out = {}
    for code, texts in langs.items():
        keys = set(texts)
        missing, extra = sorted(base - keys), sorted(keys - base)
        if missing or extra:
            out[code] = {'missing': missing, 'extra': extra}
    return out


def check(langs: dict, ref: str = 'en') -> dict:
    """ {code: {'empty': [keys None or blank], 'placeholder': [keys whose fields/$vars differ from ref]}} """
    base = langs.get(ref, {})
    out = {}
    for code, texts in langs.items():
        empty, ph = [], []
        for key, text in texts.items():
            if not isinstance(text, str) or not text.strip():
                empty.append(key)
            elif code != ref and key in base and placeholders(text) != placeholders(base[key]):
                ph.append(key)
        out[code] = {'empty': sorted(empty), 'placeholder': sorted(ph)}
    return out


def resolve(langs: dict, key, code: str):
    """ text for 'code': the chosen language, then FALLBACK, then the key; None or blank counts as missing """
    if not key:
        return key
    for lang in (code,) + FALLBACK:
        text = langs.get(lang, {}).get(key)
        if isinstance(text, str) and text.strip():
            return text
    return key


def problems(langs: dict) -> list:
    """ the hard errors: key differences and gaps in DE/EN (what 'check' exits 1 on) """
    errs = [f"{code}: {len(d['missing'])} keys missing, {len(d['extra'])} extra"
            for code, d in sorted(key_diff(langs).items())]
    rep = check(langs)
    errs += [f"{code}: {len(rep[code]['empty'])} empty texts" for code in REQUIRED
             if code in rep and rep[code]['empty']]
    return errs


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != 'check':
        print(__doc__)
        return 2
    langs = load_current()
    rep = check(langs)
    print(f"keys (EN): {len(langs.get('en', {}))}")
    for code, r in rep.items():
        print(f"{code:4} empty {len(r['empty']):5}  placeholder diff {len(r['placeholder']):5}")
        if '--all' in args:
            for key in r['placeholder']:
                print(f"     {key}")
    errs = problems(langs)
    for e in errs:
        print('ERROR', e)
    return 1 if errs else 0


if __name__ == '__main__':
    sys.exit(main())
