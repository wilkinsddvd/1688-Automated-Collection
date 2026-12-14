# PyInstaller: pyinstaller collector.spec
from PyInstaller.utils.hooks import collect_submodules
hiddenimports=collect_submodules('selenium')
a=Analysis(['collector_main.py'],pathex=['.'],hiddenimports=hiddenimports)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,a.binaries,a.datas,name='1688-collector',console=True)
