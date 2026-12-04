# PyInstaller build recipe: one windowed .exe, no console.
#
# Build (from the repository root, inside the venv):
#     pyinstaller HatenaBlogConverter.spec --clean --noconfirm
# Result:
#     dist\HatenaBlogConverter.exe
#
# At run time PyInstaller unpacks the bundle into a temporary folder
# (sys._MEIPASS). converter.py finds the templates next to its own module,
# which is that folder, so the templates are added as data under "templates".

a = Analysis(
    ["main.py"],
    datas=[("templates/template.html", "templates"),  # every page
           ("templates/list.html", "templates")],  # Batch Mode list
    # main.py imports gui inside a function (so the DPI setting comes first);
    # listing it here makes sure it is bundled.
    hiddenimports=["gui"],
    # Development-only packages that must not end up in the .exe.
    excludes=["pytest", "_pytest", "tests"],
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="HatenaBlogConverter",
    console=False,  # windowed app: no black console window
    upx=False,  # UPX-compressed exes are more often flagged by antivirus software
)
