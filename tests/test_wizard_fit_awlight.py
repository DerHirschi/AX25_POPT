"""
Wizard fit (KOORDINATION>GUI-2-101, user 28.12.): every page of every wizard in the awthemes theme 'awlight', all 11
languages, 10 % wider fonts, window 820x580 (fits 1280x720). See tests/wizard_fit_base.py. Runs only where
POPT_FUNK_AWTHEMES_DIR names an awthemes folder (tests/fit_themes.py), else skipped with the reason.
"""
import unittest

from fit_themes import missing_reason
from tests.wizard_fit_base import FitMixin


@unittest.skipIf(missing_reason(), missing_reason())
class TestWizardFitAwlight(FitMixin, unittest.TestCase):
    THEME = 'awlight'
    SCALES = (1.1,)


if __name__ == '__main__':
    unittest.main()
