"""파일로 열 때 쓸 자료 묶음을 만든다. 웹에서는 지역별 JSON을 읽는다."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent
data = {str(path.relative_to(root / "data")): json.loads(path.read_text())
        for path in sorted((root / "data").rglob("*.json"))}
(root / "data-bundle.js").write_text(
    "window.OFFLINE_DATA=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
print(f"자료 {len(data):,}개를 묶었어요.")
