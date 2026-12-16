@echo off
REM Nightly ETL wrapper for Windows Task Scheduler (Step 9)
cd /d "D:\Fleet-management"
echo [%date% %time%] Starting UET Transport DW ETL... >> etl_nightly.log
"C:\Users\AU TRADERS\AppData\Local\Programs\Python\Python313\python.exe" etl.py >> etl_nightly.log 2>&1
echo [%date% %time%] ETL finished with exit code %ERRORLEVEL% >> etl_nightly.log

