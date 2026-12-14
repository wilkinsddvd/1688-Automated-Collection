# Windows 构建

安装 Rust、Node.js LTS、Microsoft Edge 和 Visual Studio C++ Build Tools。在 `collector/` 执行 `python -m pip install -r requirements.txt` 和 `pyinstaller collector.spec`，将 `dist/1688-collector.exe` 放到桌面端安装资源目录并按 `main.rs` 调整路径。在 `desktop/` 执行 `npm install`，再执行 `npm run tauri build`。Tauri 配置已启用 NSIS 和 MSI，产物位于 `desktop/src-tauri/target/release/bundle/`。正式发布前应签名，云端地址通过登录配置，不把 MySQL 密码打进客户端。
