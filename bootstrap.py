"""Set up the private Python environment for the card graph experiments."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linear-only", action="store_true", help="skip the optional CPU PyTorch backend")
    args = parser.parse_args()
    if sys.version_info[:2] not in {(3, 10), (3, 11), (3, 12), (3, 13)}:
        parser.error("Use Python 3.10–3.13 for the pinned wheels.")
    env = ROOT / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(env)
    if not (env / "pyvenv.cfg").is_file():
        raise SystemExit("Expected the local .venv to be a Python virtual environment")
    def run(*command):
        subprocess.run([str(python), *command], cwd=ROOT, check=True)

    run("-m", "pip", "--disable-pip-version-check", "install", "tiktoken==0.12.0")
    if not args.linear_only:
        run("-m", "pip", "--disable-pip-version-check", "install", "numpy==2.2.6")
        run("-m", "pip", "--disable-pip-version-check", "install", "--index-url",
            "https://download.pytorch.org/whl/cpu", "torch==2.8.0")
    run("-c", "from cardgraph.metrics import get_encoding; get_encoding()")
    (ROOT / "private" / "corpus").mkdir(parents=True, exist_ok=True)
    (ROOT / "runs").mkdir(exist_ok=True)
    print(f"Ready: {python}")


if __name__ == "__main__":
    main()
