# Antigravity CLI for Jailbroken iOS

将 [Google Antigravity CLI (`agy`)](https://github.com/google-antigravity/antigravity-cli/releases) 静态移植到越狱 iOS 环境的自动化打包仓库，支持通过 GitHub Actions 自动跟踪上游新版本并产出 Rootless / Rootful `.deb` 安装包。

## 特性

- **纯单文件原生运行**：零外挂 dylib、零 `DYLD_INSERT_LIBRARIES`，兼容 Dopamine / palera1n 等 Rootless（`/var/jb`）与 Rootful 越狱环境。
- **全系 A12+ 兼容（ARMv8.0-A）**：
  - `LC_BUILD_VERSION` 平台标记由 `PLATFORM_MACOS` 重写为 `PLATFORM_IOS`；
  - 系统 Framework `LC_LOAD_DYLIB` 自动移除 macOS 的 `/Versions/[A-Z]/` 路径；
  - `FEAT_LRCPC2`（`LDAPUR*`/`STLUR*`）原地替换为 `LDUR*`/`STUR*`，`SB` 替换为 `NOP`；
  - `FEAT_DotProd`（`UDOT`/`SDOT`）自动合并连续指令，在 `__TEXT` 末尾零填充区生成纯 ARMv8.0-A NEON 跳板（保护 128 字节 red zone，不破坏 `LR` 与标志位）。
- **开箱即用包装器**：默认注入 `SSH_CONNECTION` 触发 [Remote SSH OAuth 流程](https://antigravity.google/docs/install/)（在手机 Safari 登录并贴回授权码），并自动配置 CA 证书路径与 `GOMEMLIMIT=384MiB` 降低 Jetsam 风险。

## 安装与使用

1. 从本仓库 **Releases** 下载对应越狱类型的 `.deb`：
   - **Rootless（iOS 15–18，Dopamine / palera1n rootless）**：`*_iphoneos-arm64_rootless.deb`
   - **Rootful**：`*_iphoneos-arm_rootful.deb`
2. 通过 Sileo / Zebra 安装，或在终端执行：
   ```bash
   dpkg -i antigravity-cli_*_rootless.deb
   ```
3. 运行 `agy` 开始登录。
   - **Google OAuth**：复制终端打印的链接到 Safari 登录，将授权码粘贴回终端。
   - **Gemini API Key**：在 `~/.gemini/antigravity-cli/settings.json` 中写入 `{"modelProvider": "gemini"}`，并在 shell 中 `export GEMINI_API_KEY="你的Key"`（详见[官方认证文档](https://antigravity.google/docs/install/)）。
4. 首次进入后建议运行 `/config`，将工具权限设为 `request-review` 或 `always-proceed`（避免触发依赖 macOS `sandbox-exec` 的沙箱模式）。

## 启用自动打包

1. 将本仓库代码推送到你的 GitHub 仓库（如 `antigravity-cli-ios`）。
2. 在 GitHub 仓库的 **Actions** 页面手动点击 **Build Antigravity CLI iOS .deb** -> **Run workflow** 即可立即构建并发布首个 Release。
3. 之后每天 UTC 04:00 会自动检查上游最新版并增量发布 `.deb`。
