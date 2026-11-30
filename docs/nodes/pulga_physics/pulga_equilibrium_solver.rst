Pulga Equilibrium Solver
========================

Find a static balance of axial springs, constant vector loads and prescribed
positions. Unlike :doc:`pulga_physics_solver`, this node minimizes potential
energy without advancing velocity or time. It does not need damping or a time
step. Each evaluation starts from **Initial_Pos**; it does not accumulate state.

Inputs
------

+------------------+--------------------------------------------------------------------------+
| Socket           | Meaning                                                                  |
+==================+==========================================================================+
| Initial_Pos      | Finite XYZ coordinates, grouped by object. Also defines automatic spring |
|                  | rest lengths.                                                            |
+------------------+--------------------------------------------------------------------------+
| Forces           | A list of Springs, constant Vector Force and Pin Force objects per       |
|                  | system.                                                                  |
+------------------+--------------------------------------------------------------------------+
| Radius (rads_in) | Non-negative radius, one value or repeated to the particle count.        |
|                  | Default 1.                                                               |
+------------------+--------------------------------------------------------------------------+
| Density          | Non-negative density, one value or repeated to the particle count.       |
|                  | Default 1.                                                               |
+------------------+--------------------------------------------------------------------------+

Particle mass is ``density * radius**3`` (the Pulga convention). It affects
mass-proportional vector loads only; inertia is absent from static equilibrium.
Use positive mass for dynamic simulations.

Supported forces
----------------

* :doc:`pulga_springs_force`: one stiffness, rest length and Clamp value or one
  per edge. The same axial force law as the dynamic solver is used.
* :doc:`pulga_vector_force`: MK2 constant vectors with scalar or per-particle
  Strength. **Proportional to Mass** multiplies by the input mass. Legacy
  constant-vector objects are also accepted with their original load law.
* :doc:`pulga_pin_force`: indices or a Boolean mask, with XYZ or selected axes.
  **Pins Goal** prescribes only the constrained coordinates. With no goal,
  those coordinates keep their initial values. One goal can be broadcast to
  every pin; otherwise provide one XYZ goal per selected vertex.

Vector fields, Fit, drag, collision, attraction, timed forces and all other
force types raise an error. They are not silently ignored. Combine supported
forces with List Join at level 2, so that each solver receives one force list.

Properties and N-panel
----------------------

**Method** selects NumPy, SciPy Newton or Auto. **Force Tolerance** is an
absolute, strictly positive force tolerance (default ``1e-6``, minimum
``1e-12``). It is not a position tolerance or a relative error. **Max
Iterations** limits accepted displacement steps and must be at least one.

**Use Numba** is in the node editor sidebar (N-panel) and is enabled by
default. It compiles spring energy, gradient and tangent evaluation for any
method. It does not compile the whole minimizer or sparse factorization.

Methods and optional dependencies
---------------------------------

**NumPy** uses a limited-memory BFGS energy minimizer and a backtracking line
search. It works without SciPy or Numba. **SciPy Newton** assembles a sparse
tangent stiffness, solves for a displacement and uses the same line search.
It requires SciPy and reports an error if it is explicitly selected without
SciPy. An invalid or non-descent Newton direction falls back to NumPy.

**Auto** starts with NumPy. If SciPy is available, it compares residuals after
50 and 100 iterations. It tries Newton once if improvement is less than a
factor of four and the residual remains above eight times the tolerance.
It continues from the current shape. It returns to NumPy if Newton cannot
find a descent step or fails to halve its best residual over three successive
steps. Above 20,000 free coordinates, Auto stays with NumPy and does not
prepare or factorize a sparse tangent. The explicit SciPy method has no such
size cutoff. Auto is a heuristic, not a guarantee of faster convergence.

Numba is independent of SciPy. With neither installed, NumPy and Auto still
work. With ``NUMBA_DISABLE_JIT=1``, the compiled path is disabled. The first
JIT evaluation can be slower because of compilation. A Numba compilation
error emits a warning and uses NumPy before changing any solver state.
Runtime errors are propagated rather than retried after partial execution.
No fastmath or parallel force accumulation is used.

Outputs and convergence
-----------------------

+----------------+--------------------------------------------------------------------------+
| Socket         | Meaning                                                                  |
+================+==========================================================================+
| Vertices       | Latest accepted positions, including prescribed pin coordinates.         |
+----------------+--------------------------------------------------------------------------+
| Pins Reactions | Support forces, in vertex order for vertices having at least one fixed   |
|                | axis. Free components are zero.                                          |
+----------------+--------------------------------------------------------------------------+
| Residual       | Maximum absolute unbalanced force over free coordinate components. Zero  |
|                | when there are no free coordinates.                                      |
+----------------+--------------------------------------------------------------------------+
| Converged      | True only when Residual is at most Force Tolerance.                      |
+----------------+--------------------------------------------------------------------------+
| Iterations     | Number of accepted steps; zero if the initial state already satisfies    |
|                | the tolerance or cannot move.                                            |
+----------------+--------------------------------------------------------------------------+
| Status         | Converged, Maximum iterations reached, Line search stalled, Non-finite   |
|                | residual, or Unbalanced load with no active springs.                     |
+----------------+--------------------------------------------------------------------------+

A reaction is the force exerted by the support on the particles. At a
converged, supported solution, reactions plus external loads sum to zero
within the remaining free-force imbalance. An all-fixed system has zero
residual even if its reactions are nonzero. An empty system converges in
zero steps. An unsupported loaded system must not be treated as equilibrated.

When iterations run out or the line search stalls, the latest positions are
returned with **Converged = False**. Inspect all four diagnostic outputs.
A larger iteration count cannot repair an unsupported load, an impossible
Clamp-limited balance, or a spring with positive rest length and coincident
endpoints. Invalid inputs and unsupported forces produce node errors.

Pretension and limitations
--------------------------

Automatic rest lengths come from the initial geometry before applying Pin
Goals. Specify shorter positive rest lengths to introduce pretension, or
move supports using Pin Goals. A linked Length input explicitly sets rest
lengths, including zero. Unlinked Length = 0 calculates them automatically.

Clamp limits signed extension to ``rest_length * Clamp``; it limits force,
not displacement. All-zero Clamp disables the limit. If any Clamp is positive,
a zero entry in that per-edge array gives that edge zero force capacity.
The energy has a quadratic part and a linear continuation past the Clamp
threshold. Its derivative changes at the threshold.

Springs resist both extension and compression; these are not tension-only
cables. There is no bending stiffness, self-contact, material yielding or
structural stability certification. Slack geometry, mechanisms, compression
and insufficient supports can produce singular tangents or multiple equilibria.
Newton avoids solving tangents with empty free-coordinate columns, rejects
non-finite data and catches reported rank deficiency. This does not make an
underconstrained structure stable.

Examples
--------

Use **Examples > Pulga physics** in the Sverchok editor, or import the JSON
files from ``json_examples/Pulga physics``. The static examples use current
nodes and English frames in functional order. Viewer Draw displays the chain
and grids. The Stethoscope displays Residual, Converged, Iterations and Status
in that order.

+-------------------------+--------------------------------------------------------------------------+
| File                    | Demonstration                                                            |
+=========================+==========================================================================+
| 01 hanging chain.json   | Thirteen vertices with end supports and downward particle loads.         |
+-------------------------+--------------------------------------------------------------------------+
| 02 four corner net.json | A square spring net supported at all four corners. Change the integer    |
|                         | Number node to vary both grid dimensions.                                |
+-------------------------+--------------------------------------------------------------------------+
| 03 pin goals grid.json  | The same grid with alternating corner heights prescribed by Pin Goals.   |
|                         | Saved force tolerance is 1e-5.                                           |
+-------------------------+--------------------------------------------------------------------------+

The chain and four-corner net use force tolerance ``1e-6``. Pin Goals uses
``1e-5`` so that NumPy and Auto also converge on coarse 5x5 grids with stiffness 500.
Its frame label and saved solver setting show that tolerance; the regression
tests use it unchanged at 5x5 and 9x9.

The grid pins are computed as ``[0, n-1, n*(n-1), n*n-1]`` and remain correct
when the resolution changes. Keep ``n >= 2``. The grid span stays fixed; loads are
per particle, so changing resolution also changes total load. These examples
are demonstrations, not a mesh-independent continuum discretization.

**01 hanging chain.json**

.. image:: https://github.com/user-attachments/assets/d40eaab6-f80c-48dc-bb67-9c8199cdd6e4
   :alt: Hanging spring chain with end supports and convergence outputs beside the computed sagging chain.
   :target: https://github.com/user-attachments/assets/d40eaab6-f80c-48dc-bb67-9c8199cdd6e4

**02 four corner net.json**

.. image:: https://github.com/user-attachments/assets/204cba9e-1fc0-4401-a00d-a1a345fc1b14
   :alt: Four-corner spring net with geometry, force, equilibrium and diagnostic frames beside the deformed mesh.
   :target: https://github.com/user-attachments/assets/204cba9e-1fc0-4401-a00d-a1a345fc1b14

**03 pin goals grid.json**

.. image:: https://github.com/user-attachments/assets/e1b8214a-4b27-4d49-bf61-fd4ee3ad7953
   :alt: Spring grid with alternating corner Pin Goals, its converged diagnostics and the resulting twisted mesh.
   :target: https://github.com/user-attachments/assets/e1b8214a-4b27-4d49-bf61-fd4ee3ad7953
