#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
echo '[1/148] Python core tests — expected 135'
PYTHONWARNINGS=error::ResourceWarning PYTHONPATH=. python -m unittest tests.test_core -q
echo '[2/148] Desktop JS adapter'
node tests/test_desktop_adapter.mjs
echo '[3/148] Desktop profile lifecycle'
node tests/test_desktop_profile_lifecycle.mjs
echo '[4/148] Desktop mock runtime parity — strict v4 IPC'
node tests/test_desktop_runtime.mjs
echo '[5/148] Desktop script ordering'
node tests/check_frontend_order.mjs
echo '[6/148] Static frontend validator'
node frontend/tools/validate-static.mjs
echo '[7/148] Desktop offline boot guard'
node tests/check_offline_boot.mjs
echo '[8/148] Protected source byte-identity'
python tools/verify_original_source.py
echo '[9/148] Native/Rust port contract v4 determinism'
PYTHONPATH=. python tools/verify_port_contract.py
echo '[10/148] Deterministic Rust skeleton / schema parity'
PYTHONPATH=. python tools/verify_rust_skeleton.py
echo '[11/148] Deterministic Tauri v2 fail-closed scaffold'
PYTHONPATH=. python tools/verify_tauri_scaffold.py
echo '[12/148] Isolated native-host process boundary'
PYTHONPATH=. python tests/test_native_host.py
echo '[13/148] JavaScript -> host -> SQLite bridge'
node tests/test_js_host_bridge.mjs
echo '[14/148] Long-horizon mutation/backup/restore stress'
PYTHONPATH=. python tests/stress_long_horizon.py
echo '[15/148] Migration BEFORE==AFTER harness'
PYTHONPATH=. python tests/test_migration_harness.py
echo '[16/148] Release readiness / Windows evidence ledger'
PYTHONPATH=. python tools/verify_release_readiness.py
echo '[17/148] Strict IPC protocol fuzz / stream recovery'
PYTHONPATH=. python tests/test_ipc_protocol_fuzz.py
echo '[18/148] Frozen Windows native-build preflight'
PYTHONPATH=. python tools/verify_native_build_preflight.py
echo '[19/148] Raw UTF-8 Tauri transport'
node tests/test_tauri_raw_transport.mjs
echo '[20/148] Native source-preparation invariants'
PYTHONPATH=. python tools/verify_native_source_preparation.py
echo '[21/148] Native Rust safety/parity source gate'
PYTHONPATH=. python tools/verify_native_rust_safety.py
echo '[22/148] Windows candidate pipeline source'
PYTHONPATH=. python tools/verify_windows_candidate_pipeline.py
echo '[23/148] Compiled 46-command smoke evidence pipeline'
PYTHONPATH=. python tools/verify_compiled_smoke_pipeline.py
echo '[24/148] Compiled contract-v4 parity evidence pipeline'
PYTHONPATH=. python tools/verify_compiled_contract_v4_pipeline.py
echo '[25/148] V18 parity/reproducibility hardening'
PYTHONPATH=. python tools/verify_v18_hardening.py
echo '[26/148] V19 evidence-backed temporary ACL promotion'
PYTHONPATH=. python tools/verify_v19_acl_promotion.py
echo '[27/148] V20 Windows acceptance evidence ledger'
PYTHONPATH=. python tools/verify_windows_acceptance_evidence.py
echo '[28/148] V21 final release evidence gate'
PYTHONPATH=. python tools/verify_v21_final_release_gate.py
echo '[29/148] V22 compiled negative contract parity'
PYTHONPATH=. python tools/verify_v22_negative_contract.py
echo '[30/148] V23 signed candidate artifact sealing'
PYTHONPATH=. python tools/verify_v23_signed_candidate.py
echo '[31/148] V24 external evidence integrity/re-hash'
PYTHONPATH=. python tools/verify_v24_evidence_integrity.py
echo '[32/148] V25 restore atomicity + archive path binding'
PYTHONPATH=. python tools/verify_v25_restore_archive_atomicity.py
echo '[33/148] V26 legacy scalar/null Python↔Rust parity'
PYTHONPATH=. python tools/verify_v26_legacy_scalar_parity.py
echo '[34/148] V27 read-only backup/restore TOCTOU hardening'
PYTHONPATH=. python tools/verify_v27_backup_restore_hardening.py
echo '[35/148] V28 transactional startup/migration'
PYTHONPATH=. python tools/verify_v28_transactional_startup.py
echo '[36/148] V29 independently frozen Tauri CLI'
PYTHONPATH=. python tools/verify_v29_tauri_cli_freeze.py
echo '[37/148] V29 production panic-free runtime audit'
PYTHONPATH=. python tools/verify_v29_no_production_panics.py
echo '[38/148] V30 Tauri close durability / pending-write drain'
PYTHONPATH=. python tools/verify_v30_close_durability.py
echo '[39/148] V31 read-only pre-write startup integrity gate'
PYTHONPATH=. python tools/verify_v31_startup_readonly_preflight.py
echo '[40/148] V32 no-clobber validated backup publish'
PYTHONPATH=. python tools/verify_v32_backup_publish_atomicity.py
echo '[41/148] V33 newest snapshot wins under overlapping failures'
PYTHONPATH=. python tools/verify_v33_newest_snapshot_wins.py
echo '[42/148] V34 idempotent profile-create recovery'
PYTHONPATH=. python tools/verify_v34_profile_create_recovery.py
echo '[43/148] V35 exact committed-save reconciliation'
PYTHONPATH=. python tools/verify_v35_exact_commit_reconciliation.py
echo '[44/148] V36 panic-free full production Rust core'
PYTHONPATH=. python tools/verify_v36_core_panic_free.py
echo '[45/148] V37 consumed restore tombstone lifecycle'
PYTHONPATH=. python tools/verify_v37_tombstone_lifecycle.py
echo '[46/148] V38 ambiguous delete commit reconciliation'
PYTHONPATH=. python tools/verify_v38_delete_commit_reconciliation.py
echo '[47/148] V39 fail-closed close-guard registration'
PYTHONPATH=. python tools/verify_v39_close_guard_registration.py
echo '[48/148] V40 Python↔Rust restore lifecycle/idempotent parity'
PYTHONPATH=. python tools/verify_v40_restore_oracle_parity.py
echo '[49/148] V41 host-owned profile-delete backup path confinement'
PYTHONPATH=. python tools/verify_v41_backup_path_confinement.py
echo '[50/148] V42 failed-delete orphan backup cleanup'
PYTHONPATH=. python tools/verify_v42_failed_delete_backup_cleanup.py
echo '[51/148] V43 exact tombstone profile-metadata restore binding'
PYTHONPATH=. python tools/verify_v43_restore_metadata_binding.py
echo '[52/148] V44 Authenticode-stable signed-candidate PE identity'
PYTHONPATH=. python tools/verify_v44_signed_pe_identity.py
echo '[53/148] V45 profile-delete metadata lifecycle barrier'
PYTHONPATH=. python tools/verify_v45_delete_metadata_barrier.py
echo '[54/148] V46 tombstone-specific restore receipts'
PYTHONPATH=. python tools/verify_v46_restore_receipts.py
echo '[55/148] V47 cryptographic recovery proof for ambiguous delete'
PYTHONPATH=. python tools/verify_v47_recovery_proof.py
echo '[56/148] V48 mock/native lifecycle parity'
PYTHONPATH=. python tools/verify_v48_mock_parity.py
echo '[57/148] V49 concurrent post-commit rollback guard'
PYTHONPATH=. python tools/verify_v49_concurrent_rollback_guard.py
echo '[58/148] V50 atomic rollback CAS critical section'
PYTHONPATH=. python tools/verify_v50_atomic_rollback_guard.py

echo '[59/148] V51 deterministic signed-sealer root resolution'
PYTHONPATH=. python tools/verify_v51_signed_sealer_root.py
echo '[60/148] V52 create-once signed evidence directory'
PYTHONPATH=. python tools/verify_v52_immutable_signed_evidence.py
echo '[61/148] V53 candidate/compiled evidence no-clobber'
PYTHONPATH=. python tools/verify_v53_evidence_no_clobber.py
echo '[62/148] V54 exact Cargo/NSIS artifact selection'
PYTHONPATH=. python tools/verify_v54_exact_build_artifacts.py
echo '[63/148] V55 immutable Windows candidate binding after evidence'
PYTHONPATH=. python tools/verify_v55_windows_binding_immutability.py
echo '[64/148] V56 immutable passed Windows evidence records'
PYTHONPATH=. python tools/verify_v56_passed_evidence_immutability.py
echo '[65/148] V57 create-once Windows acceptance ledger'
PYTHONPATH=. python tools/verify_v57_ledger_no_reset.py
echo '[66/148] V58 Windows ledger re-hash + atomic mutation'
PYTHONPATH=. python tools/verify_v58_ledger_rehash_atomicity.py
echo '[67/148] V59 machine evidence no-clobber'
PYTHONPATH=. python tools/verify_v59_machine_evidence_no_clobber.py
echo '[68/148] V60 final evidence sealers no-clobber'
PYTHONPATH=. python tools/verify_v60_final_evidence_no_clobber.py
echo '[69/148] V61 exact same-candidate final binding'
PYTHONPATH=. python tools/verify_v61_same_candidate_binding.py
echo '[70/148] V62 build/smoke/ACL/signed provenance binding'
PYTHONPATH=. python tools/verify_v62_build_provenance_binding.py
echo '[71/148] V63 self-contained final evidence root assembly'
PYTHONPATH=. python tools/verify_v63_final_root_assembly.py
echo '[72/148] V64 transactional signed sealer + signer coherence'
PYTHONPATH=. python tools/verify_v64_signed_sealer_transaction.py
echo '[73/148] V65 Windows final-root confinement'
PYTHONPATH=. python tools/verify_v65_windows_evidence_root.py
echo '[74/148] V66 updater final-root binding'
PYTHONPATH=. python tools/verify_v66_updater_root_binding.py
echo '[75/148] V67 RAR raw-verifier provenance'
PYTHONPATH=. python tools/verify_v67_rar_raw_provenance.py
echo '[76/148] V68 migration final-root binding'
PYTHONPATH=. python tools/verify_v68_migration_final_root.py
echo '[77/148] V69 candidate run-id provenance'
PYTHONPATH=. python tools/verify_v69_candidate_run_id.py
echo '[78/148] V70 machine run binding'
PYTHONPATH=. python tools/verify_v70_machine_run_binding.py
echo '[79/148] V71 Windows matrix/evidence binding'
PYTHONPATH=. python tools/verify_v71_windows_matrix_evidence.py
echo '[80/148] V72 updater run binding'
PYTHONPATH=. python tools/verify_v72_updater_run_binding.py
echo '[81/148] V73 RAR candidate binding'
PYTHONPATH=. python tools/verify_v73_rar_candidate_binding.py
echo '[82/148] V74 migration candidate binding'
PYTHONPATH=. python tools/verify_v74_migration_candidate_binding.py
echo 'GATES 1-82 PASSED — continuing V75+'

echo '[83/148] V75 build run lineage'
PYTHONPATH=. python tools/verify_v75_build_run_lineage.py
echo '[84/148] V76 ACL semantic binding'
PYTHONPATH=. python tools/verify_v76_acl_semantic_binding.py
echo '[85/148] V77 live signed artifacts'
PYTHONPATH=. python tools/verify_v77_live_signed_artifacts.py
echo '[86/148] V78 candidate transaction'
PYTHONPATH=. python tools/verify_v78_candidate_transaction.py
echo '[87/148] V79 Windows test receipts'
PYTHONPATH=. python tools/verify_v79_windows_test_receipts.py
echo '[88/148] V80 build source provenance'
PYTHONPATH=. python tools/verify_v80_build_source_provenance.py

echo '[89/148] V81 dual Cargo.lock graphs'
PYTHONPATH=. python tools/verify_v81_dual_cargo_lock.py
echo '[90/148] V82 release tooling provenance'
PYTHONPATH=. python tools/verify_v82_release_tooling_provenance.py
echo '[91/148] V83 trusted Authenticode timestamp'
PYTHONPATH=. python tools/verify_v83_trusted_timestamp.py
echo '[92/148] V84 isolated per-candidate Cargo target'
PYTHONPATH=. python tools/verify_v84_isolated_build_target.py
echo '[93/148] V85 final evidence closure manifest'
PYTHONPATH=. python tools/verify_v85_final_evidence_manifest.py
echo '[94/148] V86 mandatory cargo audit gate'
PYTHONPATH=. python tools/verify_v86_cargo_audit_gate.py
echo 'GATES 1-94 PASSED — continuing V87+'


echo '[95/148] V87 dual Cargo audit graphs'
PYTHONPATH=. python tools/verify_v87_dual_cargo_audit.py
echo '[96/148] V88 same-run toolchain continuity'
PYTHONPATH=. python tools/verify_v88_toolchain_continuity.py
echo '[97/148] V89 checkpoint source baseline'
PYTHONPATH=. python tools/verify_v89_checkpoint_source_baseline.py
echo '[98/148] V90 release-profile compiled parity'
PYTHONPATH=. python tools/verify_v90_release_profile_parity.py
echo '[99/148] V91 closure hardening'
PYTHONPATH=. python tools/verify_v91_closure_hardening.py
echo '[100/148] V92 updater evidence distinctness'
PYTHONPATH=. python tools/verify_v92_updater_evidence_distinctness.py
echo '[101/148] V93 explicit Python test dependencies'
PYTHONPATH=. python tools/verify_v93_python_test_dependencies.py
echo '[102/148] V94 one-command environment bootstrap'
PYTHONPATH=. python tools/verify_v94_environment_bootstrap.py
echo '[103/148] V95 exact test dependency'
PYTHONPATH=. python tools/verify_v95_exact_test_dependency.py
echo '[104/148] V96 vendored wheel integrity and license'
PYTHONPATH=. python tools/verify_v96_vendored_wheel.py
echo '[105/148] V97 isolated offline bootstrap installation'
PYTHONPATH=. python tools/verify_v97_offline_bootstrap_install.py
echo '[106/148] V98 Windows verification launcher'
PYTHONPATH=. python tools/verify_v98_windows_launcher.py
echo '[107/148] V99 isolated Windows verification environment'
PYTHONPATH=. python tools/verify_v99_isolated_windows_launcher.py
echo '[108/148] V100 read-only Windows readiness launcher'
PYTHONPATH=. python tools/verify_v100_windows_readiness_launcher.py
echo '[109/148] V101 Python isolated verification controller'
PYTHONPATH=. python tools/verify_v101_python_isolated_controller.py
echo '[110/148] V102 isolated controller behavioral smoke'
PYTHONPATH=. python tools/verify_v102_isolated_controller_smoke.py
echo '[111/148] V103 thin Windows launcher'
PYTHONPATH=. python tools/verify_v103_thin_windows_launcher.py
echo '[112/148] V104 guarded Windows candidate launcher'
PYTHONPATH=. python tools/verify_v104_windows_candidate_launcher.py
echo '[113/148] V105 mandatory candidate guard ordering'
PYTHONPATH=. python tools/verify_v105_candidate_launcher_order.py
echo '[114/148] V106 candidate launcher no-bypass policy'
PYTHONPATH=. python tools/verify_v106_candidate_launcher_no_bypass.py
echo '[115/148] V107 exact generated-lock integrity'
PYTHONPATH=. python tools/verify_v107_generated_lock_integrity.py
echo '[116/148] V108 fail-closed lock preparation controller'
PYTHONPATH=. python tools/verify_v108_lock_preparation_controller.py
echo '[117/148] V109 transactional lock-controller smoke'
PYTHONPATH=. python tools/verify_v109_lock_controller_smoke.py
echo '[118/148] V110 thin Windows lock launcher'
PYTHONPATH=. python tools/verify_v110_thin_lock_launcher.py
echo '[119/148] V111 candidate lock compatibility'
PYTHONPATH=. python tools/verify_v111_candidate_lock_compatibility.py
echo '[120/148] V112 explicit lock handoff'
PYTHONPATH=. python tools/verify_v112_lock_handoff.py
echo '[121/148] V113 failed cargo output rollback'
PYTHONPATH=. python tools/verify_v113_failed_cargo_output_rollback.py
echo '[122/148] V114 pre-existing lock preservation'
PYTHONPATH=. python tools/verify_v114_preexisting_lock_preservation.py
echo '[123/148] V115 checkpoint symlink rejection'
PYTHONPATH=. python tools/verify_v115_checkpoint_symlink_rejection.py
echo '[124/148] V116 generated-lock symlink rejection'
PYTHONPATH=. python tools/verify_v116_lock_symlink_rejection.py
echo '[125/148] V117 Cargo.lock structural validation'
PYTHONPATH=. python tools/verify_v117_lock_structure_validation.py
echo '[126/148] V118 lock pipeline closure'
PYTHONPATH=. python tools/verify_v118_lock_pipeline_closure.py
echo 'BASE 126 PROTOTYPE CHECKS PASSED'

echo '[127/148] V119 shared lock policy'
python tools/verify_v119_shared_lock_policy.py

echo '[128/148] V120 non-Windows preflight fast-fail'
python tools/verify_v120_nonwindows_preflight_fastfail.py

echo '[129/148] V121 preflight lock hash binding'
python tools/verify_v121_preflight_lock_hash_binding.py

echo '[130/148] V122 lock toolchain continuity'
python tools/verify_v122_lock_toolchain_continuity.py

echo '[131/148] V123 phase lock immutability'
python tools/verify_v123_phase_lock_immutability.py

echo '[132/148] V124 single Python candidate'
python tools/verify_v124_single_python_candidate.py

echo '[133/148] V125 Python identity binding'
python tools/verify_v125_python_identity_binding.py

echo '[134/148] V126 tool executable fingerprints'
python tools/verify_v126_tool_executable_fingerprints.py

echo '[135/148] V127 candidate tool identity'
python tools/verify_v127_candidate_tool_identity.py

echo '[136/148] V128 Cargo environment isolation'
python tools/verify_v128_cargo_environment_isolation.py

echo '[137/148] V129 release environment overrides'
python tools/verify_v129_release_environment_overrides.py

echo '[138/148] V130 Cargo config isolation'
python tools/verify_v130_cargo_config_isolation.py

echo '[139/148] V131 Windows SDK tool fingerprints'
python tools/verify_v131_windows_sdk_tool_fingerprints.py

echo '[140/148] V132 environment context continuity'
python tools/verify_v132_environment_context_continuity.py

echo '[141/148] V133 updater snapshot confinement'
python tools/verify_v133_updater_snapshot_confinement.py

echo '[142/148] V134 private migration source confinement'
python tools/verify_v134_private_migration_source_confinement.py

echo '[143/148] V135 signed-sealer Python identity'
python tools/verify_v135_signed_sealer_python_identity.py

echo '[144/148] V136 exact build executables'
python tools/verify_v136_exact_build_executables.py

echo '[145/148] V137 closure-manifest self integrity'
python tools/verify_v137_manifest_self_integrity.py

echo '[146/148] V138 no hardlinks in final evidence'
python tools/verify_v138_no_hardlinks_in_evidence.py

echo '[147/148] V139 private migration source no-hardlink'
python tools/verify_v139_private_migration_no_hardlink.py

echo '[148/148] V140 exact staged signing + final guards'
python tools/verify_v140_staged_signing_and_final_guards.py

echo 'ALL 148 PROTOTYPE CHECKS PASSED'
