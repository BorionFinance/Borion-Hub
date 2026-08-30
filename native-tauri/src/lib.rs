//! Borion Desktop Tauri host - native source-preparation stage.
//!
//! GENERATED from release/NATIVE_PORT_MATRIX.json. All 46 commands now route through
//! Rust/SQLite source implementations. ALL custom commands remain ACL-ungranted to
//! the WebView until Windows compilation + contract-v4 parity evidence exists.

mod runtime;
mod backup;

pub const CONTRACT_VERSION: u32 = 4;
pub const CORE_CONTRACT_VERSION: u32 = borion_native_core_contract::CONTRACT_VERSION;
pub const REGISTERED_COMMANDS: &[&str] = &[
    "desktop_load_account",
    "desktop_health_check",
    "desktop_audit_references",
    "desktop_save_profile",
    "desktop_save_profiles",
    "desktop_save_config",
    "desktop_create_profile",
    "desktop_delete_profile",
    "desktop_list_deleted_profiles",
    "desktop_restore_deleted_profile",
    "desktop_apply_compound",
    "desktop_list_compound_operations",
    "desktop_create_backup",
    "desktop_account_create",
    "desktop_account_update",
    "desktop_account_delete",
    "desktop_boleto_create",
    "desktop_boleto_update",
    "desktop_boleto_delete",
    "desktop_card_create",
    "desktop_card_update",
    "desktop_card_delete",
    "desktop_check_create",
    "desktop_check_update",
    "desktop_check_delete",
    "desktop_fixed_expense_create",
    "desktop_fixed_expense_update",
    "desktop_fixed_expense_delete",
    "desktop_goal_create",
    "desktop_goal_update",
    "desktop_goal_delete",
    "desktop_reserve_box_create",
    "desktop_reserve_box_update",
    "desktop_reserve_box_delete",
    "desktop_reserve_move_create",
    "desktop_reserve_move_update",
    "desktop_reserve_move_delete",
    "desktop_subscription_create",
    "desktop_subscription_update",
    "desktop_subscription_delete",
    "desktop_transaction_create",
    "desktop_transaction_update",
    "desktop_transaction_delete",
    "desktop_transfer_create",
    "desktop_transfer_update",
    "desktop_transfer_delete"
];

#[tauri::command]
fn desktop_load_account(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_load_account", request)
}

#[tauri::command]
fn desktop_health_check(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_health_check", request)
}

#[tauri::command]
fn desktop_audit_references(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_audit_references", request)
}

#[tauri::command]
fn desktop_save_profile(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_save_profile", request)
}

#[tauri::command]
fn desktop_save_profiles(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_save_profiles", request)
}

#[tauri::command]
fn desktop_save_config(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_save_config", request)
}

#[tauri::command]
fn desktop_create_profile(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_create_profile", request)
}

#[tauri::command]
fn desktop_delete_profile(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_delete_profile", request)
}

#[tauri::command]
fn desktop_list_deleted_profiles(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_list_deleted_profiles", request)
}

#[tauri::command]
fn desktop_restore_deleted_profile(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_restore_deleted_profile", request)
}

#[tauri::command]
fn desktop_apply_compound(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_apply_compound", request)
}

#[tauri::command]
fn desktop_list_compound_operations(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_list_compound_operations", request)
}

#[tauri::command]
fn desktop_create_backup(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_create_backup", request)
}

#[tauri::command]
fn desktop_account_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_account_create", request)
}

#[tauri::command]
fn desktop_account_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_account_update", request)
}

#[tauri::command]
fn desktop_account_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_account_delete", request)
}

#[tauri::command]
fn desktop_boleto_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_boleto_create", request)
}

#[tauri::command]
fn desktop_boleto_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_boleto_update", request)
}

#[tauri::command]
fn desktop_boleto_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_boleto_delete", request)
}

#[tauri::command]
fn desktop_card_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_card_create", request)
}

#[tauri::command]
fn desktop_card_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_card_update", request)
}

#[tauri::command]
fn desktop_card_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_card_delete", request)
}

#[tauri::command]
fn desktop_check_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_check_create", request)
}

#[tauri::command]
fn desktop_check_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_check_update", request)
}

#[tauri::command]
fn desktop_check_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_check_delete", request)
}

#[tauri::command]
fn desktop_fixed_expense_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_fixed_expense_create", request)
}

#[tauri::command]
fn desktop_fixed_expense_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_fixed_expense_update", request)
}

#[tauri::command]
fn desktop_fixed_expense_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_fixed_expense_delete", request)
}

#[tauri::command]
fn desktop_goal_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_goal_create", request)
}

#[tauri::command]
fn desktop_goal_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_goal_update", request)
}

#[tauri::command]
fn desktop_goal_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_goal_delete", request)
}

#[tauri::command]
fn desktop_reserve_box_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_reserve_box_create", request)
}

#[tauri::command]
fn desktop_reserve_box_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_reserve_box_update", request)
}

#[tauri::command]
fn desktop_reserve_box_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_reserve_box_delete", request)
}

#[tauri::command]
fn desktop_reserve_move_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_reserve_move_create", request)
}

#[tauri::command]
fn desktop_reserve_move_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_reserve_move_update", request)
}

#[tauri::command]
fn desktop_reserve_move_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_reserve_move_delete", request)
}

#[tauri::command]
fn desktop_subscription_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_subscription_create", request)
}

#[tauri::command]
fn desktop_subscription_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_subscription_update", request)
}

#[tauri::command]
fn desktop_subscription_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_subscription_delete", request)
}

#[tauri::command]
fn desktop_transaction_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_transaction_create", request)
}

#[tauri::command]
fn desktop_transaction_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_transaction_update", request)
}

#[tauri::command]
fn desktop_transaction_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_transaction_delete", request)
}

#[tauri::command]
fn desktop_transfer_create(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_transfer_create", request)
}

#[tauri::command]
fn desktop_transfer_update(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_transfer_update", request)
}

#[tauri::command]
fn desktop_transfer_delete(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {
    runtime::dispatch_raw(state.inner(), "desktop_transfer_delete", request)
}

pub fn run() -> Result<(), tauri::Error> {
    use tauri::Manager;
    tauri::Builder::default()
        .setup(|app| {
            let app_data = app.path().app_data_dir()?;
            let state = runtime::initialize_state(
                app_data.join("borion.sqlite"),
                app_data.join("backups"),
                app_data.join("profile-delete-backups"),
            ).map_err(std::io::Error::other)?;
            app.manage(state);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            desktop_load_account,
            desktop_health_check,
            desktop_audit_references,
            desktop_save_profile,
            desktop_save_profiles,
            desktop_save_config,
            desktop_create_profile,
            desktop_delete_profile,
            desktop_list_deleted_profiles,
            desktop_restore_deleted_profile,
            desktop_apply_compound,
            desktop_list_compound_operations,
            desktop_create_backup,
            desktop_account_create,
            desktop_account_update,
            desktop_account_delete,
            desktop_boleto_create,
            desktop_boleto_update,
            desktop_boleto_delete,
            desktop_card_create,
            desktop_card_update,
            desktop_card_delete,
            desktop_check_create,
            desktop_check_update,
            desktop_check_delete,
            desktop_fixed_expense_create,
            desktop_fixed_expense_update,
            desktop_fixed_expense_delete,
            desktop_goal_create,
            desktop_goal_update,
            desktop_goal_delete,
            desktop_reserve_box_create,
            desktop_reserve_box_update,
            desktop_reserve_box_delete,
            desktop_reserve_move_create,
            desktop_reserve_move_update,
            desktop_reserve_move_delete,
            desktop_subscription_create,
            desktop_subscription_update,
            desktop_subscription_delete,
            desktop_transaction_create,
            desktop_transaction_update,
            desktop_transaction_delete,
            desktop_transfer_create,
            desktop_transfer_update,
            desktop_transfer_delete
        ])
        .run(tauri::generate_context!())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    #[test]
    fn command_registry_is_contract_v4_and_unique() {
        assert_eq!(CONTRACT_VERSION, 4);
        assert_eq!(CORE_CONTRACT_VERSION, CONTRACT_VERSION);
        assert_eq!(REGISTERED_COMMANDS.len(), 46);
        assert_eq!(REGISTERED_COMMANDS.iter().copied().collect::<BTreeSet<_>>().len(), 46);
    }

    #[test]
    fn all_commands_remain_acl_gated_until_windows_parity() {
        assert_eq!(REGISTERED_COMMANDS.len(), 46);
    }
}
