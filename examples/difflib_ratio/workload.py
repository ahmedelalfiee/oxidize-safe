"""A realistic caller: a CLI "did you mean?" suggester.

Every mistyped command is compared against every known command with
`original.ratio`. This is the kind of traffic a recording captures: short,
ASCII, and nothing like the inputs that break naive ports.
"""

import keyword
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import original  # noqa: E402

COMMANDS = sorted(set(keyword.kwlist) | {
    "install", "uninstall", "upgrade", "freeze", "list", "show", "search", "download",
    "wheel", "hash", "check", "config", "cache", "index", "inspect", "debug", "help",
    "commit", "checkout", "branch", "rebase", "merge", "status", "stash", "fetch", "push", "pull",
})

TYPOS = [
    "instal", "unistall", "upgarde", "frezee", "lsit", "shwo", "serach", "donwload", "wheell",
    "comit", "chekout", "brnach", "rebsae", "mrege", "stauts", "stahs", "fecth", "psuh", "pul",
    "improt", "retrun", "lamda", "yeild", "contineu", "brek", "classs", "defn", "whiel", "fro",
]


def suggest(word: str, n: int = 3) -> list[str]:
    scored = sorted(((original.ratio(word, c), c) for c in COMMANDS), reverse=True)
    return [c for score, c in scored[:n] if score >= 0.6]


if __name__ == "__main__":
    for typo in TYPOS:
        print(f"{typo:>10} -> {', '.join(suggest(typo)) or '(no suggestion)'}")
