"""Normalize m1 facts from native Routing Trace records or PostgreSQL."""

import json
from pathlib import Path
import re
import sys


def normalized(facts):
    return json.dumps(facts, sort_keys=True, separators=(',', ':'))


def media_rows(path):
    rows = {}
    for line in Path(path).read_text().splitlines():
        if not line.startswith("m1|"):
            continue
        fields = line.split("|")
        assert len(fields) == 21
        _, node, boot, call, attempt, sec, usec, digest = fields[:8]
        assert re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", node)
        assert re.fullmatch(r"[a-f0-9]{32}", boot)
        assert re.fullmatch(r"[a-f0-9]{64}", call) and re.fullmatch(r"[a-f0-9]{64}", digest)
        key = (node, boot, call, attempt)
        assert key not in rows and int(attempt) > 0
        observed = int(sec) * 1_000_000 + int(usec)
        facts = dict(attempt=int(attempt), observed_us=observed, ng_session_sha256=digest,
                     ingress={}, egress={})
        if fields[8] != '-':
            facts['ng_branch'] = fields[8]
        for index, (leg, stream) in enumerate((('ingress', 'rtp'), ('ingress', 'rtcp'),
                                               ('egress', 'rtp'), ('egress', 'rtcp'))):
            counters = fields[9 + index * 3:12 + index * 3]
            if counters != ['-'] * 3:
                values = tuple(map(int, counters))
                assert all(value >= 0 for value in values)
                facts[leg][stream] = dict(zip(('packets', 'bytes', 'errors'), values, strict=True))
        assert facts['ingress'] or facts['egress']
        rows[key] = (str(observed), normalized(facts))
    return rows


if __name__ == "__main__":
    if sys.argv[1:] == ['--sql']:
        for line in sys.stdin:
            *key, facts = line.rstrip('\n').split('|', 5)
            print('|'.join((*key, normalized(json.loads(facts)))))
    else:
        rows = {}
        for journal in sys.argv[1:]:
            current = media_rows(journal)
            assert not rows.keys() & current.keys()
            rows.update(current)
        for key, values in sorted(rows.items()):
            print("|".join((*key, *values)))
