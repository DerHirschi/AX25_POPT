"""Long fit modules split into parts (KOORDINATION>GUI-2-61, user 24.12.: no test module longer than 5 min in a
block; suite_split.sh splits by module only). A long test runs its slice part(items, PART) of the pages, themes or
languages; the module <base>.py runs part 1, <base>_p2.py ... <base>_p<n>.py the others with the same tests.
The parts together check exactly what the one module did; check_parts() keeps it that way."""
import os

ENV = 'POPT_FUNK_FIT_PART'      # 'i.n': run part i of n (1-based) - see env_part()
_THEMES_SPLIT = []              # set while fit_themes.each_theme runs its theme slice (then the languages stay whole)

HERE = os.path.dirname(os.path.abspath(__file__))


def part(items, which) -> list:
    """ slice of items for which = (index, count): every count-th item from index on """
    index, count = which
    return list(items)[index::count]


def check_parts(test, base: str, count: int):
    """ every part module <base>_p2 ... <base>_p<count> exists and runs its own part, none beyond count """
    import importlib
    for n in range(2, count + 1):
        name = f'{base}_p{n}'
        test.assertTrue(os.path.isfile(os.path.join(HERE, name + '.py')), name)
        parts = {getattr(c, 'PART', None) for c in vars(importlib.import_module(name)).values()
                 if isinstance(c, type) and hasattr(c, 'PART')}
        test.assertEqual(parts, {(n - 1, count)}, name)
    test.assertFalse(os.path.isfile(os.path.join(HERE, f'{base}_p{count + 1}.py')), f'{base}_p{count + 1}')


def env_part():
    """ (index, count) from POPT_FUNK_FIT_PART='i.n' (1 <= i <= n), None without it (B: a slow test host - Mac, Pi -
    runs one long fit module in n blocks of <= 5 min; pi_suite passes only [A-Za-z0-9_.-], hence the dot).
    fit_themes.each_theme then runs every n-th theme, a module without it every n-th language of
    settings_fit_base.all_langs(); the n parts together check exactly what one run does (test_fit_parts_env_r82).
    A bad value is an error, not a silent full run. """
    value = os.environ.get(ENV, '').strip()
    if not value:
        return None
    try:
        index, count = (int(x) for x in value.split('.'))
    except ValueError:
        raise ValueError(f'{ENV}={value!r}: expected i.n, e.g. 2.4') from None
    if not 1 <= index <= count:
        raise ValueError(f'{ENV}={value!r}: expected 1 <= i <= n')
    return index - 1, count


def env_slice(items, kind: str) -> list:
    """ items, or the part POPT_FUNK_FIT_PART asks for; kind 'langs' stays whole while a theme slice runs """
    which = env_part()
    if which is None or (kind == 'langs' and _THEMES_SPLIT):
        return list(items)
    return part(items, which)
