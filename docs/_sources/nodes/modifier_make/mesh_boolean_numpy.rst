Mesh Boolean (NumPy)
====================

Functionality
-------------

**Mesh Boolean (NumPy)** performs Union, Difference (A minus B), and Intersect
on closed, consistently oriented polygonal solids. Its geometry engine uses
NumPy and does not require Blender geometry APIs (``bpy``, ``bmesh`` or
``mathutils``). SciPy and Numba are optional accelerators. Existing tools
**Mesh Intersection** and **Cut by Mesh** are not modified by this node.

Inputs
------

Regular mode:

* **Vertices A**, **Faces A**: left solid.
* **Vertices B**, **Faces B**: right solid.

With **Accumulate Nested** enabled, the four regular inputs are hidden and
replaced with:

* **Vertices Nested**: list of mesh vertex sets.
* **Faces Nested**: matching list of face sets.

At least two input meshes are required in nested mode. Input objects are
combined left-to-right: for Difference, ``((A - B) - C)``; for Union,
``((A union B) union C)``; and likewise for Intersection. Input ordering
matters for Difference.

**Only Final Result** (default ON) outputs a single final mesh. When OFF,
outputs have one item per intermediate Boolean stage: ``A op B``, then
``(A op B) op C``, etc. This can be substantially more expensive to visualize.
An empty intermediate intersection stays empty under subsequent Intersection
or Difference steps; a subsequent Union can add the next nonempty solid.

Outputs
-------

* **Vertices**, **Edges**, **Faces**: resulting mesh or mesh list.
* **Face Sources** (Advanced): for each stage, ``0`` identifies the current
  accumulated left operand and ``1`` identifies the newly applied right
  operand. These indices do **not** identify the original object number
  across the whole accumulation chain.
* **Cut Edges Mask** (Advanced): marks seams where the two operands of the
  **current stage** contribute faces. It is not a historical union of every
  earlier seam mask.

The **Output NumPy** options in the N-panel independently control Vertices
and Edges. Python lists are the default. Face indices remain Python lists.

Options
-------

**Operation**
    Union, Difference, Intersect.

**Accumulate Nested**
    Iterate sequentially over meshes in the nested sockets.

**Only Final Result**
    Show the last stage only, or output each intermediate stage.

**Preserve Polygons** (N-panel)
    Reconstruct valid quads/n-gons and preserve Boolean seam edges.

**Search** (N-panel)
    Auto (SciPy if installed, otherwise NumPy BVH), SciPy, NumPy BVH or
    Brute Force.

**Tolerance** (N-panel)
    Numerical tolerance. An internal local-coordinate preconditioner can
    improve robustness of solids far from the world origin.

**Advanced Outputs**
    Reveal Face Sources and Cut Edges Mask.

Requirements and limitations
----------------------------

Both nonempty operands must be closed, orientable solid surface meshes.
Boolean results are checked for watertightness and manifoldness; unions of
solids touching only at a vertex or along one edge may be rejected.
Operation cost depends on tessellation and intersection complexity. Numba
performs JIT compilation on first use, which can substantially increase the
first observed evaluation time.

Architecture
------------

* ``utils/mesh/mesh_boolean.py``: NumPy Boolean engine and left-to-right accumulation.
* ``utils/mesh/mesh_boolean_helpers.py``: geometric classification and assembly utilities.
* ``utils/mesh/mesh_boolean_reconstruction.py``: optional Numba reconstruction.
* ``utils/mesh/mesh_boolean_classification.py``: batched inside/outside classification.
* ``utils/mesh/mesh_boolean_polygons.py``: polygon recovery.
* ``nodes/modifier_make/mesh_boolean_numpy.py``: Blender node frontend.

Only ``SvMeshBooleanNpNode`` is registered. Remove obsolete experimental
node instances from .blend trees before reloading the add-on.
