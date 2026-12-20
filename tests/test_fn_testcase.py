""" tests/fn_testcase.py: MonkeyPatch undo (Review R16 Nit, KOORDINATION>PRP-6) """
import os
import unittest

from tests.fn_testcase import MonkeyPatch


class _C:
    x = 1

    @staticmethod
    def s():
        return 'orig'


class TestMonkeyPatch(unittest.TestCase):
    def test_instance_with_class_attribute_leaves_no_instance_attribute(self):
        obj = _C()
        mp = MonkeyPatch()
        mp.setattr(obj, 'x', 5)
        self.assertEqual(obj.x, 5)
        mp.undo()
        self.assertNotIn('x', vars(obj))
        _C.x = 2
        self.assertEqual(obj.x, 2)            # follows the class again
        _C.x = 1

    def test_class_staticmethod_restored(self):
        mp = MonkeyPatch()
        mp.setattr(_C, 's', staticmethod(lambda: 'new'))
        self.assertEqual(_C().s(), 'new')
        mp.undo()
        self.assertEqual(_C().s(), 'orig')
        self.assertIsInstance(_C.__dict__['s'], staticmethod)

    def test_string_target(self):
        mp = MonkeyPatch()
        mp.setattr(__name__ + '._C.x', 9)    # module name depends on how the suite is started
        self.assertEqual(_C.x, 9)
        mp.undo()
        self.assertEqual(_C.x, 1)

    def test_setitem_and_env(self):
        d = {'a': 1}
        mp = MonkeyPatch()
        mp.setitem(d, 'a', 2)
        mp.setitem(d, 'b', 3)
        mp.setenv('POPT_FN_TESTCASE_X', 7)
        self.assertEqual((d, os.environ['POPT_FN_TESTCASE_X']), ({'a': 2, 'b': 3}, '7'))
        mp.undo()
        self.assertEqual(d, {'a': 1})
        self.assertNotIn('POPT_FN_TESTCASE_X', os.environ)


if __name__ == '__main__':
    unittest.main()
