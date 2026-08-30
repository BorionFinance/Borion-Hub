# Borion Desktop — Tauri v2 scaffold

Generated deterministically from contract v4 and the dated official stack freeze.

This scaffold is deliberately **fail-closed at the WebView boundary**: all 46 command names are registered and custom commands are opted into Tauri ACL enforcement, while the `main` capability grants only `core:default` plus `core:window:allow-close`, required to re-issue a close after durable drain. Source implementations now exist for all 46 commands behind that ACL, including host-owned `.borion` backup/delete/restore paths. No Borion custom command is exposed to the WebView until Windows compilation + contract-v4 parity evidence exists. Generic filesystem, shell and updater permissions are absent. The updater dependency is pinned but not activated until keys, HTTPS endpoint and rollback evidence exist.

Compilation is not claimed without Rust/Cargo, a generated `Cargo.lock`, Windows MSVC/WebView2 prerequisites and the target acceptance evidence.
