"""Shim so `python -m pipeline.<module>` works from the repo root.

The real code lives in pipeline/pipeline/. This adds that folder to the package
search path, so `pipeline.importer` loads pipeline/pipeline/importer.py.
"""

import os

__path__.insert(0, os.path.join(os.path.dirname(__file__), "pipeline"))  # noqa: F821
