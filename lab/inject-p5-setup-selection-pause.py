"""Pause a claimed initial INVITE reply in a disposable OpenSIPS source tree."""

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--seconds", required=True, type=int, choices=(5, 12))
    args = parser.parse_args()

    path = args.source / "modules" / "tm" / "t_reply.c"
    timer = path.with_name("timer.c")
    source = path.read_text()
    timer_source = timer.read_text()
    marker = "\t/* acknowledge negative INVITE replies ASAP!"
    removal = "\tremove_from_hash_table_unsafe(  p_cell );\n"
    if source.count(marker) != 1 or "int setup_claim = 0;" not in source:
        parser.error("expected the OpenSIPS 3.6.10 P5 laboratory patch")
    if timer_source.count(removal) != 1 or "static int late_cleanup_idx" not in timer_source:
        parser.error("expected the OpenSIPS 3.6.10 P5 laboratory WAIT handler")
    if "LAB holding claimed response before TM selection" in source or "LAB setup TM removed" in timer_source:
        parser.error("the laboratory pause is already installed")

    hook = f"""\tif (setup_claim > 0 &&
\t\t\tget_to(p_msg)->tag_value.len == sizeof("lab-hold-confirm") - 1 &&
\t\t\t!memcmp(get_to(p_msg)->tag_value.s, "lab-hold-confirm",
\t\t\t\tsizeof("lab-hold-confirm") - 1)) {{
\t\tLM_NOTICE("LAB holding claimed response before TM selection hash=%u label=%u\\n",
\t\t\tt->hash_index, t->label);
\t\tsleep({args.seconds});
\t}}

"""
    path.write_text("#include <unistd.h>\n" + source.replace(marker, hook + marker))
    # The WAIT deadline may already be cleared when the cell leaves the table.
    timer.write_text(timer_source.replace(removal, removal + """\
\tif (late_cleanup_idx >= 0 && t_ctx_get_ptr(p_cell, late_cleanup_idx))
\t\tLM_NOTICE("LAB setup TM removed hash=%u label=%u\\n",
\t\t\tp_cell->hash_index, p_cell->label);
"""))


if __name__ == "__main__":
    main()
