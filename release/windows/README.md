# Windows final-acceptance evidence kit — V140

This flow does **not** claim a Windows build exists in the checkpoint. Final evidence remains create-once/fail-closed.

## Exact V140 flow on a clean Windows VM

1. **Verify checkpoint** — run `PREPARAR_E_VERIFICAR_WINDOWS.cmd`; all 148 gates must pass in the isolated offline Python environment. Symbolic entries are rejected before hashes are trusted.
2. **Prepare frozen toolchain** — install the frozen Rust/MSVC/Tauri toolchain plus `cargo-audit`. `VERIFICAR_PRONTIDAO_WINDOWS.cmd` may initially report only the expected missing-lock blockers.
3. **Prepare and review locks** — run `PREPARAR_LOCKS_WINDOWS.cmd`. It refuses any non-lock toolchain blocker, generates only regular non-link `native-tauri/Cargo.lock` and `native-rust/Cargo.lock`, validates bounded Cargo TOML structure, prints both SHA-256 values, requires a zero-blocker preflight, and rejects tool executable drift before/after generation. On failure it removes only output absent before the run and preserves existing locks. Review the two hashes before continuing. The candidate build cannot generate or bypass locks.
4. **Build staging root** — run `GERAR_CANDIDATO_WINDOWS.cmd`. It resolves one Python executable once, binds its path/version/SHA-256, rejects Cargo/Rust environment overrides, requires the exact preflight-approved rustc/cargo/rustup/cl/cargo-tauri/cargo-audit executable paths/SHA-256, then a unique `candidateRunId` is created before compiled execution. The build uses a fresh GUID-scoped `CARGO_TARGET_DIR`, requires the same rustc/cargo/cargo-tauri/cargo-audit versions that passed that run's preflight, audits **both** the Tauri and standalone native-rust dependency graphs, runs compiled contract smoke as `cargo test --release --locked --target x86_64-pc-windows-msvc`, captures ACL promotion, and stages only newly generated EXE + NSIS artifacts under `unsigned-artifacts/`.
5. **Sign exact staged artifacts** — Authenticode-sign that run's staged EXE + NSIS installer with the same signing certificate **and a trusted timestamp**. Do not substitute binaries from another target directory/run.
6. **Seal final root once** — run `seal_signed_candidate.ps1`. It copies candidate, checkpoint-source baseline, compiled smoke, ACL, source/tooling provenance, native preflight, both Cargo audit JSON/stderr pairs and signed artifacts into one new final root while revalidating hashes, PE identity, signer and timestamp.
7. **Machine evidence** — run `collect_evidence.ps1` against the exact `artifacts\borion-finance.exe` and installer inside that root.
8. **WIN-01..WIN-20** — initialize/bind `windows-acceptance-results.json`. Each passed test must use WIN-id-named raw evidence; the recorder creates an immutable `WIN-xx-receipt.json` bound to matrix/run/machine/signed candidate.
9. **Updater/rollback** — record three **distinct, non-empty** scenario files in that root named `UPD-SIGNED-*`, `UPD-DOWNLOAD-*`, `UPD-INSTALL-*`. Database before/after must be two distinct snapshot files with identical hashes after rollback.
10. **RAR** — seal real compressed RAR4/RAR5 fixtures + backend/license into the same final root.
11. **Real migration** — Python and compiled Rust reports must use the same private anonymized source; Rust report must carry the same candidateRunId + signed EXE hash.
12. **Check the four primary blocks** — run `tools/final_release_status.py --evidence-dir <final-root>` on Windows. It should report all four primary blocks ready, but release remains not-ready until closure is sealed.
13. **Seal evidence closure** — run `tools/seal_release_evidence_manifest.py --evidence-dir <final-root>`. The scanner never follows symlink/junction/reparse entries. The create-once manifest records every allowed final-root file (except itself) by path, size and SHA-256. After this point machine/WIN/updater/RAR/migration recorders refuse any mutation.
14. **Final READY** — run `tools/final_release_status.py --evidence-dir <final-root> --require-ready` **on Windows**, writing output only to stdout or a path outside `<final-root>`. It re-hashes all evidence, checkpoint baseline, source/tooling provenance, both lockfiles, both Cargo audit graphs, PE identity, live Authenticode signer/timestamp and the exact closure manifest.

No evidence from another run/root may be reused. Never overwrite a final evidence root, a passed WIN receipt or the closure manifest.

### V129–V140 release hardening
- Run from a clean shell with no build-semantic Cargo/Rust/Python/compiler overrides; the shared release policy is fail-closed.
- Remove/rename any effective `.cargo/config` or `.cargo/config.toml` in the project/ancestor/Cargo-home hierarchy for the candidate run.
- The ready preflight now requires and SHA-256 binds `cl.exe`, `link.exe`, `rc.exe`, `mt.exe`, Rust/Cargo, cargo-tauri and cargo-audit.
- `PATH`/tool-resolution context is fingerprinted and must not drift during candidate phases.
- Updater DB before/after snapshots must already live in the final evidence root before their create-once report is recorded.
- The real anonymized migration source must stay outside the final evidence root; only its hash/size and privacy-safe reports are bound.
- Signed-candidate PE fingerprinting reuses the exact candidate-bound Python; compiled smoke receives exact Python/Cargo paths plus hashes.
- Candidate Cargo commands execute through the frozen Cargo path; metadata is `--locked` and final locks/tool/environment/Python guards run again before evidence emission.
- Sign the exact two staged `unsigned-artifacts` files in place; the signed sealer rejects substituted paths.
- The closure manifest itself and every final-root regular file must be non-link/non-reparse and single-link; the private migration source must also have link count 1.

