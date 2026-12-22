"""Collect bounded, untrusted intent metadata. No URLs from prose are requested."""
import re
import subprocess

BODY_LIMIT = 4096
COMMIT_LIMIT = 10
ISSUE_LIMIT = 3
_HIDDEN = re.compile(r"<!--.*?(?:-->|$)|(?:```|~~~).*?(?:```|~~~|$)|`[^`\n]+`", re.S)
_REFS = re.compile(
    r"(?i)(?<![\w/.-])(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?|related\s+to)\s*:?\s*"
    r"(?:(?:https://github\.com/)?([a-z0-9_-]+/[\w.-]+)(?:/issues/|#)|#)"
    r"([1-9][0-9]{0,9})(?![\w/…])"
)
_PRIVATE = re.compile(r"-----BEGIN [^-\n]*PRIVATE KEY-----.*?(?:-----END [^-\n]*PRIVATE KEY-----|$)", re.S)
_SECRET = re.compile(
    r"(?i)(?:(?:authorization|cookie|secret|password|passwd|token|api[-_ ]?key|access[_-]?key)"
    r"[\w-]{0,48}[\"']?\s*[:=]|\bbearer\s+\S+|(?:github_pat_|gh[pousr]_|sk-|glpat-|xox[baprs]-)[\w-]{8,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\b[a-z]{1,16}://[^/\s]*@|https?://\S+\?)"
)


def clean(value, limit):
    value = _PRIVATE.sub("[已隐藏]", value or "")
    value = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", value)
    safe = "\n".join("[已隐藏]" if _SECRET.search(line) else line for line in value.splitlines()).strip()
    return safe if len(safe) <= limit else safe[:limit - 1] + "…"


def capture(pr, repo, comparison, api):
    body = clean(pr.get("body"), BODY_LIMIT)
    notes, commits, issues = [], [], []
    # The comparison is keyed by both SHAs, unlike a moving branch's commit list.
    for entry in comparison.get("commits", [])[:COMMIT_LIMIT]:
        message = entry["commit"]["message"].partition("\n")[0]
        commits.append({"sha": entry["sha"], "subject": clean(message, 240)})
    if not commits:
        notes.append("未取得提交摘要。")
    elif comparison.get("total_commits", len(commits)) > len(commits):
        notes.append(f"仅展示前 {len(commits)} 条提交摘要。")

    seen = set()
    for match in _REFS.finditer(_HIDDEN.sub(" ", body)):
        owner_repo, number = match.groups()
        if owner_repo and owner_repo.lower() != repo.lower():
            if "跨仓 Issue 未读取。" not in notes:
                notes.append("跨仓 Issue 未读取。")
            continue
        if number in seen:
            continue
        if len(issues) >= ISSUE_LIMIT:
            notes.append(f"仅查询前 {ISSUE_LIMIT} 个关联 Issue。")
            break
        seen.add(number)
        issue = {"number": int(number)}
        try:
            row = api(f"repos/{repo}/issues/{number}", optional=True)
            expected = f"https://github.com/{repo}/issues/{number}"
            if (row.get("number") != int(number) or "pull_request" in row
                    or row.get("html_url", "").lower() != expected.lower()):
                raise ValueError("issue identity mismatch")
            issue.update(title=clean(row["title"], 240), body=clean(row.get("body"), 768))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
            issue["unavailable"] = "未取得同仓 Issue，可能无权限、已转移或引用的是 PR。"
        issues.append(issue)
    return dict(body=body, commits=commits, issues=issues, notes=notes)
