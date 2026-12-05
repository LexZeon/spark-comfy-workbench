from pathlib import Path
import hashlib
import json

HERE = Path(__file__).resolve().parent
state = json.loads((HERE / "workflow_publish_state.json").read_text(encoding="utf-8-sig"))
note = "默认 randomize，每次运行产生新版本；满意后可选 fixed 固定种子。"
for record in state:
    path = Path(record["StagedPath"])
    wf = json.loads(path.read_text(encoding="utf-8"))
    if path.name.startswith(("13-", "14-")):
        for node in wf["nodes"]:
            if node["id"] == 109:
                node["widgets_values"] = [20261023, "randomize"]
                node["title"] = "随机种子（满意后选 fixed 固定）"
            elif node["type"] == "MarkdownNote":
                node["widgets_values"][0] = node["widgets_values"][0].replace(
                    "默认固定种子；可改成 randomize 试听不同版本，满意后再固定。", note)
    else:
        for sub in wf["definitions"]["subgraphs"]:
            for node in sub["nodes"]:
                if node["id"] == 38:
                    node["widgets_values"] = [20261023, "randomize"]
        for node in wf["nodes"]:
            if node["id"] == 39:
                node["widgets_values"][0] = node["widgets_values"][0].replace(
                    "想换一首旋律时更换种子，满意后保留种子。", note)
    content = json.dumps(wf, ensure_ascii=False, indent=2) + "\n"
    path.write_text(content, encoding="utf-8")
    (HERE / (path.stem + ".workflow.json")).write_text(content, encoding="utf-8")
    record["SHA256"] = hashlib.sha256(path.read_bytes()).hexdigest().upper()
(HERE / "workflow_publish_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
print("Updated only UI seed controls to standard randomize; all test API seeds remain fixed20261023.")
