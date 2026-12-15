"""Verify the reclamation of one abandoned ticket after the attendant reaps both producers."""

from hashlib import sha256
import json
from pathlib import Path
import sys


def verify(proof):
    log = (proof / "opensips.log").read_text(encoding="utf-8")
    lines = log.splitlines()
    (skip,) = [index for index, line in enumerate(lines)
               if "media writer skipped 1 abandoned reservations after producer exit" in line]
    producers = [index for index, line in enumerate(lines)
                 if "[Luminor media test producer] terminated" in line]
    assert len(producers) == 2 and max(producers) < skip, producers
    (origin_exit,) = [index for index, line in enumerate(lines)
                      if "P7 fixture producer exits without publishing" in line]
    (published,) = [index for index, line in enumerate(lines)
                    if "P7 fixture published the second media slot" in line]
    assert published < origin_exit < skip
    journal = (proof / "routing").read_bytes()
    expected = [
        "m1", "fixture-node", "0123456789abcdef0123456789abcdef",
        "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "2", "1700000200", "0",
        "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
        "-", "7", "1204", "0", *(["-"] * 9),
    ]
    assert journal == ("|".join(expected) + "\n").encode("ascii"), journal
    return {"reaped_producers": len(producers), "abandoned_reservations": 1,
            "original_ticket_2_published": 1, "journal_sha256": sha256(journal).hexdigest()}


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), indent=2, sort_keys=True))
