"""
209 A2-M matrix (tests/test_fwd_matrix_a2m.py) in the form real: a real PoPT instance U, the node MD2NOA is the AX.25
mock-up behind a UDP relay without delay.
"""
import unittest

from test_fwd_matrix_a2m import SECTIONS_REST, SECTIONS_TYPES, form_class

Matrix_real = form_class('real', SECTIONS_TYPES + SECTIONS_REST, 'Matrix_real')

if __name__ == '__main__':
    unittest.main()
