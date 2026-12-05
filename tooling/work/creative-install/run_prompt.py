"""Run one explicit local validation prompt and save its ComfyUI history."""
import argparse
import json
import time
from pathlib import Path
import requests

parser = argparse.ArgumentParser()
parser.add_argument("prompt", type=Path)
parser.add_argument("--timeout", type=int, default=2400)
args = parser.parse_args()
base = "http://127.0.0.1:8188"
graph = json.loads(args.prompt.read_text(encoding="utf-8-sig"))
if "prompt" in graph:
    graph = graph["prompt"]
response = requests.post(base + "/prompt", json={"prompt": graph, "client_id": "spark-install-validation"}, timeout=60)
if response.status_code != 200:
    print(response.text, flush=True)
    response.raise_for_status()
ticket = response.json()
print(json.dumps(ticket), flush=True)
if ticket.get("node_errors"):
    raise RuntimeError(ticket["node_errors"])
prompt_id = ticket["prompt_id"]
deadline = time.monotonic() + args.timeout
while time.monotonic() < deadline:
    history = requests.get(base + "/history/" + prompt_id, timeout=15).json()
    if prompt_id in history:
        result = history[prompt_id]
        path = args.prompt.with_suffix(".result.json")
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": result.get("status"), "outputs": result.get("outputs"), "result_path": str(path)}, ensure_ascii=False), flush=True)
        if result.get("status", {}).get("status_str") != "success":
            raise SystemExit(1)
        break
    time.sleep(3)
else:
    raise TimeoutError(f"Prompt remains queued or running: {prompt_id}")
