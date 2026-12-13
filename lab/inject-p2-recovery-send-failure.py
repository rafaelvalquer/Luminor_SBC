"""Instrument the TM preparation boundary for the isolated lab only."""

from pathlib import Path
import sys

file = Path(sys.argv[1]) / "modules/tm/uac.c"
source = file.read_text()
needle = "\t/* run the local route */\n"
inject = '''	/* Isolated bench instrumentation. */
	if (getenv("LUMINOR_LAB_LOCAL_SEND_FAILURE") && (dialog->T_flags & T_UAC_TRANSPORT_PENDING) &&
			method->len == INVITE_LEN && !memcmp(method->s, INVITE, INVITE_LEN)) {
		LM_NOTICE("luminor lab local send failure\\n");
		usleep(900000);
		new_cell->flags |= T_BLOCK_LOCAL_REQUEST_FLAG;
	}
'''
assert source.count(needle) == 1
file.write_text(source.replace(needle, inject + needle))
