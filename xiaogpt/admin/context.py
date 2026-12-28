"""Short extractive summaries of older turns. Never stored outside the current channel."""

import re

CHAR_LIMIT = 600
TURN_LIMIT = 12
CLAUSES = re.compile(r"(?<=[。？！!?；;\n])")
PRIORITY = re.compile(
    r"决定|确定|改为|改成|换成|取消|最后|选择|就选|不要|别用|不能|必须|需要|计划|目标|准备|预算|约定|"
    r"记得|名字|叫做|只要|最晚|至少|最多|建议|结论|推荐|\d+(?:点|月|日|元|天|人|小时)"
)


def excerpt(text, limit):
    parts = [s.strip() for s in CLAUSES.split(text) if s.strip()]
    if not parts:
        return ""
    # Prefer constraints, dates and decisions over filler. Keep the original order.
    ranked = sorted(range(len(parts)), key=lambda i: (not PRIORITY.search(parts[i]), i))
    chosen = {}
    left = limit
    for index in ranked:
        part = parts[index]
        if len(part) <= left:
            chosen[index] = part
            left -= len(part)
        elif not chosen:
            # Spoken input often has no punctuation. Preserve a late decision.
            match = PRIORITY.search(part)
            if match and match.end() >= limit - 1:
                start = min(max(0, match.start() - 10), len(part) - limit + 1)
                if start + limit - 1 == len(part):
                    return "…" + part[start:]
                return "…" + part[start : start + limit - 2] + "…"
            return part[: limit - 1] + "…"
    return "".join(chosen[i] for i in sorted(chosen))


def condense(summary, row):
    """Keep the record ID to invalidate compressed context on deletion."""
    if row["id"] is None:
        return
    item = {
        "question": excerpt(row["question"], 56),
        "answer": excerpt(row["answer"], 64),
    }
    summary.append((row["id"], item))
    while (
        len(summary) > TURN_LIMIT
        or sum(len(item["question"]) + len(item["answer"]) for _, item in summary)
        > CHAR_LIMIT
    ):
        summary.pop(0)
