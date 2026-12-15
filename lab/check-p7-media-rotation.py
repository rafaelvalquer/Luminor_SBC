"""Rotate the disposable r1/m1 journal and prove the media worker closed its old descriptor."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import time

from opensips_statistics import request_mi, sample_statistics
from prometheus_ingestion import SIP_JOB, prom_query


MEDIA_METRICS = {
    f"rtp_relay:media_observations_{suffix}" for suffix in (
        "enqueued", "queue_busy", "queue_full", "queue_closed", "evi_unavailable", "evi_error", "evi_ok"
    )
}


def check_counters(directory, complete):
    expected = dict.fromkeys(MEDIA_METRICS, 0)
    expected["rtp_relay:media_observations_enqueued"] = complete
    expected["rtp_relay:media_observations_evi_ok"] = complete
    actual = sample_statistics(directory, MEDIA_METRICS)
    if actual != expected:
        raise AssertionError(f"unexpected publication counters: {actual}")
    return actual


def rotate(directory, parent, scrape_during):
    if not re.fullmatch(r"/dev/shm/luminor-media-concurrent\.[A-Za-z0-9]+", str(directory)):
        raise ValueError("the test journal must be in the disposable SIP fixture")
    current = Path("/proc/self/ns/net").stat().st_ino
    if current != Path(f"/proc/{parent}/ns/net").stat().st_ino:
        raise ValueError("the OpenSIPS process is outside the fixture namespace")

    helpers = runpy.run_path(str(Path(__file__).with_name("check-routing-live-rotation.py")))
    descendants, no_open_inode, rename, await_condition = (
        helpers[name] for name in ("descendants", "no_open_inode", "rename", "await_condition")
    )
    open_sips = descendants(parent)
    (worker,) = [
        process["PID"] for process in request_mi(directory, "ps")["Processes"]
        if process["Type"] == "Luminor media writer"
    ]
    assert worker != parent and worker in open_sips
    journal = directory / "routing"
    original = journal.read_bytes()
    info = journal.stat()
    predecessor = (info.st_dev, info.st_ino)
    assert not no_open_inode({worker: open_sips[worker]}, predecessor), "media writer never opened predecessor"

    during = []

    def reopen(inode):
        assert inode == predecessor
        assert descendants(parent) == open_sips, "the OpenSIPS process tree changed before reopen"
        if scrape_during:
            # The predecessor is pending and the media worker still holds its descriptor.
            assert journal.with_name("routing.pending").stat().st_ino == inode[1]
            assert not no_open_inode({worker: open_sips[worker]}, inode)
            during.extend(wait_for_scrapes(4, after=time.time()))
        request_mi(directory, "evi_flat_rotate", {"path_to_file": str(journal)})
        await_condition(lambda: descendants(parent) == open_sips and no_open_inode(open_sips, inode),
                        "OpenSIPS did not retire all predecessor descriptors", seconds=5)

    before = check_counters(directory, 4)
    manifest = helpers["recovery"].resume(journal, open_sips[parent], rename, reopen)
    assert journal.stat().st_size == 0
    assert journal.with_name("routing.sealed").read_bytes() == original
    return {
        "writer_pid": worker,
        "predecessor_closed": True,
        "predecessor_sha256": sha256(original).hexdigest(),
        "rotation": manifest,
        "counters": before,
        "scrapes_during_exchange": during,
    }


def history(series, at=None):
    selector = f'{series}{{job="{SIP_JOB}"}}[45s]'
    if at is not None:
        selector += f" @ {at:.3f}"
    entries = prom_query(selector)
    if not entries:
        return []
    (entry,) = entries
    return entry["values"]


def wait_for_scrapes(complete, after=0):
    publication = "luminor_sbc_sip_rtp_relay_media_observations_evi_ok_total"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            samples = [sample for sample in history(publication) if sample[0] >= after]
            if len(samples) >= 2 and all(value == str(complete) for _, value in samples[-2:]):
                return samples[-2:]
        except OSError:
            pass
        time.sleep(.25)
    raise RuntimeError(f"no two continuous Prometheus scrapes at {complete} observations")


def verify_scrape_history():
    at = time.time()
    series = {name: history(f"luminor_sbc_sip_rtp_relay_{name.split(':', 1)[1]}_total", at)
              for name in sorted(MEDIA_METRICS)}
    publication = series["rtp_relay:media_observations_evi_ok"]
    steps = [int(value) for _, value in publication]
    assert sorted(steps) == steps and {0, 4, 8} <= set(steps), steps
    assert publication[-1][1] == "8"
    first, last = publication[0][0], publication[-1][0]
    health = [(stamp, value) for stamp, value in history("up", at) if first <= stamp <= last]
    assert health == [(stamp, "1") for stamp, _ in publication], health
    assert all(stamp - previous <= 1.5 for (previous, _), (stamp, _) in zip(health, health[1:])), health
    for name, samples in series.items():
        assert [stamp for stamp, _ in samples] == [stamp for stamp, _ in publication], name
        if name.endswith("_enqueued"):
            enqueued = [int(value) for _, value in samples]
            assert sorted(enqueued) == enqueued and {0, 4, 8} <= set(enqueued) and enqueued[-1] == 8, name
        elif not name.endswith("_evi_ok"):
            assert all(value == "0" for _, value in samples), name
    return {"up": health, "media_observations": series}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--rotate", type=int, metavar="PARENT_PID")
    mode.add_argument("--count", type=int, metavar="COMPLETE")
    mode.add_argument("--scrape", type=int, metavar="COMPLETE")
    mode.add_argument("--trace", action="store_true")
    parser.add_argument("--scrape-during", action="store_true")
    args = parser.parse_args()
    if args.scrape_during and args.rotate is None:
        parser.error("--scrape-during requires --rotate")
    if args.rotate is not None:
        report = rotate(args.directory.resolve(strict=True), args.rotate, args.scrape_during)
    elif args.count is not None:
        report = check_counters(args.directory, args.count)
    elif args.scrape is not None:
        report = wait_for_scrapes(args.scrape)
    else:
        report = verify_scrape_history()
    print(json.dumps(report, indent=2, sort_keys=True))
