# This file is part of project Sverchok. It's copyrighted by the contributors
# recorded in the version control history of the file, available from
# its original location https://github.com/nortikin/sverchok/commit/master
#
# SPDX-License-Identifier: GPL3
# License-Filename: LICENSE

from math import sqrt
import warnings

import numpy as np
from mathutils.bvhtree import BVHTree
from sverchok.utils.modules.vector_math_utils import angle_between, unit_vector
from sverchok.dependencies import FreeCAD
if FreeCAD is not None:
    import Part
    from  FreeCAD import Base
from sverchok.utils.surface.freecad import is_solid_face_surface
from sverchok.dependencies import numba, scipy
from sverchok.utils.sv_mesh_utils import polygons_to_edges_np
from sverchok.utils.modules.edge_utils import adjacent_faces_number


def _compile_numba(kernel, arguments):
    """Compile before calling a kernel which mutates particle state.

    Only compilation errors recover to NumPy. Runtime errors propagate; retrying
    after a kernel has started could apply some forces or steps twice.
    """
    try:
        kernel.compile(tuple(numba.typeof(value) for value in arguments))
    except numba.core.errors.NumbaError as error:
        warnings.warn(f"Pulga Numba compilation failed; using NumPy: {error}",
                      RuntimeWarning, stacklevel=2)
        return False
    return True

def np_dot(u, v, axis=1):
    return np.sum(u * v, axis=axis)

def reflect(v1, mirror):

    dot2 = 2 * np.sum(mirror * v1, axis=1)
    return v1 - (dot2[:, np.newaxis] * mirror)

def _pair_index_dtype(n):
    return np.int16 if n <= np.iinfo(np.int16).max + 1 else np.int32


def cross_indices3(n):
    '''create crossed indices'''

    nu = np.sum(np.arange(n, dtype=np.int64))
    ind = np.zeros((nu, 2), dtype=_pair_index_dtype(n))
    c = 0
    for i in range(n-1):
        l = n-i-1
        np_i = np.full(n-i-1, i, dtype=np.int32)
        np_j = np.arange(i+1, n, dtype=np.int32)
        np_a = np.stack((np_i, np_j), axis=-1)
        ind[c:c+l, :] = np_a
        c += l

    return ind


def numpy_match_long_repeat(p):
    '''match list length by repeating last one'''
    q = []
    maxl = 0
    for g in p:
        maxl = max(maxl, g.shape[0])
    for g in p:
        difl = maxl - g.shape[0]
        if difl > 0:
            rr = np.repeat(g[np.newaxis, -1], difl, axis=0)
            g = np.concatenate((g, rr))
        q.append(g)
    return q


def numpy_fit_long_repeat(p, maxl):
    '''match list length by repeating last one or removing end'''
    q = []
    for g in p:
        difl = maxl - g.shape[0]
        if difl > 0:
            rr = np.repeat(g[np.newaxis, -1], difl, axis=0)
            g = np.concatenate((g, rr))
        if difl < 0:
            g = g[:maxl]
        q.append(g)
    return q


def match_cylce(p, n):
    '''append cylcing till have n items'''
    difference = n - len(p)
    for i in range(difference):
        p.append(p[i % len(p)])


def expand_pols_numpy(p, len_max):
    '''to fit variable sided polygons in one array (cycling)'''
    np_match_cycle = np.vectorize(match_cylce)
    np_match_cycle(p, len_max)
    new_pols = np.zeros((len(p), len_max), dtype=np.int32)
    for i in range(len(p)):
        new_pols[i, :] = p[i]
    return new_pols


def calc_rest_length(np_verts, np_springs):
    '''calculate edges length'''
    pairs_springs = np_verts[np_springs, :]
    vect_rest = (pairs_springs[:, 0, :] - pairs_springs[:, 1, :])
    dist_rest = np.linalg.norm(vect_rest, axis=1)
    return dist_rest


def pols_normals(pol_v, mag):
    '''get actual polygons normal with controlled magnitude'''
    v1 = pol_v[:, 1, :] - pol_v[:, 0, :]
    v2 = pol_v[:, 2, :] - pol_v[:, 0, :]
    pols_normal = np.cross(v1, v2)
    pols_normal_d = np.linalg.norm(pols_normal, axis=1)
    return pols_normal / pols_normal_d[:, np.newaxis] * mag


def calc_area(pol_side_max, pol_v, pols_normal):
    '''calculate polygons area (equal sided polygons)'''
    prod = np.zeros((pol_side_max, len(pols_normal), 3), dtype=np.float32)
    for i in range(pol_side_max):
        prod[i, :, :] = np.cross(pol_v[:, i, :], pol_v[:, (i + 1) % pol_side_max, :])
    tot = np.sum(prod, axis=0)
    return abs(np.sum(tot * pols_normal, axis=1) / 2)


def calc_area_var_sides(pol_side_max, pols_sides, pol_v, pols_normal):
    '''calculate polygons area (variable sided polygons)'''
    prod = np.zeros((pol_side_max, len(pols_sides), 3), dtype=np.float32)
    for i in range(pol_side_max):
        mask = pols_sides > i
        prod[i, mask, :] = np.cross(pol_v[mask, i, :], pol_v[mask, (i + 1) % pol_side_max, :])

    tot = np.sum(prod, axis=0)
    return abs(np.sum(tot * pols_normal, axis=1) / 2)


def bvh_safe_check(verts, pols):
    len_v = len(verts)
    for p in pols:
        for c in p:
            if c > len_v:
                raise Exception(f"Index {c} should be less than vertices length ({len_v})")


def _accumulate_point_attractors(verts, points, strengths, cutoffs, decays, resultant):
    for i in range(len(verts)):
        sx = sy = sz = 0.0
        for j in range(len(points)):
            x = verts[i, 0] - points[j, 0]
            y = verts[i, 1] - points[j, 1]
            z = verts[i, 2] - points[j, 2]
            distance = sqrt(x*x + y*y + z*z)
            if distance > cutoffs[j] or distance == 0:
                continue
            denominator = min(1e4, max(1e-2, distance ** decays[j]))
            sx -= x * strengths[j] / denominator
            sy -= y * strengths[j] / denominator
            sz -= z * strengths[j] / denominator
        resultant[i, 0] += sx
        resultant[i, 1] += sy
        resultant[i, 2] += sz


_point_attractors_numba = None
if numba is not None and not numba.config.DISABLE_JIT:
    _point_attractors_numba = numba.njit(
        cache=True, boundscheck=True, error_model="numpy")(_accumulate_point_attractors)
HAS_NUMBA_ATTRACTORS = _point_attractors_numba is not None


class SvAttractorsForce():
    def __init__(self, location, strength, clamp, decay_power, use_numba=True):

        np_location = np.array(location)
        np_strength = np.array(strength)
        np_clamp = np.array(clamp)
        np_decay_pow = np.array(decay_power)
        params = numpy_match_long_repeat([np_location, np_strength, np_clamp, np_decay_pow])
        self.points = params[0]
        self.strength = params[1]
        self.use_attractors = np.any(params[1] != 0)
        self.clamp = params[2]
        self.decay = params[3]
        self.use_numba = use_numba



    def setup(self, ps):
        self._numba_ready = False
        self._numba_parameters = None
        if self.use_numba and HAS_NUMBA_ATTRACTORS:
            self._numba_parameters = tuple(np.ascontiguousarray(value, dtype=np.float64)
                for value in (self.points, self.strength, self.clamp, self.decay))


    def add(self, ps):
        if not self.use_attractors:
            return
        if (self._numba_parameters is not None and ps.verts.shape == (ps.v_len, 3)
                and ps.verts.dtype == np.float64 and ps.force_resultant.dtype == np.float64
                and ps.force_resultant.shape == ps.verts.shape
                and ps.force_resultant.flags.writeable):
            arguments = (ps.verts, *self._numba_parameters, ps.force_resultant)
            if not self._numba_ready:
                self._numba_ready = _compile_numba(_point_attractors_numba, arguments)
                if not self._numba_ready:
                    self._numba_parameters = None
            if self._numba_ready:
                _point_attractors_numba(*arguments)
                return
        v_attract = ps.verts[np.newaxis, :, :] - self.points[:, np.newaxis, :]
        dist_attract = np.linalg.norm(v_attract, axis=2)
        mask = dist_attract > self.clamp[:, np.newaxis]
        mask_true = np.invert(mask)
        dist_attract2 = np.power(np.where(dist_attract == 0, 1., dist_attract),
                                self.decay[:, np.newaxis])
        dist_attract_cor = np.clip(dist_attract2[mask_true], 1e-2, 1e4)

        v_attract *= self.strength[:, np.newaxis, np.newaxis]
        v_attract_normal = v_attract[mask_true] / dist_attract_cor[:, np.newaxis]

        v_attract[mask_true] = -v_attract_normal
        v_attract[mask, :] = 0

        r_attract = np.sum(v_attract, axis=0)
        ps.force_resultant += r_attract



class SvAttractorsLineForce():
    def __init__(self, location, direction, strength, clamp, decay_power):

        np_location = np.array(location)
        np_direction = np.array(direction)
        np_strength = np.array(strength)
        np_clamp = np.array(clamp)
        np_decay_pow = np.array(decay_power)
        params = numpy_match_long_repeat([np_location, np_direction, np_strength, np_clamp, np_decay_pow])
        self.points = params[0]
        self.direction = params[1]/np.linalg.norm(params[1], axis=1)[:, np.newaxis]
        self.strength = params[2]
        self.use_attractors = np.any(params[2] != 0)
        self.clamp = params[3]
        self.decay = params[4]



    def setup(self, ps):
        pass


    def add(self, ps):
        if not self.use_attractors:
            return
        v_attract = ps.verts[np.newaxis, :, :] - self.points[:, np.newaxis, :]
        vect_proy = np_dot(v_attract, self.direction[:, np.newaxis, :], axis=2)

        closest_point = self.points[:, np.newaxis, :] + vect_proy[:, :, np.newaxis] * self.direction[:, np.newaxis, :]

        dif_v = closest_point -  ps.verts[np.newaxis, :, :]
        dist_attract = np.linalg.norm(dif_v, axis=2)
        mask = dist_attract > self.clamp[:, np.newaxis]

        mask_true = np.invert(mask)
        dist_attract2 = np.power(dist_attract, self.decay[:, np.newaxis])
        dist_attract_cor = np.clip(dist_attract2[mask_true], 1e-2, 1e4)

        dif_v *= self.strength[:, np.newaxis, np.newaxis]
        v_attract_normal = dif_v[mask_true] / dist_attract_cor[:, np.newaxis]

        v_attract[mask_true] = v_attract_normal
        v_attract[mask, :] = 0

        r_attract = np.sum(v_attract, axis=0)
        ps.force_resultant += r_attract


class SvAttractorsPlaneForce():
    def __init__(self, location, normal, strength, clamp, decay_power):

        np_location = np.array(location)
        np_normal = np.array(normal)
        np_strength = np.array(strength)
        np_clamp = np.array(clamp)
        np_decay_pow = np.array(decay_power)
        params = numpy_match_long_repeat([np_location, np_normal, np_strength, np_clamp, np_decay_pow])

        self.points = params[0]
        self.normal = params[1]/np.linalg.norm(params[1], axis=1)[:, np.newaxis]
        self.strength = params[2]
        self.use_attractors = np.any(params[2] != 0)
        self.clamp = params[3]
        self.decay = params[4]



    def setup(self, ps):
        pass


    def add(self, ps):
        if not self.use_attractors:
            return

        v_attract = ps.verts[np.newaxis, :, :] - self.points[:, np.newaxis, :]
        signed_distance = np_dot(v_attract, self.normal[:, np.newaxis, :], axis=2)
        distance = np.abs(signed_distance)
        active = (distance <= self.clamp[:, np.newaxis]) & (distance != 0)
        # Substitute one only for inactive entries; negative/fractional powers
        # never evaluate at zero or at a signed distance.
        powered = np.power(np.where(active, distance, 1.), self.decay[:, np.newaxis])
        denominator = np.clip(powered, 1e-2, 1e4)
        scale = -np.sign(signed_distance) * self.strength[:, np.newaxis] / denominator
        scale[~active] = 0
        v_attract = self.normal[:, np.newaxis, :] * scale[:, :, np.newaxis]

        r_attract = np.sum(v_attract, axis=0)
        ps.force_resultant += r_attract


class SvVortexForce():

    def __init__(self, location, direction, rot_strength, inflow_strength, forward_strength, clamp, decay_power):


        np_location = np.array(location)
        np_direction = np.array(direction)
        np_rot_strength = np.array(rot_strength)
        np_inflow_strength = np.array(inflow_strength)
        np_forward_strength = np.array(forward_strength)
        np_clamp = np.array(clamp)
        np_decay_pow = np.array(decay_power)
        params = numpy_match_long_repeat([np_location, np_direction, np_rot_strength, np_inflow_strength, np_forward_strength, np_clamp, np_decay_pow])
        self.points = params[0]
        self.direction = params[1]/np.linalg.norm(params[1], axis=1)[:, np.newaxis]
        self.rot_strength = params[2]
        self.use_rotation = np.any(params[2] != 0)
        self.inflow_strength = params[3]
        self.use_inflow = np.any(params[3] != 0)
        self.forward_strength = params[4]
        self.use_forward = np.any(params[4] != 0)
        self.use_vortex = np.any([self.use_rotation, self.use_inflow, self.use_forward])
        self.clamp = params[5]
        self.decay = params[6]



    def setup(self, ps):
        pass


    def add(self, ps):

        if not self.use_vortex:
            return

        v_attract = ps.verts[np.newaxis, :, :] - self.points[:, np.newaxis, :]
        vect_proy = np_dot(v_attract, self.direction[:, np.newaxis, :],axis=2)

        closest_point = self.points[:, np.newaxis, :] +vect_proy[:, :, np.newaxis] * self.direction[:, np.newaxis, :]

        dif_v = closest_point -  ps.verts[np.newaxis, :, :]
        dist_attract = np.linalg.norm(dif_v, axis=2)
        mask_true = dist_attract < self.clamp[:, np.newaxis]

        dist_attract2 = np.power(dist_attract, self.decay[:, np.newaxis])
        dist_attract_cor = np.clip(dist_attract2, 1e-2, 1e4)


        v_attract_normal = dif_v/ dist_attract_cor[:, :,np.newaxis]
        v_attract[:] = 0

        if self.use_rotation:
            v_rotation = np.cross(v_attract_normal, self.direction[:, np.newaxis, :]) * self.rot_strength[:, np.newaxis, np.newaxis]
            v_attract[mask_true] += v_rotation[mask_true]

        if self.use_forward:
            v_forward = self.direction[:, np.newaxis, :] *  self.forward_strength[:, np.newaxis, np.newaxis] / dist_attract_cor[:, :,np.newaxis]
            v_attract[mask_true] += v_forward[mask_true]

        if self.use_inflow:
            v_attract_normal *= self.inflow_strength[:, np.newaxis, np.newaxis]
            v_attract[mask_true] += v_attract_normal[mask_true]


        r_attract = np.sum(v_attract, axis=0)
        ps.force_resultant += r_attract


class SvBoundingBoxForce():
    def __init__(self, b_box):

        np_bbox = np.array(b_box)
        bbox_max = np.amax(np_bbox, axis=0)
        bbox_min = np.amin(np_bbox, axis=0)
        self.bbox_min = bbox_min
        self.bbox_max = bbox_max

    def setup(self, ps):
        pass

    def add(self, ps):
        min_mask = ps.verts <= self.bbox_min + ps.rads[:, np.newaxis]
        max_mask = ps.verts >= self.bbox_max - ps.rads[:, np.newaxis]
        out_vals = np.any([min_mask, max_mask], axis=0)

        ps.vel[out_vals] = 0
        ps.force_resultant[out_vals] = 0

        ps.verts = np.clip(ps.verts, self.bbox_min + ps.rads[:, np.newaxis], self.bbox_max - ps.rads[:, np.newaxis])


def project_on_plane(vects, normal):
    distance = np.sum(vects * normal, axis=1)
    return vects - normal * distance[:,np.newaxis]


class SvBoundingSphereForce():
    def __init__(self, center, radius):


        self.center = center[0]
        self.radius = radius[0]



    def setup(self, ps):
        pass


    def add(self, ps):
        vs = ps.verts - self.center
        dist = np.linalg.norm(vs, axis=1)
        mask = dist + ps.rads > self.radius
        vs_normal = vs[mask]/dist[mask, np.newaxis]
        ps.verts[mask] = self.center + vs_normal*(self.radius - ps.rads[mask])[:,np.newaxis]

        ps.vel[mask] = project_on_plane(ps.vel[mask], vs_normal)
        ps.force_resultant[mask] = project_on_plane(ps.force_resultant[mask], vs_normal)


class SvBoundingSphereSurfaceForce():
    def __init__(self, center, radius):


        self.center = center[0]
        self.radius = radius[0]



    def setup(self, ps):
        pass


    def add(self, ps):
        vs = ps.verts - self.center
        dist = np.linalg.norm(vs, axis=1)
        mask = dist == 0
        vs[mask] = [1., 0., 0.]
        dist[mask] = 1
        vs_normal = vs/dist[:, np.newaxis]
        ps.verts = self.center + vs_normal * self.radius

        ps.vel = project_on_plane(ps.vel, vs_normal)
        ps.force_resultant = project_on_plane(ps.force_resultant, vs_normal)


class SvBoundingPlaneSurfaceForce():
    def __init__(self, center, normal):


        self.center = np.array(center[0])
        self.normal = np.array(normal[0])
        self.normal = self.normal/np.linalg.norm(self.normal)


    def setup(self, ps):
        pass


    def add(self, ps):

        vs = ps.verts - self.center
        distance = np.sum(vs * self.normal, axis=1)
        ps.verts = ps.verts - self.normal[np.newaxis, :] * distance[:, np.newaxis]

        ps.vel = project_on_plane(ps.vel, self.normal)
        ps.force_resultant = project_on_plane(ps.force_resultant, self.normal)


class SvBoundingMeshForce():
    def __init__(self, vertices, polygons, volume=False):

        bvh_safe_check(vertices, polygons)
        self.bvh = BVHTree.FromPolygons(vertices, polygons, all_triangles=False, epsilon=0.0)

        if volume:
            self.add = self.add_volume
        else:
            self.add = self.add_surface

    def setup(self, ps):
        self.nearest = np.zeros(ps.verts.shape, dtype=np.float64)
        self.normals = np.zeros(ps.verts.shape, dtype=np.float64)

    def find_nearest(self, verts):
        v_nearest = self.nearest
        v_normals = self.normals
        for v, near, norm in zip(verts, v_nearest, v_normals):
            nearest, normal, _, _ = self.bvh.find_nearest(v)

            near[0] = nearest[0]
            near[1] = nearest[1]
            near[2] = nearest[2]
            norm[0] = normal[0]
            norm[1] = normal[1]
            norm[2] = normal[2]

    def add_surface(self, ps):

        self.find_nearest(ps.verts)
        ps.verts = self.nearest
        ps.vel = project_on_plane(ps.vel, self.normals)
        ps.force_resultant = project_on_plane(ps.force_resultant, self.normals)

    def add_volume(self, ps):
        self.find_nearest(ps.verts)
        outer_mask = np_dot(self.nearest - ps.verts, self.normals) <= 0
        ps.verts[outer_mask] = self.nearest[outer_mask]

        ps.vel[outer_mask] = project_on_plane(ps.vel[outer_mask], self.normals[outer_mask])
        ps.force_resultant[outer_mask] = project_on_plane(ps.force_resultant[outer_mask], self.normals[outer_mask])


class SvBoundingSolidForce():
    def __init__(self, solid, volume=False):
        # Keep the full solid for reliable inside/outside tests.
        self.volume_shape = solid if isinstance(solid, Part.Solid) else None

        if isinstance(solid, Part.Solid):
            self.shape = solid.OuterShell
        elif is_solid_face_surface(solid):
            self.shape = solid.face
        else:
            self.shape = solid

        if volume:
            self.add = self.add_volume
        else:
            self.add = self.add_surface

    def find_closest(self,v):
        vertex = Part.Vertex(Base.Vector(v))

        dist = self.shape.distToShape(vertex)
        # 'Face'/'Edge'/'Vertex' or b'Face'/b'Edge'/b'Vertex'.
        # The old str(bytes) comparison mistakenly classified str 'Face'
        # as a vertex, causing "Sequence index out of range".
        if len(dist) < 3 or not dist[1] or not dist[2] or not dist[2][0]:
            raise RuntimeError(
                'Pulga Boundaries Solid: FreeCAD distToShape did not return '
                'a valid closest point and subelement.'
            )
        element_type = dist[2][0][0]
        if isinstance(element_type, bytes):
            element_type = element_type.decode('utf-8', errors='replace')
        elif not isinstance(element_type, str):
            element_type = str(element_type)
        if element_type.startswith("b'") and element_type.endswith("'"):
            element_type = element_type[2:-1]
        if element_type == 'Face':
            normal = self.shape.Faces[dist[2][0][1]].normalAt(*dist[2][0][2])
        elif element_type == 'Edge':
            edge = self.shape.Edges[dist[2][0][1]]
            vector = self.shape.Edges[dist[2][0][1]].valueAt(dist[2][0][2])
            face_list = self.shape.ancestorsOfType(edge, Part.Face)
            normal = [0,0,0]
            count = 0
            for face in face_list:
                for edge1 in face.Edges:

                    if edge1.isSame(edge):
                        param = face.Surface.parameter(vector)
                        normal_ed = face.normalAt(*param)
                        normal[0] += normal_ed[0]
                        normal[1] += normal_ed[1]
                        normal[2] += normal_ed[2]
                        count+=1
                        break
            if count > 0:
                normal[0] /= count
                normal[1] /= count
                normal[2] /= count
            else:
                normal = [0, 0, 1]
        elif element_type == 'Vertex':
            vertex = self.shape.Vertexes[dist[2][0][1]]
            face_list = self.shape.ancestorsOfType(vertex, Part.Face)
            normal = [0, 0, 0]
            count = 0
            for face in face_list:
                for vertex1 in face.Vertexes:

                    if vertex1.isSame(vertex):
                        param = face.Surface.parameter(vertex.Point)
                        normal_ed = face.normalAt(*param)
                        normal[0] += normal_ed[0]
                        normal[1] += normal_ed[1]
                        normal[2] += normal_ed[2]
                        count+=1
                        break
            if count > 0:
                normal[0] /= count
                normal[1] /= count
                normal[2] /= count
            else:
                normal = [0, 0, 1]
        else:
            raise RuntimeError(
                'Pulga Boundaries Solid: unsupported FreeCAD closest '
                f'subelement {element_type!r}'
            )
        return dist[1][0][0], normal

    def find(self, verts):
        v_nearest = self.nearest
        v_normals = self.normals
        for v, near, norm in zip(verts, v_nearest, v_normals):
            nearest, normal = self.find_closest(v)
            near[0] = nearest[0]
            near[1] = nearest[1]
            near[2] = nearest[2]
            norm[0] = normal[0]
            norm[1] = normal[1]
            norm[2] = normal[2]

    def find_masked(self, verts, mask):
        # Boolean indexing (self.nearest[mask]) returns a COPY in NumPy.
        # Write by the original particle index so add_volume reads the results.
        for i in np.flatnonzero(mask):
            nearest, normal = self.find_closest(verts[i])
            self.nearest[i] = nearest
            self.normals[i] = normal

    def is_outside(self, verts):

        inside_shape = self.volume_shape if self.volume_shape is not None else self.shape
        return np.array([not inside_shape.isInside(Base.Vector(v), 1e-6, False) for v in verts], dtype=np.bool_)
    def setup(self, ps):
        self.nearest = np.zeros(ps.verts.shape, dtype=np.float64)
        self.normals = np.zeros(ps.verts.shape, dtype=np.float64)


    def add_surface(self, ps):
        self.find(ps.verts)
        ps.verts = self.nearest
        ps.vel = project_on_plane(ps.vel, self.normals)
        ps.force_resultant = project_on_plane(ps.force_resultant, self.normals)

    def add_volume(self, ps):
        outside = self.is_outside(ps.verts)
        self.find_masked(ps.verts, outside)
        ps.verts[outside] =  self.nearest[outside]
        ps.vel[outside] = project_on_plane(ps.vel[outside], self.normals[outside])
        ps.force_resultant[outside] = project_on_plane(ps.force_resultant[outside], self.normals[outside])


class SvRandomForce():
    def __init__(self, random_force, random_variation, random_seed):

        # random_seed, random_force, random_variation = local_params
        np_random_force = np.array(random_force)

        np_random_variation = np.array(random_variation)
        random_force = np_random_force[:, np.newaxis]
        random_variation = np_random_variation[:, np.newaxis]
        random_variate = any(random_variation > 1e-6)
        self.seed = random_seed[0]
        self.random_force = random_force
        self.random_variate = random_variate
        self.random_variation = random_variation

    def setup(self, ps):
        self._random = np.random.RandomState(int(self.seed))
        self._force, self._variation = numpy_fit_long_repeat(
            [self.random_force, self.random_variation], ps.v_len)
        self.random_variate = np.any(self._variation > 1e-6)
        self.random_v = self._force * self._random.random_sample((ps.v_len, 3)) - self._force / 2


    def add(self, ps):

        if self.random_variate:
            random_var = 2 * self._force * self._random.random_sample((ps.v_len, 3)) - self._force
            self.random_v = self.random_v * (1 - self._variation) + random_var * self._variation
        ps.force_resultant += self.random_v


class SvCollisionForce():
    def __init__(self, magnitude, use_kdtree=False):

        self.magnitude = np.array(magnitude)
        self.uniform_magnitude = len(magnitude) < 2
        self.needs = ['dif_v', 'dist', 'dist_cor', 'collide', 'normal_v']
        self.use_kdtree = use_kdtree
        if self.use_kdtree:
            self.needs = ['kd_tree', 'max_radius', 'kd_collisions']
            self.add = self.add_kdt
        else:
            self.needs = ['indexes', 'sum_rad', 'dif_v', 'dist', 'dist_cor', 'collide', 'normal_v']
            self.add = self.add_brute_force


    def setup(self, ps):
        ps.aware = True
        for need in self.needs:
            ps.relations.needed[need] = True
        if self.uniform_magnitude:
            self.f_magnitude = self.magnitude
        else:
            self.f_magnitude = numpy_fit_long_repeat([self.magnitude], ps.v_len)[0]

    def add_brute_force(self, ps):

        id0 = ps.relations.index_inter[:, 0]
        id1 = ps.relations.index_inter[:, 1]

        le = ps.relations.dist[ps.relations.mask, np.newaxis] - ps.relations.sum_rad[ps.relations.mask, np.newaxis]
        no = ps.relations.normal_v[ps.relations.mask]
        sf = self.f_magnitude[:, np.newaxis]
        len0, len1 = [sf, sf] if self.uniform_magnitude else [sf[id1], sf[id0]]

        np.add.at(ps.force_resultant, id0, -no * le * len0)
        np.add.at(ps.force_resultant, id1, no * le * len1)

    def add_kdt(self, ps):
        relations = ps.relations
        if len(relations.kd_indexes) > 0:

            id0 = relations.kd_indexes[:, 0]
            id1 = relations.kd_indexes[:, 1]
            sum_rad = relations.kd_sum_rad
            dif_v = relations.kd_dif_v
            dist = relations.kd_dist
            mask = relations.kd_mask
            dist_cor = np.clip(dist[mask], 1e-6, 1e4)

            normal_v = dif_v[mask] / dist_cor[:, np.newaxis]



            le = (dist[mask] - sum_rad[mask])[:, np.newaxis]

            variable_coll = len(self.f_magnitude) > 1
            sf = self.f_magnitude[:, np.newaxis]
            len0, len1 = [sf[id1[mask]], sf[id0[mask]]] if variable_coll else [sf, sf]


            np.add.at(ps.force_resultant, id0[mask], -normal_v * le * len0)
            np.add.at(ps.force_resultant, id1[mask], normal_v * le * len1)


class SvAttractionForce():
    def __init__(self, magnitude, decay, max_distance, stop_on_collide=False, use_kdtree=False):

        self.magnitude = np.array(magnitude)
        self.uniform_magnitude = len(magnitude) < 2

        self.decay = np.array(decay[0])
        self.use_kdtree = use_kdtree
        self.max_distance = max_distance[0]
        self.stop_on_collide = stop_on_collide
        if self.use_kdtree:
            self.needs = ['kd_tree']
            self.add = self.add_kdt
        else:
            self.needs = ['indexes', 'sum_rad', 'mass_product', 'dif_v', 'dist', 'dist_cor', 'normal_v']
            if self.stop_on_collide:
                self.needs.append('attract_mask')
            self.add = self.add_brute_force

    def setup(self, ps):
        ps.aware = True
        for need in self.needs:
            ps.relations.needed[need] = True
        if self.uniform_magnitude:
            self.f_magnitude = self.magnitude
        else:
            self.f_magnitude = numpy_fit_long_repeat([self.magnitude], ps.v_len)[0]

    def add_brute_force(self, ps):
        relations = ps.relations
        mask = relations.dist < self.max_distance
        if self.stop_on_collide:
            if ps.size_change:
                # Fit can grow/shrink particles after relations_update. Use
                # the current radii, as the Kd-tree implementation does.
                first, second = relations.indexes.T
                mask &= relations.dist >= ps.rads[first] + ps.rads[second]
            else:
                mask &= relations.attract_mask
        mask &= relations.dist > 0
        index_non_inter = ps.relations.indexes[mask]
        id0 = index_non_inter[:, 0]
        id1 = index_non_inter[:, 1]
        dist2 = np.power(relations.dist[mask], self.decay)[:, np.newaxis]
        normal = relations.normal_v[mask]
        direction = normal / dist2 * relations.mass_product[mask, np.newaxis]


        att = self.f_magnitude
        len0, len1 = [att, att] if self.uniform_magnitude else [att[id1], att[id0]]

        if not self.uniform_magnitude:
            len0, len1 = len0[:, np.newaxis], len1[:, np.newaxis]
        np.add.at(ps.force_resultant, id0, -direction * len0)
        np.add.at(ps.force_resultant, id1, direction * len1)

    def add_kdt(self, ps):
        relations = ps.relations
        indexes = relations.kd_tree.query_pairs(r=self.max_distance, output_type='ndarray')
        if len(indexes) > 0:

            id0 = indexes[:, 0]
            id1 = indexes[:, 1]
            dif_v = ps.verts[id0, :] - ps.verts[id1, :]

            dist = np.linalg.norm(dif_v, axis=1)
            active = (dist > 0) & (dist < self.max_distance)
            if self.stop_on_collide:
                active &= dist >= ps.rads[id0] + ps.rads[id1]
            id0, id1 = id0[active], id1[active]
            mass_product = ps.mass[id0] * ps.mass[id1]
            dist_cor = np.clip(dist[active], 1e-6, 1e4)
            dist2 = np.power(dist[active], self.decay)[:, np.newaxis]
            normal_v = dif_v[active] / dist_cor[:, np.newaxis]

            direction = normal_v / dist2 * mass_product[:, np.newaxis]

            att = self.f_magnitude
            len0, len1 = [att, att] if self.uniform_magnitude else [att[id1], att[id0]]
            if not self.uniform_magnitude:
                len0, len1 = len0[:, np.newaxis], len1[:, np.newaxis]
            np.add.at(ps.force_resultant, id0, -direction * len0)
            np.add.at(ps.force_resultant, id1, direction * len1)


class SvAlignForce():
    def __init__(self, strength, decay, max_distance, use_kdtree=False):

        self.strength = np.array(strength)
        self.uniform_strength = len(strength) < 2
        self.decay = decay[0]


        self.f_strength = self.strength
        self.max_distance = np.array(max_distance[0])
        self.use_kdtree = use_kdtree
        if self.use_kdtree:
            self.needs = ['kd_tree']
            self.add = self.add_kdt
        else:
            self.needs = ['indexes', 'dif_v', 'dist', 'dist_cor']
            self.add = self.add_brute_force


    def setup(self, ps):

        ps.aware = True
        for need in self.needs:
            ps.relations.needed[need] = True
        if self.uniform_strength:
            self.f_strength = self.strength
        else:
            self.f_strength = numpy_fit_long_repeat([self.strength], ps.v_len)[0]



    def add_brute_force(self, ps):
        relations = ps.relations
        mask = relations.dist < self.max_distance
        id0 = relations.indexes[mask, 0]
        id1 = relations.indexes[mask, 1]
        dist2 = np.power(relations.dist_cor[mask], self.decay)


        if self.uniform_strength:
            constant = (self.f_strength / (dist2 * ps.v_len))[:, np.newaxis]
            np.add.at(ps.force_resultant, id0, ps.vel[id1, :] * constant)
            np.add.at(ps.force_resultant, id1, ps.vel[id0, :] * constant)

        else:
            constant0 = (self.f_strength[id0] / (dist2 * ps.v_len))[:, np.newaxis]
            constant1 = (self.f_strength[id1] / (dist2 * ps.v_len))[:, np.newaxis]
            np.add.at(ps.force_resultant, id0, ps.vel[id1, :] * constant0)
            np.add.at(ps.force_resultant, id1, ps.vel[id0, :] * constant1)

    def add_kdt(self, ps):

        relations = ps.relations
        indexes = relations.kd_tree.query_pairs(r=self.max_distance, output_type='ndarray')
        if len(indexes) > 0:
            dif_v = ps.verts[indexes[:, 0], :] - ps.verts[indexes[:, 1], :]
            dist = np.linalg.norm(dif_v, axis=1)
            active = dist < self.max_distance
            indexes = indexes[active]
            dist_cor = np.clip(dist[active], 1e-6, 1e4)
            id0 = indexes[:, 0]
            id1 = indexes[:, 1]
            dist2 = np.power(dist_cor, self.decay)


            if self.uniform_strength:
                constant = (self.f_strength / (dist2 * ps.v_len))[:, np.newaxis]
                np.add.at(ps.force_resultant, id0, ps.vel[id1, :] * constant)
                np.add.at(ps.force_resultant, id1, ps.vel[id0, :] * constant)

            else:
                constant0 = (self.f_strength[id0] / (dist2 * ps.v_len))[:, np.newaxis]
                constant1 = (self.f_strength[id1] / (dist2 * ps.v_len))[:, np.newaxis]
                np.add.at(ps.force_resultant, id0, ps.vel[id1, :] * constant0)
                np.add.at(ps.force_resultant, id1, ps.vel[id0, :] * constant1)


class SvFitForce():
    def __init__(self, magnitude, min_radius, max_radius, mode, use_kdtree=False):

        self.magnitude = np.array(magnitude)
        self.uniform_magnitude = len(magnitude) < 2
        self.min_radius = np.array(min_radius)
        self.max_radius = np.array(max_radius)
        if mode == 'Absolute':
            self.absolute = True
        else:
            self.absolute = False
            if mode == 'Percent':
                self.magnitude /= 100

        self.size_changer = True
        self.use_kdtree = use_kdtree
        if self.use_kdtree:
            self.needs = ['kd_tree', 'max_radius', 'kd_collisions']
            self.add = self.add_kdt
        else:
            self.needs = ['indexes', 'sum_rad', 'dif_v', 'dist', 'collide']
            self.add = self.add_brute_force

    def setup(self, ps):
        ps.aware = True
        self.all_range = np.arange(ps.v_len, dtype=np.intp)

        for need in self.needs:
            ps.relations.needed[need] = True
        if self.uniform_magnitude:
            self.f_magnitude = self.magnitude
        else:
            self.f_magnitude = numpy_fit_long_repeat([self.magnitude], ps.v_len)[0]

    def add_brute_force(self, ps):
        rel = ps.relations
        touch = np.unique(rel.index_inter)
        free = np.setdiff1d(self.all_range, touch)
        u_grow = self.uniform_magnitude
        grow_un, grow_tou = [self.f_magnitude, self.f_magnitude] if u_grow else [self.f_magnitude[free], self.f_magnitude[touch]]
        if self.absolute:
            ps.rads[free] += grow_un
            ps.rads[touch] -= grow_tou
        else:
            ps.rads[free] += grow_un * ps.rads[free]
            ps.rads[touch] -= grow_tou * ps.rads[touch]
        ps.rads = np.clip(ps.rads, self.min_radius, self.max_radius)

    def add_kdt(self, ps):
        relations = ps.relations
        if len(relations.kd_indexes) > 0:
            touch = np.unique(relations.kd_indexes[ps.relations.kd_mask])
            free = np.setdiff1d(self.all_range, touch)
            u_grow = self.uniform_magnitude
            grow_un, grow_tou = [self.f_magnitude, self.f_magnitude] if u_grow else [self.f_magnitude[free], self.f_magnitude[touch]]
            if self.absolute:
                ps.rads[free] += grow_un
                ps.rads[touch] -= grow_tou
            else:
                ps.rads[free] += grow_un * ps.rads[free]
                ps.rads[touch] -= grow_tou * ps.rads[touch]
            ps.rads = np.clip(ps.rads, self.min_radius, self.max_radius)
        else:
            if self.absolute:
                ps.rads += self.f_magnitude

            else:
                ps.rads += self.f_magnitude * ps.rads

            ps.rads = np.clip(ps.rads, self.min_radius, self.max_radius)


class SvFitForceMk2(SvFitForce):
    def __init__(self, magnitude, min_radius, max_radius, mode, use_kdtree=False):
        super().__init__(np.asarray(magnitude, dtype=float), min_radius, max_radius,
                         mode, use_kdtree)

    def setup(self, ps):
        super().setup(ps)
        self.all_range = np.arange(ps.v_len, dtype=np.intp)

    def add_brute_force(self, ps):
        super().add_brute_force(ps)
        self._update_mass(ps)

    def add_kdt(self, ps):
        super().add_kdt(ps)
        self._update_mass(ps)

    def _update_mass(self, ps):
        ps.mass = ps.density * np.power(ps.rads, 3)
        # Relations are prepared before forces run. Later Attraction forces
        # must see the new masses in both Brute Force and Kd-tree modes.
        if 'mass_product' in ps.relations.needed:
            first, second = ps.relations.indexes.T
            ps.relations.mass_product = ps.mass[first] * ps.mass[second]


def _accumulate_drag(velocity, radii, magnitude, exponent, linear, resultant):
    for i in range(len(velocity)):
        x, y, z = velocity[i, 0], velocity[i, 1], velocity[i, 2]
        radius = radii[0 if len(radii) == 1 else i]
        coefficient = magnitude[0 if len(magnitude) == 1 else i] * radius * radius
        if linear:
            resultant[i, 0] -= x * coefficient
            resultant[i, 1] -= y * coefficient
            resultant[i, 2] -= z * coefficient
        else:
            speed = sqrt(x*x + y*y + z*z)
            denominator = speed if speed else 1.
            power = denominator ** exponent[0 if len(exponent) == 1 else i]
            resultant[i, 0] -= (x / denominator) * power * coefficient
            resultant[i, 1] -= (y / denominator) * power * coefficient
            resultant[i, 2] -= (z / denominator) * power * coefficient


_drag_numba = None
if numba is not None and not numba.config.DISABLE_JIT:
    _drag_numba = numba.njit(cache=True, boundscheck=True, error_model="numpy")(_accumulate_drag)
HAS_NUMBA_DRAG = _drag_numba is not None


class SvDragForce():

    def __init__(self, drag_force, exponent, use_numba=True):

        self.magnitude = np.array(drag_force)
        self.surf = 0
        self.exponent = exponent
        self.use_numba = use_numba
        self.add = self.add_size_change


    def setup(self, ps):
        size_change = ps.size_change
        if len(self.magnitude) < 2:
            self.ap_magnitude = self.magnitude
        else:
            self.ap_magnitude = numpy_fit_long_repeat([self.magnitude], ps.v_len)[0]
        if len(self.exponent) < 2:
            self.ap_exponent = np.asarray(self.exponent)
        else:
            self.ap_exponent = numpy_fit_long_repeat([np.asarray(self.exponent)], ps.v_len)[0]

        self._linear = bool(np.all(self.ap_exponent == 1))
        self.surf = np.power(ps.rads, 2)
        if not size_change:
            self.constant = (self.ap_magnitude * self.surf)[:, np.newaxis]

            self._add_numpy = self.add_constant_size
        else:
            self._add_numpy = self.add_size_change
        self.add = self._add_numpy
        self._numba_ready = False
        if self.use_numba and HAS_NUMBA_DRAG:
            self._numba_parameters = tuple(np.ascontiguousarray(value, dtype=np.float64)
                for value in (self.ap_magnitude, self.ap_exponent))
            self.add = self.add_accelerated

    def add_accelerated(self, ps):
        if (ps.vel.shape != (ps.v_len, 3) or ps.vel.dtype != np.float64
                or ps.rads.ndim != 1 or ps.rads.size not in (1, ps.v_len)
                or ps.rads.dtype != np.float64
                or ps.force_resultant.shape != ps.vel.shape
                or ps.force_resultant.dtype != np.float64
                or not ps.force_resultant.flags.writeable):
            self._add_numpy(ps)
            return
        arguments = (ps.vel, ps.rads, *self._numba_parameters, self._linear, ps.force_resultant)
        if not self._numba_ready:
            self._numba_ready = _compile_numba(_drag_numba, arguments)
            if not self._numba_ready:
                self.add = self._add_numpy
        if self._numba_ready:
            _drag_numba(*arguments)
        else:
            self._add_numpy(ps)

    def add_size_change(self, ps):
        self.surf = np.power(ps.rads, 2)
        if self._linear:
            ps.force_resultant -= ps.vel * (self.ap_magnitude * self.surf)[:, np.newaxis]
            return
        vel_mag = np.linalg.norm(ps.vel, axis=1)
        vel_mag_zero = vel_mag == 0
        vel_mag[vel_mag_zero] = 1
        vel_mag2 = np.power(vel_mag, self.ap_exponent)
        vel_norm = ps.vel/vel_mag[:, np.newaxis]
        drag = -vel_norm * self.ap_magnitude[:, np.newaxis] * vel_mag2[:, np.newaxis] * self.surf[:, np.newaxis]

        ps.force_resultant += drag

    def add_constant_size(self, ps):
        if self._linear:
            ps.force_resultant -= ps.vel * self.constant
            return
        vel_mag = np.linalg.norm(ps.vel, axis=1)
        vel_mag_zero = vel_mag == 0
        vel_mag[vel_mag_zero] = 1

        vel_mag2 = np.power(vel_mag, self.ap_exponent)
        vel_norm = ps.vel/vel_mag[:, np.newaxis]

        drag = -vel_norm * vel_mag2[:, np.newaxis] *  self.constant

        ps.force_resultant += drag



class SvWorldForce():
    def __init__(self, force, strength, mass_proportional):

        self.strength, self.force = numpy_match_long_repeat([np.array(strength), np.array(force)])

        self.force *= self.strength[:, np.newaxis]
        self.func = self.apply_mass_proportional
        self.mass_proportional = mass_proportional

    def setup(self, ps):
        size_change = ps.size_change
        if len(self.force) > 1:
            self.force2 = numpy_fit_long_repeat([self.force], ps.v_len)[0]
        if size_change and self.mass_proportional:
            self.func = self.apply_mass_proportional

        elif self.mass_proportional:

            self.force_final = self.force * ps.mass[:, np.newaxis]
            self.add = self.apply_dependant
        else:

            self.force_final = self.force
            self.add = self.apply_dependant

    def apply_mass_proportional(self, ps):
        '''apply constant forces'''

        ps.force_resultant += self.force_final * ps.mass[:, np.newaxis]

    def apply_dependant(self, ps):
        '''apply constant forces'''

        ps.force_resultant += self.force_final


class SvWorldForceMk2():
    def __init__(self, force, strength, mass_proportional):
        strength, vectors = numpy_match_long_repeat([
            np.asarray(strength, dtype=float), np.asarray(force, dtype=float)])
        self.force = vectors * strength[:, np.newaxis]
        self.mass_proportional = mass_proportional

    def _matched_force(self, vertex_count):
        if len(self.force) == 1:
            return self.force
        return numpy_fit_long_repeat([self.force], vertex_count)[0]

    def load_for(self, vertex_count, mass):
        force = self._matched_force(vertex_count)
        return force * mass[:, np.newaxis] if self.mass_proportional else force

    def setup(self, ps):
        self.force_final = self._matched_force(ps.v_len)
        if self.mass_proportional and ps.size_change:
            self.add = self.apply_mass_proportional
        elif self.mass_proportional:
            self.force_final = self.force_final * ps.mass[:, np.newaxis]
            self.add = self.apply_constant
        elif self.force_final.shape == (1, 3) and np.count_nonzero(self.force_final) == 1:
            self.axis = int(np.flatnonzero(self.force_final[0])[0])
            self.component = self.force_final[0, self.axis]
            self.add = self.apply_axis
        else:
            self.add = self.apply_constant

    def apply_mass_proportional(self, ps):
        ps.force_resultant += self.force_final * ps.mass[:, np.newaxis]

    def apply_constant(self, ps):
        ps.force_resultant += self.force_final

    def apply_axis(self, ps):
        ps.force_resultant[:, self.axis] += self.component



class SvFieldForce():
    def __init__(self, field, strength, mass_proportional):

        self.field = field
        self.func = self.apply_mass_proportional
        self.mass_proportional = mass_proportional
        self.strength = np.array(strength)
        if self.mass_proportional:
            self.add_func = self.apply_dependant
        else:
            self.add_func = self.apply_mass_proportional


    def setup(self, ps):
        pass


    def apply_mass_proportional(self, ps):
        '''apply constant forces'''
        if not np.any(self.strength != 0):
            return
        xs = ps.verts[:, 0]
        ys = ps.verts[:, 1]
        zs = ps.verts[:, 2]
        rx, ry, rz = self.field.evaluate_grid(xs, ys, zs)
        ps.force_resultant[:, 0] += rx * ps.mass * self.strength
        ps.force_resultant[:, 1] += ry * ps.mass * self.strength
        ps.force_resultant[:, 2] += rz * ps.mass * self.strength

    def apply_dependant(self, ps):
        '''apply constant forces'''
        if not np.any(self.strength != 0):
            return
        xs = ps.verts[:, 0]
        ys = ps.verts[:, 1]
        zs = ps.verts[:, 2]
        rx, ry, rz = self.field.evaluate_grid(xs, ys, zs)
        ps.force_resultant[:, 0] += rx * self.strength
        ps.force_resultant[:, 1] += ry * self.strength
        ps.force_resultant[:, 2] += rz * self.strength

    def add(self, ps):
        self.add_func(ps)


class SvFieldForceMk2():
    def __init__(self, field, strength, mass_proportional):
        self.field = field
        self.mass_proportional = mass_proportional
        self.strength = np.asarray(strength)
        self.active = np.any(self.strength != 0)

    def setup(self, ps):
        self.strength_per_particle = numpy_fit_long_repeat([self.strength], ps.v_len)[0]

    def add(self, ps):
        if not self.active:
            return
        components = self.field.evaluate_grid(ps.verts[:, 0], ps.verts[:, 1], ps.verts[:, 2])
        for axis, values in enumerate(components):
            if self.mass_proportional:
                values = np.multiply(values, ps.mass)
            ps.force_resultant[:, axis] += values * self.strength_per_particle


def pin_type_get(pin_type):

    if isinstance(pin_type[0], str):
        axis = []
        for ch in pin_type[0]:
            if ch == "X":
                axis.append(0)
            elif ch == "Y":
                axis.append(1)
            else:
                axis.append(2)
        return np.array(axis)

    pin_types = [[0, 1, 2], [0, 1], [0, 2], [1, 2], [0], [1], [2]]

    return np.array(pin_types[pin_type[0]])


class SvPinForce():
    def __init__(self, indices, pin_type, pins_goal_pos, use_pins_goal):
        self.pins = np.array(indices)
        self.use_pins_goal = use_pins_goal
        self.pins_goal_pos = np.array(pins_goal_pos)
        self.pin_force = True
        self.pin_type = pin_type_get(pin_type)

    def setup(self, ps):
        pins = self.pins
        if pins.size == 0:
            pins = np.empty(0, dtype=np.intp)
        if pins.dtype == np.int32 and len(pins) == len(ps.verts):
            pins = pins == 1
        if pins.dtype == np.bool_ and pins.ndim == 1:
            if pins.size not in (0, len(ps.verts)):
                raise IndexError("Pin mask must match the number of vertices")
            pins = np.flatnonzero(pins)

        self._pin_indices = pins
        self._free_axes = tuple(axis for axis in range(3) if axis not in self.pin_type)
        if self._free_axes:
            self._pinned_components = (pins[..., np.newaxis], self.pin_type)
        else:
            self._pinned_components = (pins, slice(None))
        ps.vel[self._pinned_components] = 0

    def add(self, ps):
        if self.use_pins_goal:
            ps.verts[self._pin_indices, :] = self.pins_goal_pos
        components = self._pinned_components
        reactions = ps.params["Pins Reactions"]
        reactions[components] = -ps.force_resultant[components]
        # Preserve the order-dependent reactions of multiple Pin forces.
        for axis in self._free_axes:
            reactions[:, axis] = 0
        ps.vel[components] = 0
        ps.force_resultant[components] = 0
        ps.params['unpinned'][self._pin_indices] = False


def _accumulate_spring_forces(verts, first, second, rest, stiffness, limits,
                              use_clamp, resultant, contributions):
    for edge in range(len(first)):
        a, b = first[edge], second[edge]
        dx = verts[a, 0] - verts[b, 0]
        dy = verts[a, 1] - verts[b, 1]
        dz = verts[a, 2] - verts[b, 2]
        distance = sqrt(dx * dx + dy * dy + dz * dz)
        extension = distance - rest[0 if len(rest) == 1 else edge]
        if use_clamp:
            limit = limits[0 if len(limits) == 1 else edge]
            extension = np.minimum(np.maximum(extension, -limit), limit)

        denominator = distance if distance != 0.0 else 1.0
        strength = extension * stiffness[0 if len(stiffness) == 1 else edge]
        fx = (dx / denominator) * strength
        fy = (dy / denominator) * strength
        fz = (dz / denominator) * strength

        resultant[a, 0] -= fx
        resultant[a, 1] -= fy
        resultant[a, 2] -= fz
        contributions[edge, 0] = fx
        contributions[edge, 1] = fy
        contributions[edge, 2] = fz

    # NumPy subtracts all first endpoints before adding the second endpoints.
    # Preserve that order for vertices shared by several springs.
    for edge in range(len(second)):
        b = second[edge]
        resultant[b, 0] += contributions[edge, 0]
        resultant[b, 1] += contributions[edge, 1]
        resultant[b, 2] += contributions[edge, 2]


if numba is not None and not numba.config.DISABLE_JIT:
    _accumulate_spring_forces_numba = numba.njit(cache=True, boundscheck=True)(
        _accumulate_spring_forces)
else:
    _accumulate_spring_forces_numba = None


class SvSpringsForce():
    def __init__(self, springs, spring_k, fixed_len, clamp, use_fix_len, use_numba=True):
        self.springs = np.array(springs)
        self.spring_k = np.array(spring_k)
        self.use_fix_len = use_fix_len
        self.use_numba = use_numba
        self.fixed_len = fixed_len
        self.dist_rest = fixed_len
        self.clamp = np.array(clamp)
        self.use_clamp = np.any(self.clamp > 0)

    def setup(self, ps):
        if not self.springs.size:
            self.springs = np.empty((0, 2), dtype=np.intp)
        if self.use_fix_len or self.fixed_len[0] > 0:
            self.dist_rest = self.fixed_len
            self.clamp_distance = self.dist_rest * self.clamp
        else:
            self.dist_rest = calc_rest_length(ps.verts, self.springs)
            self.clamp_distance = self.dist_rest * self.clamp

        self._numba_parameters = None
        self._numba_ready = False
        if self.use_numba and _accumulate_spring_forces_numba is not None:
            parameters = [np.asarray(value) for value in
                          (self.dist_rest, self.spring_k, self.clamp_distance)]
            if all(value.ndim == 1 and value.size in (1, len(self.springs))
                   and value.dtype.kind in "bifu" and value.dtype.itemsize <= 8
                   for value in parameters):
                self._numba_parameters = tuple(
                    np.ascontiguousarray(value, dtype=np.float64) for value in parameters)
                self._spring_contributions = np.empty((len(self.springs), 3), dtype=np.float64)

        self._id0, self._id1 = self.springs.T

    def add(self, ps):

        id0 = self._id0
        id1 = self._id1

        # Other dtypes and broadcasting shapes keep NumPy's existing semantics.
        if (self._numba_parameters is not None
                and self.springs.dtype.kind in "iu"
                and ps.verts.ndim == 2 and ps.verts.shape[1] == 3
                and ps.verts.dtype == np.float64):
            rest, stiffness, limits = self._numba_parameters
            arguments = (
                ps.verts, id0, id1, rest, stiffness, limits,
                self.use_clamp, ps.force_resultant, self._spring_contributions)
            if not self._numba_ready:
                self._numba_ready = _compile_numba(_accumulate_spring_forces_numba, arguments)
                if not self._numba_ready:
                    self._numba_parameters = None
            if self._numba_ready:
                _accumulate_spring_forces_numba(*arguments)
                return

        dif_v = ps.verts[id0, :] - ps.verts[id1, :]
        dist = np.linalg.norm(dif_v, axis=1)

        if self.use_clamp:
            dif_l = np.clip(dist - self.dist_rest, -self.clamp_distance, self.clamp_distance)
        else:
            dif_l = dist - self.dist_rest
        dist[dist == 0] = 1

        dif_v /= dist[:, np.newaxis]
        force = dif_v * (dif_l * self.spring_k)[:, np.newaxis]

        np.subtract.at(ps.force_resultant, id0, force)
        np.add.at(ps.force_resultant, id1, force)


class SvPolygonsAngleForce():
    def __init__(self, polygons, polygons_k, fixed_angle, use_fix_angle):
        self.polygons = np.array(polygons)
        self.spring_k = np.array(polygons_k)
        self.use_fix_angle = use_fix_angle
        self.fixed_angle = fixed_angle
        self.rest_angles = np.array(fixed_angle)
        self.edges = polygons_to_edges_np([polygons], True, False)[0]
        ad_faces = adjacent_faces_number(self.edges, polygons)
        e_sorted = [sorted(e) for e in self.edges]
        ad_faces = [[] for e in self.edges]
        for idp, pol in enumerate(polygons):
            for edge in zip(pol, pol[1:] + [pol[0]]):
                e_s = sorted(edge)
                if e_s in e_sorted:
                    idx = e_sorted.index(e_s)
                    ad_faces[idx].append(idp)

        self.adjacent_faces = ad_faces
        valid_adjecent_faces = []
        valid_edges = []
        for idx, edg in enumerate(self.adjacent_faces):
            if len(edg) > 1:
                faces_idx = [edg[0], edg[1]]
                valid_adjecent_faces.append(faces_idx)
                valid_edges.append(e_sorted[idx])
            self.np_adjecent_faces = np.array(valid_adjecent_faces)
            self.valid_edges = np.array(valid_edges)

    def setup(self, ps):
        if not self.use_fix_angle:
            pol_v = ps.verts[self.polygons, :]
            pols_normal = pols_normals(pol_v, 1)
            dot_p = np_dot(pols_normal[self.np_adjecent_faces[:, 0]], pols_normal[self.np_adjecent_faces[:, 1]])
            rest_angles = np.arccos(np.clip(dot_p, -1.0, 1.0))

            self.rest_angles = rest_angles

    def add(self, ps):
        pol_v = ps.verts[self.polygons, :]
        pols_normal = pols_normals(pol_v, 1)
        v1 = pols_normal[self.np_adjecent_faces[:, 0]]
        v2 = pols_normal[self.np_adjecent_faces[:, 1]]

        act_angles = np.arccos(np.clip(np_dot(v1, v2), -1.0, 1.0))
        average_vector = (v1 + v2)/2

        force = average_vector * ((self.rest_angles - act_angles) * self.spring_k)[:, np.newaxis]

        np.add.at(ps.force_resultant, self.valid_edges[:, 0], force)
        np.add.at(ps.force_resultant, self.valid_edges[:, 1], force)


class SvEdgesAngleForce():
    def __init__(self, springs, spring_k, fixed_angle, use_fix_angle):
        self.springs = np.array(springs)
        self.spring_k = np.array(spring_k)
        self.use_fix_angle = use_fix_angle
        self.fixed_angle = fixed_angle
        self.rest_ang = fixed_angle

    def setup(self, ps):
        rel=[[] for i in range(ps.v_len)]
        for (e0, e1) in self.springs:
            rel[e0].append(e1)
            rel[e1].append(e0)
        target_v = []
        rest_ang = []
        rel_idx = []

        if self.use_fix_angle or self.fixed_angle[0] > 0:
            self.rest_ang = self.fixed_angle
            for v,r, idx in zip(ps.verts, rel, range(ps.v_len)):
                if len(r) == 2:
                    target_v.append(idx)
                    rel_idx.append(r)
                elif len(r)>2:
                    for idx0, idx1 in zip(r,r[1:]+[r[0]]):
                        target_v.append(idx)
                        rel_idx.append([idx0, idx1])

            self.target_v = np.array(target_v)
            self.rest_ang = self.fixed_angle
            self.rel_idx = np.array(rel_idx)
        else:

            for v,r, idx in zip(ps.verts, rel, range(ps.v_len)):
                if len(r) == 2:
                    vec = ps.verts[r[0]] - v
                    vec2 = ps.verts[r[1]] - v
                    rest_ang.append(angle_between([vec], [vec2])[0])
                    target_v.append(idx)
                    rel_idx.append(r)
                elif len(r)>2:
                    for idx0, idx1 in zip(r,r[1:]+[r[0]]):
                        vec = ps.verts[idx0] - v
                        vec2 = ps.verts[idx1] - v
                        rest_ang.append(angle_between([vec], [vec2])[0])
                        target_v.append(idx)
                        rel_idx.append([idx0, idx1])
            self.target_v = np.array(target_v)
            self.rest_ang = np.array(rest_ang)
            self.rel_idx = np.array(rel_idx)


    def add(self, ps):


        vs = ps.verts[self.target_v, :]
        v1_u = unit_vector(ps.verts[self.rel_idx[:,0]] - vs)
        v2_u = unit_vector(ps.verts[self.rel_idx[:,1]] - vs)
        act_ang = np.arccos(np.clip(np_dot(v1_u, v2_u), -1.0, 1.0))


        average_vector = (v1_u + v2_u)/2
        f = average_vector * ((self.rest_ang - act_ang)*self.spring_k)[:, np.newaxis]
        np.add.at(ps.force_resultant, self.target_v, f)


class SvTimedForce():
    def __init__(self, force, start, end):

        self.force = force
        self.start = start
        self.end = end
        if hasattr(force,'size_changer'):
            self.size_changer = True
        if hasattr(force,'pin_force'):
            self.pin_force = True
            self.use_pins_goal = force.use_pins_goal

    def setup(self, ps):
        if hasattr(self, 'pin_force') and not (self.start <= ps.iteration < self.end):
            velocity = ps.vel.copy()
            self.force.setup(ps)
            ps.vel[:] = velocity
        else:
            self.force.setup(ps)


    def add(self, ps):
        iteration = ps.iteration
        if self.end > iteration >= self.start:

            self.force.add(ps)


class SvObstaclesBVHForce():
    def __init__(self, verts, pols, absorption):


        bvh_safe_check(verts, pols)
        self.bvh = BVHTree.FromPolygons(verts, pols, all_triangles=False, epsilon=0.0)
        self.absorption = 1 - max(min(absorption[0],1),0)

    def setup(self, ps):
        self.nearest = np.zeros(ps.verts.shape, dtype=np.float64)
        self.normals = np.zeros(ps.verts.shape, dtype=np.float64)
        self.distance = np.zeros(len(ps.verts), dtype=np.float64)

    def find_nearest(self, verts):
        v_nearest = self.nearest
        v_normals = self.normals
        v_dist = self.distance
        for v, near, norm, idx in zip(verts, v_nearest, v_normals, range(len(verts))):
            nearest, normal, _, distance = self.bvh.find_nearest(v)

            near[0] = nearest[0]
            near[1] = nearest[1]
            near[2] = nearest[2]
            norm[0] = normal[0]
            norm[1] = normal[1]
            norm[2] = normal[2]
            v_dist[idx] = distance

    def add(self, ps):

        self.find_nearest(ps.verts)
        mask = self.distance < ps.rads
        outer_mask = np_dot(self.nearest[mask] - ps.verts[mask], self.normals[mask]) >= 0
        sign = np.ones(outer_mask.shape, dtype=np.int32)
        sign[outer_mask] = -1
        ps.verts[mask] = self.nearest[mask] + self.normals[mask] * ps.rads[mask, np.newaxis] * sign[:, np.newaxis]
        ps.vel[mask] = reflect(ps.vel[mask], self.normals[mask]) * self.absorption
        ps.force_resultant[mask] = reflect(ps.force_resultant[mask], self.normals[mask]) * self.absorption


class SvInflateForce():
    def __init__(self, pols, inflate):

        np_pols = np.array(pols)
        p_len = len(pols)
        if np_pols.dtype == object: #np.object:
            np_len = np.vectorize(len)
            pols_sides = np_len(np_pols)
            pol_side_max = np.amax(pols_sides)
            np_pols = expand_pols_numpy(np_pols, pol_side_max)
            p_regular = False
        else:
            p_regular = True
            pols_sides = np.array(p_len)
            pol_side_max = len(pols[0])

        self.pols = np_pols
        self.pols_side_max = pol_side_max
        self.pols_sides = pols_sides
        self.inflate = inflate
        self.p_regular = p_regular


    def setup(self, ps):
        pass


    def add(self, ps):

        np_pols = self.pols
        pol_side_max = self.pols_side_max
        pols_sides = self.pols_sides
        inflate = self.inflate
        p_regular = self.p_regular

        pol_v = ps.verts[np_pols, :]
        pols_normal = pols_normals(pol_v, inflate)

        if p_regular:
            p_area = calc_area(pol_side_max, pol_v, pols_normal)[:, np.newaxis]
            for i in range(pol_side_max):
                np.add.at(ps.force_resultant, np_pols[:, i], pols_normal * p_area)

        else:
            p_area = calc_area_var_sides(pol_side_max, pols_sides, pol_v, pols_normal)[:, np.newaxis]
            for i in range(pol_side_max):
                mask = pols_sides > i
                np.add.at(ps.force_resultant, np_pols[mask, i], pols_normal[mask] * p_area[mask])


def limit_speed(np_vel, max_vel):
    ''''constrain speed magniture'''
    vel_mag = np.linalg.norm(np_vel, axis=1)
    vel_exceded = vel_mag > max_vel
    limits = max_vel if len(max_vel) == 1 else max_vel[vel_exceded, np.newaxis]
    np_vel[vel_exceded] = np_vel[vel_exceded] / vel_mag[vel_exceded, np.newaxis] * limits


def _integrate_particles(verts, vel, force, mass, max_vel, limit_velocity):
    """Advance one solver step while keeping particle data in a single loop."""
    for i in range(len(verts)):
        particle_mass = mass[0 if len(mass) == 1 else i]
        vx = vel[i, 0] + force[i, 0] / particle_mass
        vy = vel[i, 1] + force[i, 1] / particle_mass
        vz = vel[i, 2] + force[i, 2] / particle_mass

        if limit_velocity:
            limit = max_vel[0 if len(max_vel) == 1 else i]
            speed = sqrt(vx * vx + vy * vy + vz * vz)
            if speed > limit:
                vx = vx / speed * limit
                vy = vy / speed * limit
                vz = vz / speed * limit

        vel[i, 0], vel[i, 1], vel[i, 2] = vx, vy, vz
        verts[i, 0] += vx
        verts[i, 1] += vy
        verts[i, 2] += vz
        force[i, 0], force[i, 1], force[i, 2] = 0.0, 0.0, 0.0


_integrate_particles_numba = None
if numba is not None and not numba.config.DISABLE_JIT:
    _integrate_particles_numba = numba.njit(
        cache=True, boundscheck=True, error_model="numpy")(_integrate_particles)

# The node uses the same availability check as the solver.
HAS_NUMBA_INTEGRATION = _integrate_particles_numba is not None


class PulgaSystem():
    '''Store states'''
    verts, rads, vel, density = [[], [], [], []]
    v_len = []
    params = {}
    def __init__(self, init_params, use_numba=True):
        self.params = {}
        self.main_setup(init_params)
        self.use_numba_integration = use_numba and HAS_NUMBA_INTEGRATION
        self._numba_ready = False
        self.mass = self.density * np.power(self.rads, 3)
        self.random_v = []
        self.force_resultant = np.zeros((self.v_len, 3), dtype=np.float64)
        self.index = np.arange(self.v_len)
        self.size_change = False
        self.aware = False
        self.iteration = 0
        self.aware = False
        self.pinned = False
        self.goal_pins = True
        self.relations = lambda: None
        self.relations.needed = {}
        for force in self.forces:
            if hasattr(force, 'pin_force'):
                self.pinned = True
                self.params['unpinned'] = np.ones(self.v_len, dtype=np.bool_)
                if force.use_pins_goal:
                    self.goal_pins = True
                    break
        if self.pinned:
            self.params["Pins Reactions"] = np.zeros(self.verts.shape, dtype=np.float64)
        else:
            self.params["Pins Reactions"] = np.array([[]])
            self.params['unpinned'] = True

        for force in self.forces:
            if hasattr(force, 'size_changer'):
                self.size_change = True


    def relations_setup(self):
        if 'indexes' in self.relations.needed:
            self.relations.indexes = cross_indices3(self.v_len)
        if 'cross_matrix' in self.relations.needed:
            self.relations.result = np.zeros((self.v_len, self.v_len, 3), dtype=np.float64)
        if not self.size_change:
            if 'sum_rad' in self.relations.needed:
                self.relations.sum_rad = self.rads[self.relations.indexes[:, 0]] + self.rads[self.relations.indexes[:, 1]]
            if 'mass_product' in self.relations.needed:
                self.relations.mass_product = self.mass[self.relations.indexes[:, 0]] * self.mass[self.relations.indexes[:, 1]]

    def relations_update(self):
        if 'max_radius' in self.relations.needed:
            self.relations.max_radius = np.amax(self.rads)
        if 'kd_tree' in self.relations.needed:
            self.relations.kd_tree = scipy.spatial.cKDTree(self.verts)
        if 'kd_collisions' in self.relations.needed:
            indexes = self.relations.kd_tree.query_pairs(r=self.relations.max_radius*2, output_type='ndarray')
            self.relations.kd_indexes = indexes
            if len(indexes) > 0:
                self.relations.kd_dif_v = self.verts[indexes[:, 0], :] - self.verts[indexes[:, 1], :]
                self.relations.kd_sum_rad = self.rads[indexes[:, 0]] + self.rads[indexes[:, 1]]
                self.relations.kd_dist = np.linalg.norm(self.relations.kd_dif_v, axis=1)
                self.relations.kd_mask = self.relations.kd_dist < self.relations.kd_sum_rad
        if self.size_change:
            if 'sum_rad' in self.relations.needed:
                self.relations.sum_rad = self.rads[self.relations.indexes[:, 0]] + self.rads[self.relations.indexes[:, 1]]
            if 'mass_product' in self.relations.needed:
                self.relations.mass_product = self.mass[self.relations.indexes[:, 0]] * self.mass[self.relations.indexes[:, 1]]


        if 'dif_v' in self.relations.needed:
            self.relations.dif_v = self.verts[self.relations.indexes[:, 0], :] - self.verts[self.relations.indexes[:, 1], :]
        if 'dist' in self.relations.needed:
            self.relations.dist = np.linalg.norm(self.relations.dif_v, axis=1)
        if 'collide' in self.relations.needed or 'attract_mask' in self.relations.needed:
            self.relations.mask = self.relations.sum_rad > self.relations.dist
            self.relations.index_inter = self.relations.indexes[self.relations.mask]
        if 'collide' in self.relations.needed:
            self.relations.some_collisions = len(self.relations.index_inter) > 0
        if 'attract_mask' in self.relations.needed:
            self.relations.attract_mask = np.invert(self.relations.mask)

        if 'dist_cor' in self.relations.needed or 'normal_v' in self.relations.needed:
            self.relations.dist_cor = np.clip(self.relations.dist, 1e-6, 1e4)

        if 'normal_v' in self.relations.needed:
            self.relations.normal_v = self.relations.dif_v / self.relations.dist_cor[:, np.newaxis]
        if 'cross_matrix' in self.relations.needed:
            self.relations.result[:] = 0

    def main_setup(self, local_params):
        '''prepare main data'''
        params = self.params
        initial_pos, _, rads_in, initial_vel, max_vel, density, forces = local_params
        self.forces = forces
        self.verts = np.array(initial_pos)
        self.rads = np.array(rads_in, dtype=np.float64)
        self.vel = np.array(initial_vel, dtype=np.float64)
        self.v_len = len(self.verts)
        params['max_vel'] = np.array(max_vel)
        self.rads, self.vel = numpy_fit_long_repeat([self.rads, self.vel], self.v_len)

        if len(params['max_vel']) > 1:
            params['max_vel'] = numpy_fit_long_repeat([params['max_vel']], self.v_len)[0]

        self.density = np.array(density)
        self._limit_velocity = bool(np.any(params['max_vel']))

        if len(density) > 1:
            self.density = numpy_fit_long_repeat([self.density], self.v_len)[0]

    def hard_update(self, cache):
        '''replace verts, rads and vel (in NumPy)'''

        size_change = self.size_change
        verts, rads, vel, react = cache
        if len(verts) == self.v_len:

            if self.pinned and self.goal_pins:
                unpinned = self.params['unpinned']
                self.verts[unpinned] = verts[unpinned]
            else:
                self.verts = verts
            self.vel = vel
            if size_change:
                self.rads = rads
                self.mass = self.density * np.power(self.rads, 3)

    def hard_update_list(self, cache):
        '''replace verts, rads and velocity'''
        size_change = self.size_change
        verts, rads, vel, react = cache
        if type(verts) == list:
            if len(verts) == self.v_len:
                if self.pinned and self.goal_pins:
                    unpinned = self.params['unpinned']
                    self.verts[unpinned] = np.array(verts)[unpinned]
                else:
                    self.verts = np.array(verts)
                if size_change:
                    self.rads = np.array(rads)
                    self.mass = self.density * np.power(self.rads, 3)
                self.vel = np.array(vel)
        else:
            self.hard_update(cache)

    def apply_forces(self):
        '''resultant --> acceleration --> speed --> position'''
        acc = self.force_resultant / self.mass[:, np.newaxis]
        self.vel += acc

        if np.any(self.params['max_vel']) > 0:
            limit_speed(self.vel, self.params['max_vel'])

        self.verts += self.vel
        self.force_resultant[:] = 0

    def integrate(self):
        if self.use_numba_integration:
            max_vel = self.params['max_vel']
            limit_velocity = self._limit_velocity
            arrays = (self.verts, self.vel, self.force_resultant)
            xyz_shape = (self.v_len, 3)
            # Keep NumPy's existing semantics for inputs with other data types
            # or broadcasting shapes. Forces can replace arrays during a step.
            if (all(data.shape == xyz_shape and data.dtype == np.float64
                    and data.flags.writeable for data in arrays)
                    and self.mass.dtype == np.float64 and self.mass.ndim == 1
                    and self.mass.size in (1, self.v_len)
                    and max_vel.ndim == 1 and max_vel.size in (1, self.v_len)
                    and max_vel.dtype.kind in "bifu" and max_vel.dtype.itemsize <= 8):
                arguments = (
                    self.verts, self.vel, self.force_resultant, self.mass,
                    max_vel, limit_velocity)
                if not self._numba_ready:
                    self._numba_ready = _compile_numba(_integrate_particles_numba, arguments)
                    if not self._numba_ready:
                        self.use_numba_integration = False
                if self._numba_ready:
                    _integrate_particles_numba(*arguments)
                    return
        self.apply_forces()

    def setup_forces(self):
        for force in self.forces:
            if hasattr(force, 'size_changer'):
                self.size_change = True
                break

        for force in self.forces:
            force.setup(self)
        if self.aware:
            self.relations_setup()

    def iterate(self):
        if self.aware:
            self.relations_update()
        if self.pinned:
            self.params['unpinned'][:] = True
        for force in self.forces:

            force.add(self)
        self.iteration += 1
        self.integrate()


def local_dict(dictionaries, name):
    '''get all related to the name'''
    return [dictionaries[0][name], dictionaries[1][name], dictionaries[2][name]]


def pulga_system_init(parameters, gates, out_lists, cache):
    '''the main function of the engine'''

    ps = PulgaSystem(parameters, use_numba=gates.get("use_numba", True))

    iterations = parameters[1]
    iterations_max = max(iterations)
    iterations_rec = [i-1 for i in iterations]
    out_params = [iterations_rec, ps, gates["output"], out_lists]
    ps.setup_forces()

    if gates["accumulate"] and len(cache) > 0:
        ps.hard_update_list(cache)

    iterate(iterations_max, out_params)

    return ps.verts, ps.rads, ps.vel, ps.params["Pins Reactions"][np.invert(ps.params['unpinned'])]


def iterate(iterations_max, out_params):
    ''' execute repeatedly the defined force map'''
    ps = out_params[1]

    for it in range(iterations_max):
        ps.iterate()
        output_data(it, out_params)


def output_data(it, params):
    '''if is pertinent output the data'''
    iterations_rec, ps, gate, out_lists = params
    record_iteration = it in iterations_rec
    if record_iteration:
        data_out = prepare_output_data(ps, gate)
        record_data(data_out, out_lists)


def prepare_output_data(ps, use_numpy_out):
    '''prepare data to output'''

    if use_numpy_out:
        return [ps.verts.copy(), ps.rads.copy(), ps.vel.copy(),
                ps.params["Pins Reactions"][np.invert(ps.params['unpinned'])].copy()]

    return [ps.verts.tolist(), ps.rads.tolist(), ps.vel.tolist(), ps.params["Pins Reactions"][np.invert(ps.params['unpinned'])].tolist()]


def record_data(data_out, out_lists):
    '''save data to main list'''
    verts_out, rads_out, velocity_out, reactions_out = out_lists
    new_verts, new_rad, new_vel, new_react = data_out
    verts_out.append(new_verts)
    rads_out.append(new_rad)
    velocity_out.append(new_vel)
    reactions_out.append(new_react)
