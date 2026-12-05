"""Compile public source and run disposable CPU fixtures."""
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent
DEPLOYMENT = ROOT / "work/deployment-20261105"


def run_python(*args):
    return subprocess.run(
        [sys.executable, "-B", *map(str, args)],
        cwd=ROOT, text=True, capture_output=True, check=True,
    ).stdout


def main():
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    for path in ROOT.rglob("*.py"):
        compile(path.read_bytes(), str(path), "exec")
    for path in ROOT.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8-sig"))
    plan = json.loads(run_python("purge_and_align_encoders.py", "--phase", "plan"))
    dependencies = plan["dependencies"]
    if len(dependencies) != 8 or not all(row["bytes_match"] for row in dependencies.values()):
        raise ValueError("Reviewed resource checksum mismatch")
    for name in (
        "encoders/h3/test_acquisition_cpu.py", "encoders/h3/test_reconstruction_cpu.py",
        "later-encoder-expansion/test_gemma_integration_v2_cpu.py",
        "later-system-orchestration/test_phase2_v4_cpu.py",
    ):
        path = DEPLOYMENT / name
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromModule(module))
        if not result.wasSuccessful():
            return 1
    checks = json.loads(run_python(DEPLOYMENT / "flux2/test_flux2_component_cpu.py"))
    if checks["count"] != 6:
        raise ValueError("Unexpected FLUX.2 fixture count")
    print("Verified source syntax, eight resource pins and six FLUX.2 component checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
