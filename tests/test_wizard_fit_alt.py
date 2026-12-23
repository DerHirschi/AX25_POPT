"""
Wizard fit (KOORDINATION R42, fit hunt DEV-GUI-2 22.12.): every page of every wizard in the ttk theme 'alt',
all 11 languages, 10 % wider fonts, window 820x580 (fits 1280x720). See tests/wizard_fit_base.py.
Needs a display (xvfb), about 1-2 minutes.
"""
import unittest

from tests.wizard_fit_base import FitMixin


class TestWizardFitAlt(FitMixin, unittest.TestCase):
    THEME = 'alt'
    SCALES = (1.1,)
