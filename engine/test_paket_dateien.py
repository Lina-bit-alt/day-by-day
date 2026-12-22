"""Alle Python-Module, die die Engine lädt, müssen in beiden Bau-Skripten in die App kopiert werden."""
import ast, re
from pathlib import Path
root = Path(__file__).resolve().parent
local = {p.stem for p in root.glob("*.py") if not p.name.startswith("test_")}
need, todo = set(), ["server"]
while todo:
    mod = todo.pop()
    if mod in need or mod not in local: continue
    need.add(mod)
    for node in ast.walk(ast.parse((root / f"{mod}.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import): todo += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module: todo.append(node.module.split(".")[0])
for script in ("Install-Day-by-Day-Mac.command", "Download-Version-bauen.command"):
    text = (root.parent / script).read_text(encoding="utf-8")
    missing = sorted(m for m in need if not re.search(rf"\b{re.escape(m)}\.py\b", text))
    assert not missing, f"{script}: fehlt {missing}"
print("PASS Paket: alle", len(need), "Engine-Module werden in beide App-Bauten kopiert")
