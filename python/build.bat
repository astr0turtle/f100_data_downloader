@echo off
rem Builds F100 Data Downloader.exe from f100_data_downloader_gui.py (one-time step).
rem Needs Python 3.10 or newer from python.org ("Add python.exe to PATH" ticked).
rem Keep app.ico, app_logo.png and app_logo_small.png in the same folder.
echo Installing the build tools...
python -m pip install --upgrade pip pyserial pyinstaller
if errorlevel 1 goto failed
echo.
echo Building the program...
python -m PyInstaller --onefile --windowed --clean --name "F100 Data Downloader" --icon app.ico --add-data "app.ico;." --add-data "app_logo.png;." --add-data "app_logo_small.png;." f100_data_downloader_gui.py
if errorlevel 1 goto failed
echo.
echo Done. The program is in dist\F100 Data Downloader.exe - copy it anywhere you like.
pause
exit /b 0
:failed
echo.
echo The build failed. Read the messages above.
pause
exit /b 1
