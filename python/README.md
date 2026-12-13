F100 DATA DOWNLOADER - GUI
==========================

What it is
----------
A window program for the "F100 Data Downloader" Arduino sketch. The Arduino
stays connected to the camera exactly as before; this program talks to the
Arduino over its USB port (115200 baud) and shows the results in tables.

IMPORTANT: this version needs the NEW sketch (F100_Data_Downloader.ino). It adds
two commands used by the Custom settings tab (b = read the settings bytes,
w = write them). They are not listed in the menu. Upload the new sketch first.
(The sketch is not part of this zip; it is a separate file.)

Files
-----
- f100_data_downloader_gui.py   the program (Python source)
- app.ico                       the program icon (used for the .exe, window and taskbar)
- app_logo.png                  the logo (window icon on non-Windows systems)
- app_logo_small.png            the small logo shown at the top right of the window
- build.bat                     builds the stand-alone F100Downloader.exe
- README.md                     this file

Building the .exe on a Windows PC
---------------------------------
1. Install Python 3.10 or newer from python.org. Tick "Add python.exe to PATH".
2. Unzip, then double-click build.bat in the F100_GUI folder.
3. The finished program is dist\F100 Data Downloader.exe. It runs on any Windows PC
   without Python. The other files are only needed for building.

To run it without building: python f100_data_downloader_gui.py   (needs: pip install pyserial)

Using it
--------
1. Plug in the Arduino (camera connected as usual). CLOSE the Arduino Serial
   Monitor first: only one program can use the port.
2. Choose the Arduino's port (Windows: COMx) and press Connect.
3. Tabs:
   - Roll data           Download roll data, then Save as CSV or "Copy for
                       spreadsheet" (tab-delimited, paste straight into Excel).
   - Camera and memory   Check memory, read and change the Recording Mode and
                       Memory Full Action, delete all roll data.
                       Read settings fills the drop-downs with what the camera
                       has; a change only takes effect when you press Apply.
                       After a delete the memory is checked automatically.
   - Custom settings     Read custom settings loads the 22 settings into
                       drop-downs (each shows the option number and text,
                       for example "0: Disabled (initial setting)"). Choose
                       new values (a red dot marks each change), then press
                       Apply changes. Undo changes resets the drop-downs.
                       Settings that differ from the initial setting are
                       highlighted. Save as text writes the same listing the
                       sketch's c command prints.
   - Log                 By default only the major events: the program's own
                       notes (they start with GUI) and the messages the Arduino
                       prints. Commands sent, the menu and the roll data rows
                       are not repeated (the rows are in the Roll data tab).
                       Errors are red.
                       Tick "Show everything" to see all the traffic: TX = sent
                       to the Arduino, RX = received from it, >> = the
                       program's notes. You can switch at any time; the whole
                       session is redrawn. Save log... saves what is shown, so
                       tick it first when a log is needed for troubleshooting.
                       The ? the program sends to check that the Arduino is
                       there is never shown.
   - About               What the program is, and its licence (PolyForm
                       Noncommercial 1.0.0; the web addresses are clickable).
                      
4. The camera is only contacted when you press a command button. The first
   command after a pause takes a second or two while the camera wakes up.
   The bar at the bottom right fills only while something is happening.

Writing custom settings - please read
-------------------------------------
- Only the bits of the settings you change are touched; every other bit is
  written back exactly as it was read, and the program asks you to confirm the
  list of changes before writing.
- The sketch reads the settings back after writing and reports an error if the
  camera did not keep them.
- A write has been confirmed on a real camera for CSM01 (changed and restored).
  Try other settings one at a time and check them on the camera.

Notes
-----
- Recording mode and Memory Full Action can only be changed while the camera
  memory is empty (the camera's rule). Delete is refused while film is loaded.
- If connecting fails, the Arduino may still be busy waiting for the camera
  (it waits up to 10 seconds). Wait a moment and try again.
- A full download (30 rolls, about 14 KB) takes roughly half a minute.
- Windows may show a SmartScreen or antivirus warning for a freshly built
  .exe (it is unsigned); choose "More info" / "Run anyway" or allow it.

