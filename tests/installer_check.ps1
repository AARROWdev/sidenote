# Runs INSIDE Windows Sandbox: installs Sidenote silently, checks it, then uninstalls it, and writes C:\evidence\installer.json.
$ErrorActionPreference = 'Continue'
# Installs and uninstalls the real program and kills Sidenote by name: only ever inside the disposable Sandbox (as selftest.py insists).
if ($env:USERNAME -ne 'WDAGUtilityAccount') { Write-Error 'installer_check.ps1 only runs inside Windows Sandbox.'; exit 2 }
$r = [ordered]@{}
function Note($k, $ok, $d = '') { $script:r[$k] = @{ ok = [bool]$ok; detail = "$d" } }
function Mutex { $m = $null; if ([Threading.Mutex]::TryOpenExisting('SidenoteAppMutex', [ref]$m)) { $m.Dispose(); $true } else { $false } }
function WaitUninstallers { for ($i = 0; $i -lt 30 -and (Get-Process -Name 'unins*', '_unins*' -ErrorAction SilentlyContinue); $i++) { Start-Sleep 1 } }
function RunKey { [bool](Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).Sidenote }

$setup = Get-ChildItem C:\setup -Filter 'SidenoteSetup-*.exe' | Select-Object -First 1
# the start-up entry exists only when it is chosen: a silent install without the task writes nothing (then it is removed again)
$p0 = Start-Process $setup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES' -Wait -PassThru
$dir0 = Join-Path $env:LOCALAPPDATA 'Programs\Sidenote'
Note 'no start-up entry unless the task is chosen' (($p0.ExitCode -eq 0) -and (Test-Path (Join-Path $dir0 'Sidenote.exe')) -and -not (RunKey)) "exit $($p0.ExitCode)"
$null = Start-Process (Join-Path $dir0 'unins000.exe') -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES' -Wait -PassThru
WaitUninstallers
for ($i = 0; $i -lt 20 -and (Test-Path (Join-Path $dir0 'Sidenote.exe')); $i++) { Start-Sleep 1 }
$p = Start-Process $setup.FullName -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES', '/TASKS=startup' -Wait -PassThru
Note 'silent install succeeds' ($p.ExitCode -eq 0) "exit $($p.ExitCode)"
$dir = Join-Path $env:LOCALAPPDATA 'Programs\Sidenote'
$exe = Join-Path $dir 'Sidenote.exe'
Note 'installed per user, no administrator' (Test-Path $exe) $dir
Note 'start menu entry' (Test-Path (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Sidenote.lnk'))
$lnkDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$aumid = (New-Object -ComObject Shell.Application).NameSpace($lnkDir).ParseName('Sidenote.lnk').ExtendedProperty('System.AppUserModel.ID')
Note 'the start menu shortcut carries the taskbar identity of the program' ($aumid -eq 'Sidenote.Sidenote') "AppUserModelID: $aumid"
Note 'a second start menu entry, Sidenote Editor' (Test-Path (Join-Path $lnkDir 'Sidenote Editor.lnk'))
$aumidEditor = (New-Object -ComObject Shell.Application).NameSpace($lnkDir).ParseName('Sidenote Editor.lnk').ExtendedProperty('System.AppUserModel.ID')
Note 'the Sidenote Editor shortcut carries its own taskbar identity' (($aumidEditor -eq 'Sidenote.Editor') -and ($aumidEditor -ne $aumid)) "AppUserModelID: $aumidEditor"
$wsh = New-Object -ComObject WScript.Shell
$editorLink = $wsh.CreateShortcut((Join-Path $lnkDir 'Sidenote Editor.lnk'))
Note 'the Sidenote Editor shortcut starts the program with --editor' (($editorLink.TargetPath -eq $exe) -and ($editorLink.Arguments -eq '--editor')) "$($editorLink.TargetPath) $($editorLink.Arguments)"
# searching "Sidenote" in Start finds both entries (Start lists the shortcuts of the Start menu folder by name)
$found = @(Get-ChildItem $lnkDir -Filter '*.lnk' | Where-Object { $_.BaseName -like '*Sidenote*' } | ForEach-Object BaseName)
Note 'the Start menu has both Sidenote and Sidenote Editor' (($found -contains 'Sidenote') -and ($found -contains 'Sidenote Editor')) ($found -join ', ')
Note 'uninstaller present' (Test-Path (Join-Path $dir 'unins000.exe'))
Note 'start with Windows task wrote the Run value' (RunKey)
Note 'license and readme shipped' ((Test-Path (Join-Path $dir 'LICENSE')) -and (Test-Path (Join-Path $dir 'README.md')))

# a windowed program has no console: PowerShell would not wait for it, so it is started and waited for
$null = Start-Process $exe -ArgumentList '--smoke', 'C:\evidence\smoke.json' -Wait -PassThru
$smoke = Get-Content C:\evidence\smoke.json -Raw | ConvertFrom-Json
Note 'reports its version' ($smoke.version -match '^\d+\.\d+\.\d+$') "$($smoke.version)"
Note 'installed program does its work (smoke)' ($smoke.ok -eq $true) ($smoke | ConvertTo-Json -Compress)

# the installed program draws a PDF in its helper process (sidenote.exe --render-pdf): the helper must say DONE, leave the pages as pictures and end with exit code 0
# (Windows draws with Direct2D, and some AMD display drivers crash a program that exits normally after it: only the helper ends itself hard, the program never does)
$pdfWork = 'C:\evidence\pdfpages'
New-Item -ItemType Directory -Force $pdfWork | Out-Null
$pp = Start-Process $exe -ArgumentList '--render-pdf', 'C:\setup\sample.pdf', $pdfWork, '5' -Wait -PassThru -RedirectStandardOutput 'C:\evidence\pdf_out.txt'
$pdfOut = if (Test-Path 'C:\evidence\pdf_out.txt') { (Get-Content 'C:\evidence\pdf_out.txt' -Raw) } else { '' }
Note 'the installed program draws a PDF in its helper process and the helper ends cleanly' (($pp.ExitCode -eq 0) -and ($pdfOut -match 'DONE') -and (Test-Path (Join-Path $pdfWork 'page0.png')) -and (Test-Path (Join-Path $pdfWork 'page1.png'))) "exit $($pp.ExitCode); $pdfOut"

# Explorer may run the start-up entry that was just installed (a fresh Sandbox starts it late): that copy is the one running copy;
# when none appears the test starts one itself. Either way there must be exactly ONE process tree before the second start below.
for ($i = 0; $i -lt 25 -and -not (Get-Process -Name Sidenote -ErrorAction SilentlyContinue); $i++) { Start-Sleep 1 }
if (-not (Get-Process -Name Sidenote -ErrorAction SilentlyContinue)) { $null = Start-Process $exe }
Start-Sleep 6
function Roots { $all = @(Get-CimInstance Win32_Process -Filter "Name='Sidenote.exe'"); ,@($all | Where-Object { $all.ProcessId -notcontains $_.ParentProcessId }) }
function LockPid { $f = Join-Path $env:LOCALAPPDATA 'Sidenote\sidenote.lock'; if (Test-Path $f) { [int](Get-Content $f -TotalCount 1) } else { 0 } }
$roots1 = Roots
$lock1 = LockPid
$tree1 = @(Get-CimInstance Win32_Process -Filter "Name='Sidenote.exe'" | Where-Object { $_.ProcessId -eq $lock1 -or $roots1.ProcessId -contains $_.ParentProcessId -or $roots1.ProcessId -contains $_.ProcessId })
Note 'starts and stays running in the tray' (($roots1.Count -eq 1) -and ($tree1.ProcessId -contains $lock1)) "roots: $(($roots1.ProcessId) -join ','); lock holder: $lock1"
$un = Join-Path $dir 'unins000.exe'
$held = Mutex
$u1 = Start-Process $un -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES' -Wait -PassThru
WaitUninstallers
Note 'the running program holds its mutex' $held
Note 'uninstall is refused while it runs' (Test-Path $exe) "exit $($u1.ExitCode)"

Add-Type @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public class SnWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  public static List<string> Titles(int[] pids) {
    var r = new List<string>();
    EnumWindows(delegate(IntPtr h, IntPtr l) { int pid; GetWindowThreadProcessId(h, out pid); if (IsWindowVisible(h) && Array.IndexOf(pids, pid) >= 0) { var sb = new StringBuilder(256); GetWindowText(h, sb, 256); if (sb.Length > 0) r.Add(sb.ToString()); } return true; }, IntPtr.Zero);
    return r;
  }
}
"@
function Titles { $pids = @(Get-Process -Name Sidenote -ErrorAction SilentlyContinue | ForEach-Object Id); [string[]][SnWin]::Titles([int[]]$pids) }
$t0 = @(Titles)
Note 'the capture panel is what the running copy shows after a plain start (never the Editor)' (($t0 -contains 'Sidenote: capture') -and -not ($t0 | Where-Object { $_ -like 'Sidenote Editor*' })) ($t0 -join ' | ')

# a second start while the first runs: the lock must stay with the first copy, and the second hands over to it and ends at once, without a message window
$second = Start-Process $exe -PassThru
$ended = $second.WaitForExit(15000)
Note 'a second start hands over to the running copy and ends quietly' ($ended -and $second.ExitCode -eq 0) "ended: $ended, exit: $(if ($ended) { $second.ExitCode })"
Start-Sleep 2
# a start of Sidenote Editor (its own shortcut: Sidenote.exe --editor) hands over too, and the Editor window opens in the running copy
$edStart = Start-Process $exe -ArgumentList '--editor' -PassThru
$edEnded = $edStart.WaitForExit(15000)
Start-Sleep 3
$t1 = @(Titles)
Note 'a start of Sidenote Editor hands over, ends quietly, and the Editor window opens in the running copy' ($edEnded -and $edStart.ExitCode -eq 0 -and ($t1 | Where-Object { $_ -like 'Sidenote Editor*' }).Count -ge 1) "ended: $edEnded, exit: $(if ($edEnded) { $edStart.ExitCode }), windows: $($t1 -join ' | ')"
$lock2 = LockPid
$detail = "lock before: $lock1; after the second start: $lock2; second pid: $($second.Id)"
$secondUp = Get-CimInstance Win32_Process -Filter "Name='Sidenote.exe'" | Where-Object { $_.ProcessId -eq $second.Id -or $_.ParentProcessId -eq $second.Id }
Stop-Process -Name Sidenote -Force -ErrorAction SilentlyContinue   # by name, so a start-up copy goes too
for ($i = 0; $i -lt 15 -and (Mutex); $i++) { Start-Sleep 1 }
Note 'a second copy does not take the lock from the first' (($lock1 -ne 0) -and ($lock2 -eq $lock1) -and ($secondUp.ProcessId -notcontains $lock2)) $detail
$stillHeld = Mutex
$u2 = Start-Process $un -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES' -Wait -PassThru
WaitUninstallers
for ($i = 0; $i -lt 20 -and (Test-Path $exe); $i++) { Start-Sleep 1 }
Note 'uninstall removes the program' (-not (Test-Path $exe)) "exit $($u2.ExitCode); mutex still held after the program ended: $stillHeld; procs: $((Get-Process | Where-Object { $_.Name -match 'unins|Sidenote' } | ForEach-Object Name) -join ',')"
Note 'uninstall removes the start-up entry' (-not (RunKey))

$r['_all_ok'] = -not ($r.GetEnumerator() | Where-Object { $_.Key -notlike '_*' -and -not $_.Value.ok })
$r | ConvertTo-Json -Depth 4 | Set-Content C:\evidence\installer.json -Encoding UTF8
