@echo off
title Dhad - Install Ollama
echo.
echo  Installing Ollama. This downloads about 2 GB and can take a while.
echo  Keep this window open until it is done.
echo.
where winget >nul 2>nul
if errorlevel 1 goto nowinget
winget install -e --id Ollama.Ollama --source winget
if errorlevel 1 goto failed
echo.
echo  Done. Go back to Dhad to choose a model.
echo.
pause
exit /b 0

:nowinget
echo  This PC does not have winget, the Windows package manager.
goto manual

:failed
echo.
echo  The installation did not finish.

:manual
echo  You can install Ollama yourself from:
echo.
echo      https://ollama.com/download/windows
echo.
echo  Press a key to open that page, or close this window.
pause >nul
start "" https://ollama.com/download/windows
exit /b 1
