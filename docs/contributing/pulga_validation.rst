Pulga springs validation
========================

Run the regression tests through the normal Sverchok discovery mechanism::

    BLENDER=/path/to/blender ./run_tests.sh 'pulga*_tests.py'

The ``pulga_springs*_tests.py`` files cover dynamic NumPy/Numba parity,
repeated endpoint accumulation, scalar and per-element parameters, automatic
rest lengths, Clamp, symmetry, pins, velocity limits, accumulated mass,
independent systems, MK2 load laws, migration through the real replacement
operator, energy derivatives, singular tangents, solver diagnostics and JSON
example evaluation. The grid examples are also evaluated at 5x5 and 9x9.
``PULGA_REQUIRE_NUMBA=1`` makes missing JIT coverage a test failure.

CI installs Numba 0.61.2 with NumPy below 2.3 for Blender 4.5's Python 3.11.
This follows the `Numba version support table
<https://numba.readthedocs.io/en/0.61.2/user/installing.html#version-support-information>`_.
Five fresh Blender processes additionally exercise neither dependency, SciPy
only, Numba only, both, and disabled JIT::

    PULGA_OPTIONAL_DEPS=neither blender -b --factory-startup --python-exit-code 1 --python tests/pulga_optional_dependencies.py

Replace ``neither`` with ``scipy``, ``numba``, ``both`` or ``jit-off``. The
bootstrap blocks imports before loading Sverchok, verifies actual dependency
availability and registers the nodes. No installed package is removed.
Compilation-error tests inject Numba's TypingError before a mutating kernel
runs, require a warning, and verify that NumPy applies the step exactly once.
Runtime errors must propagate rather than trigger an unsafe retry.

Observed validation, 25 November 2026
-------------------------------------

Local environment: Linux x86-64, AMD Ryzen 7 260, Blender 5.1.1, Python 3.13.9,
NumPy 2.3.4, Numba 0.67.0 and SciPy 1.18.1. The Pulga suite passed. The full
suite had three failures and five errors also reproduced on the unchanged
starting commit ``890a0b209``: two obsolete ``bgl`` imports, one arc precision
assertion, two legacy export fixtures and three existing JSON examples.
These were not introduced by this work. CI's Blender 4.5 environment has
not been executed locally.

No DTRSV parameter 6 or DGEMV parameter 2 warning was reproduced, including
underconstrained and rank-deficient cases. Tests retain the empty-column
protection before SuperLU and verify rank-warning/non-finite-step fallback.
Warnings are not suppressed globally. Reproducing those exact historical
BLAS messages on a different SciPy/BLAS build remains an external check.

All five JSON examples were created and evaluated through Blender MCP,
saved together, reopened and evaluated again without errors. All four static
examples converged below ``1e-6``. The Examples menu category was verified.
The user session was preserved in a separate backup before preparing the
review scene and workspace. Captures were cropped to show only the Node
Editor and 3D viewport and uploaded through the authenticated browser to
`issue #394 <https://github.com/nortikin/sverchok/issues/394#issuecomment-7170756036>`_. All three
public attachment URLs were downloaded and their pixels verified against
the cropped originals (2793 by 1643 pixels). Documentation references those
URLs directly; no screenshot PNGs are stored in the repository.

Performance observations
------------------------

``scripts/benchmark_pulga_springs.py`` records each run as JSON, including
versions, size, iteration count, tolerance, convergence and residual. Enable
Sverchok before running it inside Blender. Use a new ``NUMBA_CACHE_DIR`` when
starting Blender to include a cold compile in the first measured run.

The following dynamic measurements include setup and 200 steps. The initial
shape is a square lattice with four pinned corners, stiffness 0.08,
per-particle load 0.001 and speed limit 0.02. The five repeated runs exclude
the first call; both routes agree within ``2e-11`` in position. These fixed
step-count runs have no static convergence tolerance.

.. list-table:: Dynamic solver, milliseconds
   :header-rows: 1

   * - Vertices / springs
     - Route
     - First run
     - Repeated median
     - Repeated range
   * - 256 / 480
     - NumPy
     - 16.55
     - 15.97
     - 15.84--16.41
   * - 256 / 480
     - Numba
     - 426.09 (cold compile included)
     - 2.76
     - 2.75--2.90
   * - 1024 / 1984
     - NumPy
     - 48.59
     - 48.38
     - 48.19--49.39
   * - 1024 / 1984
     - Numba
     - 6.65 (already compiled)
     - 6.32
     - 6.27--6.89

For static equilibrium, the 225-particle, 420-spring net uses stiffness 15,
per-particle downward load 0.12, a maximum of 3000 iterations and the same
absolute force tolerance ``1e-6`` for every method. Each entry is the median
of three warmed runs; all converged. The maximum position difference between
methods was ``1.18e-6``. A separate 49-particle energy-kernel first call took
299.30 ms including cold compilation, versus a 6.35 ms warmed NumPy-minimizer
run with that kernel. Initial compilation is not counted in the table below.

.. list-table:: Static equilibrium, milliseconds
   :header-rows: 1

   * - Method
     - Spring evaluation
     - Steps
     - Residual
     - Median
     - Range
   * - NumPy
     - NumPy
     - 223
     - 9.44e-7
     - 23.96
     - 23.88--24.75
   * - NumPy
     - Numba
     - 223
     - 9.44e-7
     - 17.96
     - 17.36--18.27
   * - SciPy Newton
     - NumPy
     - 26
     - 2.36e-12
     - 25.88
     - 25.45--27.40
   * - SciPy Newton
     - Numba
     - 26
     - 2.36e-12
     - 19.66
     - 19.56--20.14
   * - Auto
     - NumPy
     - 223
     - 9.44e-7
     - 27.93
     - 24.38--28.54
   * - Auto
     - Numba
     - 223
     - 9.44e-7
     - 17.78
     - 17.69--17.93

The Newton steps overshoot the requested accuracy on these small nets, so
reported residuals are included instead of claiming identical final error.
Fewer steps do not imply less elapsed time. Auto did not switch to Newton
in these measured runs. Timings depend on hardware and are not CI thresholds.
