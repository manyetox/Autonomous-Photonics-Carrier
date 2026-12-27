@echo off
setlocal
rem Starts the MCP server for the V3 station. Start the station first (Start_Station.cmd).
rem First run creates .venv here and installs the requirements (needs internet).
rem Extra arguments are passed on, e.g.  Start_MCP.cmd --label "gemma4-26b trial 1"
cd /d "%~dp0"
if not exist "config.json" (
  echo config.json not found. Copy config.example.json to config.json and edit it for your table first.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Setting up the MCP server for the first time. This takes a few minutes...
  where py >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3 -m venv .venv
  )
  if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -c "import mcp.server.mcpserver,uvicorn,numpy,cv2" >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -m station_mcp --config config.json %*
if errorlevel 1 goto :failed
exit /b 0
:failed
echo The MCP server stopped with an error. Check the message above.
echo If Python is older than 3.11: install 64-bit Python 3.11 or newer, delete the .venv folder next to this file and run this again.
pause
exit /b 1
