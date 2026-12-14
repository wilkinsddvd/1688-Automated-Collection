from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = collect_all('selenium')
a = Analysis(['collector_main.py'], pathex=['.'], datas=datas, binaries=binaries, hiddenimports=hiddenimports)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name='1688-collector', console=True)
