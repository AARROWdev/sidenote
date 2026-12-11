# Builds Sidenote for Windows:
#   build\dist\Sidenote\Sidenote.exe          the app (PyInstaller one-folder build)
#   dist\SidenoteSetup-<ver>.exe              the installer (Inno Setup 6)
#   dist\Sidenote-<ver>-portable-win64.zip    the portable version
# Needs: .venv with requirements + pyinstaller, and Inno Setup 6 (winget install JRSoftware.InnoSetup).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
# a release is built from an empty folder: nothing left from an earlier build (a removed licence text, an old DLL) can ship
Remove-Item dist, build -Recurse -Force -ErrorAction SilentlyContinue

$m = Select-String -Path sidenote.py -Pattern '^VERSION = "([^"]+)"'
if (-not $m) { throw 'VERSION not found in sidenote.py' }
$ver = $m.Matches[0].Groups[1].Value

.\.venv\Scripts\python make_icon.py sidenote.ico
if ($LASTEXITCODE) { throw "make_icon failed ($LASTEXITCODE)" }
# Nothing in Sidenote reaches the network, so nothing that can is packed: no Qt network, web, QML or Quick modules, and none of
# Python's network libraries (tests\test_bundle.py checks the result).
# (the list of what could reach the network is network_modules.py, shared with the tests; the rest is trimmed to keep the folder small)
$net = & .\.venv\Scripts\python -c "import network_modules as n; print(' '.join(n.pyinstaller_excludes()))"
if ($LASTEXITCODE) { throw "network_modules.py could not be read ($LASTEXITCODE)" }
$drop = @($net -split ' ') + 'PySide6.QtQuickWidgets','PySide6.Qt3DCore','PySide6.QtMultimedia','PySide6.QtPdf',
        'PySide6.QtSvg','PySide6.QtOpenGL','PySide6.QtSql','PySide6.QtTest','unittest','pydoc','sqlite3','psutil','select'
$excl = $drop | ForEach-Object { '--exclude-module'; $_ }
.\.venv\Scripts\python -m PyInstaller --noconfirm --windowed --name Sidenote --icon "$PSScriptRoot\sidenote.ico" --add-data "$PSScriptRoot\fonts;fonts" @excl `
    --distpath build\dist --workpath build\work --specpath build sidenote.py
if ($LASTEXITCODE) { throw "PyInstaller failed ($LASTEXITCODE)" }
# PyInstaller packs the Qt libraries that PySide6's plugins link to; none of them is used, and some can reach the network
$qt = 'build\dist\Sidenote\_internal\PySide6'
Get-ChildItem $qt -Filter 'Qt6*.dll' | Where-Object { $_.Name -match 'Network|Qml|Quick|Pdf|OpenGL|Svg' } | Remove-Item -Force
# Qt's software OpenGL fallback (Mesa llvmpipe) is not used: Sidenote draws with QtWidgets on the raster engine. It goes, and
# tests\check_licenses.py fails if it comes back.
Remove-Item (Join-Path $qt 'opengl32sw.dll') -Force -ErrorAction SilentlyContinue
if (Test-Path (Join-Path $qt 'opengl32sw.dll')) { throw 'The software OpenGL fallback is still in the build' }
# the virtual keyboard is GPL-3.0 or commercial only, and the program does not use it: it goes, with its input-context plugin
Get-ChildItem $qt -Filter 'Qt6VirtualKeyboard*' | Remove-Item -Force
if (Get-ChildItem $qt -Filter 'Qt6VirtualKeyboard*') { throw 'The GPL-only virtual keyboard is still in the build' }
foreach ($p in 'plugins\tls', 'plugins\networkinformation', 'plugins\imageformats\qpdf.dll', 'plugins\imageformats\qsvg.dll', 'plugins\iconengines', 'plugins\platforminputcontexts') {
    Remove-Item (Join-Path $qt $p) -Recurse -Force -ErrorAction SilentlyContinue
}
Copy-Item README.md build\dist\Sidenote
Copy-Item fonts\Inter-OFL-LICENSE.txt build\dist\Sidenote
foreach ($f in 'Inter-Regular.ttf', 'Inter-Medium.ttf', 'Inter-SemiBold.ttf', 'Inter-Bold.ttf') {
    if (-not (Test-Path "build\dist\Sidenote\_internal\fonts\$f")) { throw "The font $f is not in the built program" }
}
Copy-Item LICENSE build\dist\Sidenote
Copy-Item THIRD-PARTY-NOTICES.md build\dist\Sidenote
Copy-Item LICENSES build\dist\Sidenote\LICENSES -Recurse
if (-not (Test-Path 'build\dist\Sidenote\LICENSES\LGPL-3.0-only.txt')) { throw 'The license texts are not in the built program' }
.\.venv\Scripts\python tests\check_licenses.py build\dist\Sidenote
if ($LASTEXITCODE) { throw 'The built program has a file that is not in the license table (tests\check_licenses.py)' }

.\.venv\Scripts\python tests\check_bundle.py build\dist\Sidenote
if ($LASTEXITCODE) { throw 'The built program contains something that can reach the network' }

$iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw 'Inno Setup 6 not found (winget install JRSoftware.InnoSetup)' }
New-Item -ItemType Directory -Force dist | Out-Null
& $iscc /Q "/DAppVersion=$ver" installer\sidenote.iss
if ($LASTEXITCODE) { throw "Inno Setup failed ($LASTEXITCODE)" }

$zip = "dist\Sidenote-$ver-portable-win64.zip"
Compress-Archive -Path build\dist\Sidenote -DestinationPath $zip -Force
Write-Host "Built build\dist\Sidenote\Sidenote.exe, dist\SidenoteSetup-$ver.exe, $zip"
