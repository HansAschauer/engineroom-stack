"""Is a version affected? Advisories are written by hand, so their version fields are messy.

Real examples:  ">= v3.0.0, <= v3.7.22"            one branch
                "<= 9.1.3, <= 9.0.7, <= 8.1.11"    one upper limit per branch
                ">= 33.0.0, >= 34.0.0"             the upper limits are in the "patched" field: "33.0.11, 34.0.6"
                "28.0.13, 29.0.10" / ">= 28.0.0"   both fields swapped
                "<934ee98cebea..."                 a Git commit, which says nothing about a version
"""
import re

TOKEN = re.compile(r"(<=|>=|=>|=<|<|>|=)?\s*(?<![\w.-])v?(\d+(?:\.\d+)+(?:-[0-9A-Za-z][0-9A-Za-z.]*)?)(?![\w-])")
Key = tuple  # numbers, then "is it a final release", then the pre-release text


def key(version: str) -> Key:
    numbers, _, suffix = version.partition("-")
    parts = [int(n) for n in numbers.split(".")]
    while len(parts) < 4:
        parts.append(0)
    pre_release = re.match(r"(?i)(alpha|beta|rc|ea|pre|dev)", suffix)
    order = tuple(int(p) if p.isdigit() else -1 for p in re.split(r"\D+", suffix) if p) if pre_release else ()
    return (tuple(parts), 0 if pre_release else 1, suffix[:2].lower() if pre_release else "", order)


def normalise(text: str) -> str:
    text = re.sub(r"\b(\d+(?:\.\d+)+)\s+and (?:below|earlier|prior)", r"<= \1", text or "")
    text = re.sub(r"\b(\d+(?:\.\d+)+)\s+and (?:above|later)", r">= \1", text)
    text = re.sub(r"v?(\d+(?:\.\d+)+)\s+-\s+v?(\d+(?:\.\d+)+)", r">= \1, <= \2", text)
    return re.sub(r"\b(\d+(?:\.\d+)*)\.x\b", r">= \1.0", text)


def tokens(text: str) -> list[tuple[str, str]]:
    swap = {"=>": ">=", "=<": "<=", "=": ""}
    return [(swap.get(op, op), version) for op, version in TOKEN.findall(normalise(text))]


def fits(version: Key, operator: str, limit: Key) -> bool:
    return {"<": version < limit, "<=": version <= limit, ">": version > limit, ">=": version >= limit}[operator]


def same_branch(one: str, other: str, depth: int) -> bool:
    return key(one)[0][:depth] == key(other)[0][:depth]


def fixed_in_own_branch(version: str, patched: list[str]) -> bool:
    """Advisories often have one line per branch: "< 8.4.27" and "< 8.5.12". 8.4.29 is below the second limit, but fixed."""
    own = [key(fix) for text in patched for _, fix in tokens(text) if same_branch(version, fix, 2)]
    return bool(own) and key(version) >= max(own)


def nearest_fix(version: str, patched: list[str]) -> str:
    """The fix in our own branch, or else the lowest one above our version."""
    above = sorted({fix for text in patched for _, fix in tokens(text) if key(fix) > key(version)}, key=key)
    return next((fix for fix in above if same_branch(version, fix, 2)), above[0] if above else "")


def has_upper_limit(vulnerable: str, patched: str) -> bool:
    return bool(tokens(patched)) or any(op.startswith("<") or not op for op, _ in tokens(vulnerable))


def affected(version: str, vulnerable: str, patched: str) -> bool | None:
    """True, False, or None if the advisory cannot be read."""
    limits, fixes = tokens(vulnerable), tokens(patched)
    if limits and fixes and all(not op for op, _ in limits) and all(op.startswith(">") for op, _ in fixes):
        limits, fixes = fixes, limits  # both fields swapped
    if not limits:
        return None
    mine = key(version)
    fixed_versions = [v for _, v in fixes]

    # One group per branch: (lower limit or None, upper limit or None)
    groups: list[list] = []
    for operator, limit in limits:
        if not operator:  # a single version: read it as "this branch, up to the fix"
            groups.append([(">=", ".".join(limit.split("-")[0].split(".")[:2]) + ".0"), None if fixes else ("<=", limit)])
        elif operator.startswith(">"):
            groups.append([(operator, limit), None])
        elif groups and groups[-1][1] is None:
            groups[-1][1] = (operator, limit)
        else:
            groups.append([None, (operator, limit)])

    # Several upper limits without lower ones: each counts for its own branch, only the oldest one for everything before.
    open_ended = [group for group in groups if group[0] is None]
    if len(open_ended) > 1:
        oldest = min(open_ended, key=lambda group: key(group[1][1]))
        for group in open_ended:
            if group is not oldest:
                group[0] = (">=", ".".join(group[1][1].split("-")[0].split(".")[:2]) + ".0")

    lower_limits = [key(group[0][1]) for group in groups if group[0]]
    for lower, upper in groups:
        if lower and not fits(mine, lower[0], key(lower[1])):
            continue
        if upper:
            if fits(mine, upper[0], key(upper[1])):
                return True
            continue
        # No upper limit given: the next branch's start or the fix for our own branch ends it.
        if any(key(lower[1]) < other <= mine for other in lower_limits):
            continue
        depth = 2 if any(same_branch(version, fix, 2) for fix in fixed_versions) else 1
        own_fixes = [fix for fix in fixed_versions if same_branch(version, fix, depth)]
        if own_fixes:
            if mine < max(key(fix) for fix in own_fixes):
                return True
        elif not fixed_versions or mine < max(key(fix) for fix in fixed_versions):
            return True
    return False
