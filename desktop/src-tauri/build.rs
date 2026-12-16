fn main() {
    let attributes = tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "open_main_window",
            "hide_tray_popover",
            "quit_app",
            "get_desktop_info",
            "set_autostart",
            "check_for_updates",
            "install_update",
            "open_external_url",
        ]),
    );
    tauri_build::try_build(attributes).expect("failed to run tauri-build");
}
