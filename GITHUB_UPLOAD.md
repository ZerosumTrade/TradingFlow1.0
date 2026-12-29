# TradingFlow · GitHub 上传说明（本机推送）

本仓库已整理为可直接推送的 Git 仓库：首次提交已完成，分支 `main`。
**源码包/安装包不在 Git 仓库内**，如需发布请使用 GitHub Releases。

## 1. 仓库中有什么

- 源码：`tradingflow/`、`main.py`
- 测试：`tests/`（`pytest.ini` 已排除 `patches/`、`.tools/` 等非测试目录）
- 配置模板：`config/`（只含环境变量名，不含真实凭证）
- 文档：`README.md`、`QUICKSTART.md`、`使用说明.txt`、`CHANGELOG.md`、`RISK_DISCLOSURE.md`、`docs/`（含 42 张截图，`docs/images/screenshots/`）
- 资源与脚本：`assets/`、`scripts/`、`packaging/`、`examples/`
- 报告：`reports/`（解耦、性能、Pine 兼容性、可维护性评估）
- CI：`.github/workflows/ci.yml`
- 许可：根目录 `LICENSE` 为 **MIT**（Copyright (c) 2026 Takeyama440）；`packaging/LICENSE.txt` 仍为发行包的使用许可与免责声明（仅供研究、不构成投资建议）

## 2. 已排除的内容（.gitignore）

| 排除项 | 原因 |
|---|---|
| `.venv/`、`.tools/`、`build/`、`dist/` | 本机环境、工具与构建产物（约 2GB） |
| `var/`、`data/`、`*.local.json`、`*.jsonl`、`*.log` | 本机运行数据、日志、可能含私密凭证 |
| `release/` | 旧版/新版 exe、zip、安装包与签名产物（约 383MB） |
| `patches/` | 历史补丁快照（含旧命名 `polaris/` 文件，约 3MB），默认不随源码上传；如需保留可删除 `.gitignore` 中该行 |
| `__pycache__/`、`.pytest_cache/` 等 | 缓存 |

> 敏感文件检查：`var/`、`release/` 下的 `secrets.local.json`、`ai.local.json` 均不会进入 Git；`config/exchanges.json` 只保存环境变量名；文档/测试中的 Key 均为占位符或假值。

## 3. 首次推送步骤（本机）

### 3.1 在 GitHub 创建空仓库

- GitHub → New repository → 输入名称（如 `TradingFlow`）
- **不要**勾选 “Add a README file / Add .gitignore / Choose a license”（避免与本地首次提交冲突）
- 选择 Public / Private → Create repository

### 3.2 配置提交身份（如尚未配置）

```powershell
cd E:\Workcore\polaris-quant
git config user.name "你的名字"
git config user.email "你的GitHub邮箱"
```

当前首次提交使用占位作者 `TradingFlow Maintainer <maintainer@tradingflow.local>`。
如想改成你的身份（仅首次推送前可安全 amend）：

```powershell
git commit --amend --reset-author --no-edit
```

### 3.3 关联远程并推送

HTTPS：

```powershell
git remote add origin https://github.com/<你的用户名>/TradingFlow.git
git push -u origin main
```

SSH：

```powershell
git remote add origin git@github.com:<你的用户名>/TradingFlow.git
git push -u origin main
```

或使用随仓库提供的脚本：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\push_to_github.ps1 -RepoUrl "https://github.com/<你的用户名>/TradingFlow.git"
```

### 3.4 认证方式（二选一，不要提交 Token 到仓库）

1. **HTTPS + Fine-grained PAT**（推荐给新手）：
   - GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token
   - Repository access 选择目标仓库；Permissions：`Contents: Read and write`、`Metadata: Read`
   - 执行 `git push` 时，用户名填 GitHub 用户名，密码粘贴 Token；由 Windows 凭据管理器保存
2. **SSH Key**（推荐长期使用）：
   ```powershell
   ssh-keygen -t ed25519 -C "你的GitHub邮箱"
   # 把 ~/.ssh/id_ed25519.pub 内容添加到 GitHub → Settings → SSH and GPG keys
   ssh -T git@github.com
   ```
   remote 使用 `git@github.com:<用户名>/TradingFlow.git`

## 4. 推送后建议

- 仓库首页确认：README 正常渲染、`docs/images/screenshots/` 图片可访问、`LICENSE` 显示。
- 在 **Releases** 上传发布产物（不要提交进 Git）：`release/TradingFlow-1.0.0-v5.5-source.zip` 等；GitHub 单文件硬上限 100MB。
- Actions：`.github/workflows/ci.yml` 已包含 Windows pytest + 构建 + 安装包冒烟；首次启用请在 Actions 页观察一次。公开仓库 Actions 免费（有配额），私有仓库消耗分钟数。
- 建议先设为 Private 验证一遍，再决定是否 Public。
- 如不希望公开 `reports/`（含性能/评估数据）或 `docs/images/screenshots/`（界面截图），可在推送前把它们加入 `.gitignore` 并从暂存区移除：
  ```powershell
  git rm -r --cached reports docs/images/screenshots
  ```
  然后提交。

## 5. 当前仓库状态

- 分支：`main`
- 首次提交：`Initial import: TradingFlow v5.5 source`
- 可上传文件 380 个、约 20.9MB（源码 + 测试 + 文档 + 42 张截图 + 报告）
- 不含 `release/` 二进制、`patches/` 历史快照、本机数据与凭证
- 版本仍 v5.5；未重新打包；本说明不改变任何源码行为

## 6. 常见问题

- **push 被拒绝（non-fast-forward）**：新建仓库不要初始化 README；若已初始化，执行 `git pull --rebase origin main` 后再 push。
- **403 / Authentication failed**：确认 Token 的 Contents 权限与仓库访问范围；HTTPS 密码应填 Token 而非账号密码。
- **文件过大警告**：本仓库已排除 >5MB 的二进制与 release；若自行加入大文件，请改用 Releases/LFS。
- **换行警告**：`.gitattributes` 已统一文本换行、二进制不转换；首次提交后无需处理。
