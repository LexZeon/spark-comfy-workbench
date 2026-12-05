"""Apply the reviewed two-file copy plan while the local backend is stopped.

Uses the unified backend's full preflight, journal, backups and rollback. This
helper does not start/stop services or submit generation. Re-running after a
completed transaction is refused instead of replacing the preserved originals.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT.parents[1] / "purge_and_align_encoders.py"
EXPECTED_CORE = "12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd"
SPARK = Path.home() / "AppData/Local/Programs/SparkAI"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args()
    if hashlib.sha256(CORE.read_bytes()).hexdigest() != EXPECTED_CORE:
        raise RuntimeError("Reviewed unified backend changed")
    journal = ROOT / "finalization/actual-copy-swaps.jsonl"
    if journal.exists():
        raise RuntimeError("A transaction journal already exists; inspect/recover instead of replaying")
    data = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    entries = data.get("entries", []) if isinstance(data, dict) else data
    names = {Path(e["target"]).name for e in entries}
    if len(entries) != 2 or names != {"mistral_3_small_flux2_bf16.safetensors", "qwen3vl_32b_minimax_h3_bf16.safetensors"}:
        raise RuntimeError("Exactly the two reviewed canonical aliases are required")
    if any(e.get("mode") != "copy" for e in entries):
        raise RuntimeError("This authorized transaction requires copy mode")
    spec = importlib.util.spec_from_file_location("reviewed_alignment_backend", CORE)
    backend = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backend)
    roots = [SPARK / "ComfyUI", SPARK / "encoder-pool", ROOT / "encoders/h3/native-h3-tokenizer"]
    print(json.dumps({"phase": "full_preflight_then_atomic_copies", "entries": 2, "core_sha256": EXPECTED_CORE}, ensure_ascii=False), flush=True)
    records = backend.apply_plan(entries, roots, journal, quiescent=True, urls=("http://127.0.0.1:8188",))
    backend.atomic_json(ROOT / "finalization/actual-copy-swap-records.json", records)
    mistral = next(r for r in records if r["family"] == "mistral3_small")
    original = {"path": mistral["backup"], "size": 35584897447,
                "sha256": "7d79902f60b1aeb3a6de2cfad02f4367b5e300a1387de3d03ac717cfa3df117c",
                "swap_record_id": mistral["record_id"], "journal": str(journal)}
    curated = {"mistral3_small": {"path": mistral["target"], "size": Path(mistral["target"]).stat().st_size,
               "sha256": mistral["source_sha256"], "declared_variant": "abliterated", "original_baseline": original}}
    backend.atomic_json(ROOT / "finalization/curated-active-encoder-manifest.json", curated)
    state = {"status": "copied_verified_pending_fresh_runtime", "created_utc": datetime.now(timezone.utc).isoformat(),
             "journal": str(journal), "actual_swaps": records, "generation_passed": False,
             "declared_variant_scope": "source-author declaration; not independent neutralization proof"}
    backend.persist_task_state(ROOT / "LTX-validation-state.json", "encoder_alignment", state)
    print(json.dumps({"status": state["status"], "actual_swaps": len(records), "journal": str(journal)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"status": "copy_transaction_failed", "error_type": type(error).__name__, "error": str(error)}, ensure_ascii=False), flush=True)
        sys.exit(1)
