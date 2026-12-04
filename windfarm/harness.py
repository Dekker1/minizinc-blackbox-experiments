"""Shared plumbing between the MiniZinc runs and the baseline runs.

Baselines are not MiniZinc, so `mzn_bench.schedule` cannot run them. Rather than
grow a second analysis path, baselines write the *same* files mzn-bench writes --
`{row}_{config}_sol.yml` and `{row}_{config}_stats.yml` with the same keys -- so
`mzn-bench collect-objectives`, `collect-statistics` and `plot-primal-integral`
work across both without knowing the difference.

Row numbering matches mzn-bench: the first data row of instances.csv is row 1.
"""

from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path

from ruamel.yaml import YAML

yaml = YAML(typ="safe")
yaml.default_flow_style = False

# mzn-bench writes these on every solution and every stats file.
STANDARD_KEYS = ["configuration", "problem", "model", "data_file", "status", "time"]


@dataclass
class Instance:
    row: int
    problem: str
    model: str
    data_file: str

    @property
    def model_files(self) -> list[Path]:
        return [Path(f) for f in self.model.split(":") if f]

    @property
    def data_files(self) -> list[Path]:
        return [Path(f) for f in self.data_file.split(":") if f]


def read_instances(path: Path) -> list[Instance]:
    with path.open() as f:
        reader = csv.reader(f, dialect="unix")
        next(reader)  # header
        return [Instance(i, r[0], r[1], r[2]) for i, r in enumerate(reader, start=1)]


def write_instances(path: Path, rows: list[tuple[str, str, str]]) -> None:
    with path.open("w") as f:
        w = csv.writer(f, dialect="unix")
        w.writerow(["problem", "model", "data_file"])
        w.writerows(rows)


@dataclass
class ResultWriter:
    """Streams solutions the way mzn-bench does, so primal-integral plots work.

    `record` is called every time a method finds a new incumbent; `close` writes
    the statistics file. `status` follows minizinc-python's names so that
    `mzn-bench report-status` can read the result.
    """

    output_dir: Path
    instance: Instance
    configuration: str
    extra_stats: dict = field(default_factory=dict)
    # Distinguishes the *files* two writers produce without changing the
    # "configuration" value recorded inside them. Needed whenever more than one
    # run shares (row, configuration) -- multiple seeds of one baseline method,
    # say -- since otherwise they'd all open the same path. Concurrently (as on a
    # SLURM array, where every seed is its own task) that corrupts the file with
    # interleaved writes; even run one after another it is silent data loss, only
    # the last writer's result survives `open(path, "w")` truncating the rest.
    # Defaults to `configuration`, which reproduces mzn-bench's own naming when
    # there is only ever one writer per (row, configuration) -- true for the
    # MiniZinc side, which this must stay compatible with.
    file_id: str | None = None

    def __post_init__(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        stem = f"{self.instance.row}_{self.file_id or self.configuration}"
        self._sol_path = self.output_dir / f"{stem}_sol.yml"
        self._stats_path = self.output_dir / f"{stem}_stats.yml"
        self._sol_file = self._sol_path.open("w")
        self._start = time.perf_counter()
        self._best: float | None = None
        self._n = 0
        self._closed = False

    @property
    def _base(self) -> dict:
        return {
            "problem": self.instance.problem,
            "model": self.instance.model,
            "data_file": self.instance.data_file,
            "configuration": self.configuration,
        }

    def record(self, objective: float, solution: dict | None = None) -> None:
        entry = self._base | {
            "status": "SATISFIED",
            "time": time.perf_counter() - self._start,
            "solution": (solution or {}) | {"objective": objective},
        }
        yaml.dump([entry], self._sol_file)
        self._sol_file.flush()
        self._best = objective
        self._n += 1

    def close(self, status: str = "SATISFIED", **stats) -> None:
        # Idempotent: callers usually close explicitly with extra statistics, and
        # then __exit__ closes again. First call wins, so the extras survive.
        if self._closed:
            return
        self._closed = True
        self._sol_file.close()
        out = self._base | {
            "status": status if self._n else "UNKNOWN",
            "time": time.perf_counter() - self._start,
            "nSolutions": self._n,
            **self.extra_stats,
            **stats,
        }
        if self._best is not None:
            out["objective"] = self._best
        with self._stats_path.open("w") as f:
            yaml.dump(out, f)

    def __enter__(self) -> ResultWriter:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.close(status="ERROR", error=f"{exc_type.__name__}: {exc}")
        else:
            self.close()


def demo() -> None:
    """Round-trip check: what we write must read back as mzn-bench expects."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        write_instances(d / "instances.csv", [("p", "m.mzn", "a.dzn:b.dzn")])
        (inst,) = read_instances(d / "instances.csv")
        assert inst.row == 1 and inst.problem == "p"
        assert [f.name for f in inst.data_files] == ["a.dzn", "b.dzn"]

        with ResultWriter(d, inst, "baseline-random") as w:
            w.record(10.0, {"x": [1, 2]})
            w.record(7.0, {"x": [3, 4]})

        sols = yaml.load((d / "1_baseline-random_sol.yml").read_text())
        assert len(sols) == 2, sols
        assert sols[1]["solution"]["objective"] == 7.0
        assert set(STANDARD_KEYS) - {"time"} <= set(sols[0])

        stats = yaml.load((d / "1_baseline-random_stats.yml").read_text())
        assert stats["objective"] == 7.0 and stats["nSolutions"] == 2
        assert set(STANDARD_KEYS) <= set(stats)

        # Two writers sharing (row, configuration) -- e.g. two seeds of one
        # baseline method -- must not collide. Without file_id both would open
        # "1_baseline-random_sol.yml": concurrently that corrupts it with
        # interleaved writes, sequentially the second truncates the first's
        # result away with no error at all.
        with ResultWriter(d, inst, "baseline-random", file_id="baseline-random-seed0") as w0:
            w0.record(1.0, {"x": [9]})
        with ResultWriter(d, inst, "baseline-random", file_id="baseline-random-seed1") as w1:
            w1.record(2.0, {"x": [8]})
        assert (d / "1_baseline-random-seed0_sol.yml").exists()
        assert (d / "1_baseline-random-seed1_sol.yml").exists()
        assert (d / "1_baseline-random_sol.yml").exists()  # the file_id-less one from above
        # Both still self-report the shared "configuration", not the file_id --
        # that is what lets analysis group seeds together instead of splitting
        # each into its own row.
        for seed_file in ("1_baseline-random-seed0_stats.yml", "1_baseline-random-seed1_stats.yml"):
            assert yaml.load((d / seed_file).read_text())["configuration"] == "baseline-random"
    print("harness ok")


if __name__ == "__main__":
    demo()
