# Runs INSIDE Windows Sandbox: runs the program's own self test (real screen grab, window list, area capture, redaction, scrolling
# capture) at several display scales, and writes C:\evidence\dpi.json.
#
# The Sandbox's own display cannot be changed from inside (SPI_SETLOGICALDPIOVERRIDE is refused there), so the scale is set the way Qt
# takes it from Windows: QT_SCREEN_SCALE_FACTORS gives the screen a devicePixelRatio, a logical size (physical size / scale) and keeps
# its top left in desktop pixels, which is exactly what a Windows screen at 125-200% reports to Qt. Everything else (grabbing the real
# screen, the real window list, the real pointer-free capture) is real.
$ErrorActionPreference = 'Continue'
if ($env:USERNAME -ne 'WDAGUtilityAccount') { Write-Error 'dpi_check.ps1 only runs inside Windows Sandbox.'; exit 2 }
$r = [ordered]@{}
$seen = @()
foreach ($scale in '1', '1.25', '1.5', '1.75', '2') {
    $env:QT_SCREEN_SCALE_FACTORS = $scale
    $env:QT_ENABLE_HIGHDPI_SCALING = '1'
    $f = "C:\evidence\selftest-$scale.json"
    Remove-Item $f -ErrorAction SilentlyContinue
    $p = Start-Process 'C:\app\Sidenote.exe' -ArgumentList '--selftest', $f -Wait -PassThru
    if (Test-Path $f) {
        $j = Get-Content $f -Raw | ConvertFrom-Json
        $got = if ($j._screens) { $j._screens[0][4] } else { 0 }
        $seen += $got
        $bad = @($j.PSObject.Properties | Where-Object { $_.Name -notlike '_*' -and -not $_.Value.ok } | ForEach-Object Name)
        $detail = @{ asked = $scale; ratio = $got; screens = $j._screens; failed = $bad; exit = $p.ExitCode }
        foreach ($b in $bad) { $detail[$b] = $j.$b.detail }
        $r["scale $scale (screen reports $got)"] = @{ ok = ($bad.Count -eq 0 -and [double]$got -eq [double]$scale -and $p.ExitCode -eq 0); detail = $detail }
    } else {
        $r["scale $scale"] = @{ ok = $false; detail = @{ exit = $p.ExitCode; note = 'the self test wrote nothing' } }
    }
}
$distinct = @($seen | Where-Object { $_ } | Sort-Object -Unique)
$r['the scale really changed'] = @{ ok = ($distinct.Count -ge 4); detail = "scales seen: $($distinct -join ', ')" }
$r['_all_ok'] = -not ($r.GetEnumerator() | Where-Object { $_.Key -notlike '_*' -and -not $_.Value.ok })
$r | ConvertTo-Json -Depth 6 | Set-Content C:\evidence\dpi.json -Encoding UTF8
