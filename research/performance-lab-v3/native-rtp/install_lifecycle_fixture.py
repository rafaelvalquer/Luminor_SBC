#!/usr/bin/env python3
"""Inclui a barreira de teste apenas na árvore temporária da build P6."""

from pathlib import Path
import shutil


HERE = Path(__file__).resolve().parent
source = Path("daemon/media_socket.c")
text = source.read_text(encoding="utf-8")
before, callback = text.split("static void stream_fd_readable(int fd, void *p) {\n", 1)
body, rest = callback.split("\nstatic void stream_fd_recv(", 1)
anchor = "\t\t__stream_fd_readable(&phc);"
if body.count(anchor) != 1 or "struct luminor_media_batch" not in before:
    raise ValueError("Fonte candidata divergente para a barreira P6")
body = body.replace(anchor, "\t\tint checkpoint = luminor_lifecycle_select(batch, buf, ret);\n" + anchor
                    + "\n\t\tif (checkpoint >= 0)\n\t\t\tluminor_lifecycle_checkpoint(checkpoint, batch, fd);")
shutil.copyfile(HERE / "lifecycle_checkpoint.inc", source.with_name("lifecycle_checkpoint.inc"))
source.write_text(before + '#include "lifecycle_checkpoint.inc"\n\nstatic void stream_fd_readable(int fd, void *p) {\n'
                  + body + "\nstatic void stream_fd_recv(" + rest, encoding="utf-8")
