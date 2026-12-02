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

Thirteen particles form a spring chain with both ends pinned under constant
downward loads. The Number node controls the particle count, and the Formula
node keeps the first and last particles pinned when the count changes. The
viewport shows the resulting sagging chain beside its node tree.

.. image:: https://github.com/user-attachments/assets/1a5bfd66-7005-496c-9fb4-d7bbebac612a
   :alt: Hanging chain node tree and a sagging chain of thirteen particles with two fixed end supports.
   :target: https://github.com/user-attachments/assets/1a5bfd66-7005-496c-9fb4-d7bbebac612a

**02 four corner net.json**

A square spring net is supported at all four corners under constant downward
loads. The Number node controls both grid dimensions, and the Formula node
updates the four corner pin indices automatically. The viewport shows the
net sagging between its supports.

.. image:: https://github.com/user-attachments/assets/3ed4dc4c-b0f3-47af-967a-403baaa2b54e
   :alt: Four-corner spring net node tree with its resolution control and the resulting sagging grid in the viewport.
   :target: https://github.com/user-attachments/assets/3ed4dc4c-b0f3-47af-967a-403baaa2b54e

**03 pin goals grid.json**

The List Input node supplies the four corner positions to **Pins Goal**.
Alternating corner heights prescribe the supports, producing a twisted spring
net under the applied vector load. Change the goal coordinates to move the
supports; the Number node controls grid resolution and the corner indices
update automatically.

.. image:: https://github.com/user-attachments/assets/f082703c-9d38-48b7-94ba-9d68d248effc
   :alt: Pin Goals grid node tree with four corner goal positions and the resulting twisted spring net in the viewport.
   :target: https://github.com/user-attachments/assets/f082703c-9d38-48b7-94ba-9d68d248effc
