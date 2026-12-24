"""The program that contains an engine: python -m worker.child <engine> <input folder> <output folder>

An engine is a module in worker/engines with validate(input) -> problems, and run(input, output, progress) ->
its name, version, validation, assumptions, warnings, summary and the names of the files it wrote.
"""

import importlib
import json
import sys
from pathlib import Path


def main(engine: str, given: Path, out: Path) -> None:
    module = importlib.import_module(f"worker.engines.{engine}")
    if problems := module.validate(given):
        (out / "problems.json").write_text(json.dumps(problems))
        return

    def progress(share: float) -> None:
        (out / "progress.new").write_text(f"{share:.4f}")
        (out / "progress.new").replace(out / "progress")

    progress(0)
    result = module.run(given, out, progress)
    (out / "result.json").write_text(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
