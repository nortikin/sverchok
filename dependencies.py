# This file is part of project Sverchok. It's copyrighted by the contributors
# recorded in the version control history of the file, available from
# its original location https://github.com/nortikin/sverchok/commit/master
#
# SPDX-License-Identifier: GPL3
# License-Filename: LICENSE

"""
This module contains some general code to support external dependencies in
Sverchok, and declarations of specific dependencies.

In most cases, one imports required dependency modules from this module.
If the corresponding library is not installed, this will import None value
instead of actual module, so that one can execute another version of code:

    from sverchok.dependencies import scipy

    if scipy is None:
        print("SciPy is not available, will try to do without it")
    else:
        from scipy.optimize import minimize_scalar
        ...

todo: Create dependencies.txt file and import modules from there
"""
import bpy
import logging

import sverchok.settings as settings


logger = logging.getLogger('sverchok')


class SvDependency():
    """
    Definition of external dependency package.
    """
    def __init__(self, package, url, module=None):
        """
        Args:
            package: name of package
            url: home URL of the package
            module: main package module object
        """
        self.package = package
        self.module = module
        self.url = url
        self.pip_installable = False

    @property
    def message(self):
        return f"{self.package} package is {'' if self.module else 'not '}available"


"""
Dictionary with Sverchok dependencies
"""
sv_dependencies = dict()

def get_icon(package):
    """
    Return name of icon to be displayed in preferences dialog, depending on
    whether the dependency is available or not.
    """
    if package is None:
        return 'CANCEL'
    else:
        return 'CHECKMARK'

def draw_message(box, package, dependencies=None):
    """
    Draw standard set of UI elements about dependency in preferences dialog:

    * message about whether the dependency is installed
    * visit package website
    * install or upgrade with PIP, if possible
    """
    if dependencies is None:
        dependencies = sv_dependencies

    dependency = dependencies[package]
    col = box.column(align=True)
    col.label(text=dependency.message, icon=get_icon(dependency.module))
    row = col.row(align=True)
    row.operator('wm.url_open', text="Visit package website").url = dependency.url
    if dependency.module is None and dependency.pip_installable and pip is not None:
        row.operator('node.sv_ex_pip_install', text="Install with PIP").package = dependency.package
    elif dependency.pip_installable and pip is not None:
        op = row.operator('node.sv_ex_pip_install', text="Upgrade with PIP").package = dependency.package
    return row

pip_d = sv_dependencies["pip"] = SvDependency("pip", "https://pypi.org/project/pip/")
try:
    import pip
    pip_d.module = pip
except ImportError:
    print(pip_d.message)
    pip = None

if pip is None:
    try:
        import ensurepip
    except ImportError:
        ensurepip = None
        # print("Ensurepip module is not available, user will not be able to install PIP automatically")
else:
    ensurepip = None
    # print("PIP is already installed, no need to call ensurepip")

scipy_d = sv_dependencies["scipy"] = SvDependency("scipy", "https://www.scipy.org/")
scipy_d.pip_installable = True
try:
    import scipy
    scipy_d.module = scipy
except ImportError:
    scipy = None

geomdl_d = sv_dependencies["geomdl"] = SvDependency("geomdl", "https://github.com/orbingol/NURBS-Python/tree/master/geomdl")
geomdl_d.pip_installable = True
try:
    import geomdl
    geomdl_d.module = geomdl
except ImportError:
    geomdl = None

skimage_d = sv_dependencies["skimage"] = SvDependency("scikit-image", "https://scikit-image.org/")
skimage_d.pip_installable = True
try:
    import skimage
    skimage_d.module = skimage
except ImportError:
    skimage = None

mcubes_d = sv_dependencies["mcubes"] = SvDependency("PyMCubes", "https://github.com/pmneila/PyMCubes")
mcubes_d.pip_installable = True
try:
    import mcubes
    mcubes_d.module = mcubes
except ImportError:
    mcubes = None

circlify_d = sv_dependencies["circlify"] = SvDependency("circlify", "https://github.com/elmotec/circlify")
circlify_d.pip_installable = True
try:
    import circlify
    circlify_d.module = circlify
except ImportError:
    circlify = None

shapely_d = sv_dependencies["shapely"] = SvDependency("shapely", "https://shapely.readthedocs.io/")
shapely_d.pip_installable = True
try:
    import shapely
    shapely_d.module = shapely
except ImportError:
    shapely = None

freecad_d = sv_dependencies["freecad"] = SvDependency("FreeCAD", "https://www.freecadweb.org/")
try:
    import FreeCAD
    freecad_d.module = FreeCAD
except ImportError:
    FreeCAD = None

cython_d = sv_dependencies["cython"] = SvDependency("Cython", "https://cython.org/")
cython_d.pip_installable = True
try:
    import Cython
    cython_d.module = Cython
except ImportError:
    Cython = None

numba_d = sv_dependencies["numba"] = SvDependency("Numba", "https://numba.pydata.org/")
numba_d.pip_installable = True
try:
    import numba
    numba_d.module = numba
except ImportError:
    numba = None

pyOpenSubdiv_d = sv_dependencies["pyOpenSubdiv"] = SvDependency("pyOpenSubdiv","https://github.com/GeneralPancakeMSTR/pyOpenSubdivision")
pyOpenSubdiv_d.pip_installable = True
try:
    import pyOpenSubdiv
    pyOpenSubdiv_d.module = pyOpenSubdiv
except ImportError:
    pyOpenSubdiv = None 

numexpr_d = sv_dependencies["numexpr"] = SvDependency("numexpr","https://github.com/pydata/numexpr")
numexpr_d.pip_installable = True
try:
    import numexpr
    numexpr_d.module = numexpr
except ImportError:
    numexpr = None 

ezdxf_d = sv_dependencies["ezdxf"] = SvDependency("ezdxf","https://github.com/mozman/ezdxf")
ezdxf_d.pip_installable = True
try:
    import ezdxf
    ezdxf_d.module = ezdxf
except ImportError:
    ezdxf = None 

pyacvd_d = sv_dependencies["pyacvd"] = SvDependency("pyacvd","https://github.com/pyvista/pyacvd")
pyacvd_d.pip_installable = True
try:
    import pyacvd
    pyacvd_d.module = pyacvd
except ImportError:
    pyacvd = None 

pyQuadriFlow_d = sv_dependencies["pyQuadriFlow"] = SvDependency("pyQuadriFlow","https://github.com/satabol/pyQuadriFlow")
pyQuadriFlow_d.pip_installable = True
try:
    import pyQuadriFlow
    pyQuadriFlow_d.module = pyQuadriFlow
except ImportError:
    pyQuadriFlow = None 

pySVCGAL_d = sv_dependencies["pySVCGAL"] = SvDependency("pySVCGAL","https://github.com/satabol/pySVCGAL")
pySVCGAL_d.pip_installable = True
try:
    import pySVCGAL
    pySVCGAL_d.module = pySVCGAL
except ImportError:
    pySVCGAL = None 

spyrrow_d = sv_dependencies["spyrrow"] = SvDependency("Spyrrow","https://github.com/PaulDL-RS/spyrrow")
spyrrow_d.pip_installable = True
try:
    import spyrrow
    spyrrow_d.module = spyrrow
except ImportError:
    spyrrow = None 

pyexcel_d = sv_dependencies["pyexcel"] = SvDependency("pyexcel", "https://docs.pyexcel.org/")
pyexcel_d.pip_installable = True
try:
    import pyexcel
    pyexcel_d.module = pyexcel
except ImportError:
    pyexcel = None

pyexcel_xlsx_d = sv_dependencies["pyexcel_xlsx"] = SvDependency("pyexcel-xlsx", "https://github.com/pyexcel/pyexcel-xlsx")
pyexcel_xlsx_d.pip_installable = True
try:
    import pyexcel_xlsx
    pyexcel_xlsx_d.module = pyexcel_xlsx
except ImportError:
    pyexcel_xlsx = None

manifold3d_d = sv_dependencies["manifold3d"] = SvDependency("manifold3d", "https://github.com/elalish/manifold")
manifold3d_d.pip_installable = True
try:
    import manifold3d
    manifold3d_d.module = manifold3d
except ImportError:
    manifold3d = None

more_itertools_d = sv_dependencies["more_itertools"] = SvDependency("more-itertools", "https://more-itertools.readthedocs.io/")
more_itertools_d.pip_installable = True
try:
    import more_itertools
    more_itertools_d.module = more_itertools
except ImportError:
    more_itertools = None

settings.pip = pip
settings.sv_dependencies = sv_dependencies
settings.ensurepip = ensurepip
settings.draw_message = draw_message
settings.get_icon = get_icon

class DI_OT_install_or_update_dependencies_operator(bpy.types.Operator):
    bl_idname = "sverchok.install_or_update_dependencies_operator"
    bl_label = "Install or update Sverchok Dependencies operator"
    bl_description = "Install or update installable dependencies. Not all dependencies are installable. Restart Blender after update or install dependencies.\nATTENTION: UPDATE PIP FIRST and restart Blender"

    #items: bpy.props.CollectionProperty(type=DependencyItemName)
    serialized_items: bpy.props.StringProperty()

    def execute(self, context):
        items = self.serialized_items.split(';')
        print(items)
        for item in items:
            try:
                if item in sv_dependencies:
                    dependency = sv_dependencies[item]
                    print(dependency,dependency.module)
                else:
                    sv_dependencies[item] = SvDependency(item,"None")
                    sv_dependencies[item].pip_installable = True
                    sv_dependencies[item].module = None
                    dependency = sv_dependencies[item]
                    print(sv_dependencies[item],sv_dependencies[item].pip_installable,sv_dependencies[item].module, pip)
                if dependency.module is None and dependency.pip_installable and pip is not None: # and item != 'pyOpenSubdiv':
                    print(f"===>> Install Dependency: {item}")
                    res = bpy.ops.node.sv_ex_pip_install(package = dependency.package)
                    #res = bpy.ops.node.sv_ex_pip_install('INVOKE_DEFAULT', package = dependency.package)
                elif dependency.pip_installable and pip is not None:
                    print(f"===>> Install Dependency: {item}")
                    res = bpy.ops.node.sv_ex_pip_install(package = dependency.package)
                    #res = bpy.ops.node.sv_ex_pip_install('INVOKE_DEFAULT', package = dependency.package)
                else:
                    print(f"===>> Skip Install Dependency: {item}")
                    continue
                print(f"{item} installed with result: {res}")
            except Exception as _ex:
                pass
        self.report({'INFO'}, "Please restart Blender to see effect of upgrade dependencies.")
        return {'FINISHED'}
    
def register():
    good_names = [d.package for d in sv_dependencies.values()
                  if d.module is not None and d.package is not None]
    if good_names:
        logger.info("Dependencies available: %s.", ", ".join(good_names))
    else:
        logger.info("No dependencies are available.")
    bpy.utils.register_class(DI_OT_install_or_update_dependencies_operator)

def unregister():
    bpy.utils.unregister_class(DI_OT_install_or_update_dependencies_operator)
