# symfix

Simple interactive CLI to repair broken symlinks by remapping the **parent directory of their broken targets**.

## Features

- Scan a given directory for broken symlinks
- Optional recursive mode (`-r` / `--recursive`)
- Optional dry run (`-n` / `--dry-run`)
- Group broken links by broken target parent directory
- Prompt once per group for a replacement parent directory
- Skip any group by pressing Enter on an empty prompt
- Safety check: only updates symlinks whose new destination path exists
- Colorized terminal output for easier scanning
- Print a final summary

## Installation (global with uv)

From a local repo checkout:

```bash
cd /path/to/symfix
uv tool install .
```

From GitHub:

```bash
uv tool install git+{repo-url}
```

Upgrade after pulling changes:

```bash
uv tool upgrade symfix
```

## Usage

```bash
uv run symfix <path> [-r|--recursive] [-n|--dry-run]
```

### Example

```bash
uv run symfix ./my-links --recursive --dry-run
```

Prompt behavior per group:

- Enter a path to the new target parent directory
- Or leave empty and press Enter to skip this group

After all prompts, the tool either:

- prints planned changes in dry-run mode, or
- updates symlinks and prints applied changes.

Before each update, it verifies the computed destination exists. If not, it alerts you and leaves that symlink unchanged.

## Development

```bash
uv run symfix --help
```

## Notes

- For each symlink, the filename part of the target is preserved.
- Absolute targets remain absolute.
- Relative targets are rewritten as relative paths from each symlink location.
