"""Deterministic extractive candidates. Editorial approval supplies commercial permission."""

import re


def fragments(body: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"\n[ \t]*\n(?:[ \t]*\n)*", body)
        if part.strip()
    ]


def candidates(parts, features):
    patterns = [
        (
            feature.key,
            re.compile(
                r"(?<!\w)(?:"
                + "|".join(re.escape(s) for s in feature.terms)
                + r")(?!\w)"
            ),
        )
        for feature in features
    ]
    for number, part in enumerate(parts, 1):
        # A long paragraph may contain conditions. Let the editor select an exact excerpt.
        if len(part) > 4000:
            continue
        folded = part.casefold()
        for key, pattern in patterns:
            if pattern.search(folded):
                yield number, key, part
