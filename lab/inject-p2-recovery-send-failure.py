"""Instrument the TM preparation boundary for the isolated lab only."""

from pathlib import Path
import sys

root = Path(sys.argv[1]) / "modules/tm"
file = root / "uac.c"
source = file.read_text()
needle = "\t/* run the local route */\n"
inject = '''	/* Isolated bench instrumentation. */
	if (getenv("LUMINOR_LAB_LOCAL_SEND_FAILURE") && (dialog->T_flags & T_UAC_TRANSPORT_PENDING) &&
			method->len == INVITE_LEN && !memcmp(method->s, INVITE, INVITE_LEN)) {
		LM_NOTICE("luminor lab local send failure hash=%u label=%u\\n",
			new_cell->hash_index, new_cell->label);
		usleep(900000);
		new_cell->flags |= T_BLOCK_LOCAL_REQUEST_FLAG;
	}
'''
assert source.count(needle) == 1
file.write_text(source.replace(needle, inject + needle))

file = root / "h_table.c"
source = file.read_text()
point = "\tstruct proxy_l *p;\n\n\tif ( has_tran_tmcbs( dead_cell, TMCB_TRANS_DELETED) )"
assert source.count(point) == 1
source = source.replace(point, '''	struct proxy_l *p;
	struct sip_msg *uas = dead_cell->uas.request;
	unsigned int cseq;

	if (getenv("LUMINOR_LAB_LOCAL_SEND_FAILURE") && !is_local(dead_cell) && uas &&
			uas->REQ_METHOD == METHOD_INVITE && uas->callid && uas->cseq &&
			get_cseq(uas) && str2int(&get_cseq(uas)->number, &cseq) == 0 &&
			(cseq == 41 || cseq == 51))
		LM_NOTICE("luminor lab tm uas destroy hash=%u label=%u cseq=%u refs=%u callid=%.*s\\n",
			dead_cell->hash_index, dead_cell->label, cseq, dead_cell->ref_count,
			uas->callid->body.len, uas->callid->body.s);

	if ( has_tran_tmcbs( dead_cell, TMCB_TRANS_DELETED) )''')
release = '''	if (is_local(dead_cell) && !dead_cell->nr_of_outgoings &&
			dead_cell->uac[0].request.buffer.s)
		shm_free_bulk(dead_cell->uac[0].request.buffer.s);'''
assert source.count(release) == 1
file.write_text(source.replace(release, '''	if (is_local(dead_cell) && !dead_cell->nr_of_outgoings &&
			dead_cell->uac[0].request.buffer.s) {
		shm_free_bulk(dead_cell->uac[0].request.buffer.s);
		if (getenv("LUMINOR_LAB_LOCAL_SEND_FAILURE") && (dead_cell->flags & T_BLOCK_LOCAL_REQUEST_FLAG))
			LM_NOTICE("luminor lab tm uac buffer freed hash=%u label=%u refs=%u branches=%d\\n",
				dead_cell->hash_index, dead_cell->label, dead_cell->ref_count, dead_cell->nr_of_outgoings);
	}'''))
