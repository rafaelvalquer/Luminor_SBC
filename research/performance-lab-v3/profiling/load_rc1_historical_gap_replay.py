"""Select the archived auditor and force its isolated header instrumentation."""
import importlib.util
from pathlib import Path
import sys

overlay, program = map(Path, sys.argv[1:3])
sys.path.insert(0, str(program.parent))
spec = importlib.util.spec_from_file_location("audit_p4_rtp_headers", overlay / "audit_p4_rtp_headers.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

import audit_clock_lifecycle

if audit_clock_lifecycle.audit_headers is not module.audit or Path(audit_clock_lifecycle.__file__) != program:
    raise SystemExit("historical auditor did not load the selected instrumented module")
print(f"HEADER_OVERLAY {module.__file__}", file=sys.stderr, flush=True)
sys.argv = [str(program), *sys.argv[3:]]
raise SystemExit(audit_clock_lifecycle.main())