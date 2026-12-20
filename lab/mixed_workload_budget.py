"""Shared bounds for the isolated native mixed workload."""

MAX_CALLS_PER_CLASS = 5100
MAX_CAPS_PER_CLASS = 80
MAX_DURATION_S = 1800
MIB = 1024**2
EXTENDED_CALLS = 2400
LARGE_CAPTURE_CALLS = 9000
EXTENDED_ANALYSIS_S = 120


def endpoint_span(calls):
    if not 1 <= calls <= MAX_CALLS_PER_CLASS:
        raise ValueError("call count outside the supported class budget")
    # Each leg has its own source address. SIPp allocates an RTP/RTCP port pair
    # for each dialog and can advance past a port rejected by bind().
    return max(2499, 2 * calls + 99)


def qualification_capture_mib(calls):
    if not 2 <= calls <= 2 * MAX_CALLS_PER_CLASS:
        raise ValueError("call count outside the native qualification budget")
    return max(256, (calls + 7) // 8 + 64)


if __name__ == "__main__":
    print(MAX_CALLS_PER_CLASS, MAX_CAPS_PER_CLASS, EXTENDED_CALLS, EXTENDED_ANALYSIS_S,
          LARGE_CAPTURE_CALLS, MAX_DURATION_S)
