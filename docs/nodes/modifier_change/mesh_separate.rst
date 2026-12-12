Separate Loose Parts
====================

Functionality
-------------

Split a mesh into connected components using both explicit edges and polygon
vertex incidence. Coincident coordinates alone do not connect vertices.
By default every isolated vertex becomes a separate part. Empty geometry yields no parts.

Inputs
------

* **Vertices**: coordinates, one list per input mesh.
* **Edges**: optional explicit edges, each containing two vertex indices.
* **Polygons**: optional faces, each containing at least three indices.

Edges and polygons can be connected simultaneously. Edges can connect two
otherwise disconnected groups of faces. Polygons provide connectivity even
without explicit edges, but the node does not generate missing edges.
Inputs use repeat-last list matching at the mesh level.

Outputs
-------

* **Vertices**, **Edges**, **Polygons**: aligned lists, one per connected part.
  Topology is reindexed locally, and unavailable topology is represented by
  an empty list for each part.
* **Vertex Indices**, **Edge Indices**, **Polygon Indices**: original indices
  in their respective input mesh lists, useful for transferring attributes.
* **Mesh Index**: one original matched mesh index per part, wrapped in a list.
* **Vertex Component ID**: one ID for each original vertex, in original vertex
  order. IDs start at zero for every matched input mesh and follow the part
  order. Excluded isolated vertices have ID -1. In Shared Edges mode a vertex
  belonging to multiple pieces has ID -2; Vertex Indices retains all memberships.
* **Part Count**: one number per matched input mesh, including zero for empty
  meshes or meshes with no remaining parts.

The last two sockets are aligned with input meshes, not output parts; they
are unchanged by Group by Mesh. They can be used without reconstructing geometry.

Input meshes retain their order; parts and vertices within each part are
ordered by lowest original vertex index. Edge and polygon row order,
duplicates and winding are preserved. Empty topology rows are ignored
without changing the original index of subsequent rows. Invalid indices
and nonempty rows of invalid length are errors. Inputs are not modified.

Backend
-------

NumPy is the default. Python does not need optional dependencies. NumPy uses
vectorized connectivity; Numba compiles the union/find kernel when installed
and JIT is enabled. Missing optional dependencies fall back to Python.
All backends have the same ordering and output contract. Numba compilation
adds a cost to the first call; backend performance depends on mesh structure.
Auto uses Python for very small list inputs, NumPy for most meshes, and
Numba for vertex-connected meshes with at least 250,000 vertices and
100,000 topology rows when the nonempty topology inputs are regular
integer arrays and Numba is available. The first large Auto call may
incur a JIT compilation cost. Shared Edges stays on NumPy in Auto mode.
If Numba is unavailable, Auto continues with NumPy. Explicit Numba still
falls back to Python when the dependency is missing or JIT is disabled.
Recognized Numba compilation errors warn and retry with NumPy; runtime
errors are not suppressed.

Output format
-------------

Enable **NumPy Output** in the node sidebar to return independent arrays
for vertices, edges and the three original-index sockets. Regular polygons
are also arrays; parts with mixed polygon sizes retain lists of rows.
Empty edge arrays have shape (0, 2), empty polygon arrays (0, 0), and index
arrays are one-dimensional. Vertex Component ID is also an integer array.
Mesh Index and Part Count retain their list representation.
The default output format remains Python lists, independently of the backend.

Connectivity
------------

**Shared Vertices** (default) uses incidence of all edges and polygons:
any common vertex connects two elements.

**Shared Edges** separates surface islands that only touch at a vertex.
Two polygons connect only when they share an undirected boundary edge with distinct
vertex indices (two consecutive distinct vertex indices, including the
closing edge). A diagonal does not count. All faces on a non-manifold
edge are connected. Explicit edges matching a face boundary belong to that
surface island. Other explicit edges form separate wire components by
shared endpoints; they cannot merge surfaces at a vertex. Without polygons,
the two modes produce identical wire components.

A shared vertex may be duplicated across output pieces. Vertex Indices
preserves the original index in each such piece; Vertex Component ID
uses -2 for an ambiguous membership. Every edge and polygon still belongs
to exactly one piece. Ties in minimum original vertex index are ordered
by first polygon index, then first explicit edge index. Boundary matching uses sorted NumPy arrays for regular topology in NumPy
and Numba modes. Ragged topology and the Python backend use a dictionary.
Both paths follow the same connectivity and ordering rules.

Additional options
------------------

* **Include Isolated Vertices** (enabled by default): disable to discard
  vertices not referenced by any edge or polygon. Self-loops and degenerate
  polygons still count as topology.
* **Group by Mesh** (disabled by default): add one outer list per matched
  input mesh to each per-part output, including Mesh Index. Empty meshes
  and meshes with no remaining parts contribute an empty group. For example,
  if two input meshes yield two and three parts, the flat output has five
  parts, while the grouped output has two groups containing two and three
  parts respectively. Original indices remain local to each input mesh.

Compatibility
-------------

The original node (with a combined Poly Egde socket) remains available in
Old Nodes and keeps its historical behavior, including the treatment of
isolated vertices. Replace it manually with the new node, connecting each
topology type to its corresponding socket. No automatic socket mapping is
provided because the old socket may contain edges, faces or both.

Examples
--------

Separate Loose by Shared Edges
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

In this example, selected faces of an IcoSphere are separated into
surface islands and displayed in different colors.

.. image:: https://github.com/user-attachments/assets/d653c71b-6ee3-4147-abf7-fb7895a8e2eb
  :target: https://github.com/user-attachments/assets/d653c71b-6ee3-4147-abf7-fb7895a8e2eb
  :alt: IcoSphere face selection using noise and separation into colored surface islands

The IcoSphere provides the base mesh. Component Analyzer in Center mode
calculates the center of each face. Vector Math scales these centers by
1.1 and Vector Noise samples a scalar noise field (Seed 7). Logic
Functions compares the noise values with a threshold of 0.53, and
List Mask (Out) uses the resulting mask to select faces.

The original vertices and selected polygons are connected to Separate
Loose Parts in Shared Edges mode. Faces that only share a vertex remain
in separate islands. Include Isolated Vertices is disabled so that
vertices belonging only to unselected faces do not appear in the result.
Viewer Draw+ displays each island using random colors.

Try changing the noise seed, the scale of the face centers or the
threshold to obtain different patterns. Switch to Shared Vertices to
compare how islands that meet at a single vertex are grouped.

* Generator-> :doc:`IcoSphere </nodes/generator/icosphere>`
* Analyzers-> :doc:`Component Analyzer </nodes/analyzer/component_analyzer>`
* Vector-> :doc:`Vector Math </nodes/vector/math_mk3>`
* Vector-> :doc:`Vector Noise </nodes/vector/noise_mk3>`
* Logic-> :doc:`Logic Functions </nodes/logic/logic_node>`
* List-> :doc:`List Mask (Out) </nodes/list_masks/mask>`
* Viz-> :doc:`Viewer Draw+ </nodes/viz/viewer_draw_mk5>`

`Download the example (JSON) <https://raw.githubusercontent.com/vicdoval/sverchok-examples/main/json_examples/Examples%20Node%20Studies/Separate%20Loose%20by%20Shared%20Edges.json>`_ — `Sverchok Examples catalogue <https://vicdoval.github.io/sverchok-examples/?q=Separate%20Loose%20by%20Shared%20Edges&origin=library>`_.

---------

The following legacy screenshots illustrate the same operation. In the new
node, connect edges and polygons to their respective sockets.

.. image:: https://cloud.githubusercontent.com/assets/619340/4186249/46e799f2-375f-11e4-8fab-4bf1776b244a.png
  :target: https://cloud.githubusercontent.com/assets/619340/4186249/46e799f2-375f-11e4-8fab-4bf1776b244a.png
  :alt: separate-looseDemo1.png

* Generator-> :doc:`Line </nodes/generator/line_mk4>`
* Generator-> :doc:`Plane </nodes/generator/plane_mk3>`
* List->List Main-> :doc:`List Join </nodes/list_main/join>`
* Modifiers->Modifier Change-> :doc:`Mesh Join </nodes/modifier_change/mesh_join>`
* Viz-> :doc:`Viewer Draw </nodes/viz/viewer_draw_mk4>`

---------

.. image:: https://user-images.githubusercontent.com/14288520/199344180-850a0af5-5174-464a-b89d-cc8099176051.png
  :target: https://user-images.githubusercontent.com/14288520/199344180-850a0af5-5174-464a-b89d-cc8099176051.png

* Generator-> :doc:`Cylinder </nodes/generator/cylinder_mk2>`
* Analyzers-> :doc:`Select Mesh Elements </nodes/analyzer/mesh_select_mk2>`
* Modifiers->Modifier Change-> :doc:`Mask Vertices </nodes/modifier_change/vertices_mask>`
* List-> :doc:`List Mask (Out) </nodes/list_masks/mask>`
* List->List Main-> :doc:`List Decompose </nodes/list_main/decompose>`
* NOT: Logic-> :doc:`Logic Functions </nodes/logic/logic_node>`
* Viz-> :doc:`Viewer Draw </nodes/viz/viewer_draw_mk4>`


