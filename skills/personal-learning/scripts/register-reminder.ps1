[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Vault,
    [string]$Python = (Get-Command python.exe -ErrorAction Stop).Source
)
$ErrorActionPreference = 'Stop'
$pythonw = Join-Path (Split-Path -Parent $Python) 'pythonw.exe'
$entry = Join-Path $PSScriptRoot 'study.py'
$path = (Get-Item -LiteralPath $Vault -ErrorAction Stop).FullName
if (-not (Test-Path -LiteralPath (Join-Path $path 'settings.json') -PathType Leaf)) {
    throw "Initialize the study vault first: $path"
}
if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf)) {
    throw "Missing windowless Python executable: $pythonw"
}
$hash = [System.Security.Cryptography.SHA256]::Create()
try {
    $bytes = $hash.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($path.ToUpperInvariant()))
} finally {
    $hash.Dispose()
}
$taskName = 'Personal-Learning-Review-' + [BitConverter]::ToString($bytes, 0, 6).Replace('-', '')
if ($PSCmdlet.ShouldProcess($taskName, 'Register interactive learning reminder')) {
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument ('-B "{0}" --vault "{1}" learn tick' -f $entry, $path)
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -ErrorAction Stop
}
