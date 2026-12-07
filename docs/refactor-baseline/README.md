# M0 基线冻结 · 2026-12-07

重构「蒜鸟自媒体平台」的起点快照。**后续每个里程碑的验收都以此为对照**。

- 分支：`my-easel`（8 个未提交项，M0 全程未改动）
- 机器时间：2026-12-07 08:38（pytest 结束时刻）

---

## 1. 环境

| 项 | 值 |
|---|---|
| Python | 3.12.13（`.venv`） |
| 依赖 | 127 个包，`uv` + 华为云镜像安装 |
| Node | v22.23.2 |
| 前端 | vite 8.1.4，`node_modules` 已存在 |

**biliup 装的是 1.2.9（wheel），不是最新的 1.3.8。**
1.3.8 在 Windows 没有 wheel，源码编译要 Rust + `aws-lc-sys`（MSVC 全量编 C 代码），实测 25 分钟未完成，已终止。
`setup.sh` 原本就用 `--prefer-binary` 规避同一问题，`pyproject.toml` 的约束是 `biliup>=1,<2`，1.2.9 合规。

---

## 2. 执行环境限制（影响基线可信度，必读）

我这边的执行沙箱**只允许写项目目录** `D:\data\autosocial\Easel`：

- 写 home（`C:\Users\Administrator`）或系统 TEMP → `PermissionError`
- 带 `O_TEMPORARY` 的创建（`tempfile.TemporaryFile`）→ **直接挂死**，不是报错
- PowerShell 自己的 `Set-Content` 不受限，只有 Python 子进程受限

因此基线做了三处妥协，**复现时必须用同样的命令**：

1. `TEMP/TMP/TMPDIR` 重定向到 `.pytest_tmp/`（已在 `.gitignore`）
2. deselect 5 个会探测 `~/.easel-browser-profiles` 的用例（会挂死）
3. 部分用例的临时目录清理报 `WinError 145`（沙箱副作用，非项目缺陷）

> 这意味着：**基线里的红灯有一部分是「我的环境」造成的，不是项目缺陷。**
> 你在普通终端里跑，数字会更干净。下表已按根因分开。

---

## 3. 前端基线

```
node --test "tests/frontend/*.test.mjs"
→ 142 passed / 0 failed（32.1s）
```

```
cd web/frontend && npm run build   → 通过
dist/assets/index-*.js    560.51 kB（gzip 177.17 kB）
dist/assets/index-*.css    92.69 kB（gzip  16.82 kB）
```

**M13 的验收线**：首屏 JS gzip 增幅 <15% → 上限 **≈ 203.7 kB**（当前 177.17 kB）。

---

## 4. 后端基线

```powershell
$env:TEMP="$PWD\.pytest_tmp"; $env:TMP=$env:TEMP; $env:TMPDIR=$env:TEMP
.venv\Scripts\python.exe -m pytest tests skills -v -p no:cacheprovider `
  --timeout=90 --timeout-method=thread --durations=20 `
  --deselect tests/test_pr1.py::test_cmd_web_propagates_nonzero_returncode `
  --deselect tests/test_pr1.py::test_cmd_web_returns_zero_on_success `
  --deselect tests/test_pr1.py::test_cmd_web_returns_1_when_script_missing `
  --deselect tests/test_runtime_env.py::test_web_launcher_passes_recovered_environment `
  --deselect tests/test_web_stale_dist.py::test_cmd_web_still_starts_with_stale_dist
```

```
95 failed, 1999 passed, 116 skipped, 5 deselected, 2 errors  —  361.94s
```

### 失败根因分类

| 根因 | 数量 | 性质 |
|---|---|---|
| 临时目录清理 `WinError 145` | 33 | **沙箱副作用**，非缺陷 |
| `web/app.py` 带 UTF-8 BOM | 14 | **真实缺陷，M1 必修** |
| 断言「路径不该存在却存在」 | 11 | 疑似真实缺陷（登录态标记未清理），需复核 |
| 接口 403 / 人工发布模式 | 7 | 配置态（当前处于人工发布模式） |
| 其他断言失败 | 7 | 待逐个看 |
| 未按预期抛异常（whoami） | 4 | 疑似真实缺陷，需复核 |
| 外部命令起不来 | 4 | `bun` 只是 `.ps1` shim；`openclaw` 未安装 |
| 零散（权限/采集/PDF） | 5 | 待逐个看 |
| **deselect** | 5 | 沙箱无法写 home 目录 |
| **errors** | 2 | real-lab-paper-promotion teardown |

原始输出：`pytest-baseline.txt`；分类结果：`failures-classified.txt`。

### 两个必须记下的真实缺陷

1. **`web/app.py` 以 UTF-8 BOM 开头（`EF BB BF`）**
   项目自己的用例 `test_core.py::test_text_io_always_pins_utf8_encoding[web/app.py]` 就是被它打红的，
   连带 13 个 `test_login_qr.py` 用例报 `SyntaxError: invalid non-printable character U+FEFF`。
   同类带 BOM 的文件还有 8 个（`skills/shared/scripts/ego_accounts.py` 等）。
   **M1 改名时顺手统一去 BOM**，否则后面改 `web/app.py` 会一直踩。

2. **登录态标记清理异常**（11 + 4 个用例）
   例如 `test_mp_expired_session_can_use_appid_without_faking_backend_login`：
   `api_account_whoami` 返回 `loggedIn: True` 后，旧标记 `wechat-oa-mp.json` 没有被删除。
   这块属于 M4 账户工作台的地基，**建议 M4 开工前先单独复跑确认是代码问题还是本地真实登录态干扰**。

### 未能定位的 10 个失败

`skills/builtin/real-lab-paper-promotion/scripts/test_promotion.py` 报 16 个失败，但只有 1 个详情块，
其余需单独复跑查看（该技能依赖 PDF 渲染与截图，环境敏感）。

---

## 5. 现状截图（6 页）

| 文件 | 页面 | 说明 |
|---|---|---|
| `01-dashboard.png` | 工作台 | 可见文本 1192 字 |
| `02-ideas.png` | 选题库 | **三列看板，0 条数据**（待做/进行中/已完成全是「拖点选题进来吧」） |
| `03-publish.png` | 发布中心 | |
| `04-accounts.png` | 账号 | |
| `05-outputs.png` | 内容库 | 缩略图最多的一页 |
| `06-trends.png` | 热点雷达 | 文本量最大（4308 字） |

每页附 `*.txt`（页面可见文本前 1500 字）作为「截图内容对不对」的可核验证据。
截图脚本：`_refs/baseline_shots.py`（Playwright 驱动系统 Chrome，1440×900，已跳过首次引导）。

截图里已能直接看到的现状问题：
- 侧栏品牌仍是 **Easel**（M1 要改成蒜鸟）
- 选题库是纯看板空态，没有列表/详情双栏（M5 要重做）
- 工作台首屏没有账户数据（M3 要重排）

---

## 6. 待你拍板

1. **基线 95 个红灯怎么处理？**
   - A：重构过程中顺手清零（会拖慢节奏，但地基干净）
   - B：只保证「不新增红灯」，存量单独排期（推荐，节奏优先）
2. **`web/app.py` 去 BOM** 放在 M1 一起做（我倾向放 M1，改名时顺手）。
3. **biliup 锁 1.2.9** 是否可接受（Windows 无 1.3.8 wheel，锁版本能避免以后重编）。

---

## 7. 复现方式

```powershell
# 后端
$env:TEMP="$PWD\.pytest_tmp"; $env:TMP=$env:TEMP; $env:TMPDIR=$env:TEMP
.venv\Scripts\python.exe -m pytest tests skills -q --timeout=90

# 前端
node --test "tests/frontend/*.test.mjs"
cd web/frontend && npm run build

# 截图（需先起服务）
$env:EASEL_PORT='7860'; .venv\Scripts\python.exe web\app.py
.venv\Scripts\python.exe _refs\baseline_shots.py docs/refactor-baseline
```

> 服务必须用 `python web/app.py` 直接起，不能用 `easel web`：
> 后者启动前会探测 `~/.easel-browser-profiles` 的可写性，在受限环境里会挂死。
