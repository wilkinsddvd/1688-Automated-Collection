# Windows x64 云端采集预览版

GitHub Actions 中运行 **Cloud desktop Windows x64**，成功后在对应运行的 Artifacts 下载安装包和 SHA-256 校验文件。Windows 本地复现需要 Python 3.12.10 x64 和 Inno Setup 6.4.2，运行 `./cloud-desktop/build-windows.ps1`。

安装后从开始菜单打开软件，登录软件账号，启动 Edge 并手动登录 1688，然后输入关键词并开始采集。采集结果上传到现有云端服务。预览界面提供采集和进度控制，完整的商品浏览和品类管理仍使用 macOS 端。目标电脑需要 Microsoft Edge 和联网，首次运行 Selenium 可能需要下载匹配的驱动。

安装包将界面和采集器安装在同一目录。应用通过自身路径查找采集器，不依赖当前工作目录。CI 会实际静默安装到带空格的路径，从不同工作目录启动应用并验证采集器的 JSON 握手；该测试不登录 1688 或写入云端数据库。
