#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    if let Err(error) = borion_desktop::run() {
        eprintln!("Borion Desktop runtime failed: {error}");
        std::process::exit(1);
    }
}
