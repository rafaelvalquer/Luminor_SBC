#!/usr/bin/env python3
"""Render an opt-in OpenSIPS runtime file for the direct-call latency lab."""

import argparse
from pathlib import Path
import re


MODULES = """
loadmodule "httpd.so"
loadmodule "prometheus.so"
modparam("httpd", "ip", "127.0.0.1")
modparam("httpd", "port", 18888)
modparam("httpd", "buf_size", 16384)
modparam("httpd", "conn_timeout", 2)
modparam("prometheus", "group_mode", 1)
modparam("prometheus", "statistics", "UAS_transactions UAC_transactions 2xx_transactions 3xx_transactions 4xx_transactions 5xx_transactions 6xx_transactions inuse_transactions received_replies local_replies")
modparam("prometheus", "statistics", "routing_setup_samples routing_setup_microseconds routing_setup_discarded_clock routing_setup_discarded_window routing_setup_bin_1ms routing_setup_bin_5ms routing_setup_bin_20ms routing_setup_bin_100ms routing_setup_bin_2000ms")
"""
INTAKE = 'modparam("prometheus", "statistics", "rcv_requests rcv_replies drop_requests drop_replies err_requests err_replies waiting_udp")\n'
DESTINATION = "    # BEGIN destination policy"
DIRECT_SETUP = '''    if (!b2b_init_request("top hiding")) {
        if ($T_reply_code < 200) {
            send_reply(503, "Call Setup Unavailable");
        }
    }
    exit;'''
CONFLICT = re.compile(
    r'^\s*(?:(?:include_file|import_file)\b|loadmodule\s+"(?:[^"\n]+/)?'
    r'(?:httpd|prometheus|pi_http|statistics|luminor_monotonic|mi_[A-Za-z0-9_]+)\.so")',
    re.MULTILINE,
)


def render(profile, statistics, *, intake=False):
    if (profile.count("\nroute {") != 1 or profile.count(DESTINATION) != 1 or
            profile.count(DIRECT_SETUP) != 1 or profile.count("b2b_init_request(") != 1):
        raise ValueError("expected a compiled direct-call profile")
    if CONFLICT.search(profile) or "luminor_routing_timing_" in profile:
        raise ValueError("profile already contains conflicting instrumentation or imports")
    modules = MODULES + (INTAKE if intake else "")
    profile = profile.replace("\nroute {", f"\n{modules}\n{statistics}\nroute {{", 1)
    profile = profile.replace(DESTINATION, "    route(luminor_routing_timing_begin);\n" + DESTINATION, 1)
    finish = DIRECT_SETUP.removesuffix("    }\n    exit;") + """        exit;
    }
    route(luminor_routing_timing_finish);
    exit;"""
    return profile.replace(DIRECT_SETUP, finish, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("statistics_fragment", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--intake", action="store_true")
    args = parser.parse_args()
    try:
        runtime = render(args.profile.read_text(), args.statistics_fragment.read_text(), intake=args.intake)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(runtime)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
