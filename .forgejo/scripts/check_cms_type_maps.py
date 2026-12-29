#!/usr/bin/env python3
"""Prueft, dass alle Kopien der cms_type -> content_type-Zuordnung dieselben Werte haben (Issue #324).

Die Zuordnung steht bewusst mehrfach im Repo (die Agenten sind getrennte Docker-Build-Kontexte ohne
gemeinsames Paket). Jede Kopie darf Typen auslassen, die sie nicht braucht, aber ein Typ, der in
mehreren Kopien vorkommt, muss ueberall auf denselben content_type zeigen. Sonst liest ein Agent
andere field_templates als der naechste, ohne dass ein Fehler auftritt.
"""

import ast
import re
import sys
from pathlib import Path

PYTHON_MAPS = {
    "agents/agent1/main.py": "CMS_TYPE_TO_CONTENT_TYPE",
    "agents/agent3/prompts.py": "_CMS_TYPE_MAP",
    "agents/agent4/main.py": "_CMS_TYPE_MAP",
    "agents/agent5/main.py": "CMS_TYPE_TO_CONTENT_TYPE",
}
PHP_MAPS = {"review/kaiguru-app/src/Draft/FieldComparison.php": "CONTENT_TYPES"}


def python_map(path: str, name: str) -> dict[str, str]:
    for node in ast.parse(Path(path).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit(f"FEHLER: {name} nicht gefunden in {path}")


def php_map(path: str, name: str) -> dict[str, str]:
    text = Path(path).read_text(encoding="utf-8")
    block = re.search(rf"const {name} = \[(.*?)\];", text, re.S)
    if not block:
        raise SystemExit(f"FEHLER: {name} nicht gefunden in {path}")
    return dict(re.findall(r"'([a-z_]+)'\s*=>\s*'([a-z_]+)'", block.group(1)))


def main() -> int:
    maps = {p: python_map(p, n) for p, n in PYTHON_MAPS.items()}
    maps.update({p: php_map(p, n) for p, n in PHP_MAPS.items()})
    values: dict[str, dict[str, set[str]]] = {}
    for path, mapping in maps.items():
        for cms_type, content_type in mapping.items():
            values.setdefault(cms_type, {}).setdefault(content_type, set()).add(path)
    bad = {t: v for t, v in values.items() if len(v) > 1}
    for cms_type, by_value in sorted(bad.items()):
        print(f"FEHLER: {cms_type} ist uneinheitlich zugeordnet")
        for content_type, paths in sorted(by_value.items()):
            print(f"  {content_type}: {', '.join(sorted(paths))}")
    if bad:
        return 1
    print(f"OK: {len(maps)} Zuordnungen, {len(values)} cms_type-Werte einheitlich")
    return 0


if __name__ == "__main__":
    sys.exit(main())
