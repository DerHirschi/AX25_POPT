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

Language packs (cfg/lang_packs.py, data files, never code):

  areas_current()       {key: area} of today's tables (area = module name without 'string_tab_', 'base')
  write_pack(folder, info, texts_by_area)
                        writes _info.lang and <area>.lang in the checked data form
  pack_report(folder)   header, share translated (text there and not the EN text), placeholders against EN,
                        keys EN does not know

Usage (in the PoPT folder):
    python tools/lang_gen.py check          report of today's tables, exit 1 on key or DE/EN gaps
    python tools/lang_gen.py check --all    also list every key with a placeholder difference
    python tools/lang_gen.py check --pack <folder>
                                            report of one language pack (exit 1 if the pack is refused)
    python tools/lang_gen.py dummy <target folder> [--code xx] [--name NAME] [--flag XX] [--index N]
                                            English template pack: all areas and keys, texts = EN;
                                            index: the next free one from 11 (data/lang and 0-10)
"""
import glob
import importlib
import os
import re
import sys

BUILTIN_INDEX = range(11)       # DE 0 .. ESP 10 (cfg/constant.LANG_IND), never given to a new pack
FIRST_FREE = 11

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


def areas_current() -> dict:
    """ {key: area} for today's STR_TABLE: the module table whose row object is the effective one (the last
    update() wins), else 'base' (cfg/string_tab.py itself, its rows are rebuilt with the ESP column) """
    from cfg.string_tab import STR_TABLE
    found = {}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for path in sorted(glob.glob(os.path.join(root, 'cfg', 'string_tab_*.py'))):
        name = os.path.basename(path)[:-3]
        area = name[len('string_tab_'):].lower()
        try:
            mod = importlib.import_module('.'.join(('cfg', name)))   # no 'cfg.' literal: exe_hiddenimports
        except Exception:       # noqa: BLE001  a helper module that does not import alone: no area of its own
            continue
        for var, table in vars(mod).items():
            if var.startswith('STR_TABLE') and isinstance(table, dict):
                for key, row in table.items():
                    if STR_TABLE.get(key) is row:
                        found[key] = area
    return {key: found.get(key, 'base') for key in STR_TABLE}


def _area_name(area: str) -> str:
    return re.sub(r'[^a-z0-9_]', '_', area.lower())[:40] or 'base'


def write_pack(folder: str, info: dict, texts_by_area: dict):
    """ _info.lang + <area>.lang, keys in the given order; repr keeps every escape. The result is read back by
    cfg.lang_packs (the test checks the round trip) """
    from cfg.lang_packs import EXT, INFO_FILE
    os.makedirs(folder, exist_ok=True)
    head = '# PoPT language pack - data only, never code (doc/specs/sprachpakete.md, doc/anleitungen/sprachpaket_neu.md)\n'
    with open(os.path.join(folder, INFO_FILE), 'w', encoding='utf-8') as f:
        f.write(head + 'INFO = {' + ', '.join(f'{k!r}: {info[k]!r}' for k in ('code', 'name', 'flag', 'index'))
                + '}\n')
    for area, texts in texts_by_area.items():
        lines = [head, 'TEXTS = {\n'] + [f'    {k!r}: {v!r},\n' for k, v in texts.items()] + ['}\n']
        with open(os.path.join(folder, _area_name(area) + EXT), 'w', encoding='utf-8') as f:
            f.writelines(lines)


def next_index(root: str) -> int:
    from cfg.lang_packs import discover
    used = set(BUILTIN_INDEX) | set(discover(root)[0])
    idx = FIRST_FREE
    while idx in used:
        idx += 1
    return idx


def dummy_pack(target: str, code='xx', name='Dummy (English)', flag='XX', index=None, lang_root=None):
    """ the English template: every area and key with the EN text. target/<code>/ must not exist yet """
    from cfg.lang_packs import read_info
    folder = os.path.join(target, code)
    if os.path.exists(folder):
        raise FileExistsError(folder)
    root = lang_root or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'lang')
    index = next_index(root) if index is None else int(index)
    en = load_current()['en']
    by_area = {}
    for key, area in areas_current().items():
        by_area.setdefault(area, {})[key] = en.get(key)
    write_pack(folder, {'code': code, 'name': name, 'flag': flag, 'index': index}, by_area)
    return read_info(folder)            # the template must pass the loader's own checks


def pack_report(folder: str, ref: dict = None) -> dict:
    """ {'info', 'translated', 'total', 'placeholder', 'unknown'} of one pack against EN (ref: {key: text},
    default today's EN); 'error' instead if the header is refused """
    from cfg.lang_packs import PackError, load_texts, read_info
    try:
        info = read_info(folder)
    except (PackError, OSError, UnicodeDecodeError) as ex:
        return {'error': str(ex)}
    ref = load_current()['en'] if ref is None else ref
    own = load_texts(info)
    done = [k for k, v in ref.items() if (own.get(k) or '').strip() and own[k] != v]
    ph = sorted(k for k in own if k in ref and placeholders(own[k]) != placeholders(ref[k]))
    return {'info': info, 'translated': len(done), 'total': len(ref), 'placeholder': ph,
            'unknown': sorted(set(own) - set(ref))}


def _opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
    return default


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ['dummy'] and len(args) > 1:
        info = dummy_pack(args[1], code=_opt(args, '--code', 'xx'), name=_opt(args, '--name', 'Dummy (English)'),
                          flag=_opt(args, '--flag', 'XX'), index=_opt(args, '--index'))
        print(f"template written: {info.path} (code {info.code}, index {info.index})")
        return 0
    if args[:1] == ['check'] and '--pack' in args:
        rep = pack_report(_opt(args, '--pack', ''))
        if 'error' in rep:
            print('ERROR pack refused:', rep['error'])
            return 1
        info = rep['info']
        pct = 100.0 * rep['translated'] / rep['total'] if rep['total'] else 0.0
        print(f"{info.code} '{info.name}' index {info.index}: {rep['translated']} of {rep['total']} "
              f"translated ({pct:.1f} %), placeholder diff {len(rep['placeholder'])}, unknown keys "
              f"{len(rep['unknown'])}")
        for key in rep['placeholder'] + rep['unknown']:
            print('    ', key)
        return 0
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
    # GCV-93 (blackbox E17.30): 'python tools/lang_gen.py ...' as in sprachpaket_neu.md, without PYTHONPATH -
    # the script's folder is tools/, cfg lives one up (as tools/popt_dbtool.py)
    _ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    sys.exit(main())
