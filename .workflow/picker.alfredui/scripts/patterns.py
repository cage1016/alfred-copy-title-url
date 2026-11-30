"""Pattern parsing, site-specific extractors, keyword substitution, and dataview row builders."""

import json
import re
from typing import Optional

DEFAULT_PATTERNS = """{title}
[{title}]({url})
{title} - {url}
{url}
{surl}
{title} - {surl}
[{title}]({surl})
=HYPERLINK("{url}", "{title}")"""

_BRACE_TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_LEGACY_KEYWORD_RE = re.compile(r"title|surl|url")


def parse_patterns(raw: str) -> list[str]:
    """Parse newline-separated patterns, skipping empty lines and # comments."""
    source = raw.strip() if raw and raw.strip() else DEFAULT_PATTERNS
    result = []
    for line in source.splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        result.append(item)
    return result


def parse_site_rules(raw: str) -> list[dict]:
    """Parse optional JSON array of site-specific rules; ignore invalid JSON gracefully."""
    text = (raw or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def match_site_rules(raw_rules: str, title: str, url: str) -> list[tuple[str, str, dict[str, str]]]:
    """Return matched (rule_label, pattern, extracted_fields) tuples for the current tab."""
    matched: list[tuple[str, str, dict[str, str]]] = []
    for rule in parse_site_rules(raw_rules):
        url_regex = rule.get("url_regex")
        if not isinstance(url_regex, str) or not url_regex:
            continue
        try:
            url_match = re.search(url_regex, url)
        except re.error:
            continue
        if not url_match:
            continue

        extracted = {k: (v or "").strip() for k, v in url_match.groupdict().items()}

        title_regex = rule.get("title_regex")
        if isinstance(title_regex, str) and title_regex:
            try:
                title_match = re.search(title_regex, title)
            except re.error:
                continue
            if not title_match:
                continue
            extracted.update({k: (v or "").strip() for k, v in title_match.groupdict().items()})

        rule_label = str(rule.get("label") or rule.get("name") or "").strip()
        rule_patterns = rule.get("patterns")
        if not isinstance(rule_patterns, list):
            continue
        for pat in rule_patterns:
            if isinstance(pat, str) and pat.strip():
                matched.append((rule_label, pat.strip(), extracted))
    return matched


def pattern_needs_surl(pattern: str) -> bool:
    if "{surl}" in pattern:
        return True
    return not _BRACE_TOKEN_RE.search(pattern) and "surl" in pattern


def any_pattern_needs_surl(
    patterns: list[str],
    site_matches: Optional[list[tuple[str, str, dict[str, str]]]] = None,
) -> bool:
    if any(pattern_needs_surl(p) for p in patterns):
        return True
    if site_matches and any(pattern_needs_surl(p) for _, p, _ in site_matches):
        return True
    return False


def format_pattern(
    pattern: str,
    title: str,
    url: str,
    surl: str = "",
    extra: Optional[dict[str, str]] = None,
) -> str:
    """Single-pass substitution supporting {title}/{url}/{surl}/{custom} and legacy bare keywords."""
    values: dict[str, str] = {
        "title": title,
        "surl": surl,
        "url": url,
    }
    if extra:
        values.update(extra)

    if _BRACE_TOKEN_RE.search(pattern):
        return _BRACE_TOKEN_RE.sub(
            lambda m: values[m.group(1)] if m.group(1) in values else m.group(0),
            pattern,
        )

    # Legacy fallback for patterns without {braces} (e.g. "[title](url)")
    return _LEGACY_KEYWORD_RE.sub(lambda m: values[m.group(0)], pattern)


def _make_row(
    uid: str,
    display_pattern: str,
    pattern: str,
    title: str,
    url: str,
    service: str,
    surl: Optional[str],
    shorten_error: Optional[str],
    extra: Optional[dict[str, str]] = None,
    badge_prefix: str = "",
) -> dict[str, str]:
    needs_surl = pattern_needs_surl(pattern)
    if needs_surl:
        if surl:
            preview = format_pattern(pattern, title, url, surl, extra=extra)
            badge = f"Shortened ({service}) · {len(preview)} chars"
        elif shorten_error:
            preview = format_pattern(pattern, title, url, f"<shorten failed: {shorten_error}>", extra=extra)
            badge = f"{service} failed"
        else:
            preview = format_pattern(pattern, title, url, f"<shortening via {service}…>", extra=extra)
            badge = f"Shortening via {service}…"
    else:
        preview = format_pattern(pattern, title, url, extra=extra)
        badge = f"{len(preview)} chars"

    if badge_prefix:
        badge = f"{badge_prefix} · {badge}"

    return {
        "uid": uid,
        "row_pattern.text": display_pattern,
        "row_preview.text": preview,
        "pattern": pattern,
        "extra": json.dumps(extra, ensure_ascii=False) if extra else "",
        "preview": preview,
        "badge": badge,
        "keywords": f"{display_pattern} {preview}",
    }


def build_rows(
    patterns: list[str],
    title: str,
    url: str,
    service: str,
    surl: Optional[str] = None,
    shorten_error: Optional[str] = None,
    site_rules_raw: str = "",
) -> list[dict[str, str]]:
    """Build Alfred UI dataview rows with matched site rules pinned at top."""
    rows: list[dict[str, str]] = []

    for idx, (rule_label, pat, extra) in enumerate(match_site_rules(site_rules_raw, title, url)):
        display = f"[{rule_label}] {pat}" if rule_label else pat
        rows.append(
            _make_row(
                uid=f"site-{idx}",
                display_pattern=display,
                pattern=pat,
                title=title,
                url=url,
                service=service,
                surl=surl,
                shorten_error=shorten_error,
                extra=extra,
                badge_prefix=rule_label,
            )
        )

    for idx, pattern in enumerate(patterns):
        rows.append(
            _make_row(
                uid=f"pattern-{idx}",
                display_pattern=pattern,
                pattern=pattern,
                title=title,
                url=url,
                service=service,
                surl=surl,
                shorten_error=shorten_error,
            )
        )
    return rows
