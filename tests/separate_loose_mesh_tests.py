# SPDX-License-Identifier: GPL-3.0-or-later
import copy
import importlib.util
import random
import sys
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

# Import the dependency-free kernel even outside Blender.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'utils' / 'mesh'))
import separate_loose_mesh_mk2 as kernel


def vertices(count):
    return [(i, 0, 0) for i in range(count)]


class SeparateLooseMeshTests(unittest.TestCase):
    def backends(self):
        return [b for b in ('PYTHON', 'NUMPY', 'NUMBA')
                if kernel.resolve_backend(b) == b]

    def test_empty_and_points(self):
        v = vertices(2)
        for backend in self.backends():
            self.assertEqual(kernel.separate_mesh([], backend=backend), ([],)*6)
            self.assertEqual(kernel.separate_mesh(v, backend=backend),
                             ([[v[0]], [v[1]]], [[], []], [[], []],
                              [[0], [1]], [[], []], [[], []]))

    def test_mixed_and_isolated(self):
        v = vertices(8)
        e = [[5, 6], [2, 3], [], [6, 7]]
        p = [[2, 0, 1]]
        snapshot = copy.deepcopy((v, e, p))
        expected = ([v[:4], [v[4]], v[5:]],
                    [[[2, 3]], [], [[0, 1], [1, 2]]],
                    [[[2, 0, 1]], [], []],
                    [[0, 1, 2, 3], [4], [5, 6, 7]],
                    [[1], [], [0, 3]], [[0], [], []])
        for backend in self.backends():
            self.assertEqual(kernel.separate_mesh(v, e, p, backend=backend), expected)
        self.assertEqual((v, e, p), snapshot)

    def test_invalid_indices_and_lengths(self):
        v = vertices(3)
        for e, p in (([[-1, 0]], []), ([[0, 3]], []), ([[0, 1.5]], []),
                     ([[0]], []), ([[0, 1, 2]], []), ([], [[0, 1]])):
            with self.subTest(e=e, p=p), self.assertRaises((ValueError, TypeError)):
                kernel.separate_mesh(v, e, p)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_dense_topology_validation_and_formats(self):
        import numpy as np
        v = vertices(6)
        for backend in self.backends():
            for rows in (np.array([[0, 6]], dtype=np.uint64),
                         np.array([[0, -1]], dtype=np.int32),
                         np.array([[0., 1.]]), [[0, 1.0]],
                         np.array([[0, 2**64-1]], dtype=np.uint64)):
                with self.subTest(backend=backend, rows=rows):
                    with self.assertRaises((ValueError, TypeError)):
                        kernel.separate_mesh(v, rows, backend=backend)
            for e, p in ((np.array([[0, 2], [4, 5]], dtype=np.int32),
                          np.array([[2, 1, 0]], dtype=np.uint16)),
                         (np.array([[0, 2], [4, 5]])[:, ::-1],
                          [[2, 1, 0], [], [2, 3, 4, 5]]),
                         (np.empty((3, 0), dtype=int), [[0, 1, 2]])):
                expected = kernel.separate_mesh(v, e, p)
                for mask in product((False, True), repeat=6):
                    selected, count = kernel.separate_mesh_selected(
                        v, e, p, backend=backend, outputs=mask)
                    self.assertEqual(count, len(expected[0]))
                    self.assertEqual(selected, tuple(x if want else []
                                                     for x, want in zip(expected, mask)))
            e = np.array([[0, 1], [1, 2]])
            p = np.array([[0, 1, 2]])
            result = kernel.separate_mesh(v[:3], e, p, backend=backend)
            result[1][0][0][0] = 5
            result[2][0][0][0] = 5
            self.assertEqual(e[0, 0], 0)
            self.assertEqual(p[0, 0], 0)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_native_output_contract(self):
        import numpy as np

        def normalize(result):
            return tuple([part.tolist() if isinstance(part, np.ndarray) else part
                          for part in output] for output in result)

        # Interleaved components force stable grouping; polygons include
        # empty rows, ragged faces and repeated vertex indices.
        v = np.arange(30, dtype=np.float32).reshape(10, 3)
        cases = [
            (v, [[8, 2], [7, 1], [6, 0], [9, 3], [4, 2]],
             [[8, 4, 2], [], [9, 3, 5, 9], [2, 4, 8, 2]]),
            (v, np.array([[8, 2], [7, 1], [6, 0], [9, 3], [4, 2]]),
             np.array([[8, 4, 2], [9, 3, 5], [2, 4, 8]])),
            (v[:3], np.array([[0, 1], [1, 2]]), np.array([[2, 1, 0]])),
            (v, [], []), (v[:0], [], []),
        ]
        for vertices_in, e, p in cases:
            reference = normalize(kernel.separate_mesh(vertices_in, e, p))
            for backend in self.backends():
                for mask in product((False, True), repeat=6):
                    selected, count = kernel.separate_mesh_selected(
                        vertices_in, e, p, backend=backend, outputs=mask,
                        numpy_output=True)
                    self.assertEqual(count, len(reference[0]))
                    self.assertEqual(normalize(selected), tuple(
                        x if want else [] for x, want in zip(reference, mask)))
                full = kernel.separate_mesh(vertices_in, e, p, backend=backend,
                                            numpy_output=True)
                for i, output in enumerate(full):
                    for part in output:
                        if i != 2 or isinstance(part, np.ndarray):
                            self.assertIsInstance(part, np.ndarray)
                            if i == 0:
                                self.assertEqual(part.dtype, v.dtype)
                                self.assertEqual(part.shape[1], 3)
                                self.assertFalse(np.shares_memory(part, v))
                            else:
                                self.assertEqual(part.dtype, np.dtype(np.intp))
                                if i == 1:
                                    self.assertEqual(part.shape[1], 2)
                                elif i == 2 and not len(part):
                                    self.assertEqual(part.shape, (0, 0))
                                elif i >= 3:
                                    self.assertEqual(part.ndim, 1)
                for output in full:
                    arrays = [a for a in output if isinstance(a, np.ndarray)]
                    for a, b in zip(arrays, arrays[1:]):
                        self.assertFalse(np.shares_memory(a, b))
                if len(vertices_in):
                    full[0][0][0, 0] = -100
                    self.assertEqual(v[0, 0], 0)
                if isinstance(e, np.ndarray):
                    before = e.copy()
                    for part in full[1]:
                        if part.size:
                            part[0, 0] = -100
                    np.testing.assert_array_equal(e, before)

    def test_auto_selection(self):
        self.assertEqual(kernel.resolve_backend('AUTO', vertices(3), [[0, 1]]),
                         'PYTHON')
        self.assertEqual(kernel.resolve_backend('AUTO', vertices(1000), []),
                         kernel.resolve_backend('NUMPY'))
        v = vertices(1000)
        e = [[0, 1], [6, 9]]
        self.assertEqual(kernel.separate_mesh(v, e, backend='AUTO'),
                         kernel.separate_mesh(v, e, backend='PYTHON'))

    def test_exclude_isolated_all_output_masks(self):
        has_numpy = importlib.util.find_spec('numpy') is not None
        cases = [
            (vertices(10), [[8, 2], [], [4, 4], [6, 0]],
             [[8, 2, 8], [5, 5, 5], [], [6, 0, 6, 0]]),
            (vertices(4), [], []), ([], [], []),
            (vertices(3), [[0, 1], [1, 2]], [[2, 1, 0]]),
            (vertices(4), [[1, 2]], []),
        ]
        if has_numpy:
            import numpy as np
            cases.append((np.asarray(vertices(10)),
                          np.asarray([[8, 2], [4, 4], [6, 0]]),
                          np.asarray([[8, 2, 8], [5, 5, 5]])))

        def normalize(outputs):
            return tuple([part.tolist() if hasattr(part, 'tolist')
                          else [list(v) if isinstance(v, tuple) else v for v in part]
                          for part in output] for output in outputs)

        for v, e, p in cases:
            full = kernel.separate_mesh(v, e, p)
            # Retain exactly parts referenced by a topology row, including
            # degenerate single-vertex edges/faces.
            keep = [i for i in range(len(full[0])) if full[1][i] or full[2][i]]
            expected = normalize(tuple([out[i] for i in keep] for out in full))
            for backend in self.backends() + ['AUTO']:
                for native in ((False, True) if has_numpy else (False,)):
                    for mask in product((False, True), repeat=6):
                        selected, count = kernel.separate_mesh_selected(
                            v, e, p, backend=backend, outputs=mask,
                            numpy_output=native, include_isolated=False)
                        self.assertEqual(count, len(keep))
                        self.assertEqual(normalize(selected), tuple(
                            x if want else [] for x, want in zip(expected, mask)))

    def test_component_ids_and_counts(self):
        cases = [
            (vertices(10), [[8, 2], [], [4, 4], [6, 0]],
             [[8, 2, 8], [5, 5, 5], [], [6, 0, 6, 0]]),
            (vertices(4), [], []), ([], [], []),
            (vertices(3), [[0, 1], [1, 2]], [[2, 1, 0]]),
            (vertices(4), [[1, 2]], []),
        ]
        has_numpy = importlib.util.find_spec('numpy') is not None
        if has_numpy:
            import numpy as np
            cases.append((np.asarray(vertices(10)),
                          np.asarray([[8, 2], [4, 4], [6, 0]])[:, ::-1],
                          np.asarray([[8, 2, 8], [5, 5, 5]])))
        for v, e, p in cases:
            for include in (False, True):
                reference = kernel.separate_mesh(v, e, p, include_isolated=include)
                expected = [-1]*len(v)
                for part, indices in enumerate(reference[3]):
                    for index in indices:
                        expected[index] = part
                for backend in self.backends() + ['AUTO']:
                    for native in ((False, True) if has_numpy else (False,)):
                        for mask in ((False,)*6, (True,)*6, (False, False, False, True, False, False)):
                            data, count, ids = kernel.separate_mesh_with_analysis(
                                v, e, p, backend=backend, outputs=mask,
                                numpy_output=native, include_isolated=include,
                                component_ids=True)
                            self.assertEqual(count, len(reference[0]))
                            if native:
                                self.assertEqual(ids.dtype, np.dtype(np.intp))
                                ids = ids.tolist()
                            self.assertEqual(ids, expected)
                            if mask[3]:
                                self.assertEqual([x.tolist() if native else x for x in data[3]],
                                                 reference[3])

    def test_analysis_does_not_read_coordinates_or_recompute_connectivity(self):
        class CountOnly:
            def __len__(self):
                return 4
            def __getitem__(self, index):
                raise AssertionError('Coordinates should not be read')
        for backend in self.backends():
            with patch.object(kernel, '_labels', wraps=kernel._labels) as labels:
                data, count, ids = kernel.separate_mesh_with_analysis(
                    CountOnly(), [[1, 3]], backend=backend, outputs=(False,)*6,
                    component_ids=True, include_isolated=False)
                self.assertEqual((data, count, ids),
                                 (([],)*6, 1, [-1, 0, -1, 0]))
                self.assertEqual(labels.call_count, 1)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_dense_numba_matches_ragged_reference(self):
        if kernel.resolve_backend('NUMBA') != 'NUMBA':
            self.skipTest('Numba unavailable')
        import numpy as np
        rng = random.Random(127)
        for n in (3, 10, 100):
            v = vertices(n)
            e = np.array([rng.sample(range(n), 2) for _ in range(n)], dtype=np.intp)
            p = np.array([rng.sample(range(n), 3) for _ in range(n//2)], dtype=np.intp)
            for ee, pp in ((e, p), (e[:, ::-1], p[:, ::-1]), ([], p), (e, [])):
                expected = kernel.separate_mesh(v, ee, pp)
                self.assertEqual(kernel.separate_mesh(v, ee, pp, backend='NUMBA'), expected)

    def test_edge_connectivity_contract(self):
        v = vertices(11)
        # Faces 0 and 1 meet only at vertex 0; faces 1 and 2 share
        # edge (0, 4). Free wires touch the faces but cannot merge them.
        e = [[1, 0], [], [4, 0], [2, 7], [7, 5], [2, 7], [9, 9]]
        p = [[0, 1, 2], [0, 3, 4], [4, 0, 5, 6], [], [8, 8, 8]]
        expected_vi = [[0, 1, 2], [0, 3, 4, 5, 6], [2, 5, 7], [8], [9], [10]]
        expected_ei = [[0], [2], [3, 4, 5], [], [6], []]
        expected_pi = [[0], [1, 2], [], [4], [], []]
        expected_ids = [-2, 0, -2, 1, 1, -2, 1, 2, 3, 4, 5]
        for backend in self.backends() + ['AUTO']:
            for include in (True, False):
                vi = expected_vi if include else expected_vi[:-1]
                ei = expected_ei if include else expected_ei[:-1]
                pi = expected_pi if include else expected_pi[:-1]
                ids = expected_ids if include else expected_ids[:-1] + [-1]
                expected = ([ [v[i] for i in row] for row in vi],
                            [[[row.index(i) for i in e[j]] for j in indices]
                             for row, indices in zip(vi, ei)],
                            [[[row.index(i) for i in p[j]] for j in indices]
                             for row, indices in zip(vi, pi)], vi, ei, pi)
                for mask in product((False, True), repeat=6):
                    data, count, got_ids = kernel.separate_mesh_with_analysis(
                        v, e, p, backend=backend, outputs=mask,
                        include_isolated=include, component_ids=True, connectivity='EDGE')
                    self.assertEqual(count, len(vi))
                    self.assertEqual(got_ids, ids)
                    self.assertEqual(data, tuple(x if want else [] for x, want in zip(expected, mask)))

    def test_edge_connectivity_nonmanifold_and_degenerate(self):
        v = vertices(7)
        p = [[0, 1, 2], [1, 0, 3], [0, 1, 4], [0, 0, 5], [0, 0, 6]]
        for backend in self.backends():
            r = kernel.separate_mesh(v, [], p, backend=backend, connectivity='EDGE')
            self.assertEqual(r[5], [[0, 1, 2], [3], [4]])
            self.assertEqual(r[3], [[0, 1, 2, 3, 4], [0, 5], [0, 6]])
            # Wire-only meshes retain the original vertex-connected behavior.
            e = [[0, 1], [1, 2], [4, 5]]
            self.assertEqual(kernel.separate_mesh(v, e, backend=backend, connectivity='EDGE'),
                             kernel.separate_mesh(v, e, backend=backend))
            # A diagonal is not a shared boundary edge of a quad.
            self.assertEqual(kernel.separate_mesh(v, [], [[0, 1, 2, 3], [0, 2, 4]],
                                                  backend=backend, connectivity='EDGE')[5],
                             [[0], [1], [], []])

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_dense_edge_graph_against_python(self):
        import numpy as np
        rng = np.random.default_rng(413)
        cases = [
            (8, [[0, 1, 2], [1, 0, 3], [0, 1, 4], [6, 6, 6]],
             [[1, 0], [0, 1], [0, 5], [5, 6], [6, 6], [7, 7]]),
            (5, [[0, 0, 0], [1, 1, 1]], []),
            (5, [[0, 0, 0], [1, 1, 1]], [[0, 0], [0, 1]]),
            (4, [[0, 1, 2], [2, 1, 3]], []),
        ]
        for n in range(3, 25):
            for width in (3, 4, 6):
                cases.append((n, rng.integers(n, size=(n, width)),
                              rng.integers(n, size=(n//2, 2))))
        for n, faces, wires in cases:
            v = np.arange(n*3).reshape(n, 3)
            p = np.asarray(faces, dtype=np.intp)
            e = np.asarray(wires, dtype=np.intp).reshape(-1, 2)
            for include in (True, False):
                expected = kernel.separate_mesh_with_analysis(
                    v, e, p, connectivity='EDGE', component_ids=True,
                    include_isolated=include)
                for backend in self.backends():
                    for mask in ((True,)*6, (False,)*6,
                                 (False, False, False, False, True, True)):
                        for ids in (True, False):
                            actual = kernel.separate_mesh_with_analysis(
                                v, e, p, backend=backend, connectivity='EDGE',
                                component_ids=ids, include_isolated=include,
                                outputs=mask)
                            self.assertEqual(actual, (
                                tuple(x if want else [] for x, want in zip(expected[0], mask)),
                                expected[1], expected[2] if ids else None))

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_edge_connectivity_native_copies(self):
        import numpy as np
        v = np.arange(18, dtype=np.float32).reshape(6, 3)
        p = np.array([[0, 1, 2], [0, 3, 4]], dtype=np.intp)
        e = np.array([[1, 0], [0, 3]], dtype=np.intp)
        for backend in self.backends() + ['AUTO']:
            data, count, ids = kernel.separate_mesh_with_analysis(
                v, e, p, backend=backend, connectivity='EDGE',
                numpy_output=True, component_ids=True)
            self.assertEqual(count, 3)
            self.assertEqual(ids.tolist(), [-2, 0, 0, 1, 1, 2])
            self.assertEqual([x.tolist() for x in data[3]], [[0, 1, 2], [0, 3, 4], [5]])
            self.assertEqual(data[0][0].dtype, v.dtype)
            self.assertEqual(data[1][2].shape, (0, 2))
            self.assertEqual(data[2][2].shape, (0, 0))
            data[0][0][0, 0] = -100
            self.assertEqual(v[0, 0], 0)
            self.assertEqual(data[0][1][0, 0], 0)
            data[2][0][0, 0] = -100
            self.assertEqual(p[0, 0], 0)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_auto_large_dense_policy(self):
        import numpy as np
        class CountOnly:
            def __len__(self):
                return kernel.AUTO_NUMBA_MIN_VERTICES
        v = CountOnly()
        p = np.zeros((kernel.AUTO_NUMBA_MIN_ROWS, 3), dtype=np.intp)
        with patch.object(kernel, '_numba_kernel', return_value=object()) as available:
            self.assertEqual(kernel.resolve_backend('AUTO', v, [], p), 'NUMBA')
            self.assertEqual(kernel.resolve_backend('AUTO', v, [], p, 'EDGE'), 'NUMPY')
            self.assertEqual(kernel.resolve_backend('AUTO', v, [], p[:1]), 'NUMPY')
            self.assertEqual(available.call_count, 1)
        with patch.object(kernel, '_numba_kernel', return_value=None):
            self.assertEqual(kernel.resolve_backend('AUTO', v, [], p), 'NUMPY')
        with patch.object(kernel, 'AUTO_NUMBA_MIN_VERTICES', 3), \
                patch.object(kernel, 'AUTO_NUMBA_MIN_ROWS', 1):
            v = np.arange(15).reshape(5, 3)
            p = np.array([[0, 1, 2]], dtype=np.intp)
            self.assertEqual(kernel.separate_mesh(v, [], p, backend='AUTO'),
                             kernel.separate_mesh(v, [], p, backend='PYTHON'))

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_numba_compilation_fallback(self):
        if kernel.resolve_backend('NUMBA') != 'NUMBA':
            self.skipTest('Numba unavailable')
        import numpy as np
        from numba.core.errors import TypingError
        v = vertices(7)
        e = np.array([[0, 1], [4, 5]], dtype=np.intp)
        p = np.array([[1, 2, 3]], dtype=np.intp)
        expected = kernel.separate_mesh(v, e, p, backend='NUMPY')
        def fail(parent, *args):
            parent[:] = 0  # Verify that fallback does not reuse scratch state.
            raise TypingError('injected compiler error')
        with patch.object(kernel, '_numba_dense_kernel', return_value=fail):
            with self.assertWarns(RuntimeWarning):
                self.assertEqual(kernel.separate_mesh(v, e, p, backend='NUMBA'), expected)
        with patch.object(kernel, '_numba_dense_kernel', return_value=fail), \
                patch.object(kernel, 'AUTO_NUMBA_MIN_VERTICES', 3), \
                patch.object(kernel, 'AUTO_NUMBA_MIN_ROWS', 1):
            with self.assertWarns(RuntimeWarning):
                self.assertEqual(kernel.separate_mesh(v, e, p, backend='AUTO'), expected)
        ragged = [[1, 2, 3], [4, 5, 6, 4]]
        expected_ragged = kernel.separate_mesh(v, e, ragged, backend='NUMPY')
        with patch.object(kernel, '_numba_kernel', return_value=fail):
            with self.assertWarns(RuntimeWarning):
                self.assertEqual(kernel.separate_mesh(v, e, ragged, backend='NUMBA'),
                                 expected_ragged)
        def runtime_fail(*args):
            raise RuntimeError('injected runtime error')
        with patch.object(kernel, '_numba_dense_kernel', return_value=runtime_fail):
            with self.assertRaisesRegex(RuntimeError, 'injected runtime error'):
                kernel.separate_mesh(v, e, p, backend='NUMBA')

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_readonly_and_strided_inputs(self):
        import numpy as np
        v = np.arange(60, dtype=np.float64).reshape(10, 6)[:, ::2]
        e = np.array([[0, 1], [1, 2], [4, 5], [6, 8]])[:, ::-1]
        p = np.array([[0, 1, 2], [4, 5, 6]])[:, ::-1]
        for data in (v, e, p):
            data.setflags(write=False)
        for connectivity in ('VERTEX', 'EDGE'):
            ref = kernel.separate_mesh(v, e, p, connectivity=connectivity)
            for backend in self.backends() + ['AUTO']:
                result = kernel.separate_mesh(v, e, p, backend=backend,
                                              connectivity=connectivity, numpy_output=True)
                for actual, expected in zip(result, ref):
                    self.assertEqual([x.tolist() if hasattr(x, 'tolist') else x
                                      for x in actual], expected)
                for output in result:
                    for part in output:
                        if isinstance(part, np.ndarray):
                            self.assertTrue(part.flags.writeable)
                            self.assertFalse(any(np.shares_memory(part, x)
                                                 for x in (v, e, p)))

    def test_duplicates_degenerate_and_order(self):
        v = vertices(5)
        e = [[4, 4], [2, 0], [2, 0], [0, 2]]
        p = [[], [3, 1, 3, 1]]
        for backend in self.backends():
            self.assertEqual(kernel.separate_mesh(v, e, p, backend=backend),
                             ([[v[0], v[2]], [v[1], v[3]], [v[4]]],
                              [[[1, 0], [1, 0], [0, 1]], [], [[0, 0]]],
                              [[], [[1, 0, 1, 0]], []],
                              [[0, 2], [1, 3], [4]],
                              [[1, 2, 3], [], [0]], [[], [1], []]))

    def test_random_partitions_against_reference(self):
        rng = random.Random(127)
        backends = self.backends()
        for count in range(1, 65):
            v = vertices(count)
            e = [rng.sample(range(count), 2) for _ in range(count//3)] if count > 1 else []
            p = [rng.sample(range(count), rng.randint(3, min(6, count)))
                 for _ in range(count//3)] if count > 2 else []
            groups = [{i} for i in range(count)]
            for row in e + p:
                connected = [g for g in groups if g.intersection(row)]
                merged = set().union(*connected)
                groups = [g for g in groups if not g.intersection(row)] + [merged]
            expected = sorted((sorted(g) for g in groups), key=lambda g: g[0])
            python_result = kernel.separate_mesh(v, e, p)
            self.assertEqual(python_result[3], expected)
            for backend in backends:
                result = kernel.separate_mesh(v, e, p, backend=backend)
                self.assertEqual(result, python_result)
                for ids, local, original, source in (
                        (result[3], result[1], result[4], e),
                        (result[3], result[2], result[5], p)):
                    self.assertEqual(sorted(i for part in original for i in part),
                                     list(range(len(source))))
                    for part, local_rows, original_rows in zip(ids, local, original):
                        self.assertEqual([[part[i] for i in row] for row in local_rows],
                                         [source[i] for i in original_rows])

    def test_many_parts(self):
        v = vertices(6000)
        e = [[i, i+1] for i in range(0, len(v), 2)]
        for backend in self.backends():
            result = kernel.separate_mesh(v, e, backend=backend)
            self.assertEqual(len(result[0]), 3000)
            self.assertEqual(result[1][-1], [[0, 1]])
            self.assertEqual(result[4][-1], [2999])

    def test_long_chain_reversed(self):
        v = vertices(2048)
        e = [[i+1, i] for i in reversed(range(len(v)-1))]
        for backend in self.backends():
            result = kernel.separate_mesh(v, e, backend=backend)
            self.assertEqual(result[3], [list(range(len(v)))])
            self.assertEqual(result[1], [e])

    def test_numba_fallback(self):
        with patch.object(kernel, '_numba_kernel', return_value=None):
            self.assertEqual(kernel.resolve_backend('NUMBA'), 'PYTHON')
            self.assertEqual(kernel.separate_mesh(vertices(3), [[0, 2]], backend='NUMBA'),
                             kernel.separate_mesh(vertices(3), [[0, 2]]))

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'NumPy not installed')
    def test_numpy_inputs(self):
        import numpy as np
        v = np.asarray(vertices(5))
        e = np.asarray([[0, 2], [3, 4]])
        p = np.asarray([[1, 0, 2]])
        expected = kernel.separate_mesh(v.tolist(), e.tolist(), p.tolist())
        for backend in self.backends():
            self.assertEqual(kernel.separate_mesh(v, e, p, backend=backend), expected)
        self.assertEqual(e.tolist(), [[0, 2], [3, 4]])

    def test_selected_outputs(self):
        for v, e, p in ((vertices(6), [[0, 2], [4, 5]], [[2, 1, 0]]),
                        (vertices(3), [[0, 2]], [[2, 1, 0]]),
                        (vertices(3), [], []), ([], [], [])):
            full = kernel.separate_mesh(v, e, p)
            for backend in self.backends():
                for mask in product((False, True), repeat=6):
                    selected, count = kernel.separate_mesh_selected(
                        v, e, p, backend=backend, outputs=mask)
                    self.assertEqual(count, len(full[0]))
                    self.assertEqual(selected, tuple(x if want else []
                                                     for x, want in zip(full, mask)))

    def test_unrequested_coordinates_are_not_read(self):
        class CountOnly:
            def __len__(self):
                return 3
            def __getitem__(self, index):
                raise AssertionError('Coordinates should not be read')
        for backend in self.backends():
            result, count = kernel.separate_mesh_selected(
                CountOnly(), [[0, 2]], backend=backend,
                outputs=(False, False, False, True, False, False))
            self.assertEqual(count, 2)
            self.assertEqual(result[3], [[0, 2], [1]])

    def test_coordinates_are_not_aliased(self):
        v = [[0, 0, 0], [1, 0, 0]]
        result = kernel.separate_mesh(v, [[0, 1]])
        result[0][0][0][0] = 9
        self.assertEqual(v[0][0], 0)


if __name__ == '__main__':
    unittest.main()
