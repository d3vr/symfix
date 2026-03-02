#!/usr/bin/env python3
"""Find and repair broken symlinks by remapping target parent directories."""

from __future__ import annotations

import argparse
import os
import sys
import textwrap
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List


class Style:
    def __init__(self) -> None:
        self.enabled = bool(
            sys.stdout.isatty()
            and os.environ.get("TERM", "") != "dumb"
            and "NO_COLOR" not in os.environ
        )

    def _c(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def heading(self, text: str) -> str:
        return self._c("1;36", text)  # bold cyan

    def ok(self, text: str) -> str:
        return self._c("1;32", text)  # bold green

    def warn(self, text: str) -> str:
        return self._c("1;33", text)  # bold yellow

    def err(self, text: str) -> str:
        return self._c("1;31", text)  # bold red

    def dim(self, text: str) -> str:
        return self._c("2", text)


STYLE = Style()


@dataclass
class BrokenSymlink:
    link_path: Path
    original_target_raw: str
    resolved_target_abs: Path

    @property
    def target_parent_abs(self) -> Path:
        return self.resolved_target_abs.parent

    @property
    def target_name(self) -> str:
        return self.resolved_target_abs.name

    @property
    def original_was_absolute(self) -> bool:
        return os.path.isabs(self.original_target_raw)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Scan a directory for broken symlinks, group by target parent directory, "
            "and interactively remap each group."
        )
    )
    parser.add_argument("path", help="Directory to scan for symlinks")
    parser.add_argument("-r", "--recursive", action="store_true", help="Scan recursively")
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Show planned changes without rewriting symlinks",
    )
    return parser.parse_args()


def iter_candidate_paths(base_dir: Path, recursive: bool) -> Iterable[Path]:
    if recursive:
        for root, dirs, files in os.walk(base_dir):
            root_path = Path(root)
            for name in dirs + files:
                yield root_path / name
    else:
        for child in base_dir.iterdir():
            yield child


def resolve_target_absolute(link_path: Path, target_raw: str) -> Path:
    if os.path.isabs(target_raw):
        return Path(os.path.normpath(target_raw))
    return (link_path.parent / target_raw).resolve(strict=False)


def find_broken_symlinks(base_dir: Path, recursive: bool) -> List[BrokenSymlink]:
    broken: List[BrokenSymlink] = []
    for candidate in iter_candidate_paths(base_dir, recursive):
        if not candidate.is_symlink():
            continue

        target_raw = os.readlink(candidate)
        if candidate.exists():
            continue

        resolved_abs = resolve_target_absolute(candidate, target_raw)
        broken.append(
            BrokenSymlink(
                link_path=candidate,
                original_target_raw=target_raw,
                resolved_target_abs=resolved_abs,
            )
        )

    return sorted(broken, key=lambda x: str(x.link_path))


def group_by_target_parent(items: List[BrokenSymlink]) -> Dict[Path, List[BrokenSymlink]]:
    grouped: Dict[Path, List[BrokenSymlink]] = defaultdict(list)
    for item in items:
        grouped[item.target_parent_abs].append(item)
    return dict(sorted(grouped.items(), key=lambda kv: str(kv[0])))


def fmt_wrapped(prefix: str, text: str, width: int = 96) -> str:
    indent = " " * len(prefix)
    return textwrap.fill(text, width=width, initial_indent=prefix, subsequent_indent=indent)


def print_group_item(item: BrokenSymlink) -> None:
    print(fmt_wrapped("  - link: ", str(item.link_path)))
    print(fmt_wrapped("    old:  ", item.original_target_raw))


def prompt_group_remaps(groups: Dict[Path, List[BrokenSymlink]]) -> Dict[Path, Path | None]:
    remaps: Dict[Path, Path | None] = {}

    total = sum(len(v) for v in groups.values())
    print(f"\nFound {STYLE.heading(str(total))} broken symlink(s) in {STYLE.heading(str(len(groups)))} group(s).")

    for group_parent, links in groups.items():
        print("\n" + STYLE.dim("=" * 72))
        print(f"{STYLE.heading('Broken target parent:')} {group_parent}")
        print(f"{STYLE.heading('Links in this group:')} {len(links)}")
        for item in links:
            print_group_item(item)

        answer = input("\nNew target parent path (leave empty to skip this group): ").strip()

        if not answer:
            remaps[group_parent] = None
            continue

        new_parent = Path(answer).expanduser()
        if not new_parent.is_absolute():
            new_parent = (Path.cwd() / new_parent).resolve(strict=False)
        else:
            new_parent = new_parent.resolve(strict=False)

        remaps[group_parent] = new_parent

    return remaps


def new_target_abs(link: BrokenSymlink, new_parent_abs: Path) -> Path:
    return new_parent_abs / link.target_name


def build_new_target(link: BrokenSymlink, new_parent_abs: Path) -> str:
    target_abs = new_target_abs(link, new_parent_abs)
    if link.original_was_absolute:
        return str(target_abs)
    return os.path.relpath(target_abs, start=link.link_path.parent)


def apply_fixes(
    groups: Dict[Path, List[BrokenSymlink]],
    remaps: Dict[Path, Path | None],
    dry_run: bool,
) -> tuple[List[str], List[str], List[str], List[str]]:
    fixed: List[str] = []
    skipped: List[str] = []
    errors: List[str] = []
    alerts: List[str] = []

    for old_parent, links in groups.items():
        new_parent = remaps.get(old_parent)
        if new_parent is None:
            for link in links:
                skipped.append(f"{link.link_path} (group skipped)")
            continue

        for link in links:
            try:
                target_abs = new_target_abs(link, new_parent)
                if not target_abs.exists():
                    alerts.append(
                        f"{link.link_path}\n    missing destination: {target_abs}"
                    )
                    continue

                new_target = build_new_target(link, new_parent)
                if not dry_run:
                    link.link_path.unlink()
                    link.link_path.symlink_to(new_target)
                fixed.append(
                    f"{link.link_path}\n    from: {link.original_target_raw}\n    to:   {new_target}"
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{link.link_path}: {exc}")

    return fixed, skipped, errors, alerts


def print_multiline_list(title: str, lines: List[str], color: str | None = None) -> None:
    if not lines:
        return
    title_txt = title
    if color == "ok":
        title_txt = STYLE.ok(title)
    elif color == "warn":
        title_txt = STYLE.warn(title)
    elif color == "err":
        title_txt = STYLE.err(title)
    print(f"\n{title_txt}")
    for line in lines:
        for idx, part in enumerate(line.split("\n")):
            prefix = "  - " if idx == 0 else "    "
            print(fmt_wrapped(prefix, part))


def print_summary(
    fixed: List[str],
    skipped: List[str],
    errors: List[str],
    alerts: List[str],
    dry_run: bool,
) -> None:
    print("\n" + STYLE.dim("#" * 72))
    print(STYLE.heading("Dry-run summary" if dry_run else "Fix summary"))
    print(STYLE.dim("#" * 72))

    fixed_label = "Planned" if dry_run else "Fixed"
    print(f"{STYLE.ok(fixed_label + ':'):8} {len(fixed)}")
    print(f"{STYLE.dim('Skipped:'):8} {len(skipped)}")
    print(f"{STYLE.warn('Alerts:'):8} {len(alerts)}")
    print(f"{STYLE.err('Errors:'):8} {len(errors)}")

    print_multiline_list("Planned updates:" if dry_run else "Updated symlinks:", fixed, "ok")
    print_multiline_list("Skipped symlinks:", skipped)
    print_multiline_list("Alerts (missing destination paths):", alerts, "warn")
    print_multiline_list("Errors:", errors, "err")


def main() -> int:
    args = parse_args()

    base_dir = Path(args.path).expanduser().resolve(strict=False)
    if not base_dir.exists() or not base_dir.is_dir():
        print(STYLE.err(f"Error: '{base_dir}' is not a directory"), file=sys.stderr)
        return 1

    broken = find_broken_symlinks(base_dir, recursive=args.recursive)
    if not broken:
        print(STYLE.ok("No broken symlinks found."))
        return 0

    groups = group_by_target_parent(broken)
    remaps = prompt_group_remaps(groups)
    fixed, skipped, errors, alerts = apply_fixes(groups, remaps, dry_run=args.dry_run)
    print_summary(fixed, skipped, errors, alerts, dry_run=args.dry_run)

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
