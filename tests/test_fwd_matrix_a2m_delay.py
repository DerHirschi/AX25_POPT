"""
209 A2-M matrix (tests/test_fwd_matrix_a2m.py) in the form delay: as real, the relay holds every datagram 0.2 s, TXD
50. The node types here; the other sections in test_fwd_matrix_a2m_delay_rest.py (blocks under 5 min).
"""
import unittest

from test_fwd_matrix_a2m import SECTIONS_TYPES, form_class

Matrix_delay = form_class('delay', SECTIONS_TYPES, 'Matrix_delay')

if __name__ == '__main__':
    unittest.main()
