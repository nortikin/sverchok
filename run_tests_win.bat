:: usage
:: PS C:\Users\you\Desktop\GITHUB\sverchok> .\run_tests_win.bat C:\fullpathto\b281\blender.exe

echo off

:: blender executable path
set arg1=%1 

shift
%arg1% -b --python-exit-code 1 --python-expr "import addon_utils; addon_utils.check('sverchok')[1] or addon_utils.enable('sverchok', default_set=True)" --python utils/testing.py --
