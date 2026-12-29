# Tao cronjob Windows: dong bo tin moi gio bang Task Scheduler.
# Chay:   powershell -ExecutionPolicy Bypass -File .\cai-cronjob.ps1
# Go bo:  powershell -ExecutionPolicy Bypass -File .\cai-cronjob.ps1 -GoBo

param([switch]$GoBo)

$ErrorActionPreference = 'Stop'
$TenTask = 'RaovatDongBo'
$ThuMuc  = Split-Path -Parent $MyInvocation.MyCommand.Path
$Bat     = Join-Path $ThuMuc 'chay_hang_ngay.bat'

if ($GoBo) {
  Unregister-ScheduledTask -TaskName $TenTask -Confirm:$false -ErrorAction SilentlyContinue
  Write-Host ("Da go cronjob '{0}'." -f $TenTask) -ForegroundColor Yellow
  return
}

if (-not (Test-Path $Bat)) { throw ("Khong thay {0}" -f $Bat) }

# Chay moi gio, bat dau tu bay gio, lap vo thoi han.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)

# StartWhenAvailable: lo nhip (may ngu/tat) thi chay bu ngay khi bat lai.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 55)

# Chay duoi tai khoan hien tai, khong can mat khau (chi chay khi da dang nhap).
$principal = New-ScheduledTaskPrincipal -UserId ("{0}\{1}" -f $env:USERDOMAIN, $env:USERNAME) -LogonType Interactive -RunLevel Limited

# Chay qua chay_an.vbs de khong hien cua so cmd
$Vbs = Join-Path $ThuMuc 'chay_an.vbs'
if (-not (Test-Path $Vbs)) { throw ("Khong thay {0}" -f $Vbs) }
$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('"{0}" chay_hang_ngay.bat' -f $Vbs) -WorkingDirectory $ThuMuc

Register-ScheduledTask -TaskName $TenTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null

Write-Host ("Da tao cronjob '{0}' - chay moi gio." -f $TenTask) -ForegroundColor Green
$info = Get-ScheduledTask -TaskName $TenTask | Get-ScheduledTaskInfo
Write-Host ("Lan chay ke tiep: {0}" -f $info.NextRunTime)
Write-Host ("Chay thu ngay:    Start-ScheduledTask -TaskName {0}" -f $TenTask)
Write-Host ("Nhat ky chay:     {0}" -f (Join-Path $ThuMuc 'logs\chay-hang-ngay.log'))
