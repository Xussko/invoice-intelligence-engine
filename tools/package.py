"""Build a clean Lambda ZIP for Amazon Linux x86-64 using the locked wheel set."""

import subprocess
import tempfile
import zipfile
from pathlib import Path


def package():
    out = Path("work")
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        req = Path(tmp) / "requirements.txt"
        subprocess.run(
            ["uv", "export", "--locked", "--no-dev", "--no-emit-project", "-o", str(req)],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        libs = Path(tmp) / "lambda"
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--target",
                str(libs),
                "--python-platform",
                "x86_64-manylinux_2_28",
                "--python-version",
                "3.12",
                "--only-binary",
                ":all:",
                "--no-deps",
                "--require-hashes",
                "-r",
                str(req),
            ],
            check=True,
        )
        with zipfile.ZipFile(out / "lambda.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for root in (libs, Path("src")):
                for file in sorted(root.rglob("*")):
                    path = file.relative_to(root)
                    if (
                        file.is_file()
                        and "__pycache__" not in path.parts
                        and path.parts[0] != "bin"
                        and "lab" not in path.parts
                    ):
                        if file.suffix == ".so" and file.read_bytes()[:4] != b"\x7fELF":
                            raise ValueError("Not a Linux wheel")
                        info = zipfile.ZipInfo(path.as_posix())
                        info.compress_type = zipfile.ZIP_DEFLATED
                        info.external_attr = 0o100644 << 16
                        z.writestr(info, file.read_bytes())
        with zipfile.ZipFile(out / "lambda.zip") as z:
            assert z.testzip() is None
            assert sum(i.file_size for i in z.infolist()) < 250 * 1024**2
            assert "invoice_engine/domain/demo-v1.csv" in z.namelist()
            assert any("x86_64-linux" in name for name in z.namelist())
            print("Lambda ZIP bytes", (out / "lambda.zip").stat().st_size)


if __name__ == "__main__":
    package()
