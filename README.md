# scriptlint

Shell script collection auditor. Analyze all scripts in your project for consistency and best practices. Complements ShellCheck with project-level analysis. Zero dependencies.

## Why?

ShellCheck is excellent at catching bugs in individual scripts. But it can't tell you:

- "Half your scripts use bash, the other half use sh"
- "Only 3 of your 20 scripts have `set -e`"
- "5 scripts have shebangs but aren't executable"
- "Your shebang style is inconsistent"

**scriptlint** looks at your script collection as a whole. It finds inconsistencies, missing best practices, and potential issues that only appear when you see the full picture.

## Features

**Per-file checks:**
- Missing shebang line
- Not executable (has shebang but missing `chmod +x`)
- Missing error handling (`set -e`, `set -u`, `set -o pipefail`)
- Uses `sudo`, `rm -rf` on absolute paths
- Hardcoded user paths (`/home/*`, `/Users/*`)
- No `--help` for scripts >50 lines
- TODO/FIXME/HACK comments

**Project-level checks:**
- Mixed shell interpreters (bash vs sh vs zsh)
- Inconsistent shebang style (`#!/bin/bash` vs `#!/usr/bin/env bash`)
- Inconsistent error handling across scripts
- Scripts with missing execute permissions

## Installation

```bash
curl -O https://raw.githubusercontent.com/kriskimmerle/scriptlint/main/scriptlint.py
chmod +x scriptlint.py
```

## Usage

```bash
python scriptlint.py .              # Full audit report
python scriptlint.py . --stats      # Statistics only
python scriptlint.py . --json       # JSON output
python scriptlint.py . --check      # CI mode: exit 1 on warnings
python scriptlint.py . --exclude vendor --exclude third_party
```

## Example Output

```
═══ Script Collection Audit ═══

  Scripts:        12
  Total lines:    847
  Avg lines:      71
  Functions:      34
  Executable:     9/12
  Shells:         bash: 8, sh: 3, zsh: 1
  set -e:         ██████████████░░░░░░ 67%
  Has --help:     5/12
  Uses sudo:      3

  Project Issues:
    ℹ Mixed shell interpreters: bash (8), sh (3), zsh (1)
    ℹ Mixed shebang styles: 4 use /usr/bin/env, 8 use direct path
    ⚠ Inconsistent error handling: 67% of scripts use "set -e"
    ⚠ 3 script(s) have shebang but are not executable

  Per-File Findings:

    deploy.sh (bash, 95L)
      ⚠ Missing "set -e" (exit on error)
      ⚠ Uses sudo
      ℹ Hardcoded paths: /home/deploy/app

  Total: 8 warning(s), 6 info(s)
```

## Script Discovery

scriptlint finds scripts by:
1. **File extension**: `.sh`, `.bash`, `.zsh`, `.ksh`, `.fish`
2. **Shebang detection**: Extensionless files with `#!/bin/bash`, `#!/usr/bin/env sh`, etc.

## CI Integration

```yaml
# GitHub Actions
- name: Lint shell scripts
  run: python scriptlint.py . --check
```

## vs ShellCheck

| Feature | ShellCheck | scriptlint |
|---------|-----------|------------|
| Per-line bugs | ✅ Deep | ❌ Not covered |
| Shell compatibility | ✅ Detailed | ❌ Not covered |
| Project consistency | ❌ | ✅ |
| Error handling audit | ❌ | ✅ |
| Permission checks | ❌ | ✅ |
| Collection statistics | ❌ | ✅ |
| Zero dependencies | ❌ (Haskell) | ✅ (Python stdlib) |

**Use both together.** ShellCheck for code correctness, scriptlint for project hygiene.

## License

MIT
