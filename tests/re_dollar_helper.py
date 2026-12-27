"""
R73 RE-DOLLAR (KOORDINATION, Testwache list RE_MATCH_DOLLAR_R72): shared check - a pattern takes the good value
and refuses the same value with a trailing '\\n' ('$' took it, \\Z does not).
"""
import importlib


def check_patterns(test, cases):
    """ cases: (module, attribute, good value) """
    for module, name, good in cases:
        pattern = getattr(importlib.import_module(module), name)
        with test.subTest(module=module, name=name):
            test.assertTrue(pattern.match(good), good)
            test.assertIsNone(pattern.match(good + '\n'))
            test.assertIsNone(pattern.search(good + '\n'))
