"""Run an entirely local rehearsal using the bundled synthetic annotations."""
import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("linear", "tiny", "both"), default="both")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    output = args.out or ROOT / "runs" / ("demo-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)

    def cli(*command):
        subprocess.run([sys.executable, "-X", "utf8", "-m", "cardgraph", *map(str, command)], cwd=ROOT, check=True)

    src = output / "source.json"
    cli("ingest", "examples/new-material.txt", "--id", "demo-labels", "--family", "demo-family",
        "--split", "train", "--out", src)
    cli("prompt", src, "--out", output / "teacher-prompt.txt")
    cli("import-draft", src, "examples/teacher-response.json", "--out", output / "draft.json")
    cli("validate", "examples/corpus")
    for backend in (("linear", "tiny") if args.backend == "both" else (args.backend,)):
        model = output / (backend + ".cgm")
        cli("train", "examples/corpus", "--backend", backend, "--out", model)
        cli("predict", model, src, "--out", output / (backend + "-cards.json"))
        for name, hops in (("flat", 0), ("graph", 2)):
            cli("evaluate", model, "examples/corpus", "examples/tasks.json", "--budget", 210,
                "--hops", hops, "--probes", "examples/reader-probes.json", "--out", output / (backend + "-" + name))
    print(output)


if __name__ == "__main__":
    main()
