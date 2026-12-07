"""Set short transaction timeouts in a generated, isolated lab configuration."""

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("mode", choices=("relay-timeout", "answer-timeout", "answer-silent"))
    args = parser.parse_args()
    config = args.config.read_text()
    if args.mode == "answer-silent":
        anchor = 'modparam("b2b_entities", "db_mode", 0)\n'
        replacement = 'modparam("tm", "fr_timeout", 2)\n' + anchor
    else:
        anchor = 'modparam("rtpengine", "rtpengine_sock", "udp:127.0.0.1:2223")\n'
        replacement = (anchor + 'modparam("rtpengine", "rtpengine_retr", 1)\n'
                       'modparam("rtpengine", "rtpengine_disable_tout", 1)\n')
    if config.count(anchor) != 1:
        raise SystemExit("Expected one set of isolated OpenSIPS timeout parameters")
    args.config.write_text(config.replace(anchor, replacement))


if __name__ == "__main__":
    main()
