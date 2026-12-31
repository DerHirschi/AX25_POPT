"""
209 A2-M matrix (tests/test_fwd_matrix_a2m.py) in the form delay, the sections after the node types (contexts,
misses, stacks, variants, end rule, A2E-2).
"""
import unittest

from test_fwd_matrix_a2m import SECTIONS_REST, form_class

Matrix_delay_rest = form_class('delay', SECTIONS_REST, 'Matrix_delay_rest')

if __name__ == '__main__':
    unittest.main()
