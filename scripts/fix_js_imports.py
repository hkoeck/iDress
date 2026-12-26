"""Rebuild the import header of every module in static/js from what it uses.

The frontend is native ES modules without a bundler, so nothing else checks
that each module imports exactly the names it uses. Run after moving code:

    uv run python scripts/fix_js_imports.py          # rewrite the headers
    uv run python scripts/fix_js_imports.py --check  # exit 1 if any would change
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "static" / "js"
ID = r"[A-Za-z_$][\w$]*"
DECLARATION = re.compile(
    rf"^export\s+(?:async\s+)?(?:function\s+({ID})|const\s+({ID})\s*=|let\s+({ID})\s*[=;])", re.M
)
I18N_EXPORTS = re.findall(r"^export (?:let |const |function )(\w+)",
                          (ROOT / "static" / "i18n.js").read_text(), re.M)


def strip_comments(code: str) -> str:
    code = re.sub(r"(?<!\w)/\*.*?\*/", "", code, flags=re.S)  # not the one in "image/*"
    return re.sub(r"(?<!:)//[^\n]*", "", code)


def uses(ident: str, code: str) -> bool:
    return re.search(rf"(?<![\w$.]){re.escape(ident)}(?![\w$])", code) is not None


def split(text: str) -> tuple[str, str]:
    """Header comment and body, without the import statements in between."""
    header_end = text.index("*/") + 2
    rest = text[header_end:]
    imports = re.match(r"\s*(?:import[\s\S]*?from\s+\"[^\"]+\";\s*)*", rest)
    return text[:header_end], rest[imports.end():]


def main() -> None:
    check = "--check" in sys.argv
    modules = {path.stem: split(path.read_text()) for path in sorted(JS.glob("*.js"))}

    owner: dict[str, str] = {}
    for name, (_, body) in modules.items():
        for match in DECLARATION.finditer(body):
            ident = next(group for group in match.groups() if group)
            if ident in owner:
                sys.exit(f"{ident} is exported by both {owner[ident]} and {name}")
            owner[ident] = name

    changed = []
    for name, (header, body) in modules.items():
        code = strip_comments(body)
        lines = []
        i18n = sorted(ident for ident in I18N_EXPORTS if uses(ident, code))
        if i18n:
            lines.append("import { " + ", ".join(i18n) + ' } from "/static/i18n.js";')
        by_module: dict[str, list[str]] = {}
        for ident, module in owner.items():
            if module != name and uses(ident, code):
                by_module.setdefault(module, []).append(ident)
        for module in sorted(by_module):
            names = ", ".join(sorted(by_module[module]))
            lines.append(f'import {{\n  {names}\n}} from "/static/js/{module}.js";')
        new = header + "\n\n" + "\n".join(lines) + "\n\n" + body.lstrip("\n")
        path = JS / f"{name}.js"
        if new != path.read_text():
            changed.append(name)
            if not check:
                path.write_text(new)
    if changed:
        print(("would change: " if check else "rewrote: ") + ", ".join(changed))
        if check:
            sys.exit(1)


if __name__ == "__main__":
    main()
