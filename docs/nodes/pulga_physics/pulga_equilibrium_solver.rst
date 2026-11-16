Pulga Equilibrium Solver
=======================

Finds a static balance of **Springs**, **Vector Force** with fixed vectors, and
**Pin Force**. Use the same Forces list as in Pulga Physics Solver. Connect
**Initial_Pos** and, for mass-proportional loads, supply the same **Radius**
and **Density**. Springs use the initial geometry for automatic rest lengths.
Pin goals act on the selected axes. Reactions are listed in vertex order for
vertices with at least one constrained axis.

**Auto** starts with the **NumPy** limited-memory energy minimizer. If SciPy is
available, it compares the residual after 50 and 100 iterations. It
tries sparse Newton once if the residual improved by less than a factor of
four and remains above eight times the tolerance. It continues from the
current shape. If Newton cannot find a descent step or makes little progress,
Auto continues with NumPy. Above 20,000 free coordinates, Auto uses NumPy
throughout and skips sparse matrix preparation. You can choose either
method explicitly. Newton skips a tangent solve if a free coordinate has
a zero column in the assembled matrix.

**Use Numba** in the N panel
accelerates spring evaluation in both methods when Numba is installed.
With **NumPy** selected, this option does not require SciPy.
Both methods use the same equilibrium equations. Compression, slack or
insufficient supports can make the tangent singular or prevent convergence.

**Residual** is the maximum absolute unbalanced force component over free
axes. Check **Converged** and **Status** before using the result. The node
returns its latest iterate when the tolerance is not reached. Unsupported
forces, including vector fields, produce a node error.
