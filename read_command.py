#!/usr/bin/env python3
"""
read_command.py — Convert all PDFs in a directory into categorised .txt files.

Usage:
    python3 read_command.py [DIRECTORY]

Each top-level sub-folder becomes its own .txt file inside a 'formatted txt/'
folder at the target root.  PDFs sitting directly at the root are grouped into
'misc.txt'.  Skips any existing 'formatted txt/' folder and any '_old_versions/' folders.

(Bundled with moodle-tool; needs pymupdf: python3 -m pip install pymupdf)

Examples:
    python3 read_command.py                              # current directory
    python3 read_command.py ~/Desktop/My-Course          # specific directory
    python3 ~/Desktop/read_command.py ~/Documents/Notes  # from anywhere
"""

import sys
try:
    import pymupdf as fitz  # current name
except ImportError:
    import fitz  # older pymupdf
from pathlib import Path


def extract_text(pdf_path: Path) -> str:
    try:
        doc = fitz.open(str(pdf_path))
        # Ensure each page text is a string — some get_text() variants may return
        # lists or dicts depending on options, which breaks str.join typing.
        pages = [str(page.get_text() or "") for page in doc]
        doc.close()
        return "\n".join(pages)
    except Exception as e:
        return f"[ERROR extracting {pdf_path.name}: {e}]"


def write_category(label: str, pdf_paths: list, out_path: Path):
    sections = []
    for pdf in sorted(pdf_paths):
        print(f"  [{label}] {pdf.name}")
        text = extract_text(pdf)
        sections.append(
            f"{'=' * 80}\nFILE: {pdf.name}\nPATH: {pdf.parent}\n{'=' * 80}\n{text}"
        )
    header = f"{'#' * 80}\n# {label.upper()}\n{'#' * 80}\n\n"
    out_path.write_text(header + "\n\n".join(sections), encoding="utf-8")
    count = len(sections)
    print(f"  -> {out_path.name}  ({count} file{'s' if count != 1 else ''})")


def main():
    target = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else Path.cwd()

    if not target.is_dir():
        print(f"Error: '{target}' is not a directory.", file=sys.stderr)
        sys.exit(1)

    out_dir = target / "formatted txt"
    out_dir.mkdir(exist_ok=True)
    print(f"Source : {target}")
    print(f"Output : {out_dir}\n")

    # PDFs sitting directly at the root → misc.txt
    root_pdfs = sorted(target.glob("*.pdf"))

    # First-level sub-directories (skip 'formatted txt' and hidden folders)
    subdirs = sorted(
        d for d in target.iterdir()
        if d.is_dir() and d.name != "formatted txt" and not d.name.startswith((".", "_"))
    )

    categories: dict[str, list] = {}

    if root_pdfs:
        categories["misc"] = root_pdfs

    for subdir in subdirs:
        # skip generated output and archived versions at any depth (moodle-tool keeps old copies in _old_versions)
        pdfs = sorted(
            p for p in subdir.rglob("*.pdf")
            if not any(part in ("formatted txt", "_old_versions") or part.startswith(".") for part in p.relative_to(subdir).parts[:-1])
        )
        if pdfs:
            categories[subdir.name] = pdfs

    if not categories:
        print("No PDFs found.")
        sys.exit(0)

    for label, pdfs in categories.items():
        safe_name = label.replace("/", "_").replace(" ", "_")
        write_category(label, pdfs, out_dir / f"{safe_name}.txt")

    total = sum(len(v) for v in categories.values())
    print(f"\nDone. {total} PDF(s) → {len(categories)} category file(s) in '{out_dir}'")


if __name__ == "__main__":
    main()
