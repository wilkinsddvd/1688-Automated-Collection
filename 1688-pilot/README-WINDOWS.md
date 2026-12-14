# 1688 智能选品 Windows 桌面端

项目包含现有 1688 采集工作台、Selenium Edge 采集器和 Tauri Windows 桌面端。Windows 安装包由 `.github/workflows/windows-build.yml` 在 GitHub Actions 的 Windows runner 上生成，产物包括 MSI 和 NSIS EXE。

## 发布安装包

推送 `v*` 标签，或在 GitHub Actions 手动运行 `Windows installers`。构建会自动安装 Python 依赖、用 PyInstaller 生成 `1688-collector.exe`、把采集器作为 Tauri resource 打包，并生成 MSI/NSIS 安装包。首次运行要求电脑已安装 Microsoft Edge，用户在打开的 Edge 窗口中完成 1688 登录。

当前安装包不需要用户安装 Python、Node.js、Selenium、EdgeDriver 或浏览器插件。云端 API 的地址和登录配置仍需在产品配置中设置，MySQL 密码只放在云端服务。
