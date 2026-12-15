"""Use a política AUTO do candidato com o binário da rodada isolada."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


if __name__ == "__main__":
    binary, config = sys.argv[1:]
    loader = spec_from_file_location("rtpengine_runtime", Path("installer/rtpengine-runtime.py"))
    runtime = module_from_spec(loader)
    loader.loader.exec_module(runtime)
    runtime.LUMINOR_RTPENGINE = Path(binary)
    runtime.LUMINOR_RTPENGINE_MANIFEST = Path("auto-runtime.sha256")
    sys.argv = [sys.argv[0], config]
    runtime.main()
