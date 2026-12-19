"""Fail the conditional recovery termination callback in a lab build."""

from pathlib import Path
import sys


path = Path(sys.argv[1]) / "modules/b2b_logic/logic.c"
source = path.read_text()
point = """int b2bl_terminate_recovery_v1(str *key, const str *entity_key,
		enum b2b_entity_type type, const str *callid)
{
	char key_storage[sizeof("4294967295.4294967295")];
	str safe_key = {key_storage, 0};"""
replacement = point + """

	/* Lab-only fault: leave the recovery timer and media deletion intact. */
	if (getenv("LUMINOR_LAB_RECOVERY_TERMINATION_FAILURE")) {
		LM_NOTICE("luminor lab conditional recovery termination unavailable tick=%u\\n",
			get_ticks());
		return -1;
	}"""
assert source.count(point) == 1
path.write_text(source.replace(point, replacement))
