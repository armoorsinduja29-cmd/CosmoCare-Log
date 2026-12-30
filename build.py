"""Build both AWS Lambda deployment archives."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parent
out = root / "dist"
out.mkdir(exist_ok=True)
with TemporaryDirectory() as tmp:
    subprocess.run([sys.executable, "-m", "pip", "install", "--target", tmp,
                    "--platform", "manylinux2014_x86_64", "--python-version", "3.12",
                    "--implementation", "cp", "--abi", "cp312", "--only-binary=:all:",
                    "--no-compile", "-r", str(root / "requirements.txt")], check=True)
    with ZipFile(out / "cosmocare-web35.zip", "w", ZIP_DEFLATED) as web:
        for path in Path(tmp).rglob("*"):
            if path.is_file() and path.relative_to(tmp).parts[0] != "bin":
                web.write(path, path.relative_to(tmp).as_posix())
        for path in [root / "app.py", root / "handler.py", *(root / "static").rglob("*")]:
            if path.is_file():
                web.write(path, path.relative_to(root).as_posix())
with ZipFile(out / "cosmocare-mailer31.zip", "w", ZIP_DEFLATED) as mail:
    mail.write(root / "mailer.py", "mailer.py")
