F100 Data Downloader - Pro Micro (5V/16MHz, ATmega32U4)
=======================================================

This sketch interfaces with the Nikon F100 camera to download
and manage roll data, camera settings, etc.

F100 Data Downloader Commands:
 - g  Get roll data from camera
 - d  Delete all roll data from camera
 - m  Display the number of rolls and frames in the camera memory
 - s  Display the current shooting data mode settings
 - e  Enable / Disable recording of shooting data
 - r  Set Recording Mode (Simple / Detailed)
 - f  Set Memory Full Action (Delete Old Data / Stop Shooting)
 - c  List current CSM camera settings


Notes
-----
- Roll data is output tab delimited (for pasting into a spreadsheet) or screen formatted (aligned columns), chosen after the g command.
- Delete roll data is refused while film is loaded. (camera requirement)
- Recording mode and Memory Full Action can only be changed while the camera memory is empty. (also camera requirement)

Serial1:
  - USB to PC (serial monitor, 115200, Newline)

Serial2:
  - 9600 baud, 8E1
  - D1 (TX) -> 100R -> camera pin 1
  - D0 (RX) <- camera pin 8 (2K pull-up to 5V)
  - GND -> camera pin 6

