"""做安装包：python packaging/build.py
需要 Pillow 和 Inno Setup 6（winget install JRSoftware.InnoSetup）。成品在 dist/。"""
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT, TMP = ROOT / "dist", ROOT / "build"
PY = "3.13.14"
PY_URL = f"https://www.python.org/ftp/python/{PY}/python-{PY}-embed-amd64.zip"
PY_SHA = "90b4e5b9898b72d744650524bff92377c367f44bd5fbd09e3148656c080ad907"


def art():
    web, ico = ROOT / "app/web", ROOT / "app/kuro.ico"
    chibi = Image.open(web / "kuro-chibi.webp").convert("RGBA")
    if not ico.exists():
        chibi.crop(chibi.getbbox()).resize((256, 256), Image.LANCZOS).save(ico, sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    small = Image.new("RGB", (138, 138), "white")
    c = chibi.resize((138, 138), Image.LANCZOS)
    small.paste(c, (0, 0), c)
    small.save(TMP / "small.bmp")
    full = Image.open(web / "kuro.webp").convert("RGBA").crop((0, 0, 639, 1223)).resize((328, 628), Image.LANCZOS)
    side = Image.new("RGB", (328, 628), "#f3f3f4")
    side.paste(full, (0, 0), full)
    side.save(TMP / "side.bmp")


def runtime():
    z = TMP / PY_URL.rsplit("/", 1)[1]
    if not z.exists():
        urllib.request.urlretrieve(PY_URL, z)
    if hashlib.sha256(z.read_bytes()).hexdigest() != PY_SHA:
        z.unlink()
        sys.exit("Python 下载包的校验值不对，已删除，重新运行一次")
    dst = TMP / "runtime"
    shutil.rmtree(dst, ignore_errors=True)
    with zipfile.ZipFile(z) as f:
        f.extractall(dst)
    next(dst.glob("python*._pth")).write_text(f"python{''.join(PY.split('.')[:2])}.zip\n.\n..\\app\n")


def main():
    TMP.mkdir(exist_ok=True)
    art()
    runtime()
    places = [Path(os.environ[k]) / d for k, d in (("LOCALAPPDATA", "Programs"), ("ProgramFiles(x86)", ""), ("ProgramFiles", "")) if os.environ.get(k)]
    iscc = shutil.which("iscc") or next((p for p in (d / "Inno Setup 6/ISCC.exe" for d in places) if p.exists()), None)
    if not iscc:
        sys.exit("没找到 Inno Setup 6：winget install JRSoftware.InnoSetup")
    subprocess.run([str(iscc), "/Q", str(ROOT / "packaging/kuro.iss")], check=True)
    for p in OUT.glob("*.exe"):
        print(p, f"{p.stat().st_size / 1e6:.1f} MB", hashlib.sha256(p.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
