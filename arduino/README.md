F100 Data Downloader - Pro Micro (5V/16MHz, ATmega32U4)<br>
=======================================================

This sketch interfaces with the Nikon F100 camera to download
and manage roll data, camera settings, etc.

F100 Data Downloader Commands:<br>
  g  Get roll data from camera<br>
  d  Delete all roll data from camera<br>
  m  Display the number of rolls and frames in the camera memory<br>
  s  Display the current shooting data mode settings<br>
  r  Set Recording Mode (Simple / Detailed)<br>
  f  Set Memory Full Action (Delete Old Data / Stop Shooting)<br>
  c  List current CSM camera settings<br>


Serial  = USB to PC (serial monitor, 115200, Newline)<br>
Serial1 = D1 (TX) -> 330R -> camera pin 1<br>
          D0 (RX) <- camera pin 8 (10k pull-up to 5V)<br>
          GND -> camera pins 6 and 7<br>

9600 baud, 8E1. Roll data is output tab delimited (for pasting into a
spreadsheet) or screen formatted (aligned columns), chosen after the g command.
Commands sent: 00 (wake), C, D (write custom settings), M, O, L (read),
E (delete), N (write settings).<br>

C reply payload 61 B1 B2 B3 B4: the 22 custom settings (CSM) packed into
  32 bits, bit 0 = lowest bit of B1. All zero = factory defaults.
  D = 44 50 00 04 B1 B2 B3 B4 writes them back (reply 00 01 61).<br><br>
M reply payload 61 SS, SS = shooting data settings byte:
  bit 0 memory full action (1 = delete old data, 0 = stop shooting)
  bit 3 recording mode (1 = detailed / FULL, 0 = simple)
  bit 1 always 1 so far, bit 4 set while shooting data is stored<br><br>
N command 4E 50 00 01 VV writes the whole settings byte (reply 61 = OK).<br><br>
O reply 61 LL LL = data length = 5 * rolls + frameSize * frames (0 = empty).<br><br>
L data starts 61 MM F3 00 NN: MM = 01 detailed (13 byte frames),
                              MM = 00 simple (5 byte frames).

Two commands are not listed in the menu because they are meant for the
GUI program: b shows the four custom settings bytes, w writes four bytes.<br><br><br>


SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
Required Notice: Copyright (c) 2006 Luis Esteves (https://astroturtle.com)

This software is licensed under the PolyForm Noncommercial License 1.0.0.
You may use, copy, modify, and distribute this software for noncommercial
purposes only. Commercial use is strictly prohibited.

Full license text: https://polyformproject.org/licenses/noncommercial/1.0.0
