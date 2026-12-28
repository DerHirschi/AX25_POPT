"""System schema view model - its old name (DEV-GUI SY1). The model lives in core/schema_model.py since P159
(KOORDINATION>WEB-49 F5: the CLI command MAP SCHEMA uses it, and cli/ may not import gui/). This name is the same
module object: `import gui.schema.model`, `from gui.schema.model import build_view` and mock.patch on this name
reach core/schema_model.py. Owner of the rules: DEV-GUI-2.
"""
import sys

import core.schema_model as _model

sys.modules[__name__] = _model
