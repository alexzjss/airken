# Receita do PyInstaller: ``pyinstaller tools/windows/airken.spec`` cria dist/airken.
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

SOURCE = "../../src/airken"
datas = [
    (f"{SOURCE}/capture/web", "airken/capture/web"),
    (f"{SOURCE}/ui/arrow.svg", "airken/ui"),
    # Este roda com o Python do Flyboard, então vai como arquivo comum
    (f"{SOURCE}/voice/bridge.py", "airken/voice"),
]
binaries, hidden = [], []
found = collect_all("mediapipe")
datas, binaries, hidden = datas + found[0], binaries + found[1], hidden + found[2]
if sys.platform == "win32":
    hidden += collect_submodules("winrt") + collect_submodules("comtypes")
hidden += collect_submodules("aiortc") + collect_submodules("airken")

a = Analysis(
    ["start.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "IPython", "jax", "torch", "tensorflow"],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    exclude_binaries=True,
    name="airken",
    console=False,
    icon="airken.ico" if sys.platform == "win32" else None,
)
COLLECT(exe, a.binaries, a.datas, name="airken")
