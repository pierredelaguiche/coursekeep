"""Command-line front end for `create notes` (called from moodle_sync.py --create-notes)."""
import sys
from pathlib import Path

from . import notes
from .llm import LLMError, make_provider


def resolve_module(root, name):
    """A module folder from an absolute path, a name under dest_root, or a unique prefix such as 'LZSCC.323'."""
    p = Path(name).expanduser()
    if p.is_absolute():
        if p.is_dir():
            return p
        raise SystemExit(f"Not a folder: {p}")
    if (root / name).is_dir():
        return root / name
    hits = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))
            and d.name.lower().startswith(name.lower())]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"No module folder starting with '{name}' under {root}")
    raise SystemExit(f"'{name}' matches several folders: {', '.join(sorted(h.name for h in hits))}")


def confirm(question, input_fn=input, interactive=None):
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if not interactive:
        return False
    return input_fn(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def run(module_name, cfg, root, here, what="all", week=None, yes=False, force=False, dry_run=False,
        input_fn=input, interactive=None, provider=None, log=print):
    """Returns a process exit code."""
    try:
        kinds = notes.parse_what(what)
    except ValueError as e:
        log(str(e))
        return 2
    module = resolve_module(root, module_name)
    if week is not None and "study_guide" in kinds and kinds != {"study_guide"}:
        log("Note: --week limits lectures/workshops; the study guide always covers the whole module and is skipped.")
    try:
        plan = notes.build_plan(module, kinds, week, cfg.get("notes"), force=force, log=log)
    except RuntimeError as e:                                   # e.g. pymupdf missing
        log(str(e))
        return 1
    if provider is None:
        try:
            provider = make_provider(cfg.get("llm"), here, cache_dir=Path(here) / ".notes_cache")
        except LLMError as e:
            if not dry_run:
                log(str(e))
                return 1
            log(f"(no LLM configured yet: {e})")
    log(notes.describe(plan, provider))
    if not plan.runnable():
        return 0
    if dry_run:
        log("\nDry run: nothing sent, nothing written.")
        return 0
    if plan.needs_confirm() and not yes:
        why = "includes the study guide" if any(j.kind == "study_guide" for j in plan.runnable()) \
            else f"is over {plan.cfg['confirm_tokens']:,} input tokens"
        if not confirm(f"\nThis run {why}. Send it?", input_fn, interactive):
            log("Cancelled. Nothing was sent. (Use --yes to skip this question, or --what/--week to make it smaller.)")
            return 1
    totals = notes.execute(plan, provider, log=log, force=force)
    log(f"\nDone: {totals['written']} written, {totals['skipped']} skipped, {totals['failed']} failed. "
        f"Tokens used: {totals['in']:,} in, {totals['out']:,} out" + (f" ({totals['cached']} request(s) answered from cache)." if totals["cached"] else "."))
    return 1 if totals["failed"] else 0
