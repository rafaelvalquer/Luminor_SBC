"""Instrument the OpenSIPS candidate for the isolated allocation-failure gate."""

from pathlib import Path
import sys

path = Path(sys.argv[1]) / "modules/b2b_entities/dlg.c"
source = path.read_text()
entry = "int b2b_prescript_f(struct sip_msg *msg, void *uparam)"
body = source.index(entry)
end = source.index("\nrun_cb:", body)
before, prescript, after = source[:body], source[body:end], source[end:]
guard = '''static int lab_allocation_fails(struct sip_msg *msg, const char *point)
{
	const char *selected = getenv("LUMINOR_LAB_RECOVERY_ALLOC");
	unsigned int cseq;

	if (!selected || strcmp(selected, point) != 0 ||
			!msg->cseq || !get_cseq(msg) ||
			str2int(&get_cseq(msg)->number, &cseq) < 0 || cseq != 41)
		return 0;
	LM_NOTICE("luminor lab allocation failure at %s\\n", point);
	return 1;
}

'''
for indentation, leg in (("\t\t", "cancel"), ("\t", "invite")):
    items = (
        ("ctx = b2b_get_context();", f'ctx = lab_allocation_fails(msg, "{leg}-ctx") ? NULL : b2b_get_context();'),
        ("if (dlg->logic_key.s && pkg_str_dup(&ctx->b2bl_key, &dlg->logic_key) < 0) {",
         f'if (dlg->logic_key.s && (lab_allocation_fails(msg, "{leg}-key") ||\n'
         f"{indentation}\t\tpkg_str_dup(&ctx->b2bl_key, &dlg->logic_key) < 0)) {{"),
    )
    for old, new in items:
        old, new = f"\n{indentation}{old}", f"\n{indentation}{new}"
        assert prescript.count(old) == 1, (leg, old)
        prescript = prescript.replace(old, new)
path.write_text(before + guard + prescript + after)
