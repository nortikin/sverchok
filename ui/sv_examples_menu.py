# This file is part of project Sverchok. It's copyrighted by the contributors
# recorded in the version control history of the file, available from
# its original location https://github.com/nortikin/sverchok/commit/master
#
# SPDX-License-Identifier: GPL3
# License-Filename: LICENSE

from collections.abc import MutableMapping
from os.path import basename
from zipfile import BadZipFile
from pathlib import Path

import bpy
from bpy.types import Operator

import sverchok
from sverchok.ui.utils import datafiles
from sverchok.utils.sv_json_import import JSONImporter
from sverchok.ui.sv_3d_panel import preview_collections
from sverchok.utils.sv_examples_catalog import (
    Catalog, canonical_root, menu_identifier, scan_catalog,
)



def node_examples_pulldown(self, context):
    if context.space_data.tree_type == 'SverchCustomTreeType':
        layout = self.layout
        row = layout.row(align=True)
        row.scale_x = 1.3
        #row.alert = True
        row.menu("SV_MT_layouts_examples", icon="RNA")


def node_settings_pulldown(self, context):
    if context.space_data.tree_type == 'SverchCustomTreeType':
        plugin_icons = preview_collections['sverchok_logo']
        layout = self.layout
        row = layout.row(align=True)
        row.scale_x = 1.3
        row.operator(
                "preferences.addon_show", icon="SETTINGS" #, text="Settings"
            ).module = __package__.split('.')[0]
        row.operator("switcher.console", icon="CONSOLE", text="")
        if bpy.context.preferences.inputs.use_rotate_around_active==True:
            row.operator("sv.orbit_around_selection", icon="PROP_CON",text="",)
        else:
            row.operator("sv.orbit_around_selection", icon="SNAP_NORMAL", text="")
        row.template_icon(icon_value=plugin_icons['sverchock_icon_b.png'].icon_id)
        row.menu("SV_MT_layouts_Splash", text='👈☝ ( ͡° ͜ʖ ͡°)') #, icon_value=plugin_icons['sverchock_icon_b.png'].icon_id)
        

class SV_MT_LayoutsSplash(bpy.types.Menu):
    """Node tree examples"""
    bl_idname = 'SV_MT_layouts_Splash'
    bl_space_type = 'NODE_EDITOR'
    bl_label = ""
    bl_description = "Quick help can be downloaded from github repo and used inside node tree as popup splash screen"

    @classmethod
    def poll(cls, context):
        try:
            return context.space_data.node_tree.bl_idname == 'SverchCustomTreeType'
        except Exception as err:
            return False


    def draw(self, context):
        if bpy.app.version <= (3,6,18): return
        layout = self.layout
        col = layout.column(align=True)
        col.operator('sv.download_splash_images', text='Download helps', icon='URL')
        for path, category_name in sv_helps_categories_names():
            op = col.operator('sv.splash_screen_simple', text=category_name, icon='HIDE_OFF')
            op.group = category_name

class SW_OT_Console(Operator):
    """Show/hide console"""
    bl_label = "Open Blender system console"
    bl_idname = "switcher.console"
    def execute(self, context):
        bpy.ops.wm.console_toggle()
        return {'FINISHED'}

class SW_OT_Orbit_Around_Selection(Operator):
    '''Orbit Around Selection [On/Off]'''
    bl_label = "Edit->Preferences->Navigation->Orbit Around Selection"
    bl_idname = "sv.orbit_around_selection"
    @classmethod
    def poll(self, context):
        # Activate always
        res = True
        return res

    def execute(self, context):
        bpy.context.preferences.inputs.use_rotate_around_active = not(bpy.context.preferences.inputs.use_rotate_around_active)
        if bpy.context.preferences.inputs.use_rotate_around_active:
            bpy.context.preferences.inputs.use_mouse_depth_navigate = bpy.context.preferences.inputs.use_rotate_around_active
        return {'FINISHED'}

class ExampleLibraries(MutableMapping):
    """Legacy mapping API with synchronous updates on provider changes.

    Old add-ons use extra_examples.pop() during unregister. Treat this like
    remove_extra_examples(), without polling the filesystem in the background.
    """
    def __init__(self):
        self._paths = {}

    def __getitem__(self, provider):
        return self._paths[provider]

    def __setitem__(self, provider, path):
        self._paths[provider] = Path(path)
        refresh_examples()

    def __delitem__(self, provider):
        del self._paths[provider]
        refresh_examples()

    def __iter__(self):
        return iter(self._paths)

    def __len__(self):
        return len(self._paths)

    def copy(self):
        return self._paths.copy()


# Existing extensions retain their own legacy submenu classes.
extra_examples = ExampleLibraries()
submenu_classes = {}  # Only classes owned by Sverchok, keyed by catalog key.
_catalog = Catalog((), {}, ())
_registered = False


def _libraries():
    yield 'Sverchok', Path(sverchok.__file__).parent / 'json_examples'
    yield from sorted(extra_examples.items(), key=lambda item: str(item[0]).casefold())


def _draw_example(layout, example, text=None):
    op = layout.operator('node.tree_importer_silent',
                         text=text or example.label)
    op.filepath = example.filepath


def _draw_folder(layout, key):
    folder = _catalog.folders.get(key)
    if folder is None:
        layout.label(text="Example folder no longer available")
        return
    for child in folder.children:
        layout.menu(menu_identifier(child), text=_catalog.folders[child].label, icon='FILE_FOLDER')
    for example in folder.examples:
        _draw_example(layout, example)


def _make_catalog_menu(key):
    def draw(self, context):
        _draw_folder(self.layout, key)

    class_name = menu_identifier(key)
    provider, _, relative = key
    return type(class_name, (bpy.types.Menu,), {
        'bl_label': relative[-1] if relative else provider,
        'bl_idname': class_name,
        'draw': draw,
    })


def refresh_examples():
    """Rescan and reconcile only changed menu classes, outside UI drawing.

    Call from Blender's main thread during registration, library changes or
    an explicit user refresh. Normal drawing and searching use the index.
    """
    global _catalog
    if not _registered:
        return
    new_catalog = scan_catalog(_libraries())
    if new_catalog == _catalog:
        return
    new_keys = new_catalog.folders.keys()
    added = []
    try:
        for key in new_keys - submenu_classes.keys():
            cls = _make_catalog_menu(key)
            bpy.utils.register_class(cls)
            submenu_classes[key] = cls
            added.append(key)
    except Exception:
        for key in reversed(added):
            bpy.utils.unregister_class(submenu_classes.pop(key))
        raise

    for key in submenu_classes.keys() - new_keys:
        bpy.utils.unregister_class(submenu_classes.pop(key))
    _catalog = new_catalog


def add_extra_examples(provider, path):
    """Register or replace an example library; retains the legacy API."""
    extra_examples[provider] = path


def remove_extra_examples(provider):
    """Unregister a provider without touching other libraries."""
    extra_examples.pop(provider, None)


def example_categories_names():
    """Legacy iterator of immediate categories, for older add-ons."""
    for _, path in _libraries():
        path = Path(path)
        try:
            categories = sorted(path.iterdir(), key=lambda p: p.name.casefold())
            for category in categories:
                if category.is_dir():
                    yield path, category.name
        except OSError:
            continue


def make_submenu_classes(path, category_name):
    """Legacy factory: the calling add-on still owns class registration.

    Managed menus use a different namespace, so an existing add-on may
    register its own class before OR after add_extra_examples().
    """
    root = canonical_root(path)
    relative = Path(category_name).parts
    class_name = menu_identifier((root, relative), legacy=True)

    def draw(self, context):
        for key in _catalog.folders:
            if key[1:] == (root, relative):
                _draw_folder(self.layout, key)
                return
        # The old factory may also be used without registering a library.
        self.path_menu(searchpaths=[str(Path(root).joinpath(*relative))],
                       operator='node.tree_importer_silent',
                       filter_ext=lambda ext: ext.lower() in {'.json', '.zip'})

    return type(class_name, (bpy.types.Menu,), {
        'bl_label': category_name,
        'bl_idname': class_name,
        'draw': draw,
    })


def _in_sverchok_editor(context):
    return getattr(getattr(context, 'space_data', None), 'tree_type', None) == 'SverchCustomTreeType'


class SV_MT_LayoutsExamples(bpy.types.Menu):
    """Node tree examples"""
    bl_idname = 'SV_MT_layouts_examples'
    bl_space_type = 'NODE_EDITOR'
    bl_label = "E X A M P L E S"
    bl_description = "List of Sverchok Examples"

    @classmethod
    def poll(cls, context):
        return _in_sverchok_editor(context)

    def draw(self, context):
        layout = self.layout
        row = layout.row()
        row.operator_context = 'INVOKE_DEFAULT'
        row.operator('node.sv_search_examples', icon='VIEWZOOM')
        layout.operator('node.sv_refresh_examples', icon='FILE_REFRESH')
        row = layout.row(align=True)
        row.prop(context.window_manager, 'sv_examples_search_string', icon='VIEWZOOM', text="")
        if context.window_manager.sv_examples_search_string:
            row.operator('wm.sv_examples_clear_search', text="", icon='X')
        layout.separator()

        query = context.window_manager.sv_examples_search_string.strip()
        if query:
            examples = _catalog.search(query)
            if not examples:
                layout.label(text="No examples found")
            previous = None
            for example in examples:
                key = (example.provider, example.root)
                if key != previous:
                    layout.label(text=example.provider)
                    previous = key
                _draw_example(layout, example, ' / '.join(example.relative))
        else:
            for key in _catalog.roots:
                layout.menu(menu_identifier(key), text=_catalog.folders[key].label,
                            icon='FILE_FOLDER')
            if not _catalog.roots:
                layout.label(text="No examples found")


# Blender's dynamic enum requires Python to keep references to its strings.
# Use a snapshot for the duration of a search, independent of catalog changes.
_search_items = []
_search_paths = {}


def _example_search_items(self, context):
    return _search_items


class SV_OT_SearchExamples(bpy.types.Operator):
    """Find an example by provider, folder or filename and import it"""
    bl_idname = 'node.sv_search_examples'
    bl_label = "Search Examples"
    bl_property = 'example'

    example: bpy.props.EnumProperty(items=_example_search_items, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _in_sverchok_editor(context)

    def invoke(self, context, event):
        global _search_items, _search_paths
        _search_paths = {}
        _search_items = []
        for number, item in enumerate(_catalog.examples):
            identifier = menu_identifier((item.provider, item.root, item.relative))
            _search_paths[identifier] = item
            _search_items.append((identifier, item.search_label, item.filepath, number))
        if not _search_items:
            self.report({'INFO'}, "No examples found")
            return {'CANCELLED'}
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        item = _search_paths.get(self.example)
        # Check the current index; the importer checks the selected file on disk.
        if item is None or item not in _catalog.examples:
            self.report({'WARNING'}, "Example is no longer available")
            return {'CANCELLED'}
        return bpy.ops.node.tree_importer_silent(filepath=item.filepath)


class SV_OT_RefreshExamples(bpy.types.Operator):
    """Refresh registered example libraries from disk now"""
    bl_idname = 'node.sv_refresh_examples'
    bl_label = "Refresh Examples"

    @classmethod
    def poll(cls, context):
        return _in_sverchok_editor(context)

    def execute(self, context):
        refresh_examples()
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


def sv_helps_categories_names():
    splash_path = Path(datafiles) / 'splash_images'
    names = []
    for category_path in splash_path.iterdir():
        if category_path.is_dir():
            names.append((splash_path, category_path.name))
    for name in names:
        yield name

class SvNodeTreeImporterSilent(bpy.types.Operator):
    """Importing template tree"""
    bl_idname = "node.tree_importer_silent"
    bl_label = "sv NodeTree Import Silent"

    filepath: bpy.props.StringProperty(  # path to template file got from path_menu
        name="File Path",
        description="File path used to import from",
        default="", subtype='FILE_PATH')

    def execute(self, context):
        # A file may disappear after a menu was opened.
        try:
            if not Path(self.filepath).is_file():
                self.report({'WARNING'}, "Example file is no longer available")
                return {'CANCELLED'}
            importer = JSONImporter.init_from_path(self.filepath)
            if importer is None or importer._structure is None:
                self.report({'WARNING'}, "Not a valid JSON or ZIP example")
                return {'CANCELLED'}
        except (OSError, ValueError, BadZipFile) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}

        # if triggered from a non-initialized tree, we first make a tree
        tree = context.space_data.node_tree
        if tree is None:
            tree = bpy.data.node_groups.new(basename(self.filepath), 'SverchCustomTreeType')
            context.space_data.node_tree = tree  # pass this tree to the active node view

        # if user is editing a subgroup, target the currently edited tree
        # so the example is inserted into the subgroup, not the root tree
        if len(context.space_data.path) > 1:
            tree = context.space_data.path[-1].node_tree

        # Deselect everything, so as a result only imported nodes will be selected
        bpy.ops.node.select_all(action='DESELECT')
        importer.import_into_tree(tree)
        return {'FINISHED'}


# Operators for search functionality
class SV_OT_ToggleExamplesSearch(bpy.types.Operator):
    """Toggle between search and categories view"""
    bl_idname = "wm.sv_examples_toggle_search"
    bl_label = "Toggle Examples Search"

    def execute(self, context):
        wm = context.window_manager
        wm.sv_examples_show_search = not wm.sv_examples_show_search
        if not wm.sv_examples_show_search:
            wm.sv_examples_search_string = ""  # Clear search when switching to categories
        return {'FINISHED'}


class SV_OT_ClearExamplesSearch(bpy.types.Operator):
    """Clear search string"""
    bl_idname = "wm.sv_examples_clear_search"
    bl_label = "Clear Examples Search"

    def execute(self, context):
        context.window_manager.sv_examples_search_string = ""
        return {'FINISHED'}

classes = [
    SW_OT_Orbit_Around_Selection,
    SW_OT_Console,
    SV_MT_LayoutsExamples,
    SV_MT_LayoutsSplash,
    SvNodeTreeImporterSilent,
    SV_OT_ToggleExamplesSearch,
    SV_OT_ClearExamplesSearch,
    SV_OT_SearchExamples,
    SV_OT_RefreshExamples,
]



def register():
    global _registered
    bpy.types.WindowManager.sv_examples_search_string = bpy.props.StringProperty(
        name="Search Examples",
        description="Search through Sverchok examples",
        default=""
    )
    bpy.types.WindowManager.sv_examples_show_search = bpy.props.BoolProperty(
        name="Show Search",
        description="Show search field instead of categories",
        default=False
    )
    for cls in classes:
        bpy.utils.register_class(cls)
    _registered = True
    refresh_examples()
    bpy.types.NODE_HT_header.append(node_examples_pulldown)
    bpy.types.NODE_HT_header.append(node_settings_pulldown)


def unregister():
    global _registered, _catalog
    _registered = False
    bpy.types.NODE_HT_header.remove(node_settings_pulldown)
    bpy.types.NODE_HT_header.remove(node_examples_pulldown)
    for cls in reversed(list(submenu_classes.values())):
        bpy.utils.unregister_class(cls)
    submenu_classes.clear()
    _catalog = Catalog((), {}, ())
    _search_items.clear()
    _search_paths.clear()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.WindowManager.sv_examples_search_string
    del bpy.types.WindowManager.sv_examples_show_search
