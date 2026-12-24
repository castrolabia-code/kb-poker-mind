# Instala, ejecuta, reinstala y desinstala el producto real en silencio.
param([string]$Setup = "dist\KB-POKER-MIND-Setup-x64.exe", [string]$Out = "reports")
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$app = Join-Path $env:LOCALAPPDATA "Programs\KB POKER MIND"
$exe = Join-Path $app "KB-POKER-MIND.exe"
$menu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\KB POKER MIND"
$desk = Join-Path ([Environment]::GetFolderPath("Desktop")) "KB POKER MIND.lnk"
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0E7C1B-5E0B-4B53-9B5D-9E1C7A2F4D10}_is1"
function Check($name, $ok) {
  Write-Host ("[{0}] {1}" -f $(if ($ok) { "OK" } else { "FALLO" }), $name)
  if (-not $ok) { throw "Falló: $name" }
}
function Install {
  $p = Start-Process $Setup "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /TASKS=desktopicon /LOG=$Out\install.log" -Wait -PassThru
  Check "instalador termina con 0" ($p.ExitCode -eq 0)
}
# Sin Python en el PATH: el producto debe bastarse a sí mismo.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
Remove-Item Env:PYTHON* -ErrorAction SilentlyContinue
$env:KBPOKER_CONFIG_DIR = Join-Path $env:TEMP "kbpoker-test"

Install
Check "ejecutable instalado" (Test-Path $exe)
Check "acceso directo en el menú Inicio" (Test-Path (Join-Path $menu "KB POKER MIND.lnk"))
Check "acceso directo en el escritorio" (Test-Path $desk)
Check "registrado en Aplicaciones" (Test-Path $key)
Check "licencias incluidas" (Test-Path (Join-Path $app "_internal\licenses\LGPL-3.0.txt"))
$mb = [math]::Round((Get-ChildItem $app -Recurse | Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host "Tamaño instalado: $mb MB · instalador: $([math]::Round((Get-Item $Setup).Length / 1MB, 1)) MB"

foreach ($scale in "1", "1.25", "1.5", "2") {
  $env:QT_SCALE_FACTOR = $scale
  $json = "$Out\self-test-$scale.json"
  $p = Start-Process $exe "--self-test `"$json`"" -Wait -PassThru
  Get-Content $json -Encoding UTF8 | Write-Host
  Check "autocomprobación a escala $scale" ($p.ExitCode -eq 0)
}
Remove-Item Env:QT_SCALE_FACTOR

# Arranque normal, como lo haría el usuario.
$p = Start-Process $exe -PassThru
Start-Sleep 8
$p.Refresh()
Check "arranca y sigue abierto" (-not $p.HasExited)
Write-Host "Memoria tras arrancar: $([math]::Round($p.WorkingSet64 / 1MB, 1)) MB · hilos: $($p.Threads.Count)"
$c0 = $p.TotalProcessorTime; Start-Sleep 5; $p.Refresh()
Write-Host "CPU en reposo: $([math]::Round(($p.TotalProcessorTime - $c0).TotalSeconds / 5 * 100, 2)) % de un núcleo"
Stop-Process $p -Force; Start-Sleep 1
Check "guardó la configuración" (Test-Path (Join-Path $env:KBPOKER_CONFIG_DIR "settings.json"))

Install  # actualización sobre una versión existente
Check "reinstalación conserva el ejecutable" (Test-Path $exe)

$p = Start-Process (Join-Path $app "unins000.exe") "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait -PassThru
for ($i = 0; $i -lt 40 -and (Test-Path $app); $i++) { Start-Sleep -Milliseconds 500 }
Check "carpeta eliminada" (-not (Test-Path $app))
Check "menú Inicio limpio" (-not (Test-Path $menu))
Check "escritorio limpio" (-not (Test-Path $desk))
Check "registro limpio" (-not (Test-Path $key))
Write-Host "Instalación y desinstalación correctas."
