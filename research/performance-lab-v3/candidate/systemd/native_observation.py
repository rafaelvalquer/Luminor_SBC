"""Valida observação contínua do Windows e do WSL durante o executor instalado."""
from datetime import datetime
from pathlib import Path
import time


class Observation:
    def __init__(self, directory):
        self.logs = (directory / "internal.tsv", directory / "external.tsv")
        self.last_checked = 0.0

    def epochs(self, path):
        raw = path.read_bytes()
        rows = raw.splitlines(keepends=True)
        epochs = []
        marker = "\twindows+other-wsl" if path == self.logs[1] else ""
        for row in rows:
            if not row.endswith(b"\n"):
                raise RuntimeError(f"observação incompleta em {path.name}")
            stamp, separator, flags = row.decode("utf-8").rstrip("\r\n").partition("\t")
            if not separator or flags != "\t".join(("quiet", "")) + marker:
                raise RuntimeError(f"concorrência ou observação indeterminada em {path.name}")
            observed = datetime.fromisoformat(stamp)
            if observed.utcoffset() is None:
                raise RuntimeError(f"observação sem fuso em {path.name}")
            epoch = observed.timestamp()
            if epochs and not 0 < epoch - epochs[-1] <= 15:
                raise RuntimeError(f"cadência inválida em {path.name}")
            epochs.append(epoch)
        return epochs

    def check(self, *, force=False):
        if not force and time.monotonic() - self.last_checked < 0.5:
            return
        for path in self.logs:
            epochs = self.epochs(path)
            if not epochs or not 0 <= time.time() - epochs[-1] <= 15:
                raise RuntimeError(f"observação ausente ou vencida em {path.name}")
        self.last_checked = time.monotonic()

    def cover(self, start, stop):
        deadline = time.monotonic() + 15
        while True:
            self.check(force=True)
            histories = [self.epochs(path) for path in self.logs]
            if any(epochs[0] > start for epochs in histories):
                raise RuntimeError("observação começou depois do lançamento")
            if all(epochs[-1] >= stop for epochs in histories):
                return {
                    "status": "PASS_OBSERVATION_COVERAGE",
                    "window_epoch": [start, stop],
                    "coverage": {path.name: {"samples": len(epochs), "max_gap_s":
                                 max(right - left for left, right in zip(epochs, epochs[1:]))}
                                 for path, epochs in zip(self.logs, histories, strict=True)},
                }
            if time.monotonic() >= deadline:
                raise RuntimeError("observação deixou de cobrir o fim da janela")
            time.sleep(0.25)


def installed_observation():
    path = Path("/run/luminor-observations")
    return Observation(path) if path.is_dir() else None
