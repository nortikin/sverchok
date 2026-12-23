Bisect
======

**MK2** defaults to NumPy. The previous Bisect node is retained in
``old_nodes`` with its original identifier and algorithm, so saved trees
retain their original behavior. New nodes can explicitly select BMesh.
The NumPy geometry core does not depend on ``bpy``, ``bmesh`` or ``mathutils``.
The following geometry descriptions apply to the NumPy engine unless
otherwise noted.

Functionality
-------------

Bisect a mesh using a plane defined by a matrix's translation and
local Z direction, or by an explicit point and normal. A single cut splits polygons along the plane without
triangulating convex polygons. New intersection vertices are shared between
adjacent faces. Concave polygons are triangulated locally when the plane
actually crosses them.

With **Inner** and **Outer** both disabled (the default), the node retains both sides of the mesh.
**Inner** removes the negative side of the plane; **Outer** removes the positive
side. Both enabled produce section edges with Fill disabled, or only
the generated planar cap surface with Fill enabled.

Inputs
------

* **vertices:** coordinates of the input mesh.
* **edges:** optional mesh edges, including loose edges.
* **polygons:** optional polygon faces.
* **cut_matrix:** plane matrices, with a plane normal along local Z
  (Matrix mode, default identity if unconnected).
* **Point / Normal:** plane origin and normal in Point + Normal mode.
  Defaults to (0, 0, 0) and (0, 0, 1). The normal need not be unit length.
* **Threshold:** nonnegative on-plane tolerance in mesh coordinate units,
  default 0.00001. Can vary per cut in either plane mode.

By default, the node accepts separate Edges and Polygons sockets. Connect
either or both; edges bounding polygons are inferred automatically and
explicit duplicates are not processed twice. Loose edges are clipped together
with the surface. With neither topology socket connected, vertices are
treated as isolated points. Optional unlinked topology inputs do not
participate in list matching.

Choose **Combined** in Topology Inputs to use the previous ``edg_pol``
socket (either edges or polygons). Old JSON imports and explicit replacement
of the original Bisect use Combined. Mode switches keep links but ignore
inactive sockets.

Outputs
-------

* **vertices:** resulting vertices.
* **edges:** resulting edges.
* **polygons:** remaining and split polygon faces.
* **Cut Vertices Mask:** true for output vertices on the cutting plane,
  including original vertices within Threshold.
* **Cut Edges Mask:** true for output edges lying on the section before
  Fill. Includes existing coplanar edges, but excludes new cap diagonals.
* **New Vertices Mask:** true for intersections created by clipping, not
  original vertices already on the plane.
* **Cap Faces Mask:** true only for faces actually created by Fill, not
  original coplanar faces.
* **Face Side:** -1 for negative, +1 for positive and 0 for coplanar or
  cap faces (also 0 if a degenerate output face spans both sides).

* **Original Vertex Index:** input vertex index, or -1 for a new intersection.
* **Vertex Sources:** two input vertex indices per output vertex. For a
  retained input vertex both indices are identical.
* **Vertex Factor:** interpolation factor t, where an output value can
  be transferred from input values a and b as a + t * (b - a).
  Retained vertices have t = 0. Concave-face triangulation can create
  intersections on internal diagonals, not only original mesh edges.
* **Original Edge Index:** input edge row index for an unchanged edge or
  a fragment of that edge. Newly generated cut edges and cap diagonals
  have index -1. Explicit Edges (or Combined edge input) defines the
  original order; duplicate pairs use their first occurrence. If no
  explicit edges are supplied, indices refer to the unique polygon
  boundary pairs sorted lexicographically by vertex IDs. With a partial
  nonempty explicit edge list, unlisted polygon edges have index -1.
  In Sequential and Between Planes the indices refer to the initial
  mesh. This output is evaluated only when connected.
* **Original Face Index:** input polygon index, or -1 for a generated cap.
  Clipped fragments and locally triangulated faces retain their source index.
* **Vertex Source Indices / Vertex Source Weights:** variable-length lists
  of original vertex indices and corresponding interpolation weights per
  output vertex. Transfer a numeric attribute by summing the original
  values multiplied by these weights. These outputs also work for single
  cuts and Split. Successive cuts can have more than two sources;
  connecting Vertex Sources or Vertex Factor in that case raises an error
  instead of returning invalid pair indices.
* **Section Contours:** ordered 3D polylines from the cut-edge mask
  (Vertices socket).
* **Section Contours 2D:** the same paths as (u, v, 0) vertices in a local
  orthonormal plane coordinate system, with the cut point as origin. The basis is derived
  from the normal using the least-aligned world axis, independent of
  matrix scale and in-plane rotation.
* **Section Closed:** one boolean per contour. Closed paths do not repeat
  their first vertex. Open chains and isolated on-plane points are
  retained; branches are split into maximal paths. Ordering is deterministic,
  but loop winding is not an outer/hole classification.
* **Contour Edges:** local vertex index pairs for each ordered path,
  including the closing edge of a closed path. Isolated points have no
  edges. Indices refer to either Section Contours coordinate output.
* **Contour Polygons:** one polygon per closed path with at least three
  vertices (only when Fill is enabled). Open paths and isolated points
  have no polygons. These are individual contour polygons, not the
  hole-aware, potentially triangulated caps of the main polygons output.
  Use the main geometry with both Remove flags and Fill enabled for a
  filled section that preserves holes.

Contours are optional NumPy-only outputs. They are generated from retained
section edges, excluding new cap diagonals. In Sequential and Between
Planes they refer to the final plane only (inverted Between Planes
returns both boundaries). Split returns contours for
each half. Join concatenates contour lists without welding; local 2D
coordinates remain relative to each cut's own frame. By default, the
coordinate and topology outputs keep each contour as a separate list
within the result. Flatten Contours removes the grouping by input mesh and cut result so
that each contour becomes a separate Sverchok object. The vertex lists
are never concatenated and topology indices remain local to each contour.
Section Closed is flattened to one boolean per contour in the same order.

Masks and provenance are separate optional NumPy-engine metadata groups.
Each group is evaluated only when at least one of its outputs is linked. Connecting them in BMesh mode produces an explicit
error instead of approximate masks. Each list aligns with its corresponding
output geometry, including Clean Output, Per Object, Flat, None and Join.
For Join, the values describe the plane associated with each joined piece.
Provenance always refers to the original input mesh, so Join concatenates
metadata without offsetting source indices. The geometry is unchanged by
enabling metadata; interpolation reconstructs the cut coordinates to
floating-point precision (the core additionally projects new vertices onto
the plane to remove numerical drift).

For Sequential and Between Planes, Original Vertex Index and Original Face
Index refer to the initial input. Cut Vertices Mask, New Vertices Mask and
Cap Faces Mask are cumulative, including retained original vertices on
earlier planes and surviving fragments of earlier caps. Cut Edges Mask,
Face Side and Section Contours still refer to the final plane only. A prior cap can therefore have a nonzero Face Side. Between Planes
orders the cuts along the first normal; reversing the order or direction
may change indexing but not the intended retained region. Weighted source
indices/weights are composed across the steps, not estimated by proximity.

Parameters
----------

* **Implementation:** NumPy (default) or BMesh. Changing the engine can
  change element ordering, indices and topology. Replacing a legacy node
  through Replace Node initially selects BMesh.
* **Topology Inputs (N-panel):** Edges + Polygons (default for new nodes)
  or Combined. Legacy node replacement selects Combined automatically;
  imported trees keep their stored input mode.
* **Plane Input:** Matrix (default) or Point + Normal. Both are supported
  by both engines. Inactive plane sockets keep their connections and are
  ignored; Blender may keep a linked inactive socket visible.
* **Operation:** Independent (default), Split, Sequential or Between Planes.
  Split ignores Inner/Outer
  and emits the positive then negative half as separately indexed meshes
  for each plane. Fill closes each half independently; both halves retain
  original coplanar geometry. NumPy shares plane classification, eligible
  vectorized face clipping and, when encounter order matches, intersection
  coordinates; BMesh performs two independent cuts on copies of one
  prepared source mesh. Both preserve their respective half-space algorithms.
* **Sequential:** apply the planes in input order to the previous result;
  return only the final mesh per input mesh. Inner/Outer and Fill are
  applied at each step. Loose edges are retained between cuts.
* **Between Planes:** exactly two distinct parallel planes per input mesh.
  Keep the slab between them regardless of normal direction or input order.
  **Invert** (off by default) removes the slab and retains both exterior
  half-spaces as a single mesh with disconnected components, without
  welding or offsetting original source indices. Fill closes the retained
  pieces independently. Both exterior cuts use the original input mesh,
  and their masks and contours are concatenated. Face Side and local 2D
  coordinates refer to the respective boundary plane for each piece.
  If the two tolerance bands overlap, Invert raises an error rather than
  duplicate geometry. Near-parallel normals within 1e-7 radians use the
  first plane's normal as the common axis.
* **Inner / Outer:** control which half-spaces are removed in Independent
  and Sequential modes. Both are ignored in Split and Between Planes.
* **Fill:** cap closed section loops when one side is removed. With both
  Remove flags enabled, return only the generated cap surface, oriented
  along the plane normal (NumPy). Open seams, original coplanar faces,
  isolated points and loose edges do not generate surfaces. This replaces
  the former Section Surface operation; development-era JSON imports are
  converted to Independent with Inner, Outer and Fill enabled.
  Nested contours preserve holes. N-gons combines compatible triangles
  into simple, possibly concave polygons around holes rather than treating
  a region with a hole as one invalid polygon. An annular cap is split into
  two n-gons when the planar partition permits it. The dissolve retains
  all boundary vertices and preferentially removes long diagonals.
* **Cap Type (NumPy):** N-gons (default) or Triangles. Triangles subdivides
  only generated cap faces, retaining all original boundary vertices,
  hole topology and winding. No extra vertices are created. The mask
  for section edges excludes new cap diagonals in both modes.
  BMesh retains its original Fill method.
* **Per Object:** match meshes and matrices one-to-one; otherwise evaluate each
  input mesh against every matrix independently in Independent and Split.
  Both engines prepare the input mesh once for independent cuts; BMesh
  clips a fresh copy for each plane. Sequential and Between Planes always consume the complete plane group
  and return one final mesh per input mesh; Per Object and Simplify Output
  are not applied in these two operations.
* **Simplify Output:** controls the nesting for Independent and Split
  when Per Object is disabled. None retains the list of cut results per
  input mesh; Flat Output (default) outputs one mesh per cut result;
  Join combines all cut results for each input mesh without welding.
  The same grouping applies to masks, provenance and contours. It does
  not apply in Sequential, Between Planes or Per Object mode.
* **Clean Output:** omit empty results.
* **Mask / Mesh Data / Contours:** expand or collapse optional output
  socket groups independently. Mask contains the four mask sockets;
  Mesh Data starts at Face Side and ends at Vertex Source Weights;
  Contours contains both coordinate outputs, Section Closed, Contour
  Edges and (when Fill is enabled) Contour Polygons.
  All three groups start collapsed. Connected outputs remain visible
  and retain their links. If Fill is disabled, an already linked Contour
  Polygons socket remains connected but returns no data. Visibility is independent of computation:
  metadata is still calculated only when requested by a connected socket.
  New nodes have a default width of 180 pixels.
* **Flatten Contours:** off by default. When on, outputs one object per
  contour, removing the extra input mesh / cut result grouping from the
  contour sockets regardless of Simplify Output. For example, two
  contours of one mesh are output as ``[contour_a, contour_b]`` instead
  of ``[[contour_a, contour_b]]``. Each contour retains its own vertices,
  edges and polygons with local indices starting at zero. Section Closed
  is flattened to a matching list of booleans. The option appears on the
  node when Contours is expanded and is available in the N-panel even
  when Contours is collapsed. It does not change the main mesh outputs.

The node's N-panel contains **Implementation**, **Topology Inputs**, **Simplify Output** (Flat / None / Join),
**List Match** and independent **Output NumPy**
options for vertices and edges. The default outputs are Python lists, matching
the legacy node for benchmarking. Output NumPy is also available in the
node's right-click menu.

Limitations
-----------

* Fill supports disjoint simple closed contours, including nested loops
  (for example the annular section of a hollow tube). Containment uses
  even/odd parity. Touching, intersecting or very near-degenerate contours
  are not guaranteed to be supported. Complex nested caps can be slower
  than simple caps.
* Fill with neither side removed does not introduce overlapping caps; this
  differs from some legacy Bisect + Fill configurations.
* Very near-degenerate geometry and non-manifold input can produce different
  topology from BMesh. Face/edge ordering is not expected to match BMesh.
* Fill orients new caps toward the removed half-space, assuming that
  closed input surfaces use outward winding. The node does not globally
  reorient source faces; inward-wound inputs may therefore have an
  inconsistent cap seam.
* BMesh is the explicit legacy algorithm alternative. It does not silently
  fall back to NumPy or guarantee NumPy's cap winding or hole behavior.
  Compare both visual output and performance before changing engines.

Examples
--------

The following examples are available in the Sverchok Examples library under
**Examples Node Studies > Mesh > CAD > Bisect**. Download the individual JSON files and import them
into a Sverchok node tree.

Cut by Two Planes
~~~~~~~~~~~~~~~~~

Use **Between Planes** with **Point + Normal** and **Fill**. A centered Line along Z supplies two points for parallel planes with the default Z normal. The first Bisect retains the enclosed slab; the second enables **Invert**, removing the slab and retaining the two capped exterior components. A Matrix In translates the second viewer for comparison.

.. image:: https://github.com/user-attachments/assets/0b0da8d3-98fa-4a75-843d-f13e90799a29
   :alt: Box clipped between two planes and inverted result
   :target: https://github.com/user-attachments/assets/0b0da8d3-98fa-4a75-843d-f13e90799a29

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Cut%20by%20two%20Planes.json>`__
from Sverchok Examples.

Cutting a Box in two pieces
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Connect a Box to Bisect in **Combined** topology mode and define the plane with a Matrix In rotated 30 degrees about X. Leave **Inner**, **Outer** and **Fill** disabled: the plane splits the intersected faces, but both sides remain part of the same mesh. Enable **Mesh Data** and connect **Face Side** to the viewer's Polygon Color input to distinguish the two sides.

.. image:: https://github.com/user-attachments/assets/3438c508-e36b-4f60-bd9d-bfdad03009e7
   :alt: Box cut by a tilted plane with the two sides colored differently
   :target: https://github.com/user-attachments/assets/3438c508-e36b-4f60-bd9d-bfdad03009e7

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Cutting%20a%20Box%20in%20two%20pieces.json>`__
from Sverchok Examples.

Section of a Torus
~~~~~~~~~~~~~~~~~~

Use **Point + Normal** with a slightly tilted normal and a point above the torus center. Enable **Inner**, **Outer** and **Fill** to extract the planar section while preserving its hole. Enable **Contours** and **Flatten Contours** to expose each contour independently. Connect **Section Contours 2D** and **Contour Edges** to a second viewer, translated sideways, to display the paths in the plane's own coordinates. The main geometry outputs display the filled three-dimensional section.

.. image:: https://github.com/user-attachments/assets/ba4ca08e-2bf9-4229-9b74-6c3983df237f
   :alt: Torus with its inclined filled section and flattened two-dimensional contours
   :target: https://github.com/user-attachments/assets/ba4ca08e-2bf9-4229-9b74-6c3983df237f

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Section%20of%20a%20Torus.json>`__
from Sverchok Examples.

Sequential Cuts
~~~~~~~~~~~~~~~

Choose **Sequential** and **Point + Normal**. A List Input node supplies three plane normals, all through the default point at the origin. With **Inner** and **Fill** enabled, each plane cuts the geometry produced by the preceding plane and caps the retained part. Only the final clipped mesh is returned; the original box is shown as a wireframe reference.

.. image:: https://github.com/user-attachments/assets/ae090c9b-141a-4cc4-8304-f15fa2241843
   :alt: Box with the result of three successive cuts
   :target: https://github.com/user-attachments/assets/ae090c9b-141a-4cc4-8304-f15fa2241843

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Sequential%20Cuts.json>`__
from Sverchok Examples.

Slicing a Box
~~~~~~~~~~~~~

A Number controls the number of points on a centered vertical Line (eight in the example). Matrix In turns those points into parallel cutting matrices. In **Independent** mode, enable both **Inner** and **Outer** and leave **Fill** disabled to extract the section edges at each height. With **Flat Output**, each slice is a separate object, visualized with different colors.

.. image:: https://github.com/user-attachments/assets/b240461a-5399-4fc0-8814-d3cc1b6af0c3
   :alt: Eight horizontal section contours through a box
   :target: https://github.com/user-attachments/assets/b240461a-5399-4fc0-8814-d3cc1b6af0c3

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Slicing%20a%20Box.json>`__
from Sverchok Examples.

Split a box in two parts
~~~~~~~~~~~~~~~~~~~~~~~~

Choose **Split** with **Point + Normal** and enable **Fill** to return two separate closed mesh objects, one on each side of the plane. A Bounding Box node computes each piece's center; Scale reduces the pieces about their own centers to 85 percent, making the separation visible. The viewer uses the original Bisect edge and polygon indices with these scaled vertices.

.. image:: https://github.com/user-attachments/assets/2155c748-06fb-44be-9000-bfcf46266a90
   :alt: Two individually scaled closed halves of a box
   :target: https://github.com/user-attachments/assets/2155c748-06fb-44be-9000-bfcf46266a90

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Split%20a%20box%20in%20two%20parts.json>`__
from Sverchok Examples.

Reconstruct vertex data after a cut
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The **Vertex Source Indices** and **Vertex Source Weights** outputs make
it possible to transfer data from the original mesh to the bisected mesh.
This example cuts a box while retaining both sides, with Fill disabled.
Random Num Gen provides one scalar value per original vertex; spheres
with radii driven by these values visualize the attribute before and
after the cut. The original mesh is translated for comparison.

.. image:: https://raw.githubusercontent.com/vicdoval/sverchok-examples/gh-pages/assets/previews/Bisect%20-%20Reconstruct%20Vert%20Data.webp
   :alt: Original box and bisected box with spheres representing vertex data
   :target: https://raw.githubusercontent.com/vicdoval/sverchok-examples/gh-pages/assets/previews/Bisect%20-%20Reconstruct%20Vert%20Data.webp

Enable **Mesh Data** in Bisect and connect **Vertex Source Indices** to
the Index input of List Item (Level 2). Connect the original scalar values
to its Data input. List Item preserves the nested index groups, producing
one list of source values for each output vertex.

There are two ways to reconstruct the attribute in this tree:

* **Weighted interpolation:** multiply the source values by
  **Vertex Source Weights** using Scalar Math (Multiply). Use List Math
  (Sum, Level 2, Wrap disabled) to reduce each group to a single value.
  An unchanged vertex retains its original value; a new intersection
  receives the weighted sum of its source values. This is the branch
  connected to the radii of the green spheres.
* **Maximum:** connect the source values directly to List Math
  (Maximum, Level 2, Wrap enabled) to select the largest contributing
  value instead of interpolating. This illustrates an alternative
  attribute-transfer rule; its result is inspected with Stethoscope.

The Stethoscope nodes show the source indices, weights, gathered values
and reconstructed data at each stage. The Face Side output also drives
the polygon colors of the bisected mesh.

.. image:: https://raw.githubusercontent.com/vicdoval/sverchok-examples/gh-pages/assets/previews/Bisect%20-%20Reconstruct%20Vert%20Data_nodes.webp
   :alt: Node tree showing the weighted interpolation and maximum reconstruction branches
   :target: https://raw.githubusercontent.com/vicdoval/sverchok-examples/gh-pages/assets/previews/Bisect%20-%20Reconstruct%20Vert%20Data_nodes.webp

`Download this example (.json) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Mesh/CAD/Bisect/Bisect%20-%20Reconstruct%20Vert%20Data.json>`__
from Sverchok Examples and import it into a Sverchok node tree.
The example requires Bisect MK2 and the List Item implementation that
supports nested index lists.

Benchmark
---------

Compare two copies of the node with different implementations and identical inputs, **Inner**, **Outer**,
**Fill**, **Threshold**, and **Per Object** settings. Enable Sverchok's per-node
timing display, and measure after a warm-up. Alternatively run the isolated
Blender benchmark from the repository root:

.. code-block:: bash

    blender --background --factory-startup \
      --python tests/benchmark_mesh_bisect_numpy_blender.py -- \
      --cuts 12 --runs 7 --keep positive

This measures the BMesh and NumPy paths on identical subdivided cube data,
including construction/output conversion but excluding Sverchok's node-tree
scheduling. It reports medians; no performance advantage is assumed.
For multiple independent planes, the corresponding isolated benchmark
prepares the source once for either engine (including the BMesh work
copies), and reports geometric checks alongside timings:

.. code-block:: bash

    blender --background --factory-startup --python-exit-code 1 \
      --python tests/benchmark_mesh_bisect_multiplane_blender.py -- /tmp/bisect-multiplane.csv

The Bisect CI runs correctness checks on pull requests and master; extended
performance benchmarks can be run on demand using its workflow dispatch.

