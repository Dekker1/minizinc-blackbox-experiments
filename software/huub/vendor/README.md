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

It differs from the published crate in two places, each marked with a
comment that starts with `Local patch`:

- `build.rs` tells Cargo to rerun the build when the CaDiCaL sources change.
  The crate's `include` globs use braces, which Cargo's change tracking does
  not expand, so without this an edit to a vendored source file would not be
  compiled.
- `build.rs` turns off C++ compiler warnings in the Cargo output. As a path
  dependency, the crate would otherwise print CaDiCaL's warnings on every
  build, which a registry dependency keeps quiet.

The copy exists so that CaDiCaL can be patched: pindakaas-cadical 0.2.1 is the
last 0.2 release, the line pindakaas 0.2.3 depends on.
