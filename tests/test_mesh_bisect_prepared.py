# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepared cuts must match independent cuts and own all output data."""
import unittest
from unittest.mock import patch
import numpy as np

from test_mesh_bisect_batch_fastpath import cube_grid, equal_result
from test_mesh_bisect_fill_fast import prisms
import mesh_bisect_numpy as core


class TestPreparedBisect(unittest.TestCase):
    def test_multiple_planes_and_modes(self):
        for v, f in (cube_grid(2), cube_grid(21), prisms(128, (4, 8))):
            prepared = core.PreparedBisectMesh(v, f)
            for point, normal in (((0, 0, .13), (0, 0, 1)),
                                  ((0, 0, .23), (.01, .02, 1)),
                                  ((0, 0, 10), (0, 0, 1)),
                                  ((0, 0, -10), (0, 0, 1))):
                for ci, co in ((False, False), (True, False),
                               (False, True), (True, True)):
                    for fill in (False, True):
                        kw = dict(clear_inner=ci, clear_outer=co, fill=fill)
                        with self.subTest(point=point, ci=ci, co=co, fill=fill):
                            equal_result(self, core.bisect_mesh(v, f, point, normal, **kw),
                                         prepared.bisect(point, normal, **kw))

    def test_snapshot_and_output_isolation(self):
        v, f = cube_grid(4)
        vertices, faces = v.copy(), np.asarray(f)
        prepared = core.PreparedBisectMesh(vertices, faces)
        vertices[:] = 99
        faces[:] = 0
        for z in (10, .13, -10, 10):
            args = ((0, 0, z), (0, 0, 1))
            expected = core.bisect_mesh(v, f, *args)
            first = prepared.bisect(*args)
            second = prepared.bisect(*args)
            equal_result(self, expected, first)
            first.vertices[:] = 99
            first.edges[:] = 0
            first.faces[0][:] = [0]
            equal_result(self, expected, second)
            equal_result(self, expected, prepared.bisect(*args))

    def test_cached_no_cut_edges_and_self_edges(self):
        v = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
        f = [[0, 0, 1, 2]] * 128
        prepared = core.PreparedBisectMesh(v, f)
        args = ((0, 0, 10), (0, 0, 1))
        expected = [core.bisect_mesh(v, f, *args, **kw)
                    for kw in ({}, {'clear_outer': True})]
        with patch.object(core, '_face_edges', wraps=core._face_edges) as called:
            for _ in range(3):
                for i, kw in enumerate(({}, {'clear_outer': True})):
                    equal_result(self, expected[i], prepared.bisect(*args, **kw))
            self.assertEqual(called.call_count, 2)

    def test_reuse_polygon_groups_and_concavity(self):
        for v, f in (prisms(32, (4, 8)), prisms(32, (4,))):
            prepared = core.PreparedBisectMesh(v, f)
            dense = len(set(map(len, f))) == 1
            cases = [((0,0,z), (0,0,1), eps)
                     for z,eps in ((.1,1e-5),(.2,1e-5),(-.1,1e-5),
                                   (.3,1e-3),(-.3,1e-3),(.4,1e-5))]
            expected = [core.bisect_mesh(v,f,p,n,threshold=eps)
                        for p,n,eps in cases]
            with patch.object(core, '_polygon_groups', wraps=core._polygon_groups) as groups, \
                 patch.object(core, '_quad_concavity', wraps=core._quad_concavity) as concavity:
                # A nonintersecting plane must not allocate classification caches.
                prepared.bisect((0,0,10),(0,0,1))
                self.assertEqual(groups.call_count,0)
                self.assertEqual(concavity.call_count,0)
                for (p,n,eps), result in zip(cases,expected):
                    equal_result(self,result,prepared.bisect(p,n,threshold=eps))
                self.assertEqual(groups.call_count,0 if dense else 1)
                self.assertEqual(concavity.call_count,3)

    def test_concavity_cache_handles_different_crossing_sets(self):
        v,f = cube_grid(10)
        prepared = core.PreparedBisectMesh(v,f)
        for z in (-.81,-.41,.03,.43,.83,-.81):
            for threshold in (1e-5,.01):
                args = ((0,0,z),(.03,.07,1))
                kw = dict(clear_inner=True,threshold=threshold)
                equal_result(self,core.bisect_mesh(v,f,*args,**kw),
                             prepared.bisect(*args,**kw))

    def test_concave_ngon_triangulation_is_reused_and_invalidated(self):
        # Large concave caps (like the Boolean face in CNC_CIRCLE...) are
        # expensive to ear-clip. All crossing planes share the same source
        # decomposition, but tolerance changes must invalidate it.
        count = 40
        theta = np.arange(count) * (2*np.pi/count)
        radius = np.where(np.arange(count) % 2, .65, 1.)
        ring = np.column_stack((radius*np.cos(theta), radius*np.sin(theta)))
        v = np.vstack((np.column_stack((ring,np.full(count,-1.))),
                       np.column_stack((ring,np.full(count,1.)))))
        f = [list(reversed(range(count))),list(range(count,2*count))]
        f += [[i,(i+1)%count,(i+1)%count+count,i+count] for i in range(count)]
        cases = [((offset,0.,0.),(1.,.04,0.),tolerance)
                 for offset,tolerance in ((.11,1e-5),(-.13,1e-5),
                                          (.17,1e-4),(-.21,1e-4))]
        options = dict(clear_inner=True,clear_outer=True,fill=True,
                       with_masks=True,with_provenance=True)
        reference = [core.bisect_mesh(v,f,p,n,threshold=eps,**options)
                     for p,n,eps in cases]
        prepared = core.PreparedBisectMesh(v,f)
        with patch.object(core,'_earclip_face',wraps=core._earclip_face) as earclip:
            for i,((p,n,eps),expected) in enumerate(zip(cases,reference)):
                actual = prepared.bisect(p,n,threshold=eps,**options)
                equal_result(self,expected,actual)
                for x,y in zip(expected.masks.as_lists(),actual.masks.as_lists()):
                    self.assertEqual(x,y)
                for x,y in zip(expected.provenance.as_lists(),actual.provenance.as_lists()):
                    self.assertEqual(x,y)
                self.assertEqual(earclip.call_count,2 if i<2 else 4)
                # Returned polygon and vertex data never alias cached pieces.
                if actual.faces:
                    actual.faces[0][:] = [0]
                    actual.vertices[:] = 99
            equal_result(self,reference[-1],
                         prepared.bisect(*cases[-1][:2],threshold=cases[-1][2],**options))
            self.assertEqual(earclip.call_count,4)

    def test_parallel_planes_and_axis_changes(self):
        for v,f in (cube_grid(10), prisms(32,(4,8))):
            prepared = core.PreparedBisectMesh(v,f)
            # Reverse normals and changing axes must produce independent cuts.
            cases = [((0,0,.1),(0,0,1)), ((0,0,.2),(0,0,1)),
                     ((0,0,-.2),(0,0,-1)), ((0,0,.1),(.1,.2,1)),
                     ((0,.1,0),(0,1,0)), ((0,.2,0),(0,1,0)),
                     ((0,-.2,0),(0,-1,0))]
            expected = [core.bisect_mesh(v,f,p,n) for p,n in cases]
            for (p,n), result in zip(cases,expected):
                equal_result(self,result,prepared.bisect(p,n))

    def test_parallel_tolerance_and_section(self):
        for v,f in (cube_grid(8), prisms(32,(4,8))):
            v = np.asarray(v) + (10000,-20000,30000)
            prepared = core.PreparedBisectMesh(v,f)
            for threshold in (0.,1e-5,.01):
                for offset in (-threshold,0.,threshold,.25):
                    for direction in (-1,1):
                        args = ((10000,-20000,30000+offset),(0,0,direction))
                        for ci,co,fill in ((False,False,False),(True,False,False),
                                           (False,True,True),(True,True,False)):
                            kw = dict(clear_inner=ci,clear_outer=co,fill=fill,
                                      threshold=threshold)
                            equal_result(self,core.bisect_mesh(v,f,*args,**kw),
                                         prepared.bisect(*args,**kw))

    def test_grouped_flags_match_direct_classification(self):
        rng = np.random.default_rng(42)
        xyz = rng.normal(size=(500,3))
        polys = [rng.choice(len(xyz), int(k), replace=False).tolist()
                 for k in rng.choice([3,4,8,17], 300)]
        for axis in range(3):
            cache = {}
            for offset, direction, threshold in ((0.,1,0.),(.25,1,.01),
                                                   (-.25,-1,1e-5)):
                normal = np.eye(3)[axis] * direction
                point = np.eye(3)[axis] * offset
                signed = (xyz-point) @ normal
                sides = np.where(signed>threshold,1,np.where(signed<-threshold,-1,0))
                positive,negative,_ = core._batch_face_flags_and_concavity(
                    xyz,sides,polys,threshold,cache=cache)
                for side,actual in zip((1,-1),(positive,negative)):
                    expected = [any(sides[i]==side for i in face) for face in polys]
                    np.testing.assert_array_equal(actual,expected)

    def test_wire_and_empty(self):
        for v, f in (([[-1,0,0],[1,0,0],[0,1,0]], [[0,1],[1,2]]), ([], [])):
            prepared = core.PreparedBisectMesh(v, iter(f))
            for ci, co in ((False,False),(True,False),(False,True),(True,True)):
                kw = dict(clear_inner=ci, clear_outer=co)
                equal_result(self, core.bisect_mesh(v,f,(0,0,0),(1,0,0),**kw),
                             prepared.bisect((0,0,0),(1,0,0),**kw))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            core.PreparedBisectMesh([[0,0,0]], [[0,1,2]])
        with self.assertRaises(ValueError):
            core.PreparedBisectMesh([[float('nan'),0,0]], [])
        p = core.PreparedBisectMesh([[0,0,0]], [])
        with self.assertRaises(ValueError):
            p.bisect((0,0,0),(0,0,0))


if __name__ == '__main__':
    unittest.main()
