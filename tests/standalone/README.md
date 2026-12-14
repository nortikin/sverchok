# Standalone area development

No Blender installation is needed for any area calculation in NumPy / Numba mode.

```sh
python -m pip install numpy
PYTHONPATH=utils/modules python -m unittest discover -s tests -p 'area_*_standalone_tests.py'
PYTHONPATH=utils/modules python tests/benchmark_area_numpy.py --max-faces 65536
python -m pip install numba
PYTHONPATH=utils/modules python -m unittest discover -s tests -p 'area_*_standalone_tests.py'
PYTHONPATH=utils/modules python tests/benchmark_area_numpy.py --threads 4
```

The benchmark reports first calls separately from warm medians, input conversion
and array/list output. To measure process peak memory, run one backend at a time
with `/usr/bin/time -v` on Linux. That figure includes Python, NumPy, Numba,
reference results and benchmark data, not just kernel temporaries.

The general entry point `areas_from_polygons` supports triangle/quad lists and
arrays, mixed face sizes, and simple ngons. Planar ngons use the oriented
area vector; warped ngons use an independent ScanFill-compatible sweep.
Unsupported sweep projections fall back to dominant-axis triangulation,
which may differ from Blender. Self-intersections
and holes are outside the contract. The strict `dense_areas` entry point
continues to expose individual dense backends. Automatic dispatch in NumPy / Numba mode amortizes JIT
over 5 million faces; Numba is optional. Blender is only used in the separate
integration and legacy-comparison tests and the explicitly selected
Mathutils (Legacy) node mode. The independent kernel never imports the legacy module.
The 160-case warped ngon reference sample is now a required parity test.

Run the additional general topology benchmark:

```sh
PYTHONPATH=utils/modules python tests/benchmark_area_general.py
```

Large mixed batches reuse one float32 vertex pool. Planar ngons are batched by arity, with bounded corner-count chunks and scalar fallback for warped or degenerate faces.

The dense automatic path starts at 8 faces for NumPy arrays, 32 for NumPy
vertices with face lists, and 64 for vertex lists when conversion is
reasonable. The scalar path caches referenced coordinates only for the
current calculation; no input is mutated or cached between evaluations.

The standalone test files also match Sverchok's default `*_tests.py` pattern
and run under the normal Blender CI; only the import-isolation assertion is
skipped when Blender is already loaded. `tests/area_numpy_tests.py` tests the
node and historical Mathutils compatibility. `Output NumPy` preserves the dense
result array without a list conversion; it is disabled by default.
