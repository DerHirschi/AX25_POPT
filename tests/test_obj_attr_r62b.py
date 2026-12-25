import cli  # noqa: F401
"""
R62b (KOORDINATION>CONFIG-103): set_obj_att_fm_dict and convert_obj_to_dict live in the pure cfg/obj_attr.py;
cfg/cfg_fnc.py keeps the names (same objects).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import test_import_allowed_pure as P                     # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class Obj:
    a = 1
    b = 'x'

    def method(self):
        return 0


class TestObjAttr(unittest.TestCase):
    def test_same_objects(self):
        from cfg import cfg_fnc, obj_attr
        self.assertIs(cfg_fnc.set_obj_att_fm_dict, obj_attr.set_obj_att_fm_dict)
        self.assertIs(cfg_fnc.convert_obj_to_dict, obj_attr.convert_obj_to_dict)

    def test_round_trip(self):
        from cfg.obj_attr import convert_obj_to_dict, set_obj_att_fm_dict
        obj = set_obj_att_fm_dict(Obj(), {'a': 5, 'unknown': 1, 'method': 3})
        self.assertEqual(convert_obj_to_dict(obj), {'a': 5, 'b': 'x'})
        self.assertFalse(hasattr(obj, 'unknown'))
        self.assertTrue(callable(obj.method))                       # a method is never overwritten

    def test_pure(self):
        self.assertEqual(P.violations('cfg.obj_attr', ROOT), [])
        found = P.violations('cfg.popt_config', ROOT)             # counter-check: the probe does find state
        self.assertTrue(any('POPT_CFG' in v for v in found), found)


if __name__ == '__main__':
    unittest.main()
