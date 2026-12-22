# Bisect NumPy development notes

## Optional Numba experiments

Numba is intentionally not required by the node. Experimental clipping,
topology, remap, face classification and cap-contour kernels were tested
with Python 3.11, NumPy 2.2.6 and Numba 0.61.2. The combined experiment
reduced median warm end-to-end time by 9.8% over NumPy, or 15% for
many separate caps. Individual clipping and topology/remap improvements
were around 2%. The first full JIT cut cost roughly one second, in addition
to import and other kernel compilation.

These experiments did not justify maintaining a second implementation.
They are retained in Git history at commit
`d6b826c52e9f6b9785eea539905451a1cfecc3e2` (including their tests and CI workflow).
The combined experiment was reported in Actions run 47696313697.
No Numba dependency or code path is active in production.

## Geometry and benchmark policy

Exact differential tests against earlier NumPy revisions protect unchanged
output ordering. BMesh comparisons use approximate vertex correspondence and
surface/volume diagnostics, not identical polygon triangulation.
Nested caps use even/odd containment and preserve boundary vertices.
For the nested-cap fixtures, BMesh's positive-side cap winding was
inconsistent with the adjacent faces. Compare consistently oriented volume
as a separate diagnostic and require NumPy winding consistency.
This was confirmed in runs 47712932851 and 47713745645.

Timings include mesh construction and default list conversion, not node-tree
scheduling. Ratios from separate runners are approximate, not evidence of
regression. Prefer paired comparisons on the same runner.

## Final pre-integration validation

GitHub Actions run 47822072192 passed all 102 standalone tests,
198 exact differential comparisons against the historical Fill Fast
revision, 54 prepared-cut groups, 20 exact nested-cap revision comparisons,
48 BMesh matrix cases, 27 BMesh multi-plane groups and 20 BMesh nested-cap
geometry comparisons. The four committed JSON examples passed import and
connected-socket evaluation, including layout and links.

Median NumPy/BMesh wall-time ratios (lower is better) were 0.743 for
individual cuts, 0.826 for crossing planes, 0.510 for mixed crossing/missing
planes, 0.094 for missing planes, and 1.990 for nested caps. NumPy was
faster in 35/48 individual cases, 27/27 multi-plane groups, and 3/20
nested-cap cases. These measurements are not performance guarantees.
The simplified prepared implementation had a paired median ratio of
1.004 versus the preceding implementation. Nested-cap validation batching
had a paired median ratio of 0.894 versus Ear Cache.

The routine CI no longer fetches historical development commits: it
tests the current implementation and compares it with BMesh and independent
cuts. The historical comparison scripts remain available for reproducing
the earlier results with explicitly supplied baseline module files.
Interactive visual inspection of the examples remains separate from
background Blender validation.

## MK2 Split initial benchmark

Actions run 47857666286 passed 66/66 exact two-half comparisons. Median
Split / two independent prepared NumPy cuts was 0.912 for crossing planes
without Fill (21/22 faster), 0.948 with Fill (22/22), and 0.916 for misses
(20/22). The ordinary cut path passed 198 exact historical comparisons;
paired ratios were 0.999 small, 1.001 large, and 0.998 missing planes.
The Blender BMesh comparison passed its geometry checks, with median
NumPy/BMesh 0.683 single cut, 0.656 crossing planes, 0.503 mixed planes,
0.117 misses, and 1.933 nested caps. The node smoke test failed because it
imported the PlaneCut class before Blender reloaded the addon. This is
corrected by importing addon classes after enabling it. Shared batch
clipping for Split is evaluated in a separate paired revision benchmark.

## Shared batch Split validation

Actions run 47860891150 passed both jobs, including 66/66 exact split
comparisons, 198 exact ordinary comparisons, Blender node evaluation
and the four committed JSON examples. Split / two independent prepared
cuts was 0.887 (cross), 0.939 (fill), 0.955 (miss). Relative to the
initial Split on the same runner, medians were 0.997, 1.000, 0.999:
shared batch clipping offers little additional median benefit.
Ordinary paired ratios were 0.996, 1.000, 0.999. BMesh comparisons were
0.740 single, 0.721 crossing, 0.519 mixed, 0.123 miss, 1.948 nested caps.

## Sequential and Between Planes validation

Actions run 47865720642 passed both jobs: 127 standalone tests,
198 exact ordinary comparisons, 66 exact split comparisons, 54 prepared
groups, Blender node evaluation and all four JSON imports. The ordinary
paired median ratios were 0.999 small, 1.000 large, 1.000 misses.
Split paired ratios were 0.998 crossing, 1.001 fill, 0.999 misses
relative to the preceding implementation. NumPy/BMesh medians were
0.791 single, 0.790 crossing, 0.533 mixed, 0.104 miss, 1.962 nested caps.

## Advanced caps validation

Actions run 47869506565 passed Blender smoke (including new cap modes),
all four JSON imports, 48 individual and 27 multi-plane BMesh groups,
and 20/20 nested-cap geometry checks. Standalone failed the directed-edge
check for cube_grid(4), whose faces are inward oriented; the strict test
now asserts that input winding and reverses the fixture before cutting.
Paired revision benchmarks did not run because of that test failure.
NumPy/BMesh medians: 0.717 single, 0.823 crossing, 0.511 mixed,
0.096 miss, 1.964 nested caps. The next run includes ordered contours.

## Full MK2 feature validation

Actions run 47880153445 passed both jobs: 136 standalone tests,
198 exact differential cases plus edge cases, 66 exact Split groups,
Blender node processing and the four existing JSON imports. The ordinary
paired ratios were 0.999 small, 1.000 large, 0.997 misses; Split revision
ratios were 1.003 crossing, 1.001 fill, 0.998 misses.
NumPy/BMesh medians: 0.668 single, 0.667 crossing, 0.508 mixed,
0.117 misses and 1.938 nested caps (20/20 geometry matches).
Five new native examples will be generated by Blender CI and included
from its verified exports, with strict committed-file checking restored
after generation.

## Native examples and pre-PR cleanup

Actions run 47881387179 passed both jobs and all nine example round trips,
including the exact weighted-source and contour data. The five new native
exports are included directly from the successful Blender job. The routine
CI now checks all nine committed files and no longer fetches a historical
baseline SHA. Historical paired comparison scripts remain available.
The last paired ordinary ratios were 1.001 small, 1.001 large, 0.999 misses;
Split revision ratios were 1.001, 1.002, 1.002. NumPy/BMesh medians:
0.667 single, 0.724 crossing, 0.508 mixed, 0.111 misses, 1.908 nested caps.
The upstream comparison at the preceding commit reported 34 commits ahead
and zero behind master (66e1ee97351925468554a0534a332548da65a840).

## Pre-PR audit

Actions 47889156326 passed both jobs: 136 standalone tests, 66 exact
Split groups, connected legacy replacement, nine committed JSON imports,
and all BMesh geometry checks. NumPy/BMesh medians 0.743 single,
0.712 crossing, 0.501 mixed, 0.094 misses, 1.770 nested caps.
Upstream master was unchanged (35 commits ahead, zero behind).
The audit consolidates plane extraction, ensures temporary BMesh copies
are freed on exceptions, and tests a vectorized explicit-edge filter for
large uniform polygon meshes. The latter is benchmarked against the
previous core in a separate same-runner comparison; it is not assumed to
be faster until measured. No ordinary-cut output semantics are changed.

## Final audited performance and validation

Actions run 47902923069 passed both jobs (the same source tree as
c0483288ac7a97e27e45ce267ce97f274a3f88e6, retried with an empty commit
after scheduling stalled). Results:

* 137 standalone tests passed.
* Connected legacy replacement and temporary BMesh exception cleanup passed.
* All nine committed JSON examples passed native Blender round trips.
* 66/66 exact Split comparisons; Split / independent prepared cuts:
  0.912 crossing, 0.939 fill, 0.963 miss.
* 66/66 exact explicit-topology comparisons against pre-audit MK2.
  Large uniform polygon meshes with explicit edges: median current/previous
  0.795, faster in 27/27 groups. Scalar fallback: 0.999, faster in 21/39.
  Retain the vectorized filter. The paired benchmark remains reproducible
  with `tests/benchmark_mesh_bisect_explicit_edges.py` and the previous
  core from cfdacb84fd88dd77385062e81d810bd96db25bfa, but is not run
  routinely after development.
* Prepared / independent cuts: 0.823 crossing, 0.750 mixed, 0.381 miss,
  faster in all 54 groups.
* Blender NumPy/BMesh medians: 0.711 single cut (35/48 faster),
  0.802 multiple crossing planes, 0.540 mixed planes, 0.096 misses,
  2.005 nested caps (20/20 geometry matches, 3/20 faster).
  Multiple-plane groups: 9/9 faster in each category.
  These BMesh comparisons are same-runner within each benchmark, not
  revision comparisons across different runners.

No further geometry changes are included in this cleanup. Remaining
limitations include the cost of nested cap triangulation, unsupported
touching/intersecting cap contours, and explicit engine differences.
Interactive visual review and integration with future Mesh Socket work
are separate from the automated validation.

## Interactive feedback follow-up

Move Implementation to the N-panel, expose both section contour outputs
as Vertices sockets (local 2D coordinates use zero Z), use both Remove
flags plus Fill instead of a separate Section Surface operation, migrate
the old development enum and JSON sockets, accumulate Cut Vertices Mask
through successive cuts, and merge compatible nested cap triangles into
convex patches in N-gons mode. The final-plane cut-edge/contour semantics
are retained. The new behavior needs CI validation; no performance result
is assumed.

## Concave planar dissolve follow-up

Actions 49510026628 passed both jobs after the interactive feedback.
NumPy/BMesh medians: 0.753 single, 0.721 crossing, 0.518 mixed,
0.105 misses and 2.611 nested caps (20/20 geometric matches). Convex-only
merging retained many avoidable diagonals on annular caps.

Replace convex merging with a reusable vertex-preserving planar dissolve.
Regions are merged only when their vertex intersection consists of the
endpoints of one oppositely oriented shared edge. This preserves a simple
disk boundary without requiring convexity, using union-by-size and a
single boundary reconstruction rather than rebuilding rings per merge.
The longest diagonals are processed first; the result is deterministic,
not a globally optimal polygon partition for arbitrary multiple holes.
Full angle-based Limited Dissolve and interior vertex removal are out of
scope. New tests check two-face annuli, concave regions, multiple holes,
boundary edges, winding, protected edges and source groups. The paired
benchmark measures both the dissolve stage and full nested-cap generation.

## Planar dissolve validation and compact node layout

Actions 49755323644 passed both jobs. All 14 annular benchmark
configurations (8 to 256 points per ring, two hole sizes) yielded two
simple faces. Same-runner median new/previous timing: 0.162 for the
dissolve stage, 0.696 for complete cap generation; faster in 14/14
cases for each stage. NumPy/BMesh medians: 0.747 single, 0.830 crossing,
0.517 mixed, 0.097 miss, 2.115 nested caps (20/20 geometry matches).
The compact UI uses three independent collapsed output groups, keeps
linked sockets visible, and defaults to 180 px width. The geometry
algorithm is unchanged in this UI follow-up.

## Edge provenance follow-up

Merge 2794e3b passed Bisect NumPy CI (49773905820) and Link Search
(49773905847). The new optional Original Edge Index output follows
the actual input edge row order, or sorted inferred boundary pairs
when no explicit edges exist. It composes edge origins through successive
cuts and uses -1 for generated edges. Only an active edge-origin output
requests the additional mapping; ordinary geometry behavior is unchanged.
Topology Inputs moves to the N-panel, retaining the separate-input default
and the legacy replacement behavior.

## Inverted Between Planes

Previous run 49785163092 passed standalone suites but failed the Blender
Original Edge Index socket integration assertion. Guard metadata socket
upgrades against partially constructed collections and enforce canonical
output ordering. Keep the original assertion and add diagnostic checks.

Between Planes gains Invert, default off. It evaluates the two exterior
half-space cuts independently and joins their geometry without welding,
preserving source indices and concatenating masks/contours in piece
order. It retains one result per input mesh (including empty results
unless Clean Output is enabled). Both engines use their existing cutting
routines. Inverted cuts reject overlapping tolerance bands. New tests
cover complement volume, caps, provenance, both engines, contours,
output type, reversal, empty results and JSON property persistence.


### Real-world concave Boolean mesh: CNC circle example

The bundled `CNC_CIRCLE_BISEECT_NEST_EXPORT.json` example slices a Boolean
difference with 67 planes, using both Remove flags and Fill. On a local
Blender 4.3.2 reconstruction (769 vertices, 592 faces, largest face 169
vertices), profiling showed that repeated ear-clipping of the large
concave polygon consumed most of the NumPy time. The previous section
implementation also built and annotated a half-mesh before discarding it.

The prepared mesh now lazily caches the plane-independent decomposition of
crossing faces for the current tolerance. Filled section extraction exports
the cap directly from expanded vertex IDs and does not construct discarded
half-mesh edges/metadata; tests check exact geometry, masks and provenance.
Ear clipping uses Python float pairs for scalar predicates, retaining the
same dominant-axis projection, tolerance and ear order.

The reconstructed example's median NumPy N-gon runtime dropped from about
7.1 s to 0.29 s in local Blender measurements (machine-dependent; not the
full node graph). BMesh and NumPy can differ in topology: triangulating
source n-gons for clipping can create additional collinear section vertices.

The Blender CI runs `benchmark_mesh_bisect_cnc_example_blender.py` against
the actual upstream input graph of the bundled example, without requiring
the optional downstream export/nesting dependencies. It reports both MK2
engines and the legacy prepared BMesh path, with no speed assertion.
