# Vendored crates

This directory holds crates that Huub's workspace builds from source in the
repository instead of from crates.io. They are not workspace members. The
`[patch.crates-io]` section in `../Cargo.toml` puts them in place of the
registry versions, so `Cargo.lock` lists them without a source or checksum.

## pindakaas-cadical

`pindakaas-cadical/` is pindakaas-cadical 0.2.1 from crates.io, the crate
through which pindakaas 0.2.3 links CaDiCaL 2.1.3 into Huub. Upstream it lives
at `crates/pindakaas-cadical` in github.com/pindakaashq/pindakaas, commit
7567925e. The copy is the published crate without three files: `.cargo-ok`,
which Cargo writes when it unpacks a crate, and `.cargo_vcs_info.json` and
`Cargo.lock`, which `cargo package` adds to the archive.

It differs from the published crate in three places, each marked with a
comment that starts with `Local patch`:

- `vendor/cadical/src/analyze.cpp` fixes a crash in CaDiCaL's conflict
  analysis. With lazy reasons from an external propagator, a conflict can
  turn out to have no literal left on its conflict level once the reasons are
  known. CaDiCaL 2.1.3 then runs past the start of the trail while it looks
  for the first UIP, and Huub dies with SIGSEGV or SIGBUS. The patch detects
  this case and restarts the analysis, which then sees the corrected levels.
  `../CRASH-pb5.md` describes the crash, and the test
  `lazy_reasons_lowering_the_conflict_level` in
  `../crates/huub/src/solver/engine.rs` reproduces it.
- `build.rs` tells Cargo to rerun the build when the CaDiCaL sources change.
  The crate's `include` globs use braces, which Cargo's change tracking does
  not expand, so without this an edit to a vendored source file would not be
  compiled.
- `build.rs` turns off C++ compiler warnings in the Cargo output. As a path
  dependency, the crate would otherwise print CaDiCaL's warnings on every
  build, which a registry dependency keeps quiet.

pindakaas-cadical 0.2.1 is the last 0.2 release, so no semver-compatible
release carries a fix. Upstream Huub moved to pindakaas 0.6 and CaDiCaL 3.0 on
`develop` in commit af68305 ("feat: update to CaDiCaL version 3.0.0"), and
there the crash does not occur. When `software/huub` moves to a Huub version
that contains af68305, this directory can be removed, together with the
`[patch.crates-io]` section and the `exclude` entry in `../Cargo.toml`.
