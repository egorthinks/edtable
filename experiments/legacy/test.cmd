@echo off
setlocal
pushd "%~dp0"
ver > result.txt
.\python.exe z3_worker.py --demo < demo-model.json >> result.txt 2>&1
set "status=%errorlevel%"
type result.txt
if not "%status%"=="0" echo Test failed, exit code %status%
popd
if /i not "%~1"=="--quiet" pause
exit /b %status%
