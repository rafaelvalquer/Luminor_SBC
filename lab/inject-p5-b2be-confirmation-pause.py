"""Pause a tagged SIP fixture after B2BE confirmation and before B2BL publication."""

import argparse
from pathlib import Path


CONFIRM = "\t\t\t\t\tdlg->state = B2B_CONFIRMED;\n"
HANDOFF = (
    "\t\t\t\t\tB2BE_LOCK_RELEASE(htable, hash_index);\n\n"
    "\t\t\t\t\tif(add_infof && add_infof(logic_key.s?&logic_key:0, b2b_key,"
)
NOTICE = "LAB B2BE confirmed before B2BL publication"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable patched OpenSIPS 3.6.10 tree")
    parser.add_argument("--seconds", required=True, type=int, choices=(5, 15))
    args = parser.parse_args()

    entities = args.source / "modules" / "b2b_entities" / "dlg.c"
    logic = args.source / "modules" / "b2b_logic" / "b2b_logic.c"
    source = entities.read_text()
    if (
        source.count(HANDOFF) != 1
        or source.count(CONFIRM) != 1
        or NOTICE in source
        or "b2b_abandon_initial_setup_v1" not in source
        or "B2B setup cleaner preserved confirmed initial dialog" not in logic.read_text()
    ):
        parser.error("expected the uninstrumented OpenSIPS 3.6.10 W2 setup handoff")
    confirmation = source.index(CONFIRM) + len(CONFIRM)
    handoff = source.index(HANDOFF)
    if handoff <= confirmation or source[confirmation:handoff].count("B2BE_LOCK_"):
        parser.error("expected confirmation under the entity lock immediately before handoff")

    unlock, callback = HANDOFF.split("\n\n")
    hook = f"""\t\t\t\t\tif (to_tag.len == sizeof("lab-hold-confirm") - 1 &&
\t\t\t\t\t\t\t!memcmp(to_tag.s, "lab-hold-confirm", to_tag.len)) {{
\t\t\t\t\t\tunsigned int remaining = {args.seconds};
\t\t\t\t\t\tLM_NOTICE("{NOTICE}\\n");
\t\t\t\t\t\twhile (remaining)
\t\t\t\t\t\t\tremaining = sleep(remaining);
\t\t\t\t\t\tLM_NOTICE("LAB B2BE confirmation pause finished\\n");
\t\t\t\t\t}}
"""
    entities.write_text(
        "#include <unistd.h>\n" + source.replace(HANDOFF, unlock + "\n\n" + hook + "\n" + callback)
    )


if __name__ == "__main__":
    main()
