#!/usr/bin/env python3
"""scriptlint - Shell Script Collection Auditor.

Analyze all shell scripts in a project for consistency and best practices.
Complements ShellCheck (per-file) with project-level analysis.
Zero dependencies - Python 3.9+ stdlib only.

Usage:
    python scriptlint.py .                    # Audit all scripts
    python scriptlint.py . --stats            # Summary statistics
    python scriptlint.py . --json             # JSON output
    python scriptlint.py . --check            # CI mode: exit 1 on issues
"""

from __future__ import annotations

import argparse
import json as json_mod
import os
import re
import stat
import sys
from collections import Counter, defaultdict
from pathlib import Path

__version__ = "1.0.0"

# ─── Script Discovery ───────────────────────────────────────────────────────

SHELL_EXTENSIONS = {'.sh', '.bash', '.zsh', '.ksh', '.fish'}
SCRIPT_NAMES = {
    'Makefile', 'makefile', 'GNUmakefile',
    'Justfile', 'justfile',
}
EXCLUDE_DIRS = {
    '.git', '.hg', '.svn', 'node_modules', '__pycache__',
    '.tox', '.venv', 'venv', 'env', 'build', 'dist',
    '.eggs', '.terraform',
}

SHEBANG_PATTERN = re.compile(r'^#!\s*(/\S+)')
SHELL_SHEBANGS = {
    '/bin/sh', '/bin/bash', '/bin/zsh', '/bin/ksh', '/bin/dash',
    '/bin/fish', '/usr/bin/env bash', '/usr/bin/env sh',
    '/usr/bin/env zsh', '/usr/bin/env fish',
}


def find_scripts(root: str, exclude: list[str] | None = None) -> list[Path]:
    """Find all shell scripts in a directory."""
    exclude_set = EXCLUDE_DIRS | set(exclude or [])
    scripts = []
    root_path = Path(root).resolve()

    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = [d for d in dirnames if d not in exclude_set]

        for fname in filenames:
            fp = Path(dirpath) / fname
            ext = fp.suffix.lower()

            # Check by extension
            if ext in SHELL_EXTENSIONS:
                scripts.append(fp)
                continue

            # Check by shebang (for extensionless scripts)
            if not ext or ext not in {'.py', '.js', '.ts', '.go', '.rs', '.rb',
                                        '.java', '.c', '.cpp', '.h', '.md',
                                        '.txt', '.json', '.yaml', '.yml',
                                        '.toml', '.xml', '.css', '.html',
                                        '.lock', '.sum', '.mod'}:
                try:
                    with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                        first_line = f.readline(256)
                    if first_line.startswith('#!'):
                        match = SHEBANG_PATTERN.match(first_line)
                        if match:
                            shebang = first_line.strip()[2:].strip()
                            if any(s in shebang for s in ['sh', 'bash', 'zsh', 'ksh', 'fish', 'dash']):
                                scripts.append(fp)
                except (OSError, UnicodeDecodeError):
                    pass

    return sorted(scripts)


# ─── Script Analysis ────────────────────────────────────────────────────────

class ScriptInfo:
    """Analysis results for a single script."""

    def __init__(self, path: Path, root: Path):
        self.path = path
        self.rel_path = str(path.relative_to(root))
        self.findings: list[dict] = []
        self.shebang: str = ""
        self.shell: str = ""
        self.lines: int = 0
        self.has_set_e: bool = False
        self.has_set_u: bool = False
        self.has_set_o_pipefail: bool = False
        self.has_help: bool = False
        self.is_executable: bool = False
        self.has_shebang: bool = False
        self.functions: list[str] = []
        self.sources: list[str] = []
        self.uses_sudo: bool = False
        self.uses_rm_rf: bool = False
        self.hardcoded_paths: list[str] = []
        self.todos: list[str] = []

    def to_dict(self) -> dict:
        return {
            'file': self.rel_path,
            'shebang': self.shebang,
            'shell': self.shell,
            'lines': self.lines,
            'executable': self.is_executable,
            'error_handling': {
                'set_e': self.has_set_e,
                'set_u': self.has_set_u,
                'pipefail': self.has_set_o_pipefail,
            },
            'has_help': self.has_help,
            'functions': self.functions,
            'findings': self.findings,
        }


def analyze_script(path: Path, root: Path) -> ScriptInfo:
    """Analyze a single script."""
    info = ScriptInfo(path, root)

    try:
        text = path.read_text(encoding='utf-8', errors='ignore')
    except OSError:
        info.findings.append({
            'severity': 'error',
            'rule': 'read-error',
            'message': 'Could not read file',
        })
        return info

    lines = text.splitlines()
    info.lines = len(lines)

    # Executable check
    try:
        mode = path.stat().st_mode
        info.is_executable = bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
    except OSError:
        pass

    # Shebang
    if lines:
        first = lines[0]
        if first.startswith('#!'):
            info.has_shebang = True
            info.shebang = first.strip()
            shebang_path = first[2:].strip()
            # Determine shell
            if 'bash' in shebang_path:
                info.shell = 'bash'
            elif 'zsh' in shebang_path:
                info.shell = 'zsh'
            elif 'fish' in shebang_path:
                info.shell = 'fish'
            elif 'ksh' in shebang_path:
                info.shell = 'ksh'
            elif 'dash' in shebang_path:
                info.shell = 'dash'
            elif shebang_path.endswith('/sh') or shebang_path.endswith(' sh'):
                info.shell = 'sh'
            else:
                info.shell = 'unknown'
        else:
            info.has_shebang = False
            info.shell = 'unknown'
            # Only flag if it looks like a shell script (has extension)
            if path.suffix.lower() in SHELL_EXTENSIONS:
                info.findings.append({
                    'severity': 'warning',
                    'rule': 'no-shebang',
                    'message': 'Missing shebang line',
                    'line': 1,
                })

    # Scan content
    for i, line in enumerate(lines, 1):
        stripped = line.strip()

        # Skip comments and empty lines for most checks
        if stripped.startswith('#') and not stripped.startswith('#!'):
            # Check for TODOs
            if re.search(r'\bTODO\b|\bFIXME\b|\bHACK\b|\bXXX\b', stripped, re.IGNORECASE):
                info.todos.append(f"L{i}: {stripped}")
            continue

        if not stripped:
            continue

        # Error handling
        if re.match(r'set\s+-[euxo]', stripped) or 'set -e' in stripped:
            if '-e' in stripped or 'errexit' in stripped:
                info.has_set_e = True
            if '-u' in stripped or 'nounset' in stripped:
                info.has_set_u = True
        if 'pipefail' in stripped:
            info.has_set_o_pipefail = True

        # Help flag
        if re.search(r'--help|-h\b.*\)', stripped) or re.search(r'usage|Usage|USAGE', stripped):
            info.has_help = True

        # Functions
        func_match = re.match(r'(?:function\s+)?(\w+)\s*\(\s*\)', stripped)
        if func_match:
            info.functions.append(func_match.group(1))

        # Source/include
        if re.match(r'(?:\.|source)\s+', stripped):
            info.sources.append(stripped)

        # Dangerous patterns
        if re.search(r'\bsudo\b', stripped):
            info.uses_sudo = True

        if re.search(r'\brm\s+(-[rf]+\s+)*/', stripped):
            info.uses_rm_rf = True

        # Hardcoded paths (absolute paths that aren't standard)
        path_match = re.findall(r'(/(?:home|Users|opt|srv)/\S+)', stripped)
        for p in path_match:
            if p not in info.hardcoded_paths:
                info.hardcoded_paths.append(p)

    # Generate findings
    if not info.is_executable and info.has_shebang:
        info.findings.append({
            'severity': 'warning',
            'rule': 'not-executable',
            'message': 'Has shebang but not executable (chmod +x)',
        })

    if info.lines > 5 and not info.has_set_e and info.shell in ('bash', 'sh', 'zsh', 'dash'):
        info.findings.append({
            'severity': 'warning',
            'rule': 'no-set-e',
            'message': 'Missing "set -e" (exit on error)',
        })

    if info.lines > 5 and not info.has_set_u and info.shell in ('bash', 'zsh'):
        info.findings.append({
            'severity': 'info',
            'rule': 'no-set-u',
            'message': 'Missing "set -u" (error on undefined variables)',
        })

    if info.lines > 5 and not info.has_set_o_pipefail and info.shell in ('bash', 'zsh'):
        info.findings.append({
            'severity': 'info',
            'rule': 'no-pipefail',
            'message': 'Missing "set -o pipefail"',
        })

    if info.uses_sudo:
        info.findings.append({
            'severity': 'warning',
            'rule': 'uses-sudo',
            'message': 'Uses sudo — ensure this is intentional',
        })

    if info.uses_rm_rf:
        info.findings.append({
            'severity': 'warning',
            'rule': 'rm-rf',
            'message': 'Uses rm with force/recursive on absolute path — verify safety',
        })

    if info.hardcoded_paths:
        info.findings.append({
            'severity': 'info',
            'rule': 'hardcoded-path',
            'message': f'Hardcoded paths: {", ".join(info.hardcoded_paths[:3])}',
        })

    if info.lines > 50 and not info.has_help:
        info.findings.append({
            'severity': 'info',
            'rule': 'no-help',
            'message': 'No --help/usage message for script >50 lines',
        })

    return info


# ─── Project-Level Analysis ─────────────────────────────────────────────────

def analyze_project(scripts: list[ScriptInfo]) -> dict:
    """Analyze the script collection for project-level issues."""
    issues: list[dict] = []

    if not scripts:
        return {'issues': [], 'stats': {}}

    # Shell consistency
    shells = Counter(s.shell for s in scripts if s.shell != 'unknown')
    if len(shells) > 1:
        shell_list = ', '.join(f"{shell} ({count})" for shell, count in shells.most_common())
        issues.append({
            'severity': 'info',
            'rule': 'mixed-shells',
            'message': f'Mixed shell interpreters: {shell_list}',
            'detail': 'Consider standardizing on one shell for consistency',
        })

    # Shebang style consistency
    shebangs = Counter(s.shebang for s in scripts if s.has_shebang)
    env_shebangs = sum(1 for s in scripts if s.has_shebang and '/usr/bin/env' in s.shebang)
    direct_shebangs = sum(1 for s in scripts if s.has_shebang and '/usr/bin/env' not in s.shebang)
    if env_shebangs > 0 and direct_shebangs > 0:
        issues.append({
            'severity': 'info',
            'rule': 'mixed-shebang-style',
            'message': f'Mixed shebang styles: {env_shebangs} use /usr/bin/env, {direct_shebangs} use direct path',
            'detail': 'Prefer #!/usr/bin/env bash for portability',
        })

    # Error handling consistency
    with_set_e = sum(1 for s in scripts if s.has_set_e)
    without_set_e = sum(1 for s in scripts if not s.has_set_e and s.lines > 5)
    if with_set_e > 0 and without_set_e > 0:
        pct = round(with_set_e / len(scripts) * 100)
        issues.append({
            'severity': 'warning',
            'rule': 'inconsistent-error-handling',
            'message': f'Inconsistent error handling: {pct}% of scripts use "set -e"',
            'detail': f'{with_set_e} with, {without_set_e} without (scripts >5 lines)',
        })

    # Permission issues
    not_exec = [s for s in scripts if s.has_shebang and not s.is_executable]
    if not_exec:
        issues.append({
            'severity': 'warning',
            'rule': 'missing-permissions',
            'message': f'{len(not_exec)} script(s) have shebang but are not executable',
            'detail': ', '.join(s.rel_path for s in not_exec[:5]),
        })

    # Stats
    total_lines = sum(s.lines for s in scripts)
    total_functions = sum(len(s.functions) for s in scripts)
    total_findings = sum(len(s.findings) for s in scripts)
    with_help = sum(1 for s in scripts if s.has_help)
    with_sudo = sum(1 for s in scripts if s.uses_sudo)

    stats = {
        'total_scripts': len(scripts),
        'total_lines': total_lines,
        'total_functions': total_functions,
        'total_findings': total_findings + len(issues),
        'shells': dict(shells.most_common()),
        'shebangs': dict(shebangs.most_common()),
        'error_handling': {
            'set_e': with_set_e,
            'set_u': sum(1 for s in scripts if s.has_set_u),
            'pipefail': sum(1 for s in scripts if s.has_set_o_pipefail),
        },
        'executable': sum(1 for s in scripts if s.is_executable),
        'with_help': with_help,
        'with_sudo': with_sudo,
        'avg_lines': round(total_lines / len(scripts)) if scripts else 0,
        'largest': max(scripts, key=lambda s: s.lines).rel_path if scripts else "",
    }

    return {'issues': issues, 'stats': stats}


# ─── Output ──────────────────────────────────────────────────────────────────

class Colors:
    RED = '\033[91m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    RESET = '\033[0m'


def _c(text: str, color: str, use_color: bool) -> str:
    if not use_color:
        return text
    return f"{color}{text}{Colors.RESET}"


SEVERITY_COLORS = {
    'error': Colors.RED,
    'warning': Colors.YELLOW,
    'info': Colors.BLUE,
}

SEVERITY_ICONS = {
    'error': '✗',
    'warning': '⚠',
    'info': 'ℹ',
}


def print_report(scripts: list[ScriptInfo], project: dict, use_color: bool = True):
    """Print the full audit report."""
    stats = project['stats']
    issues = project['issues']

    print(_c("═══ Script Collection Audit ═══", Colors.BOLD, use_color))
    print()

    # Stats summary
    print(f"  Scripts:        {stats['total_scripts']}")
    print(f"  Total lines:    {stats['total_lines']}")
    print(f"  Avg lines:      {stats['avg_lines']}")
    print(f"  Functions:      {stats['total_functions']}")
    print(f"  Executable:     {stats['executable']}/{stats['total_scripts']}")

    # Shell distribution
    if stats['shells']:
        shell_str = ', '.join(f"{s}: {c}" for s, c in stats['shells'].items())
        print(f"  Shells:         {shell_str}")

    # Error handling bar
    total = stats['total_scripts']
    if total > 0:
        set_e_pct = stats['error_handling']['set_e'] / total * 100
        bar_filled = int(set_e_pct / 5)
        bar = _c("█" * bar_filled, Colors.GREEN, use_color) + _c("░" * (20 - bar_filled), Colors.DIM, use_color)
        print(f"  set -e:         {bar} {set_e_pct:.0f}%")

    print(f"  Has --help:     {stats['with_help']}/{stats['total_scripts']}")

    if stats['with_sudo']:
        print(f"  Uses sudo:      {_c(str(stats['with_sudo']), Colors.YELLOW, use_color)}")

    print()

    # Project-level issues
    if issues:
        print(_c("  Project Issues:", Colors.BOLD, use_color))
        for issue in issues:
            sev = issue['severity']
            icon = SEVERITY_ICONS.get(sev, '·')
            color = SEVERITY_COLORS.get(sev, Colors.DIM)
            print(f"    {_c(icon, color, use_color)} {issue['message']}")
            if 'detail' in issue:
                print(f"      {_c(issue['detail'], Colors.DIM, use_color)}")
        print()

    # Per-file findings
    scripts_with_findings = [s for s in scripts if s.findings]
    if scripts_with_findings:
        print(_c("  Per-File Findings:", Colors.BOLD, use_color))
        for script in scripts_with_findings:
            print(f"\n    {_c(script.rel_path, Colors.CYAN, use_color)} "
                  f"{_c(f'({script.shell}, {script.lines}L)', Colors.DIM, use_color)}")
            for finding in script.findings:
                sev = finding['severity']
                icon = SEVERITY_ICONS.get(sev, '·')
                color = SEVERITY_COLORS.get(sev, Colors.DIM)
                line_info = f"L{finding['line']}: " if 'line' in finding else ""
                print(f"      {_c(icon, color, use_color)} {line_info}{finding['message']}")
        print()

    # Summary
    total_findings = stats['total_findings']
    if total_findings == 0:
        print(_c("  ✓ No issues found", Colors.GREEN, use_color))
    else:
        errors = sum(1 for s in scripts for f in s.findings if f['severity'] == 'error')
        errors += sum(1 for i in issues if i['severity'] == 'error')
        warnings = sum(1 for s in scripts for f in s.findings if f['severity'] == 'warning')
        warnings += sum(1 for i in issues if i['severity'] == 'warning')
        infos = total_findings - errors - warnings

        parts = []
        if errors:
            parts.append(_c(f"{errors} error(s)", Colors.RED, use_color))
        if warnings:
            parts.append(_c(f"{warnings} warning(s)", Colors.YELLOW, use_color))
        if infos:
            parts.append(_c(f"{infos} info(s)", Colors.BLUE, use_color))
        print(f"  Total: {', '.join(parts)}")


def print_stats(stats: dict, use_color: bool = True):
    """Print just the statistics."""
    print(_c("═══ Script Statistics ═══", Colors.BOLD, use_color))
    print()

    for key, value in stats.items():
        if isinstance(value, dict):
            print(f"  {key}:")
            for k, v in value.items():
                print(f"    {k}: {v}")
        else:
            print(f"  {key}: {value}")


def output_json(scripts: list[ScriptInfo], project: dict):
    """Output JSON."""
    result = {
        'scripts': [s.to_dict() for s in scripts],
        'project': {
            'issues': project['issues'],
            'stats': project['stats'],
        },
    }
    print(json_mod.dumps(result, indent=2))


# ─── CLI ─────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        prog="scriptlint",
        description="Shell Script Collection Auditor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Checks performed:
  Per-file:
    • Missing shebang line
    • Not executable (has shebang but missing chmod +x)
    • Missing error handling (set -e, set -u, set -o pipefail)
    • Uses sudo, rm -rf on absolute paths
    • Hardcoded user paths (/home/*, /Users/*)
    • No --help for scripts >50 lines
    • TODO/FIXME/HACK comments

  Project-level:
    • Mixed shell interpreters (bash vs sh vs zsh)
    • Inconsistent shebang style (#!/bin/bash vs #!/usr/bin/env bash)
    • Inconsistent error handling across scripts
    • Scripts with missing execute permissions

Examples:
  scriptlint .                    Full audit report
  scriptlint . --stats            Summary statistics only
  scriptlint . --json             JSON output
  scriptlint . --check            CI mode: exit 1 on warnings/errors""",
    )

    parser.add_argument("path", nargs="?", default=".",
                        help="Project root (default: .)")
    parser.add_argument("--stats", action="store_true",
                        help="Show only statistics")
    parser.add_argument("--json", action="store_true",
                        help="JSON output")
    parser.add_argument("--check", action="store_true",
                        help="CI mode: exit 1 on warnings or errors")
    parser.add_argument("--exclude", action="append", default=[],
                        help="Exclude directories")
    parser.add_argument("--no-color", action="store_true",
                        help="Disable color")
    parser.add_argument("--version", action="version",
                        version=f"scriptlint {__version__}")

    args = parser.parse_args()
    use_color = not args.no_color and sys.stdout.isatty()

    if not os.path.isdir(args.path):
        print(f"Error: '{args.path}' is not a directory", file=sys.stderr)
        return 1

    # Find and analyze scripts
    script_paths = find_scripts(args.path, args.exclude)
    root_path = Path(args.path).resolve()

    if not script_paths:
        print("No shell scripts found.", file=sys.stderr)
        return 0

    scripts = [analyze_script(p, root_path) for p in script_paths]
    project = analyze_project(scripts)

    # Output
    if args.json:
        output_json(scripts, project)
    elif args.stats:
        print_stats(project['stats'], use_color)
    else:
        print_report(scripts, project, use_color)

    # CI check
    if args.check:
        has_issues = any(
            f['severity'] in ('error', 'warning')
            for s in scripts for f in s.findings
        ) or any(
            i['severity'] in ('error', 'warning')
            for i in project['issues']
        )
        return 1 if has_issues else 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
