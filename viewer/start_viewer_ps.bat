@echo off
rem start_viewer.ps1 을 더블 클릭으로 띄우기 위한 한 줄짜리 발판.
rem .ps1 은 탐색기에서 더블 클릭하면 실행이 아니라 메모장으로 열린다.
rem 여기에는 한글을 두지 않는다 (cmd 가 CP949 로 읽어 깨지면 명령이 쪼개진다).
setlocal
cd /d "%~dp0"
where pwsh >nul 2>nul && (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_viewer.ps1" %*
) || (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_viewer.ps1" %*
)
