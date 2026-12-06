"""The shared checks of the study importers."""

from __future__ import annotations

import json
import os

from common import study


def test_model_text_ignores_comments_layout_and_the_library_path(tmp_path):
    a, b = tmp_path / "a.mzn", tmp_path / "b.mzn"
    a.write_text(
        'include "globals.mzn";\ninclude "blackbox_libs.mzn";\ninclude "alldifferent.mzn";\n'
        'constraint blackbox_dll("../lib/libx.so", "f", [x, y,]);  % call\n'
    )
    b.write_text(
        'include "alldifferent.mzn";\ninclude "globals.mzn";\n'
        'constraint blackbox_dll(\n  mzn_resolve_blackbox_source(LIBX, "x"), "f", [x,y]\n);\n'
    )
    assert study.model_text(a) == study.model_text(b)
    b.write_text(b.read_text().replace("[x,y]", "[y,x]"))
    assert study.model_text(a) != study.model_text(b)


def test_code_digest_ignores_comments_and_layout(tmp_path):
    a, b = tmp_path / "a.cpp", tmp_path / "b.cpp"
    a.write_text("// header\nint f(int x) {\n  return x + 1; /* one */\n}\n")
    b.write_text("int f(int x){return x+1;}")
    assert study.code_digest(a) == study.code_digest(b)
    b.write_text("int f(int x){return x+2;}")
    assert study.code_digest(a) != study.code_digest(b)


def _study(tmp_path):
    """A study directory with one model, one library and its source."""
    root = tmp_path / "study"
    (root / "models").mkdir(parents=True)
    (root / "blackbox" / "lib").mkdir(parents=True)
    (root / "models" / "m.mzn").write_text("var 1..3: x;\n")
    src = root / "blackbox" / "bb.cpp"
    src.write_text("int f(){return 1;}")
    lib = root / "blackbox" / "lib" / "libbb.so"
    lib.write_text("binary")
    os.utime(src, (1, 1))
    ours = tmp_path / "ours"
    (ours / "models").mkdir(parents=True)
    (ours / "models" / "m.mzn").write_text("var 1..3 : x;  % same\n")
    names = ["models/m.mzn", "blackbox/lib/libbb.so"]
    record = {"identity": {"digests": {n: study.sha256(root / n) for n in names}}}
    return root, ours, record, {"bb.cpp": study.code_digest(src)}


def test_check_files_and_library(tmp_path):
    root, ours, record, sources = _study(tmp_path)

    def check():
        return study.check_files(
            [record, record],
            root,
            counterpart=lambda name: ours / name,
            library=lambda lib: study.check_library(lib, sources),
        )

    assert check() == []
    (ours / "models" / "m.mzn").write_text("var 1..4: x;\n")
    assert check() == ["models/m.mzn: differs from " + str(ours / "models" / "m.mzn")]
    (ours / "models" / "m.mzn").write_text("var 1..3: x;\n")
    sources["bb.cpp"] = "0" * 64
    assert check() == [
        f"{root}/blackbox/bb.cpp: not the source this experiment's blackbox started from"
    ]
    (root / "models" / "m.mzn").write_text("var 1..5: x;\n")
    assert check()[0] == "models/m.mzn: changed in the study since it ran"


def test_read_and_write_records(tmp_path):
    for campaign, problems in [("c1", ["relu", "packing"]), ("c2", ["relu"])]:
        (tmp_path / campaign).mkdir()
        lines = [json.dumps({"problem": p, "id": f"{campaign}-{p}"}) for p in problems]
        (tmp_path / campaign / "records.jsonl").write_text("\n".join(lines) + "\n\n")
    records = study.read_records(tmp_path, ["c1", "c2"], "relu")
    assert [(r["id"], r["campaign"]) for r in records] == [("c1-relu", "c1"), ("c2-relu", "c2")]
    out = tmp_path / "out" / "records.jsonl"
    study.write_records(records, out)
    assert study.load_records(out) == records
    assert study.load_records(tmp_path / "none.jsonl") == []
