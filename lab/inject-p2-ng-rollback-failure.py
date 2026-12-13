"""Add rollback test faults to a disposable copy of the patched daemon source."""

import argparse
from pathlib import Path


BEFORE_APPLY = "\tif (admission && !call_codec_direction_begin(call, peak)) {"
AFTER_APPLY = "\tg_clear_pointer(&prepared_ports, g_hash_table_destroy);\n\tif (!ret) {"
BEFORE_SETTLEMENT = "\tif (admission) {\n\t\tbool confirmed = !ret && opmode == OP_ANSWER && final;"


def reject(stage, opmode):
    return (
        f'\tif (!ret && admission && transaction == 2 && opmode == {opmode}\n'
        f'\t\t\t&& !str_cmp(&flags.call_id, "p2-rollback-{stage}")) {{\n'
        f'\t\tilog(LOG_NOTICE, "lab rollback fault: {stage}");\n\t\tret = -1;\n\t}}\n'
    )


def instrument(source):
    contents = source.read_text(encoding="utf-8")
    if "lab rollback fault:" in contents:
        raise ValueError("Source is already instrumented")
    before_apply_fault = (
        '\tif (admission && transaction == 2 && opmode == OP_OFFER\n'
        '\t\t\t&& !str_cmp(&flags.call_id, "p2-rollback-before-apply")) {\n'
        '\t\tilog(LOG_NOTICE, "lab rollback fault: before-apply");\n'
        '\t\tif (reserved_here)\n\t\t\tcall_release_codec_transcoding(call);\n'
        '\t\terrstr = "Error rewriting SDP";\n\t\tgoto out;\n\t}\n'
    )
    after_apply, before_render = AFTER_APPLY.split("\n", 1)
    replacements = (
        (BEFORE_APPLY, before_apply_fault + BEFORE_APPLY),
        (AFTER_APPLY, after_apply + "\n" + reject("offer-applied", "OP_OFFER")
         + reject("answer-applied", "OP_ANSWER") + before_render),
        (BEFORE_SETTLEMENT, reject("answer-rendered", "OP_ANSWER") + BEFORE_SETTLEMENT),
    )
    for anchor, replacement in replacements:
        if contents.count(anchor) != 1:
            raise ValueError(f"Expected exactly one source boundary matching {anchor.strip()!r}")
        contents = contents.replace(anchor, replacement, 1)
    source.write_text(contents, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable daemon/call_interfaces.c")
    args = parser.parse_args()
    instrument(args.source)
