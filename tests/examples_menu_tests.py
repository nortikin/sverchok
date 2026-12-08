# This file is part of project Sverchok.
# SPDX-License-Identifier: GPL3
# License-Filename: LICENSE

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

import bpy
from sverchok.ui import sv_examples_menu as menu
from sverchok.utils.sv_examples_catalog import canonical_root, menu_identifier, scan_catalog
from sverchok.utils.sv_json_import import JSONImporter


class ExampleCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def put(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{}')
        return path

    def test_recursive_catalog_and_search(self):
        self.put('one/root.json')
        self.put('one/Geometry/A/Shared/More/Surface.zip')
        self.put('one/Geometry/B/Shared/Surface.JSON')
        self.put('two/Geometry/A/Shared/Surface.zip')
        self.put('two/ignored.txt')
        (self.root / 'one/empty').mkdir()
        libraries = [('Sverchok', self.root / 'one'), ('Open3d', self.root / 'two'),
                     ('Missing', self.root / 'missing')]
        catalog = scan_catalog(libraries)
        self.assertEqual(len(catalog.examples), 4)
        self.assertEqual([key[0] for key in catalog.roots], ['Sverchok', 'Open3d'])
        self.assertEqual(len(catalog.search('surface')), 3)
        self.assertEqual(len(catalog.search('SURFACE open3D shared')), 1)
        self.assertEqual(len(catalog.search('surface more geometry')), 1)
        self.assertEqual(len(catalog.search('root.json')), 1)
        self.assertEqual(catalog.search('ignored'), [])
        self.assertFalse(any(key[2] == ('empty',) for key in catalog.folders))
        shared = [key for key in catalog.folders if key[2] and key[2][-1] == 'Shared']
        self.assertEqual(len(shared), 3)
        self.assertEqual(len({menu_identifier(key) for key in shared}), 3)
        self.assertTrue(all(len(menu_identifier(key).encode()) < 64 for key in shared))
        self.assertEqual(catalog, scan_catalog(libraries))

    def test_live_files_and_directory_symlink(self):
        original = self.put('library/original.json')
        path = self.root / 'library'
        try:
            (path / 'loop').symlink_to(path, target_is_directory=True)
        except OSError:
            pass  # Some platforms require special symlink privileges.
        libraries = [('Library', path)]
        before = scan_catalog(libraries)
        self.assertEqual(len(before.examples), 1)
        added = self.put('library/nested/another/deep/New.zip')
        after = scan_catalog(libraries)
        self.assertEqual(len(after.examples), 2)
        original.unlink()
        added.unlink()
        self.assertEqual(scan_catalog(libraries).roots, ())

    def test_json_and_zip_importer_extensions(self):
        payload = {'export_version': 1.0}
        json_path = self.root / 'sample.JSON'
        json_path.write_text(json.dumps(payload))
        zip_path = self.root / 'sample.ZIP'
        with ZipFile(zip_path, 'w') as archive:
            archive.writestr('sample.json', json.dumps(payload))
        for path in (json_path, zip_path):
            with self.subTest(path=path):
                importer = JSONImporter.init_from_path(str(path))
                self.assertEqual(importer._structure, payload)


class ExampleMenuRegistrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.providers = ('SV test provider A', 'SV test provider B')
        self.legacy_classes = []
        self.addCleanup(self.cleanup_libraries)
        self.assertTrue(menu._registered)

    def cleanup_libraries(self):
        for provider in self.providers:
            menu.remove_extra_examples(provider)
        for cls in reversed(self.legacy_classes):
            bpy.utils.unregister_class(cls)

    def put(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{}')
        return path

    def register_legacy(self, root):
        cls = menu.make_submenu_classes(root, 'Shared')
        bpy.utils.register_class(cls)
        self.legacy_classes.append(cls)
        return cls

    def test_legacy_registration_both_orders_and_removal(self):
        a, b = self.providers
        self.put('A/Shared/A.json')
        self.put('B/Shared/B.zip')
        root_a, root_b = self.root / 'A', self.root / 'B'
        # Open3D registers its own menu before adding the provider.
        legacy_a = self.register_legacy(root_a)
        menu.add_extra_examples(a, root_a)
        # Architecture adds the provider before registering its own menu.
        menu.add_extra_examples(b, root_b)
        legacy_b = self.register_legacy(root_b)
        key_a = (a, canonical_root(root_a), ('Shared',))
        key_b = (b, canonical_root(root_b), ('Shared',))
        cls_a = menu.submenu_classes[key_a]
        cls_b = menu.submenu_classes[key_b]
        self.assertEqual(len({cls.bl_idname for cls in (cls_a, cls_b, legacy_a, legacy_b)}), 4)
        self.assertIs(bpy.types.Menu.bl_rna_get_subclass_py(cls_a.bl_idname), cls_a)
        self.assertIs(bpy.types.Menu.bl_rna_get_subclass_py(cls_b.bl_idname), cls_b)
        menu.extra_examples.pop(a)  # Existing extensions use this direct API.
        self.assertNotIn(key_a, menu.submenu_classes)
        self.assertIsNone(bpy.types.Menu.bl_rna_get_subclass_py(cls_a.bl_idname))
        self.assertIs(menu.submenu_classes[key_b], cls_b)
        self.assertIs(bpy.types.Menu.bl_rna_get_subclass_py(legacy_a.bl_idname), legacy_a)
        menu.remove_extra_examples(b)
        self.assertNotIn(key_b, menu.submenu_classes)
        self.assertIs(bpy.types.Menu.bl_rna_get_subclass_py(legacy_b.bl_idname), legacy_b)

    def test_refresh_creates_and_removes_submenus_without_restarting(self):
        provider = self.providers[0]
        root = self.root / 'A'
        menu.add_extra_examples(provider, root)  # Root may not exist yet.
        key = (provider, canonical_root(root), ('Nested', 'Deep'))
        self.assertNotIn(key, menu.submenu_classes)
        path = self.put('A/Nested/Deep/example.json')
        # Filesystem changes alone do not modify the cached catalog.
        self.assertNotIn(key, menu.submenu_classes)
        self.assertEqual(menu._catalog.search(provider + ' nested deep example'), [])
        menu.refresh_examples()
        cls = menu.submenu_classes[key]
        self.assertIs(bpy.types.Menu.bl_rna_get_subclass_py(cls.bl_idname), cls)
        self.assertEqual(len(menu._catalog.search(provider + ' nested deep example')), 1)
        menu.refresh_examples()
        self.assertIs(menu.submenu_classes[key], cls)
        path.unlink()
        self.assertIn(key, menu.submenu_classes)
        menu.refresh_examples()
        self.assertNotIn(key, menu.submenu_classes)
        self.assertIsNone(bpy.types.Menu.bl_rna_get_subclass_py(cls.bl_idname))

    def test_direct_mapping_registration_and_removal(self):
        provider = self.providers[0]
        self.put('A/Shared/example.json')
        root = self.root / 'A'
        key = (provider, canonical_root(root), ('Shared',))
        menu.extra_examples[provider] = root
        self.assertIn(key, menu.submenu_classes)
        del menu.extra_examples[provider]
        self.assertNotIn(key, menu.submenu_classes)

    def test_cached_search_does_not_scan_filesystem(self):
        provider = self.providers[0]
        self.put('A/Shared/example.json')
        menu.add_extra_examples(provider, self.root / 'A')
        with patch.object(menu, 'scan_catalog', side_effect=AssertionError('Unexpected scan')):
            self.assertEqual(len(menu._catalog.search(provider + ' example')), 1)


class ExampleMainMenuTests(unittest.TestCase):
    def test_all_libraries_expose_top_level_categories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('core/Geometry/Deep/example.json', 'core/Pulga/example.json',
                         'core/root.json', 'external/Geometry/example.zip',
                         'external/Open3d/Deep/example.json', 'external/root.zip'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}')
            catalog = scan_catalog([('Sverchok', root / 'core'),
                                    ('Open3d', root / 'external')])
            core, external = catalog.roots
            geometry, pulga = catalog.folders[core].children
            external_geometry, open3d = catalog.folders[external].children
            self.assertNotEqual(menu_identifier(geometry), menu_identifier(external_geometry))
            layout = Mock()
            with patch.object(menu, '_catalog', catalog):
                menu._draw_examples_menu(layout)
            self.assertEqual(layout.mock_calls, [
                call.menu(menu_identifier(geometry), text='Geometry', icon='FILE_FOLDER'),
                call.menu(menu_identifier(pulga), text='Pulga', icon='FILE_FOLDER'),
                call.operator('node.tree_importer_silent', text='root.json'),
                call.menu(menu_identifier(external_geometry), text='Geometry', icon='FILE_FOLDER'),
                call.menu(menu_identifier(open3d), text='Open3d', icon='FILE_FOLDER'),
                call.operator('node.tree_importer_silent', text='root.zip'),
                call.separator(),
                call.row(),
                call.row().operator('node.sv_search_examples', icon='VIEWZOOM'),
                call.operator('node.sv_refresh_examples', icon='FILE_REFRESH'),
            ])
            self.assertEqual(layout.row.return_value.operator_context, 'INVOKE_DEFAULT')
            self.assertEqual(menu.SV_OT_RefreshExamples.bl_label, 'Update Examples')

    def test_builtin_only_and_empty_menu(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'Geometry').mkdir()
            (root / 'Geometry' / 'example.json').write_text('{}')
            catalog = scan_catalog([('Sverchok', root)])
            layout = Mock()
            with patch.object(menu, '_catalog', catalog):
                menu._draw_examples_menu(layout)
            layout.menu.assert_called_once_with(
                menu_identifier(catalog.folders[catalog.roots[0]].children[0]),
                text='Geometry', icon='FILE_FOLDER')
            layout.row.return_value.operator.assert_called_once_with(
                'node.sv_search_examples', icon='VIEWZOOM')
            layout.prop.assert_not_called()

            empty = scan_catalog([])
            layout = Mock()
            with patch.object(menu, '_catalog', empty):
                menu._draw_examples_menu(layout)
            layout.menu.assert_not_called()
            layout.label.assert_called_once_with(text='No examples found')
            layout.operator.assert_called_once_with('node.sv_refresh_examples', icon='FILE_REFRESH')
