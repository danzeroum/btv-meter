"""Fail when a tracked file holds a forbidden path or a leak-shaped literal."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SELF = "scripts/anti_leak.py"
SKIP = {SELF, "LICENSE"}
FORBIDDEN_PATH = re.compile(
    r"(^|/)(build|dist|\.venv|venv|\.pytest_cache|\.ruff_cache|__pycache__)/|\.egg-info(/|$)|\.env$|\.pyc$"
)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
DOC_IP = ("192.0.2.", "198.51.100.", "203.0.113.")
URL = re.compile(r"https?://\S+")
URL_OK = re.compile(r"https?://([^/\s]*\.example\b|json-schema\.org/|github\.com/danzeroum/)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PATTERNS = {
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "api secret key": re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    "slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    "formatted cpf": re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"),
    "formatted cnpj": re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b"),
    "grouped card number": re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b"),
    "quoted credential": re.compile(
        r"(?i)\b(password|passwd|secret|api_?key|token)\b['\"]?\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"
    ),
    "placeholder marker": re.compile(r"\bTBD\b"),
}


def main() -> int:
    files = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    problems: list[str] = []
    for name in files:
        if FORBIDDEN_PATH.search(name):
            problems.append(f"{name}: forbidden path")
        if name in SKIP:
            continue
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            problems.append(f"{name}: not readable as utf-8 text")
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for match in IPV4.finditer(line):
                if not match.group(0).startswith(DOC_IP):
                    problems.append(f"{name}:{number}: ipv4 literal")
            for match in URL.finditer(line):
                if not URL_OK.match(match.group(0)):
                    problems.append(f"{name}:{number}: url literal")
            for match in EMAIL.finditer(line):
                if not match.group(0).lower().endswith(".example"):
                    problems.append(f"{name}:{number}: email literal")
            for label, pattern in PATTERNS.items():
                if pattern.search(line):
                    problems.append(f"{name}:{number}: {label}")
    for item in problems:
        print(item)
    print(f"anti-leak: {len(files)} tracked files scanned, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
