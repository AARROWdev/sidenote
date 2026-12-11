# Runs INSIDE Windows Sandbox: runs the program's own self test again and again at ONE display scale and writes C:\evidence\repeat.json,
# to find out whether a check that failed once is a real fault or a one-off (sandbox_selftest.py repeat <scale> <count>).
#
# The scale is set the way dpi_check.ps1 sets it (QT_SCREEN_SCALE_FACTORS). One warm-up run at scale 1 comes first and is not counted: the
# failure being looked into happened on the second run after the Sandbox started. Every run is a fresh Sidenote process; a run's own
# result file stays in the evidence folder.
param([string]$Scale = '1.25', [int]$Count = 20)
$ErrorActionPreference = 'Continue'
if ($env:USERNAME -ne 'WDAGUtilityAccount') { Write-Error 'dpi_repeat.ps1 only runs inside Windows Sandbox.'; exit 2 }
$env:QT_ENABLE_HIGHDPI_SCALING = '1'
$r = [ordered]@{}

function One($scaleToUse, $name) {
    $env:QT_SCREEN_SCALE_FACTORS = $scaleToUse
    $f = "C:\evidence\$name.json"
    Remove-Item $f -ErrorAction SilentlyContinue
    $t0 = Get-Date
    $p = Start-Process 'C:\app\Sidenote.exe' -ArgumentList '--selftest', $f -Wait -PassThru
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    if (-not (Test-Path $f)) { return @{ ok = $false; detail = @{ exit = $p.ExitCode; secs = $secs; note = 'the self test wrote nothing' } } }
    $j = Get-Content $f -Raw | ConvertFrom-Json
    $got = if ($j._screens) { $j._screens[0][4] } else { 0 }
    $bad = @($j.PSObject.Properties | Where-Object { $_.Name -notlike '_*' -and -not $_.Value.ok } | ForEach-Object Name)
    $detail = @{ ratio = $got; failed = $bad; exit = $p.ExitCode; secs = $secs }
    foreach ($b in $bad) { $detail[$b] = $j.$b.detail }
    $scroll = $j.PSObject.Properties['a scrolling window is joined into one exact picture']
    if ($scroll) { $detail['scroll_ok'] = [bool]$scroll.Value.ok; $detail['scroll_detail'] = $scroll.Value.detail }
    return @{ ok = ($bad.Count -eq 0 -and [double]$got -eq [double]$scaleToUse -and $p.ExitCode -eq 0); detail = $detail }
}

$warm = One '1' 'warmup'
$r['warm-up at scale 1 (not counted)'] = $warm
$failed = 0
$scrollFailed = 0
for ($i = 1; $i -le $Count; $i++) {
    $res = One $Scale ("run-{0:D2}" -f $i)
    if (-not $res.ok) { $failed++ }
    if ($res.detail.ContainsKey('scroll_ok') -and -not $res.detail['scroll_ok']) { $scrollFailed++ }
    $r[("run {0:D2} at scale {1}" -f $i, $Scale)] = $res
    # written after every run, so a run that is cut short still leaves what it had
    $r['_runs_so_far'] = $i
    $r['_runs_failed'] = $failed
    $r['_scroll_failed'] = $scrollFailed
    $r['_all_ok'] = ($failed -eq 0)
    $r | ConvertTo-Json -Depth 8 | Set-Content C:\evidence\repeat-progress.json -Encoding UTF8
}
$r['_runs'] = $Count
$r['_runs_failed'] = $failed
$r['_scroll_failed'] = $scrollFailed
$r['_all_ok'] = ($failed -eq 0)
$r | ConvertTo-Json -Depth 8 | Set-Content C:\evidence\repeat.json -Encoding UTF8
