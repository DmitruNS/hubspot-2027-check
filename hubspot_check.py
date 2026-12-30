#!/usr/bin/env python3
"""Find code hit by HubSpot's 2027 deadlines: two that break calls, three that end support.

Zero dependencies. Python 3.8+.

    python hubspot_check.py path/to/repo
    python hubspot_check.py . --json
    python hubspot_check.py . --fail-within 60   # CI: fail if a deadline is <= 60 days away

What it looks for, by date:
  2027-02-01  design manager serverless functions stop running (/_hcms/api/, serverless.json
              outside a developer project)
  2027-02-16  OAuth v1 endpoints (/oauth/v1/token, /access-tokens, /refresh-tokens), also when
              called through the official SDKs' default OAuth clients, which still send them to v1
  2027-03-30  v4 APIs (/crm/v4/, /automation/v4/, SDK crm.associations.v4, automation.actions)
  2027-03     developer projects on platformVersion 2025.2 (no day given by HubSpot)
  2027-09     v1-v3 APIs, the official SDKs as a dependency, legacy public apps (no day given)
  already     developer projects on platformVersion 2025.1, 2023.2, 2023.1

Sources (checked 2026-12-30), one per rule, are in SOURCES below.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import textwrap
from typing import Dict, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple

DATA_CHECKED = "2026-12-30"
CHANGELOG = "https://developers.hubspot.com/changelog/"
DOCS = "https://developers.hubspot.com/docs/"

SOURCES: Dict[str, str] = {
    "serverless": CHANGELOG + "sunsetting-design-manager-serverless-functions-and-older-node.js-runtimes-for-custom-code-actions",
    "oauth": DOCS + "api-reference/legacy/authentication/oauth-tokens/v1/migration-guide",
    "v4": CHANGELOG + "deprecating-support-for-hubspot-v4-apis",
    "legacy": CHANGELOG + "legacy-apis-and-legacy-apps-whats-going-unsupported-and-when",
    "api-migration": DOCS + "api-reference/legacy/migration-guide",
    "app-migration": DOCS + "apps/developer-platform/build-apps/migrate-an-app/overview",
}

# The two pages disagree on which platformVersion is "current". Both versions run Node.js 24
# (serverless page), so neither is flagged; new work should target the newer one.
PLATFORM_TARGET = "2026.09"
PLATFORM_NOTE = (
    "HubSpot's pages disagree on the current platformVersion: the legacy changelog says 2026.09, "
    "the migrate-an-app guide says 2026.03. Both run Node.js 24, so neither is flagged here; "
    "target 2026.09 for new work.")

# The latest official SDK releases still build legacy paths (read from the published packages).
SDK_NODE = "@hubspot/api-client"
SDK_NODE_LATEST = "14.1.3 (npm, 2026-11-02)"
SDK_PY = "hubspot-api-client"
SDK_PY_LATEST = "13.0.0 (PyPI, 2026-11-02)"
SDK_NOTE = ("the latest release, {latest}, still sends this call to {path}; "
            "updating the SDK does not fix it today, call the new endpoint directly")
# Both SDKs also ship an oauth.v3 client (/oauth/v3/token, /token/introspect, /token/revoke).
# HubSpot sunsets only v1 on 2027-02-16, so for OAuth calls it is a way out inside the SDK.
SDK_V3_NODE = "oauth.v3.advancedApi"
SDK_V3_PY = "oauth.v3.advanced_api"
SDK_NOTE_OAUTH = ("the latest release, {latest}, still sends this call to {path}; "
                  "updating the SDK does not fix it today: switch to the SDK's {v3} client "
                  "or call the new endpoint directly")


class Finding(NamedTuple):
    path: str
    line: int
    column: int
    match: str
    deadline: str      # "2027-02-16", "2027-09" (month only) or "already"
    replacement: str
    note: str
    source: str
    text: str


class Rule(NamedTuple):
    deadline: str
    pattern: "re.Pattern[str]"
    label: str
    replacement: str
    note: str
    source: str


OAUTH_V1: List[Tuple["re.Pattern[str]", str, str, str]] = [
    (re.compile(r"/oauth/v1/token\b"), "/oauth/v1/token", "POST /oauth/2026-03/token",
     "send every parameter as a form-encoded body field, not in the query string"),
    (re.compile(r"/oauth/v1/access-tokens\b"), "/oauth/v1/access-tokens", "POST /oauth/2026-03/token/introspect",
     "the token moves from the path to the body, and the response model changes"),
    (re.compile(r"/oauth/v1/refresh-tokens\b"), "/oauth/v1/refresh-tokens",
     "GET -> POST /oauth/2026-03/token/introspect; DELETE -> POST /oauth/2026-03/token/revoke",
     "the token moves from the path to the body"),
]

# Calls through the official SDKs (Node and Python spellings). Only reported when the repo
# mentions HubSpot somewhere, so a generic `automation.actions` elsewhere stays quiet.
SDK_CALLS: List[Rule] = [
    Rule("2027-02-16", re.compile(r"\boauth\.(?:tokensApi|tokens_api)\.create\b"),
         "oauth tokens create (SDK)", "POST /oauth/2026-03/token", "/oauth/v1/token", "oauth"),
    Rule("2027-02-16", re.compile(r"\boauth\.(?:accessTokensApi|access_tokens_api)\.get\b"),
         "oauth access token get (SDK)", "POST /oauth/2026-03/token/introspect",
         "/oauth/v1/access-tokens/{token}", "oauth"),
    Rule("2027-02-16", re.compile(r"\boauth\.(?:refreshTokensApi|refresh_tokens_api)\.get\b"),
         "oauth refresh token get (SDK)", "POST /oauth/2026-03/token/introspect",
         "/oauth/v1/refresh-tokens/{token}", "oauth"),
    Rule("2027-02-16", re.compile(r"\boauth\.(?:refreshTokensApi|refresh_tokens_api)\.archive\b"),
         "oauth refresh token archive (SDK)", "POST /oauth/2026-03/token/revoke",
         "/oauth/v1/refresh-tokens/{token}", "oauth"),
    Rule("2027-03-30", re.compile(r"\bcrm\.associations\.v4\b"),
         "crm.associations.v4 (SDK)", "associations API, date-based version 2026-09",
         "/crm/v4/associations", "v4"),
    Rule("2027-03-30", re.compile(r"\bautomation\.actions\b"),
         "automation.actions (SDK)", "automation actions API, date-based version 2026-09",
         "/automation/v4/actions", "v4"),
]

HCMS = Rule("2027-02-01", re.compile(r"/_hcms/api/"), "/_hcms/api/",
            "/hs/serverless/ in a developer project",
            "design manager functions stop running; requests to /_hcms/api/ fail", "serverless")

# First path segment of HubSpot REST APIs. The first group is every prefix the official
# SDKs call; the second is the older families found in HubSpot's legacy API reference.
API_PREFIXES: Set[str] = {
    "crm", "cms", "marketing", "files", "automation", "integrators", "webhooks", "settings",
    "oauth", "crm-object-schemas", "events", "communication-preferences",
    "visitor-identification", "business-units",
    "contacts", "deals", "companies", "engagements", "owners", "forms", "email", "content",
    "hubdb", "properties", "crm-associations", "comments", "url-mappings", "form-integrations",
    "submissions", "conversations", "account-info", "appinstalls", "extensions", "analytics",
    "reports", "integrations", "scheduler", "media-bridge",
}
# Prefixes shared with other well-known APIs: only the versions HubSpot uses count as bare paths
# (HubSpot analytics is v2; /analytics/v3/ is Google Analytics).
BARE_VERSIONS: Dict[str, Set[str]] = {"analytics": {"2"}}

HOST = re.compile(r"api(?:-[a-z0-9]+)?\.hub(?:api|spot)\.com(/[^\s\"'`)<>\\]*)", re.I)
VERSIONED = re.compile(r"/((?:[a-z][a-z0-9-]*/){1,3}?)v([1-4])/", re.I)
# A bare path such as "/crm/v3/objects": not preceded by a word char, dot, colon or slash,
# so it is not the tail of a URL on some other host.
BARE = re.compile(r"(?<![\w.:/-])/((?:[a-z][a-z0-9-]*/){1,3}?)v([1-4])/", re.I)
# Bare paths, SDK calls and the legacy-app hint count only in files that name HubSpot
# (a hubapi URL, the word HubSpot, an @hubspot/... import or `from hubspot import`).
HUBSPOT_WORD = re.compile(r"hubapi|hubspot", re.I)
CRM_OBJECTS_V3 = re.compile(r"^/crm/v3/objects/([A-Za-z0-9_-]+)")

PLATFORM = re.compile(r'"platformVersion"\s*:\s*"([^"]+)"')
PLATFORM_DONE = {"2023.1", "2023.2", "2025.1"}
PLATFORM_MARCH = {"2025.2"}
PACKAGE_DEP = re.compile(r'"@hubspot/api-client"\s*:\s*"([^"]*)"')
PY_DEP = re.compile(r"(?<![\w-])hubspot-api-client(?:\s*[<>=!~^]=?\s*[\w.*]+(?:\s*,\s*[<>=!~]=?\s*[\w.*]+)*)?", re.I)
PY_DEP_FILES = re.compile(r"^(requirements.*\.txt|pyproject\.toml|Pipfile|setup\.py|setup\.cfg|constraints.*\.txt)$")
OAUTH_ANY = re.compile(r"/oauth/(?:v[1-3]|20\d\d-\d\d)/|\boauth\.(?:tokensApi|tokens_api)\b")

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", ".venv", "venv", "env", "__pycache__",
    "dist", "build", ".next", ".nuxt", "target", ".tox", ".mypy_cache", ".pytest_cache",
    "coverage", ".idea", ".vscode",
}
TEXT_EXT = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rb", ".php", ".java", ".kt",
    ".kts", ".swift", ".cs", ".rs", ".dart", ".scala", ".ex", ".exs", ".lua", ".sh", ".bash",
    ".zsh", ".ps1", ".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env",
    ".properties", ".tf", ".hcl", ".sql", ".md", ".mdx", ".txt", ".html", ".hubl", ".vue",
    ".svelte", ".astro", ".liquid", ".ipynb", ".xml", ".gradle",
}
TEXT_NAMES = {"Dockerfile", "Makefile", "Procfile", "Pipfile", ".env"}
MAX_BYTES = 2_000_000


def classify_path(path: str) -> Optional[Tuple[str, str, str, str, str]]:
    """Map an API path like /crm/v4/associations to (deadline, label, replacement, note, source)."""
    for pattern, label, replacement, note in OAUTH_V1:
        if pattern.match(path):
            return "2027-02-16", label, replacement, note, "oauth"
    m = VERSIONED.match(path)
    if not m or m.group(1).split("/")[0].lower() not in API_PREFIXES:
        return None
    family, version = "/" + m.group(1).rstrip("/"), m.group(2)
    label = f"{family}/v{version}/"
    if family.lower() == "/oauth":
        target = "/oauth/2026-03/token/introspect" if "introspect" in path[:40] else "/oauth/2026-03/token"
        return ("2027-09", label, target, "numbered OAuth versions are legacy too; HubSpot recommends /oauth/2026-03",
                "legacy")
    if version == "4":
        return "2027-03-30", label, "date-based version 2026-09", "", "v4"
    obj = CRM_OBJECTS_V3.match(path)
    if obj:
        return ("2027-09", label, f"/crm/objects/2026-09/{obj.group(1)}",
                "same contract per HubSpot's migration guide; confirm the full new URL", "api-migration")
    note = "the path shape can change; some v1 and v2 endpoints have no date-based equivalent yet"
    return "2027-09", label, "date-based version 2026-09", note, "api-migration"


def _line_col(text: str, offset: int) -> Tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


def _line_text(text: str, line: int) -> str:
    return text.splitlines()[line - 1].strip()[:200]


def scan_text(text: str, path: str, hubspot_file: Optional[bool] = None) -> Iterator[Finding]:
    """Findings in one file. Bare-path and SDK-call rules run only in a file that names HubSpot."""
    if hubspot_file is None:
        hubspot_file = bool(HUBSPOT_WORD.search(text))
    seen: Set[Tuple[int, str]] = set()

    def emit(offset: int, deadline: str, label: str, replacement: str, note: str, source: str) -> Iterator[Finding]:
        line, col = _line_col(text, offset)
        if (line, label) in seen:
            return
        seen.add((line, label))
        yield Finding(path, line, col, label, deadline, replacement, note, SOURCES[source], _line_text(text, line))

    for m in HOST.finditer(text):
        hit = classify_path(m.group(1))
        if hit:
            yield from emit(m.start(1), *hit)
    if hubspot_file:
        for m in BARE.finditer(text):
            allowed = BARE_VERSIONS.get(m.group(1).split("/")[0].lower())
            if allowed is not None and m.group(2) not in allowed:
                continue
            hit = classify_path(text[m.start():m.start() + 200])
            if hit:
                yield from emit(m.start(), *hit)
        is_py = path.endswith(".py")
        latest = SDK_PY_LATEST if is_py else SDK_NODE_LATEST
        for rule in SDK_CALLS:
            if rule.source == "oauth":
                note = SDK_NOTE_OAUTH.format(latest=latest, path=rule.note,
                                             v3=SDK_V3_PY if is_py else SDK_V3_NODE)
            else:
                note = SDK_NOTE.format(latest=latest, path=rule.note)
            for m in rule.pattern.finditer(text):
                yield from emit(m.start(), rule.deadline, rule.label, rule.replacement, note, rule.source)
    for m in HCMS.pattern.finditer(text):
        yield from emit(m.start(), HCMS.deadline, HCMS.label, HCMS.replacement, HCMS.note, HCMS.source)


def scan_project_file(text: str, path: str) -> Iterator[Finding]:
    m = PLATFORM.search(text)
    if not m:
        return
    version = m.group(1)
    line, col = _line_col(text, m.start(1))
    common = dict(path=path, line=line, column=col, match=f"platformVersion {version}",
                  source=SOURCES["app-migration"], text=_line_text(text, line))
    if version in PLATFORM_DONE:
        yield Finding(deadline="already", replacement=f"platformVersion {PLATFORM_TARGET}",
                      note="already sunset: builds and deploys are blocked, functions run Node.js 18 or 20 "
                           "without security updates; run hs project migrate, then redeploy", **common)
    elif version in PLATFORM_MARCH:
        yield Finding(deadline="2027-03", replacement=f"platformVersion {PLATFORM_TARGET}",
                      note="supported through March 2027", **common)


def scan_dependency_file(text: str, path: str, name: str) -> Iterator[Finding]:
    if name == "package.json":
        hits = [(m.start(), f"{SDK_NODE} {m.group(1)}", SDK_NODE_LATEST) for m in PACKAGE_DEP.finditer(text)]
    elif PY_DEP_FILES.match(name):
        hits = [(m.start(), m.group(0).replace(" ", ""), SDK_PY_LATEST) for m in PY_DEP.finditer(text)]
    else:
        return
    for offset, label, latest in hits:
        line, col = _line_col(text, offset)
        yield Finding(path, line, col, label, "2027-09", "direct calls to date-based 2026-09 endpoints",
                      f"the latest release, {latest}, still builds v3, v4 and /oauth/v1 paths, so every "
                      "call made through it is a legacy call", SOURCES["legacy"], _line_text(text, line))


def iter_files(root: str) -> Iterator[str]:
    if os.path.isfile(root):
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            ext = os.path.splitext(name)[1].lower()
            if ext in TEXT_EXT or name in TEXT_NAMES or name.startswith(".env"):
                yield os.path.join(dirpath, name)


def _has_project_above(path: str, root: str) -> bool:
    """True if hsproject.json sits in the file's folder or any folder above it, up to root."""
    root = os.path.abspath(root if os.path.isdir(root) else os.path.dirname(root))
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isfile(os.path.join(d, "hsproject.json")):
            return True
        if d == root or os.path.dirname(d) == d:
            return False
        d = os.path.dirname(d)


def scan_path(root: str) -> List[Finding]:
    files: List[Tuple[str, str, str]] = []
    for path in iter_files(root):
        try:
            if os.path.getsize(path) > MAX_BYTES:
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        rel = os.path.relpath(path, root) if os.path.isdir(root) else path
        files.append((path, rel, text))

    out: List[Finding] = []
    legacy_app: Optional[Finding] = None
    for path, rel, text in files:
        name = os.path.basename(path)
        hubspot_file = bool(HUBSPOT_WORD.search(text))
        out.extend(scan_text(text, rel, hubspot_file))
        if name == "hsproject.json":
            out.extend(scan_project_file(text, rel))
        out.extend(scan_dependency_file(text, rel, name))
        parent = os.path.basename(os.path.dirname(path))
        if (name == "serverless.json" and parent.endswith(".functions") and '"appFunctions"' not in text
                and not _has_project_above(path, root)):
            out.append(Finding(rel, 1, 1, "design manager function folder", "2027-02-01",
                               "a function in a developer project (served from /hs/serverless/)",
                               "functions in this folder stop running; HubSpot can't migrate them for you",
                               SOURCES["serverless"], _line_text(text, 1) if text.strip() else ""))
        if legacy_app is None and hubspot_file and not _has_project_above(path, root):
            m = OAUTH_ANY.search(text)
            if m:
                line, col = _line_col(text, m.start())
                legacy_app = Finding(rel, line, col, "OAuth app without hsproject.json", "2027-09",
                                     "a Projects-based app (hs app migrate)",
                                     "if this is a public app created before June 23, 2026, it is a legacy app: "
                                     "it loses support and becomes eligible for Marketplace delisting",
                                     SOURCES["legacy"], _line_text(text, line))
    if legacy_app:
        out.append(legacy_app)
    return out


def deadline_date(deadline: str) -> dt.date:
    """Exact dates as given; month-only deadlines count from the 1st; 'already' sorts first."""
    if deadline == "already":
        return dt.date.min
    if len(deadline) == 7:
        return dt.date.fromisoformat(deadline + "-01")
    return dt.date.fromisoformat(deadline)


def days_left(deadline: str, today: dt.date) -> Optional[int]:
    return None if deadline == "already" else (deadline_date(deadline) - today).days


def heading(deadline: str, today: dt.date) -> str:
    if deadline == "already":
        return "Already sunset"
    left = days_left(deadline, today)
    assert left is not None
    when = f"{left} days left" if left > 0 else ("today" if left == 0 else f"passed {-left} days ago")
    if len(deadline) == 7:
        month = deadline_date(deadline).strftime("%B %Y")
        return f"Deadline {month} (HubSpot gives no day; counted from {deadline}-01, {when})"
    return f"Deadline {deadline} ({when})"


def wrap(line: str, width: Optional[int], indent: str) -> List[str]:
    """Break a line at spaces so it fits the terminal. Words longer than the width (URLs, long paths) stay whole."""
    if not width or len(line) <= width:
        return [line]
    return textwrap.wrap(line, width=width, subsequent_indent=indent,
                         break_long_words=False, break_on_hyphens=False) or [line]


def heading_lines(title: str, hits: int, width: Optional[int]) -> List[str]:
    """Too wide for the terminal: the count stays on the first line, the bracket moves to the next."""
    line = f"{title}: {hits} hit(s)"
    if not width or len(line) <= width or " (" not in title:
        return [line]
    head, bracket = title.split(" (", 1)
    return wrap(f"{head}: {hits} hit(s)", width, "    ") + wrap(f"    ({bracket}", width, "     ")


def hit_lines(f: Finding, width: Optional[int]) -> List[str]:
    """Too wide for the terminal: the replacement moves under the match, starting with "->"."""
    line = f"  {f.path}:{f.line}:{f.column}  {f.match}  ->  {f.replacement}"
    if not width or len(line) <= width:
        return [line]
    return (wrap(f"  {f.path}:{f.line}:{f.column}  {f.match}", width, "    ")
            + wrap(f"    ->  {f.replacement}", width, "        "))


def render_text(findings: Sequence[Finding], today: dt.date, width: Optional[int] = None) -> str:
    lines: List[str] = []
    if not findings:
        lines.extend(wrap(f"No HubSpot 2027 deadline hits found (data checked {DATA_CHECKED}).", width, ""))
    for deadline in sorted({f.deadline for f in findings}, key=deadline_date):
        group = [f for f in findings if f.deadline == deadline]
        lines.append("")
        lines.extend(heading_lines(heading(deadline, today), len(group), width))
        for f in group:
            lines.extend(hit_lines(f, width))
            if f.note:
                lines.extend(wrap(f"      note: {f.note}", width, " " * 12))
    sources = sorted({f.source for f in findings})
    if sources:
        lines.append("")
        lines.append(f"Sources (checked {DATA_CHECKED}):")
        lines.extend(f"  {s}" for s in sources)
    lines.append("")
    lines.extend(wrap("Not visible in code: Node.js 20 custom code actions in workflows, legacy private apps, "
                      "and runtime calls. Check Development > Migrations and Development > Legacy apps in HubSpot.",
                      width, ""))
    lines.extend(wrap(f"platformVersion: {PLATFORM_NOTE}", width, ""))
    lines.append(f"  {SOURCES['legacy']}")
    lines.append(f"  {SOURCES['app-migration']}")
    return "\n".join(lines).lstrip("\n") + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Find code hit by HubSpot's 2027 deadlines: two that break calls, three that end support.")
    p.add_argument("paths", nargs="*", default=["."], help="files or directories to scan (default: .)")
    p.add_argument("--json", action="store_true", help="print findings as JSON")
    p.add_argument("--fail-within", type=int, metavar="DAYS",
                   help="exit 1 if any hit has a deadline within DAYS days (or already passed)")
    p.add_argument("--today", help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    findings: List[Finding] = []
    for root in args.paths:
        if not os.path.exists(root):
            print(f"hubspot_check: no such path: {root}", file=sys.stderr)
            return 2
        findings.extend(scan_path(root))
    findings.sort(key=lambda f: (deadline_date(f.deadline), f.path, f.line, f.column))

    if args.json:
        print(json.dumps({"checked": DATA_CHECKED, "platform_note": PLATFORM_NOTE,
                          "findings": [f._asdict() for f in findings]}, indent=2))
    else:
        # In a terminal, long lines break at spaces to fit its width; piped output keeps one finding per line.
        width = shutil.get_terminal_size().columns if sys.stdout.isatty() else None
        sys.stdout.write(render_text(findings, today, width))

    if args.fail_within is not None:
        for f in findings:
            left = days_left(f.deadline, today)
            if left is None or left <= args.fail_within:
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
