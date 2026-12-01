# PyInstaller spec: two executables sharing one analysis.
#   bluetti-monitor.exe         console window (logs, Ctrl+C)
#   bluetti-monitor-silent.exe  no console window (close with the panel's button)
# Build: pyinstaller --noconfirm bluetti-monitor.spec   (on Windows this produces .exe files)

block_cipher = None

a = Analysis(
    ["launcher.py"],
    pathex=["."],
    binaries=[],
    datas=[("bluetti_monitor/web", "bluetti_monitor/web")],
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
    name="bluetti-monitor",
    console=True,
    upx=False,
)

exe_silent = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name="bluetti-monitor-silent",
    console=False,
    upx=False,
)
