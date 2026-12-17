:: usage
:: PS C:\Users\you\Desktop\GITHUB\sverchok> .\run_tests_win.bat C:\fullpathto\b281\blender.exe

echo off

:: blender executable path
set arg1=%1 

shift
%arg1% -b --python-expr "import addon_utils; addon_utils.enable('sverchok', default_set=True)" --python utils/testing.py --python-exit-code 1 --
