# SPDX-License-Identifier: GPL-3.0-or-later
"""Fresh-process dependency checks, invoked explicitly by the CI workflow.

Run in Blender with --factory-startup --python tests/pulga_optional_dependencies.py.
PULGA_OPTIONAL_DEPS: neither, scipy, numba, both or jit-off. Import blocking
models an absent package before Sverchok is loaded; no installation is changed.
"""
import importlib.abc
import os
from pathlib import Path
import sys
import unittest

mode = os.environ.get('PULGA_OPTIONAL_DEPS', 'both')
allowed = {'neither': set(), 'scipy': {'scipy'}, 'numba': {'numba'},
           'both': {'scipy', 'numba'}, 'jit-off': {'scipy', 'numba'}}[mode]
if mode == 'jit-off':
    os.environ['NUMBA_DISABLE_JIT'] = '1'


class MissingOptionalDependency(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split('.')[0]
        if root in {'scipy', 'numba'} - allowed:
            raise ModuleNotFoundError(f'{root} disabled for Pulga dependency test')


sys.meta_path.insert(0, MissingOptionalDependency())
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import addon_utils
addon_utils.enable('sverchok', default_set=True)
from sverchok import dependencies
from sverchok.utils import pulga_physics_modular_core as core
assert (dependencies.scipy is not None) == ('scipy' in allowed)
assert (dependencies.numba is not None) == ('numba' in allowed)
assert core.HAS_NUMBA_INTEGRATION == ('numba' in allowed and mode != 'jit-off')
if core.HAS_NUMBA_INTEGRATION:
    os.environ['PULGA_REQUIRE_NUMBA'] = '1'
suite = unittest.TestSuite(unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern)
    for pattern in ('pulga_springs*_tests.py', 'pulga_force_audit_tests.py'))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful():
    raise RuntimeError(f'Pulga dependency checks failed: {mode}')
print(f'Pulga dependency checks passed: {mode}')
