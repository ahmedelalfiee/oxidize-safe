import re


def slugify(title: str, max_len: int) -> str:
    words = re.findall(r"\w+", title.lower())
    return "-".join(words)[:max_len]
