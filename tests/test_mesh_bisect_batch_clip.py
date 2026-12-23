# SPDX-License-Identifier: GPL-3.0-or-later
"""Ordered batch clipping must match the general path, including fallback."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'utils' / 'mesh'))
import mesh_bisect_numpy as core


def prisms(count, sides):
    vertices, faces = [], []
    for i in range(count):
        base = len(vertices)
        vertices.extend((3*i+np.cos(2*np.pi*j/sides), np.sin(2*np.pi*j/sides), z)
                        for z in (-1.,1.) for j in range(sides))
        faces.extend([list(range(base+sides-1,base-1,-1)),
                      list(range(base+sides,base+2*sides))])
        for j in range(sides):
            k=(j+1)%sides
            faces.append([base+j,base+k,base+sides+k,base+sides+j])
    return vertices, faces


class TestBatchClip(unittest.TestCase):
    def compare(self, v, f, point, normal, ci=False, co=False, fill=False, eligible=True):
        kwargs = dict(clear_inner=ci, clear_outer=co, fill=fill)
        seen=[]
        original=core._batch_clip_faces
        def observe(*args):
            result=original(*args)
            seen.append(result is not None)
            return result
        with patch.object(core, '_batch_clip_faces', side_effect=observe):
            actual=core.bisect_mesh(v,f,point,normal,**kwargs)
        self.assertEqual(seen,[eligible])
        with patch.object(core, '_batch_clip_faces', return_value=None):
            expected=core.bisect_mesh(v,f,point,normal,**kwargs)
        np.testing.assert_array_equal(actual.vertices,expected.vertices)
        np.testing.assert_array_equal(actual.edges,expected.edges)
        self.assertEqual(actual.faces,expected.faces)

    def test_quad_and_mixed_ngon_prisms(self):
        for sides in (4,8):
            v,f=prisms(128,sides)
            for ci,co,fill in ((False,False,False),(True,False,False),
                               (False,True,False),(True,False,True),(False,True,True)):
                self.compare(v,f,(0,0,.1),(0,0,1),ci,co,fill)

    def test_triangles_shuffled_arbitrary_planes(self):
        rng=np.random.default_rng(42)
        v=rng.normal(size=(1024,3))
        f=[rng.choice(len(v),3,replace=False).tolist() for _ in range(1024)]
        for i in range(8):
            normal=rng.normal(size=3)
            rng.shuffle(f)
            for ci,co in ((False,False),(True,False),(False,True)):
                self.compare(v,f,(0.,0.,0.),normal,ci,co)

    def test_fallback_on_plane_and_repeated_indices(self):
        v,f=prisms(128,4)
        v=list(v); v[0]=(*v[0][:2],0.)
        self.compare(v,f,(0,0,0),(0,0,1),eligible=False)
        # Repeated-index triangle still crosses the plane; no batch allowed.
        v,f=prisms(128,4)
        tri=[[a,b,c] for a,b,c,d in f]+[[a,c,d] for a,b,c,d in f]
        tri[2]=[0,0,4]
        self.compare(v,tri,(0,0,0),(0,0,1),eligible=False)

    def test_section_and_small_batch(self):
        v,f=prisms(128,4)
        self.compare(v,f,(0,0,0),(0,0,1),True,True,eligible=False)
        v,f=prisms(3,4)
        self.compare(v,f,(0,0,0),(0,0,1),eligible=False)

    def test_mixed_crossing_arities_and_concave_guard(self):
        v,f=prisms(128,4)
        a,b,c,d=f[2]; f[2:3]=[[a,b,c],[a,c,d]]
        self.compare(v,f,(0,0,0),(0,0,1),eligible=False)
        # Directly check the guard without requiring the external ear-clipper.
        v,f=prisms(128,4); a=np.asarray(v); dense=np.asarray(f)
        sides=np.sign(a[:,2]); flags=sides[dense]
        pos=np.any(flags>0,axis=1); neg=np.any(flags<0,axis=1)
        concave=np.zeros(len(f),bool); concave[2]=True
        self.assertIsNone(core._batch_clip_faces(f,dense,sides,pos,neg,concave,len(v),False,False))

if __name__ == '__main__':
    unittest.main()
