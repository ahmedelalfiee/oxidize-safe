"""Two small numeric functions that look trivial to port to Rust.

Both are the kind of thing that sits in a hot loop (metrics pipelines, scoring)
and both hide a difference between Python and Rust arithmetic.
"""


def time_bucket(seconds: int, width: int) -> int:
    """Start of the bucket `seconds` falls into, e.g. width=3600 for hourly buckets."""
    return seconds // width * width


def round_score(score: float) -> int:
    """Round an average rating to a whole star."""
    return round(score)
