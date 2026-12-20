"""Read the Windows host's native core, SMT and L3 affinity masks."""

import ctypes
from datetime import datetime, timezone
import json
import struct
import sys


def relationships(kind):
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise RuntimeError("the topology reader requires native Windows amd64")
    api = ctypes.WinDLL("kernel32", use_last_error=True).GetLogicalProcessorInformationEx
    api.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
    api.restype = ctypes.c_int
    size = ctypes.c_ulong()
    if api(kind, None, ctypes.byref(size)) or ctypes.get_last_error() != 122 or not 0 < size.value <= 1024**2:
        raise ctypes.WinError(ctypes.get_last_error())
    buffer = ctypes.create_string_buffer(size.value)
    if not api(kind, buffer, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    if size.value > len(buffer):
        raise ValueError("Windows reported a topology larger than its buffer")
    yield from decode_records(buffer.raw[:size.value], kind)


def decode_records(data, kind):
    cache = kind == 2  # RelationCache. RelationProcessorCore is zero.
    count_offset, mask_offset = (38, 40) if cache else (30, 32)
    offset = 0
    while offset < len(data):
        relation, size = struct.unpack_from("<II", data, offset)
        if relation != kind or not mask_offset + 16 <= size <= len(data) - offset:
            raise ValueError("invalid Windows processor record")
        count, = struct.unpack_from("<H", data, offset + count_offset)
        if cache and count == 0 and size == mask_offset + 16:
            count = 1  # Legacy CACHE_RELATIONSHIP contains one GroupMask.
        if not 1 <= count <= (size - mask_offset) // 16:
            raise ValueError("invalid Windows processor group count")
        level = data[offset + 8]
        if not cache or level == 3:
            for group_index in range(count):
                mask, group = struct.unpack_from("<QH", data, offset + mask_offset + 16 * group_index)
                cpus = [cpu for cpu in range(64) if mask & (1 << cpu)]
                if not cpus:
                    raise ValueError("empty Windows processor affinity")
                details = {"bytes": struct.unpack_from("<I", data, offset + 12)[0]} if cache else {"smt": bool(level & 1)}
                yield {"grupo": group, "cpus": cpus, **details}
        offset += size


def main():
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as cpu:
        model = winreg.QueryValueEx(cpu, "ProcessorNameString")[0].strip()
    result = {"schema": 1, "escopo": "topologia nativa do host Windows",
              "coleta_utc": datetime.now(timezone.utc).isoformat(), "fonte": "GetLogicalProcessorInformationEx",
              "modelo": model, "nucleos": list(relationships(0)), "cache_l3": list(relationships(2))}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
