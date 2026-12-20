"""Build a passive transaction-lifetime observer in an offline lab source tree."""

import argparse
from pathlib import Path


OBSERVER = r'''/* Preserve the identity by value across free_cell(). */
struct lab_tm_destroyed_invite {
	char call_id[256];
	unsigned int refs, hash, label, cseq;
	int local;
};

static int lab_tm_get_header(str *value, const char *prefix, int prefix_len,
		const str *buffer)
{
	uintptr_t start = (uintptr_t)buffer->s, address = (uintptr_t)value->s;

	if (!buffer->s || buffer->len <= 0 || !value->s || value->len < prefix_len ||
			address < start || address - start > (size_t)buffer->len ||
			(size_t)value->len > (size_t)buffer->len - (address - start) ||
			memcmp(value->s, prefix, prefix_len))
		return -1;
	value->s += prefix_len;
	value->len -= prefix_len;
	trim(value);
	return 0;
}

static int lab_tm_capture_invite(struct cell *cell, struct lab_tm_destroyed_invite *out)
{
	struct sip_msg *request = cell->uas.request;
	str call_id, cseq;
	int i;

	out->local = !!is_local(cell);
	if (!is_invite(cell))
		return -1;
	if (out->local) {
		if (!cell->nr_of_outgoings)
			return -1;
		call_id = cell->callid;
		cseq = cell->cseq_n;
		if (lab_tm_get_header(&call_id, "Call-ID:", sizeof("Call-ID:") - 1,
					&cell->uac[0].request.buffer) < 0 ||
				lab_tm_get_header(&cseq, "CSeq:", sizeof("CSeq:") - 1,
					&cell->uac[0].request.buffer) < 0)
			return -1;
	} else {
		if (!request || !request->callid || !request->cseq || !get_cseq(request))
			return -1;
		call_id = request->callid->body;
		cseq = get_cseq(request)->number;
	}
	if (!call_id.s || call_id.len <= 0 || (size_t)call_id.len >= sizeof(out->call_id) ||
			!cseq.s || cseq.len <= 0 || str2int(&cseq, &out->cseq) < 0)
		return -1;
	for (i = 0; i < call_id.len; i++)
		if ((unsigned char)call_id.s[i] < 0x21 || (unsigned char)call_id.s[i] > 0x7e)
			return -1;
	memcpy(out->call_id, call_id.s, call_id.len);
	out->call_id[call_id.len] = '\0';
	out->refs = cell->ref_count;
	out->hash = cell->hash_index;
	out->label = cell->label;
	return 0;
}

'''


def instrument(source):
    header = '#include "config.h"'
    function = "static void delete_cell( struct cell *p_cell, int unlock )"
    release = (
        '\t\tLM_DBG("delete transaction %p\\n", p_cell );\n'
        "\t\tfree_cell( p_cell );"
    )
    replacement = r'''		struct lab_tm_destroyed_invite record;
		int observed = lab_tm_capture_invite(p_cell, &record) == 0;

		LM_DBG("delete transaction %p\n", p_cell);
		free_cell(p_cell);
		if (observed)
			LM_NOTICE("luminor lab tm destroyed role=%s callid=%s cseq=%u refs=%u hash=%u label=%u\n",
				record.local ? "uac" : "uas", record.call_id, record.cseq,
				record.refs, record.hash, record.label);'''
    for before, after in (
        (header, "#include <stdint.h>\n\n" + header),
        (function, OBSERVER + function),
        (release, replacement),
    ):
        if source.count(before) != 1:
            raise ValueError("unexpected OpenSIPS TM source at observer insertion point")
        source = source.replace(before, after)
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_tree", type=Path)
    args = parser.parse_args()
    timer = args.source_tree / "modules" / "tm" / "timer.c"
    timer.write_text(instrument(timer.read_text(encoding="utf-8")), encoding="utf-8")
