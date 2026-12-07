@ECHO off
REM ============================================================
REM  DSH 的 Electron 形态启动器（模板）
REM
REM  为什么需要它：Easel 只认 "DeepSeek Harness.exe" --expose-internals "…dsh/lib/bin.js"
REM  这种 Electron 形态的 shim；npm 装出来的 dsh.cmd 是 `node …\lib\bin.js` 形态，
REM  解析不出 --expose-internals，会直接报「dsh 的 Windows 启动入口无法识别」。
REM
REM  用法：复制本文件为 tools\dsh-electron.cmd，把下面两个路径改成自己机器上的实际路径，
REM  然后启动 Web 前设置环境变量 EASEL_DSH_CLI=…\tools\dsh-electron.cmd
REM  （或直接把这个文件放到 Easel 的 tools/ 目录，Easel 会自动优先读取它）
REM ============================================================
SETLOCAL
SET "ELECTRON_RUN_AS_NODE=1"
"C:\Program Files\DeepSeek Harness\DeepSeek Harness.exe" --expose-internals "C:\Program Files\DeepSeek Harness\resources\app\dsh\node_modules\@deepseek-ai\dsh\lib\bin.js" %*
EXIT /b %ERRORLEVEL%
