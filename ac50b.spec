# PyInstaller spec: two executables sharing one analysis.
#   ac50b.exe         console window (logs, Ctrl+C)
#   ac50b-silent.exe  no console window (close with the panel's button)
# Build: pyinstaller --noconfirm ac50b.spec   (on Windows this produces .exe files)

block_cipher = None

a = Analysis(
    ["launcher.py"],
    pathex=["."],
    binaries=[],
    datas=[("ac50b/web", "ac50b/web")],
    hiddenimports=[],
    excludes=["tkinter", "test", "unittest"],
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe_console = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name="ac50b",
    console=True,
    upx=False,
)

exe_silent = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name="ac50b-silent",
    console=False,
    upx=False,
)
