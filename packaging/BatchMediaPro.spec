# PyInstaller 打包設定：Windows / macOS / Linux 各自喺自己平台執行
# 先跑 packaging/fetch_codecs.py 下載 FFmpeg 入 bundled-tools，
# 引擎會打包入 App，用戶零安裝。
import sys
from pathlib import Path
ROOT = Path(SPECPATH).parent
datas = [('../README.md', '.'), ('../用戶手冊.md', '.'),
         ('../LICENSE_EULA.md', '.'), ('../PRIVACY.md', '.'),
         ('../assets/icon.png', 'assets')]
bundled = ROOT / 'packaging' / 'bundled-tools'
if bundled.exists():
    datas.append((str(bundled), 'tools'))
a = Analysis(['../batch_media.py'], pathex=[], binaries=[], datas=datas,
             hiddenimports=[], hookspath=[], runtime_hooks=[],
             excludes=['pandas', 'matplotlib', 'scipy', 'numpy'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='BatchMediaPro',
          debug=False, strip=False, upx=False, console=False,
          icon=('../assets/icon.ico' if sys.platform == 'win32' else None))
if sys.platform == 'darwin':
    app = BUNDLE(exe, name='BatchMediaPro.app', icon=None,
                 bundle_identifier='hk.batchmedia.pro',
                 info_plist={'CFBundleName': 'BatchMediaPro',
                             'CFBundleShortVersionString': '1.0.0',
                             'NSHighResolutionCapable': True})
