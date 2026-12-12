$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '../..')
$originalPath = $env:PATH
try {
    # При поиске DLL предпочитаем библиотеки OR-Tools системным копиям protobuf.
    $solverLibs = python -c "import ortools, pathlib; print(pathlib.Path(ortools.__file__).parent / '.libs')"
    if ($LASTEXITCODE) { throw 'OR-Tools is missing' }
    $env:PATH = "$solverLibs;$originalPath"
    $common = @(
        '--onefile', '--noconfirm', '--noupx', '--clean', '--log-level', 'WARN',
        '--specpath', 'build', '--paths', "$PWD/src", '--paths', "$PWD",
        '--collect-binaries', 'ortools'
    )
    $resources = @(
        '--runtime-hook', "$PWD/packaging/windows/preload_solver.py",
        '--add-data', "$PWD/gui/*.ui:gui", '--add-data', "$PWD/gui/editor.qss:gui",
        '--add-data', "$PWD/gui/icons:gui/icons", '--add-data', "$PWD/examples/demo.zip:examples"
    )
    python -m PyInstaller @common --name EdTable --windowed @resources packaging/windows/desktop.py
    if ($LASTEXITCODE) { throw 'Desktop build failed' }

    python -m PyInstaller @common --name EdTable-CLI --console --python-option 'X utf8' src/edtable/__main__.py
    if ($LASTEXITCODE) { throw 'CLI build failed' }

    $desktop = Start-Process -FilePath "$PWD/dist/EdTable.exe" -ArgumentList '--smoke-test' -PassThru -WindowStyle Hidden
    if (!$desktop.WaitForExit(120000)) {
        $desktop.Kill()
        throw 'Desktop smoke test timed out'
    }
    if ($desktop.ExitCode) { throw "Desktop smoke test failed: $($desktop.ExitCode)" }
    & ./dist/EdTable-CLI.exe examples/school.json --time-limit 30
    if ($LASTEXITCODE) { throw 'CLI smoke test failed' }
}
finally {
    $env:PATH = $originalPath
    Pop-Location
}
