# SPDX-License-Identifier: GPL-3.0-or-later
"""Fresh Blender process: first large Auto call and warmed timings."""
from statistics import median
from time import perf_counter
import numpy as np
import addon_utils
addon_utils.enable('sverchok', default_set=True)
from sverchok.utils.mesh.separate_loose_mesh_mk2 import (
    resolve_backend, separate_mesh_with_analysis)

side = 512
n = side*side
ids = np.arange(n, dtype=np.intp).reshape(side, side)
p = np.stack((ids[:-1, :-1], ids[:-1, 1:], ids[1:, 1:],
              ids[1:, :-1]), axis=-1).reshape(-1, 4)
v = np.zeros((n, 3))
e = np.empty((0, 2), dtype=np.intp)
# Include selection, import/dispatcher creation, compilation and execution
# in the first measurement. Resolve the backend only after timing.
times = []
for _ in range(8):
    t = perf_counter()
    result = separate_mesh_with_analysis(v, e, p, backend='AUTO',
        outputs=(False,)*6, numpy_output=True, component_ids=True)
    times.append((perf_counter()-t)*1000)
    assert result[1] == 1 and not result[2].any()
assert resolve_backend('AUTO', v, e, p) == 'NUMBA'
print(f'SEPARATE_LOOSE_BENCHMARK auto-cold NUMBA-component-id {n} 0 {len(p)} 1 {times[0]:.3f} {median(times[1:]):.3f}', flush=True)
