# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the node and kernel tests with Numba absent or JIT disabled."""
import importlib.abc
import os
import sys
import unittest
from pathlib import Path

mode = os.environ.get('SEPARATE_LOOSE_OPTIONAL', 'missing')
if mode == 'missing':
    class MissingNumba(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname.split('.')[0] == 'numba':
                raise ModuleNotFoundError('Numba disabled for Separate Loose test')
    sys.meta_path.insert(0, MissingNumba())
elif mode == 'jit-off':
    os.environ['NUMBA_DISABLE_JIT'] = '1'
else:
    raise ValueError(mode)

os.environ['SEPARATE_LOOSE_EXPECT_FALLBACK'] = '1'
import addon_utils
addon_utils.enable('sverchok', default_set=True)
from sverchok.utils.mesh.separate_loose_mesh_mk2 import resolve_backend
assert resolve_backend('NUMBA') == 'PYTHON'
suite = unittest.TestSuite(unittest.defaultTestLoader.discover(
    str(Path(__file__).parent), pattern)
    for pattern in ('separate_loose_mesh_tests.py', 'separate_loose_mk2_node_tests.py'))
if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
    raise RuntimeError('Separate Loose optional dependency tests failed: ' + mode)
