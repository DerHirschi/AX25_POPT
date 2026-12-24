"""Long fit modules split into parts (KOORDINATION>GUI-2-61, user 24.12.: no test module longer than 5 min in a
block; suite_split.sh splits by module only). A long test runs its slice part(items, PART) of the pages, themes or
languages; the module <base>.py runs part 1, <base>_p2.py ... <base>_p<n>.py the others with the same tests.
The parts together check exactly what the one module did; check_parts() keeps it that way."""
import os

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
