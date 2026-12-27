#!/usr/bin/env python3
"""Suspend the CDR onreply route for the two tagged P5 laboratory calls."""

import argparse
from pathlib import Path


MARKER = "onreply_route[luminor_cdr_reply] {"
ROUTES = r'''onreply_route[luminor_cdr_reply] {
    if (is_method("INVITE") && $rs >= 200 && $rs < 300) {
        if ($tt == "lab-hold-confirm") {
            xlog("L_NOTICE", "LAB async reply suspend tag=$tt\n");
            async(sleep(7), luminor_lab_resume_reply);
        }
        if ($tt == "lab-normal-confirm") {
            xlog("L_NOTICE", "LAB async reply suspend tag=$tt\n");
            async(usleep(150000), luminor_lab_resume_reply);
        }
    }
    route(luminor_lab_cdr_reply);
}

route[luminor_lab_resume_reply] {
    xlog("L_NOTICE", "LAB async reply resume tag=$tt\n");
    route(luminor_lab_cdr_reply);
}

route[luminor_lab_cdr_reply] {'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="disposable copy of opensips.cfg")
    args = parser.parse_args()
    config = args.config.read_text(encoding="utf-8")
    if config.count(MARKER) != 1 or "luminor_lab_resume_reply" in config:
        parser.error("expected exactly one unmodified luminor_cdr_reply route")
    args.config.write_text(config.replace(MARKER, ROUTES), encoding="utf-8")


if __name__ == "__main__":
    main()
