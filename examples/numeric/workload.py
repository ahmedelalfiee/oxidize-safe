"""A realistic caller: a small metrics job.

It buckets this year's event timestamps into minutes, hours and days, and turns
average ratings (each from three reviews) into star counts. Real data like this
never contains a negative timestamp, a negative width or an exact .5 average.
"""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(__file__))
import original  # noqa: E402

random.seed(7)
YEAR_START = 1_767_225_600  # 2026-01-01T00:00:00Z

if __name__ == "__main__":
    buckets = {}
    for _ in range(2000):
        ts = YEAR_START + random.randrange(0, 365 * 86400)
        for width in (60, 3600, 86400):
            key = (width, original.time_bucket(ts, width))
            buckets[key] = buckets.get(key, 0) + 1

    stars = {}
    for _ in range(2000):
        avg = sum(random.randint(1, 5) for _ in range(3)) / 3
        s = original.round_score(avg)
        stars[s] = stars.get(s, 0) + 1

    print(f"{len(buckets)} buckets, star histogram {dict(sorted(stars.items()))}")
