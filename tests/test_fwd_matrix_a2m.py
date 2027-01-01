"""
209 A2-M (KOORDINATION>CORE-297): the expectation table tests/fixtures/fwd_connect_expect.json as a matrix against
the onward connect detection (tests/fwd_matrix_a2m.py), form mock (in the test process). The forms real and delay
(a real PoPT instance and the AX.25 mock-up as the node) are in test_fwd_matrix_a2m_real.py and
test_fwd_matrix_a2m_delay*.py, so that each block stays under 5 min.
Each table entry is a subTest with its ID; entries with 'vorschlag' skip ('pending A2-I'); a still open deviation
A2E-n is red in test_known (expectedFailure: it turns into an unexpected success when it is fixed).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

import fwd_matrix_a2m as A

SECTIONS_TYPES = ('TNN', 'TheNet_NETROM', 'BPQ', 'FlexNet', 'Xnet', 'XRouter', 'PoPT_Knoten', 'Linux_NETROM',
                  'unbekannt_minimal')
SECTIONS_REST = ('FWD_Skript', 'Reconnect_Strom', 'Routen_Bestaetigung', 'Prompt_Lernen', 'fehltreffer', 'mehrstufig',
                 'varianten', 'end_regel', 'a2e')


class Matrix_mock(unittest.TestCase):
    FORM = 'mock'
    SECTIONS = SECTIONS_TYPES + SECTIONS_REST
    driver = None

    @classmethod
    def setUpClass(cls):
        cls.driver = A.InProcDriver() if cls.FORM == 'mock' else A.AgentDriver(cls.FORM)

    @classmethod
    def tearDownClass(cls):
        if cls.driver is not None and hasattr(cls.driver, 'close'):
            cls.driver.close()

    def _run(self, case):
        try:
            snaps = self.driver.run(case)
        except AssertionError as ex:
            self.fail(f'{case.id} [{self.FORM}]: {ex}')
        self.assertTrue(case.check(snaps), f'{case.id} [{self.FORM}] {case.text!r}: {snaps}')

    def test_matrix(self):
        cases = [c for c in A.all_cases() if c.section in self.SECTIONS]
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(id=case.id, form=self.FORM):
                if case.skip:
                    self.skipTest(case.skip)
                self._run(case)

    def test_counts(self):
        """ every entry of the table is a case (none lost by a new section of the table) """
        d = A.table()
        ids = {c.id for c in A.all_cases()}
        for e in [e for es in d['typen'].values() for e in es] + d['fehltreffer'] + d['mehrstufig']:
            self.assertIn(e['id'], ids)
        for e in d['varianten']:
            self.assertTrue(any(i == e['id'] or i.startswith(e['id'] + '/') for i in ids), e['id'])


def _known(self):
    """ the deviations A2E-n still open after FWDCONN: the table's expectation, red until the fix (KNOWN) """
    cases = [c for c in A.all_cases() if c.id in A.KNOWN and c.section in self.SECTIONS]
    if not cases:
        self.skipTest('no open deviation in these sections')
    bad = []
    for case in cases:
        try:
            snaps = self.driver.run(case)
            if not case.check(snaps):
                bad.append(case.id)
        except AssertionError:
            bad.append(case.id)
    self.assertEqual(bad, [])


def form_class(form: str, sections, name: str):
    cls = type(name, (Matrix_mock,), dict(FORM=form, SECTIONS=tuple(sections)))
    return cls


if A.KNOWN:
    Matrix_mock.test_known = unittest.expectedFailure(_known)

if __name__ == '__main__':
    unittest.main()
