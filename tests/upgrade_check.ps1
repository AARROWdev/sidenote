# Runs INSIDE Windows Sandbox: installs the old program (Sidenote, before the rename) with a copy of a real library, starts it,
# pins it to the taskbar, then installs Snapjot over it silently and checks the upgrade. Then the harder cases of the installer: Sidenote kept running
# (the person chose not to close it), a folder chosen for Snapjot kept by the next install, and the uninstaller. Writes C:\evidence\upgrade.json.
$ErrorActionPreference = 'Continue'
if ($env:USERNAME -ne 'WDAGUtilityAccount') { Write-Error 'upgrade_check.ps1 only runs inside Windows Sandbox.'; exit 2 }
$r = [ordered]@{}
function Note($k, $ok, $d = '') { $script:r[$k] = @{ ok = [bool]$ok; detail = "$d" } }
function Held($name) { $m = $null; if ([Threading.Mutex]::TryOpenExisting($name, [ref]$m)) { $m.Dispose(); $true } else { $false } }
function RunValue($n) { (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).$n }
function Hashes($root) {
    $h = @{}
    if (Test-Path $root) {
        Get-ChildItem $root -Recurse -File | ForEach-Object { $h[$_.FullName.Substring($root.Length + 1)] = (Get-FileHash $_.FullName -Algorithm SHA256).Hash }
    }
    $h
}
$wsh = New-Object -ComObject WScript.Shell
function Aumid($dir, $name) { (New-Object -ComObject Shell.Application).NameSpace($dir).ParseName($name).ExtendedProperty('System.AppUserModel.ID') }

$oldSetup = Get-ChildItem C:\setup -Filter 'SidenoteSetup-*.exe' | Select-Object -First 1
$newSetup = Get-ChildItem C:\setup -Filter 'SnapjotSetup-*.exe' | Select-Object -First 1
$progs = Join-Path $env:LOCALAPPDATA 'Programs'
$oldDir = Join-Path $progs 'Sidenote'; $oldExe = Join-Path $oldDir 'Sidenote.exe'
$newDir = Join-Path $progs 'Snapjot'; $newExe = Join-Path $newDir 'Snapjot.exe'
$oldData = Join-Path $env:LOCALAPPDATA 'Sidenote'; $newData = Join-Path $env:LOCALAPPDATA 'Snapjot'
$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$desktop = [Environment]::GetFolderPath('Desktop')
$pins = Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar'

# 1. the old program, as a person has it: installed with both tasks, their library in its data folder, running, pinned
$p0 = Start-Process $oldSetup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES', '/TASKS=desktopicon,startup' -Wait -PassThru
Set-Content (Join-Path $oldDir 'my notes.txt') 'a file of the person''s own in the program folder'
New-Item -ItemType Directory -Force $oldData | Out-Null
robocopy C:\library $oldData /E /NFL /NDL /NJH /NJS | Out-Null
$source = Hashes 'C:\library'
New-Item -ItemType Directory -Force $pins | Out-Null
$pin = $wsh.CreateShortcut((Join-Path $pins 'Sidenote.lnk')); $pin.TargetPath = $oldExe; $pin.Save()
$null = Start-Process $oldExe
for ($i = 0; $i -lt 30 -and -not (Held 'SidenoteAppMutex'); $i++) { Start-Sleep 1 }
Start-Sleep 3
Note 'before: Sidenote installed, its library in place, running, pinned, starts with Windows' (($p0.ExitCode -eq 0) -and (Test-Path $oldExe) -and (Held 'SidenoteAppMutex') -and (RunValue 'Sidenote') -and (Test-Path (Join-Path $desktop 'Sidenote.lnk'))) "exit $($p0.ExitCode); files in library: $($source.Count)"

# 2. Snapjot installed over it, silently, while it runs
$p1 = Start-Process $newSetup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES', '/CLOSEAPPLICATIONS' -Wait -PassThru
Start-Sleep 2
Note 'the Snapjot installer succeeds' ($p1.ExitCode -eq 0) "exit $($p1.ExitCode)"
Note 'Sidenote was closed' ((-not (Get-Process -Name Sidenote -ErrorAction SilentlyContinue)) -and -not (Held 'SidenoteAppMutex'))
Note 'Snapjot is installed in its own folder' (Test-Path $newExe) $newDir
$left = if (Test-Path $oldDir) { (Get-ChildItem $oldDir -Recurse -Force | ForEach-Object Name) -join ', ' } else { '' }
Note 'the old program is removed from its folder, and only a file of the person''s own is left there' ($left -eq 'my notes.txt') $left
$sm = @(Get-ChildItem $startMenu -Filter '*.lnk' | ForEach-Object BaseName)
Note 'the Start menu has Snapjot and Snapjot Editor, and no Sidenote shortcut' (($sm -contains 'Snapjot') -and ($sm -contains 'Snapjot Editor') -and -not ($sm | Where-Object { $_ -like 'Sidenote*' })) ($sm -join ', ')
$dk = @(Get-ChildItem $desktop -Filter '*.lnk' | ForEach-Object BaseName)
Note 'the desktop shortcut is Snapjot (the task carried over) and the Sidenote one is gone' (($dk -contains 'Snapjot') -and -not ($dk | Where-Object { $_ -like 'Sidenote*' })) ($dk -join ', ')
Note 'the start-up entry is Snapjot (the task carried over) and the Sidenote one is gone' ((-not (RunValue 'Sidenote')) -and ((RunValue 'Snapjot') -like "*$newExe*")) "Snapjot: $(RunValue 'Snapjot'); Sidenote: $(RunValue 'Sidenote')"
$pinNow = $wsh.CreateShortcut((Join-Path $pins 'Sidenote.lnk'))
$pinId = Aumid $pins 'Sidenote.lnk'
Note 'the taskbar pin now starts Snapjot, with its taskbar identity and its icon' (($pinNow.TargetPath -eq $newExe) -and ($pinId -eq 'Snapjot.Snapjot') -and ($pinNow.IconLocation -eq "$newExe,0")) "$($pinNow.TargetPath) / $pinId / $($pinNow.IconLocation)"
$un = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F1B2C7E-3A54-4D0B-9E21-5B7A8C4D1F36}_is1' -ErrorAction SilentlyContinue
$entries = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall' | ForEach-Object { (Get-ItemProperty $_.PSPath).DisplayName } | Where-Object { $_ -match 'Sidenote|Snapjot' })
Note 'one entry in Installed apps, named Snapjot, pointing at the new folder' (($entries.Count -eq 1) -and ($un.DisplayName -like 'Snapjot*') -and ($un.InstallLocation.TrimEnd('\') -eq $newDir)) "$($entries -join ' | '); $($un.InstallLocation)"
foreach ($ext in '.snapjot', '.sidenote') {
    $prog = (Get-ItemProperty "HKCU:\Software\Classes\$ext" -ErrorAction SilentlyContinue).'(default)'
    Note "$ext files open with Snapjot" ($prog -eq 'Snapjot.Project') $prog
}
$cmd = (Get-ItemProperty 'HKCU:\Software\Classes\Snapjot.Project\shell\open\command' -ErrorAction SilentlyContinue).'(default)'
Note 'the open command is Snapjot.exe --open' ($cmd -eq "`"$newExe`" --open `"%1`"") $cmd

# 3. the first start of Snapjot moves the library
$before = Hashes $oldData
$oldLog = if (Test-Path (Join-Path $oldData 'sidenote.log')) { [IO.File]::ReadAllBytes((Join-Path $oldData 'sidenote.log')) } else { $null }
$null = Start-Process $newExe
for ($i = 0; $i -lt 40 -and -not (Held 'SnapjotAppMutex'); $i++) { Start-Sleep 1 }
Start-Sleep 4
$after = Hashes $newData
$missing = @(); $changed = @()
foreach ($k in $before.Keys) {
    if ($k -eq 'sidenote.lock') { continue }
    $to = if ($k -eq 'sidenote.log') { 'snapjot.log' } else { $k }
    if (-not $after.ContainsKey($to)) { $missing += $k } elseif ($after[$to] -ne $before[$k] -and $k -notin 'settings.json', 'sidenote.log') { $changed += $k }
}
if ($null -ne $oldLog) {  # (the log keeps its old lines at the top; Snapjot adds its own after them)
    $newLog = [IO.File]::ReadAllBytes((Join-Path $newData 'snapjot.log'))
    $kept = ($newLog.Length -ge $oldLog.Length) -and ([BitConverter]::ToString($newLog, 0, $oldLog.Length) -eq [BitConverter]::ToString($oldLog))
    if (-not $kept) { $changed += 'sidenote.log' }
}
$caps = @($before.Keys | Where-Object { $_ -like 'captures\*' }).Count
Note 'Snapjot starts' (Held 'SnapjotAppMutex')
Note 'the old data folder is gone (moved, not copied)' (-not (Test-Path $oldData))
Note 'every file of the library is in the new folder, byte for byte' (($missing.Count -eq 0) -and ($changed.Count -eq 0) -and ($caps -gt 0)) "files before: $($before.Count) ($caps in captures); missing: $($missing -join ', '); changed: $($changed -join ', ')"
$srcCaps = @($source.Keys | Where-Object { $_ -like 'captures\*' })
$srcDiff = @($srcCaps | Where-Object { $after[$_] -ne $source[$_] })
Note 'every capture file of the copied library is unchanged after the whole upgrade' (($srcCaps.Count -gt 0) -and ($srcDiff.Count -eq 0)) "captures files: $($srcCaps.Count); differ: $($srcDiff -join ', ')"
Note 'settings carried over' ($after.ContainsKey('settings.json')) "same bytes: $($after['settings.json'] -eq $before['settings.json'])"

# 4. a .sidenote file opens with a double click (through the shell, into the running copy)
$capsBefore = @(Get-ChildItem (Join-Path $newData 'captures') -Directory).Count
$null = Start-Process 'C:\setup\before-the-rename.sidenote'
for ($i = 0; $i -lt 30 -and @(Get-ChildItem (Join-Path $newData 'captures') -Directory).Count -le $capsBefore; $i++) { Start-Sleep 1 }
$capsAfter = @(Get-ChildItem (Join-Path $newData 'captures') -Directory).Count
$roots = @(Get-CimInstance Win32_Process -Filter "Name='Snapjot.exe'")
Note 'a double-clicked .sidenote project opens in the running Snapjot as a new capture' ($capsAfter -eq $capsBefore + 1) "captures: $capsBefore -> $capsAfter; Snapjot processes: $($roots.Count)"

Stop-Process -Name Snapjot -Force -ErrorAction SilentlyContinue
for ($i = 0; $i -lt 15 -and (Held 'SnapjotAppMutex'); $i++) { Start-Sleep 1 }
$null = Start-Process $newExe -ArgumentList '--smoke', 'C:\evidence\smoke.json' -Wait -PassThru
$smoke = if (Test-Path C:\evidence\smoke.json) { Get-Content C:\evidence\smoke.json -Raw | ConvertFrom-Json }
Note 'the installed program reports 0.2.0 and does its work' (($smoke.version -eq '0.2.0') -and ($smoke.ok -eq $true)) ($smoke | ConvertTo-Json -Compress)

# 5. Sidenote kept running: the person chose not to close it. Nothing of it is touched; its folder is remembered and removed by the next install.
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F1B2C7E-3A54-4D0B-9E21-5B7A8C4D1F36}_is1'
function Remembered { (Get-ItemProperty 'HKCU:\Software\Snapjot\Setup' -ErrorAction SilentlyContinue).OldProgramFolder }
$custom = 'C:\Custom place\Snapjot'
$p2 = Start-Process $oldSetup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES', "/DIR=$oldDir" -Wait -PassThru
$null = Start-Process $oldExe
for ($i = 0; $i -lt 30 -and -not (Held 'SidenoteAppMutex'); $i++) { Start-Sleep 1 }
Start-Sleep 3
$p3 = Start-Process $newSetup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES', '/NOCLOSEAPPLICATIONS', "/DIR=`"$custom`"" -Wait -PassThru  # (quoted: the folder has a space)
Start-Sleep 2
$oldParts = (Test-Path $oldExe) -and (Test-Path (Join-Path $oldDir '_internal'))
Note 'with Sidenote kept running, the upgrade leaves it alone: still running, its files all there, its folder remembered' (($p2.ExitCode -eq 0) -and ($p3.ExitCode -eq 0) -and (Held 'SidenoteAppMutex') -and $oldParts -and ((Remembered) -eq $oldDir)) "exits $($p2.ExitCode)/$($p3.ExitCode); remembered: $(Remembered)"
Note 'Snapjot is installed in the folder chosen for it' (Test-Path (Join-Path $custom 'Snapjot.exe')) $custom
Stop-Process -Name Sidenote -Force -ErrorAction SilentlyContinue
for ($i = 0; $i -lt 15 -and (Held 'SidenoteAppMutex'); $i++) { Start-Sleep 1 }
$p4 = Start-Process $newSetup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES', '/CLOSEAPPLICATIONS' -Wait -PassThru
Start-Sleep 2
$loc = (Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue).InstallLocation
$left2 = if (Test-Path $oldDir) { (Get-ChildItem $oldDir -Recurse -Force | ForEach-Object Name) -join ', ' } else { '' }
Note 'the next install removes the Sidenote it had to leave, and forgets it' (($p4.ExitCode -eq 0) -and ($left2 -eq 'my notes.txt') -and -not (Remembered)) "exit $($p4.ExitCode); left: $left2; remembered: $(Remembered)"
Note 'the next install stays in the folder chosen for Snapjot (no second copy in the default folder)' (($loc.TrimEnd('\') -eq $custom) -and (Test-Path (Join-Path $custom 'Snapjot.exe'))) "$loc"

# 6. the uninstaller: removes a Sidenote folder an upgrade had to leave (only Sidenote's own files) and leaves the person's pin file
$fake = 'C:\Left behind\Sidenote'
New-Item -ItemType Directory -Force (Join-Path $fake '_internal') | Out-Null
Copy-Item $oldSetup.FullName (Join-Path $fake 'Sidenote.exe'); Set-Content (Join-Path $fake '_internal\x.dll') 'x'; Set-Content (Join-Path $fake 'keep.txt') 'mine'
New-Item -Force 'HKCU:\Software\Snapjot\Setup' | Out-Null
Set-ItemProperty 'HKCU:\Software\Snapjot\Setup' -Name OldProgramFolder -Value $fake
$p5 = Start-Process (Join-Path $custom 'unins000.exe') -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES' -Wait -PassThru
for ($i = 0; $i -lt 30 -and (Test-Path (Join-Path $custom 'Snapjot.exe')); $i++) { Start-Sleep 1 }
Start-Sleep 2
$left3 = if (Test-Path $fake) { (Get-ChildItem $fake -Recurse -Force | ForEach-Object Name) -join ', ' } else { '' }
Note 'uninstall removes the program and the left Sidenote (only its own files), and forgets it' (($p5.ExitCode -eq 0) -and -not (Test-Path (Join-Path $custom 'Snapjot.exe')) -and ($left3 -eq 'keep.txt') -and -not (Test-Path 'HKCU:\Software\Snapjot')) "exit $($p5.ExitCode); left: $left3"
Note 'uninstall leaves the person''s own taskbar pin file (as for any program that was uninstalled)' (Test-Path (Join-Path $pins 'Sidenote.lnk'))

$r['_all_ok'] = -not ($r.GetEnumerator() | Where-Object { $_.Key -notlike '_*' -and -not $_.Value.ok })
$r | ConvertTo-Json -Depth 4 | Set-Content C:\evidence\upgrade.json -Encoding UTF8
