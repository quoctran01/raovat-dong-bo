@echo off
REM Dong bo tin tu nguoivietraovat.com sang trang moi. Nhat ky: logs\chay-hang-ngay.log
cd /d "%~dp0"
if not exist logs mkdir logs
echo ===== %date% %time% ===== >> "logs\chay-hang-ngay.log"
python dong_bo.py >> "logs\chay-hang-ngay.log" 2>&1
