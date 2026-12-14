# Package marker so Python 3.10 `unittest discover -s tests/agx4 -t .` resolves tests.agx4 cleanly.
#
# Legacy suites import shared fixtures as top-level siblings (e.g. `from test_coding_agent import
# FakeModel`). With `-t .` the tests directory is no longer on sys.path, so append it here. It is
# appended (never prepended) so root application modules such as `security.py` keep precedence
# over anything under tests/.
import os as _os
import sys as _sys

_TESTS_DIR = _os.path.dirname(_os.path.abspath(__file__))
if _TESTS_DIR not in _sys.path:
    _sys.path.append(_TESTS_DIR)
