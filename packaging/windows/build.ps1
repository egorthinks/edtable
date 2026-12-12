param([switch]$Legacy)

$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '../..')
$originalPath = $env:PATH
try {
    $common = @(
        '--onefile', '--noconfirm', '--noupx', '--clean', '--log-level', 'WARN',
        '--specpath', 'build', '--paths', "$PWD/src", '--paths', "$PWD"
    )
    $resources = @(
        '--add-data', "$PWD/gui/*.ui:gui", '--add-data', "$PWD/gui/editor.qss:gui",
        '--add-data', "$PWD/gui/icons:gui/icons", '--add-data', "$PWD/examples/demo.zip:examples"
    )
    if ($Legacy) {
        $name = 'EdTable-Legacy'
        python -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 8) and sys.maxsize == 2147483647 else 1)"
        if ($LASTEXITCODE) { throw 'Legacy requires Python 3.8 x86' }
        $solverLibs = python -c "import z3, pathlib; print(pathlib.Path(z3.__file__).parent / 'lib')"
        if ($LASTEXITCODE) { throw 'Z3 is missing' }
        $common += @('--exclude-module', 'ortools', '--add-binary', "$solverLibs/*.dll:z3/lib")
    } else {
        $name = 'EdTable'
        python -c "import sys; sys.exit(0 if sys.maxsize > 2147483647 else 1)"
        if ($LASTEXITCODE) { throw 'Modern requires Python x64' }
        $solverLibs = python -c "import ortools, pathlib; print(pathlib.Path(ortools.__file__).parent / '.libs')"
        if ($LASTEXITCODE) { throw 'OR-Tools is missing' }
        $common += @('--collect-binaries', 'ortools', '--exclude-module', 'z3')
        $resources += @('--runtime-hook', "$PWD/packaging/windows/preload_solver.py")
    }
    # При сборке предпочитаем DLL из пакета решателя системным копиям.
    $env:PATH = "$solverLibs;$originalPath"
    python -m PyInstaller @common --name $name --windowed @resources packaging/windows/desktop.py
    if ($LASTEXITCODE) { throw 'Desktop build failed' }
    $env:PATH = $originalPath
    $desktop = Start-Process -FilePath "$PWD/dist/$name.exe" -ArgumentList '--smoke-test' -PassThru -WindowStyle Hidden
    if (!$desktop.WaitForExit(120000)) {
        $desktop.Kill()
        throw 'Desktop smoke test timed out'
    }
    if ($desktop.ExitCode) { throw "Desktop smoke test failed: $($desktop.ExitCode)" }
    if ($Legacy) { return }

    $env:PATH = "$solverLibs;$originalPath"
    python -m PyInstaller @common --name EdTable-CLI --console --python-option 'X utf8' src/edtable/__main__.py
    if ($LASTEXITCODE) { throw 'CLI build failed' }
    $env:PATH = $originalPath
    & ./dist/EdTable-CLI.exe examples/school.json --time-limit 30
    if ($LASTEXITCODE) { throw 'CLI smoke test failed' }
}
finally {
    $env:PATH = $originalPath
    Pop-Location
}
