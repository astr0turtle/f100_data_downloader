// F100 Data Downloader - Pro Micro (5V/16MHz, ATmega32U4)
//
// This sketch interfaces with the Nikon F100 camera to download
// and manage roll data, camera settings, etc.
// 
// Serial  = USB to PC (serial monitor, 115200, Newline)
// Serial1 = D1 (TX) -> 330R -> camera pin 1
//           D0 (RX) <- camera pin 8 (10k pull-up to 5V)
//           GND -> camera pins 6 and 7
//
// 9600 baud, 8E1. Roll data is output tab delimited (for pasting into a
// spreadsheet) or screen formatted (aligned columns), chosen after the g command.
// Commands sent: 00 (wake), C, D (write custom settings), M, O, L (read),
// E (delete), N (write settings).
//
// C reply payload 61 B1 B2 B3 B4: the 22 custom settings (CSM) packed into
//   32 bits, bit 0 = lowest bit of B1. All zero = factory defaults.
//   D = 44 50 00 04 B1 B2 B3 B4 writes them back (reply 00 01 61).
// M reply payload 61 SS, SS = shooting data settings byte:
//   bit 0 memory full action (1 = delete old data, 0 = stop shooting)
//   bit 3 recording mode (1 = detailed / FULL, 0 = simple)
//   bit 1 record shooting data (1 = enabled, 0 = disabled)
//   bit 4 set while shooting data is stored
// N command 4E 50 00 01 VV writes the whole settings byte (reply 61 = OK).
//   Record shooting data cannot be changed while a roll is in the camera or
//   shooting data is stored.
// O reply 61 LL LL = data length = 5 * rolls + frameSize * frames (0 = empty).
// L data starts 61 MM F3 00 NN: MM = 01 detailed (13 byte frames),
//                               MM = 00 simple (5 byte frames).
//
// Two commands are not listed in the menu because they are meant for the
// GUI program: b shows the four custom settings bytes, w writes four bytes.
//
// 
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Required Notice: Copyright (c) 2026 Luis Esteves (https://astroturtle.com)
// 
// This software is licensed under the PolyForm Noncommercial License 1.0.0.
// You may use, copy, modify, and distribute this software for noncommercial
// purposes only. Commercial use is strictly prohibited.
// 
// Full license text: https://polyformproject.org/licenses/noncommercial/1.0.0
// 
 
#include <avr/pgmspace.h>
 
// Remove the // in front of a line to switch the feature on.
// Show the Raw column in the roll data (troubleshooting):
// #define SHOW_RAW 1
// Also print the four settings bytes before the c listing:
// #define SHOW_CSM_BYTES 1
 
const uint8_t CMD_C[4] = {0x43, 0x51, 0x00, 0x00};
const uint8_t CMD_M[4] = {0x4D, 0x51, 0x00, 0x00};
const uint8_t CMD_O[4] = {0x4F, 0x51, 0x00, 0x00};
const uint8_t CMD_L[4] = {0x4C, 0x51, 0x00, 0x00};
const uint8_t CMD_E[4] = {0x45, 0x50, 0x00, 0x00};   // delete all shooting data
 
char     lineBuf[32];
uint8_t  lineLen = 0;
 
// what the next typed line answers
const uint8_t PEND_NONE   = 0;
const uint8_t PEND_DELETE = 1;
const uint8_t PEND_REC    = 2;
const uint8_t PEND_FULL   = 3;
const uint8_t PEND_FORMAT = 4;
const uint8_t PEND_CSM    = 5;
const uint8_t PEND_RSD    = 6;   // record shooting data on/off
uint8_t  pending = PEND_NONE;
 
// output format of the g command: false = tab delimited, true = screen formatted
bool     screenFormat = false;
 
// ---- receive FIFO: keeps camera bytes while we print ----
uint8_t  fifo[256];
uint8_t  fifoHead  = 0;      // wraps at 256 automatically
uint8_t  fifoTail  = 0;
uint16_t fifoCount = 0;
bool     fifoOverflow = false;
uint32_t lastRxMs  = 0;
 
// ---- stream parser state ----
const uint8_t MAX_BUFFERED = 42;   // frames of one roll held until its ISO is known
uint8_t  recBuf[MAX_BUFFERED][13];
uint8_t  bufCount      = 0;
bool     headerPrinted = false;
bool     dataError     = false;
bool     quietMode     = false;   // count rolls and frames without printing
uint8_t  ring[5];
uint8_t  ringCount     = 0;
uint8_t  rec[13];
uint8_t  recPos        = 0;
uint8_t  recSize       = 13;      // 13 = detailed frames, 5 = simple frames
uint16_t rollFrames    = 0;
uint16_t rolls         = 0;     // rolls downloaded; also the displayed roll number
uint16_t records       = 0;
uint8_t  cameraCounter = 0;     // highest roll number sent by the camera
 
// ---- output line buffer (one USB write per row) ----
char     outBuf[256];
uint16_t outLen     = 0;
uint16_t fieldStart = 0;        // start of the current column in outBuf
uint8_t  colIdx     = 0;        // current column (screen format)
 
// Screen format: characters per column (column text plus the gap to the next).
// Detailed: Frame, Shutter Speed, Aperture, Lens, Focal Length, Max Aperture,
// Exposure Value Diff, Exposure Compensation, Metering Mode, Exposure Mode,
// Flash Type, Flash Mode, Flash Compensation.
const uint8_t COLW_DETAIL[13] PROGMEM = {7, 15, 10, 12, 14, 14, 21, 23, 15, 19, 12, 16, 18};
// Simple: Frame, Shutter Speed, Aperture, Focal Length, Flash Type.
const uint8_t COLW_SIMPLE[5]  PROGMEM = {7, 15, 10, 14, 12};
 
// ---- nominal value tables ----
// shutter codes -30..3 step 3 (long exposures)
const char* const SEC_NOM[] = {"30", "20", "15", "10", "8", "6", "4", "3",
                               "2", "1.5", "1", "0.7"};
// shutter codes 6..78 step 3
const uint16_t DEN_NOM[] = {2, 3, 4, 6, 8, 10, 15, 20, 30, 45, 60, 90, 125,
                            180, 250, 350, 500, 750, 1000, 1500, 2000, 3000,
                            4000, 6000, 8000};
// aperture codes 6..60 step 3
const char* const AP_NOM[] = {"1.4", "1.7", "2", "2.4", "2.8", "3.3", "4",
                              "4.8", "5.6", "6.7", "8", "9.5", "11", "13",
                              "16", "19", "22", "27", "32"};
const uint16_t FOCAL_NOM[] = {12, 14, 15, 16, 17, 18, 20, 24, 28, 35, 50, 55,
                              70, 80, 85, 90, 100, 105, 135, 150, 180, 200,
                              210, 300};
const uint16_t ISO_NOM[] = {6, 8, 10, 12, 16, 20, 25, 32, 40, 50, 64, 80, 100,
                            125, 160, 200, 250, 320, 400, 500, 640, 800, 1000,
                            1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400};
// 2^(k/24) in 1/1024 units (focal length), 2^(k/12) (aperture)
const uint16_t T24[24] = {1024, 1054, 1085, 1117, 1149, 1183, 1218, 1253, 1290,
                          1328, 1367, 1407, 1448, 1491, 1534, 1579, 1625, 1673,
                          1722, 1773, 1825, 1878, 1933, 1990};
const float T12[12] = {1.0, 1.05946, 1.12246, 1.18921, 1.25992, 1.33484,
                       1.41421, 1.49831, 1.5874, 1.68179, 1.7818, 1.88775};
 
// ---- receive helpers ----
void pollRx() {
  while (Serial1.available()) {
    uint8_t b = Serial1.read();
    lastRxMs = millis();
    if (fifoCount < 256) {
      fifo[fifoHead++] = b;
      fifoCount++;
    } else {
      fifoOverflow = true;
    }
  }
}
 
bool readByte(uint8_t& b, uint16_t timeoutMs) {
  uint32_t t = millis();
  while (!Serial1.available()) {
    if (millis() - t > timeoutMs) return false;
  }
  b = Serial1.read();
  return true;
}
 
int32_t readLength(uint16_t timeoutMs) {
  uint8_t hi, lo;
  if (!readByte(hi, timeoutMs)) return -1;
  if (!readByte(lo, 100)) return -1;
  return ((int32_t)hi << 8) | lo;
}
 
// Returns payload length (stored up to maxLen), -1 no reply, -2 cut off
int16_t readShort(uint8_t* buf, uint8_t maxLen, uint16_t timeoutMs) {
  int32_t len = readLength(timeoutMs);
  if (len < 0) return -1;
  for (int32_t i = 0; i < len; i++) {
    uint8_t b;
    if (!readByte(b, 200)) return -2;
    if (i < maxLen) buf[i] = b;
  }
  return (len > maxLen) ? maxLen : (int16_t)len;
}
 
// ---- output line builder ----
void outChar(char c) {
  if (outLen < sizeof(outBuf)) outBuf[outLen++] = c;
}
 
void outStr(const char* s) {
  while (*s) outChar(*s++);
}
 
void outP(const char* p) {
  char c;
  while ((c = pgm_read_byte(p++)) != 0) outChar(c);
}
 
void outUInt(uint16_t v) {
  char tmp[6];
  uint8_t n = 0;
  if (v == 0) tmp[n++] = '0';
  while (v > 0) {
    tmp[n++] = '0' + (v % 10);
    v /= 10;
  }
  while (n > 0) outChar(tmp[--n]);
}
 
void outInt(int16_t v) {
  if (v < 0) {
    outChar('-');
    v = -v;
  }
  outUInt((uint16_t)v);
}
 
void outHex2(uint8_t b) {
  const char* hex = "0123456789ABCDEF";
  outChar(hex[b >> 4]);
  outChar(hex[b & 0x0F]);
}
 
// value in tenths, e.g. -107 -> -10.7
void outTenths(int16_t t, bool plusSign) {
  if (t < 0) {
    outChar('-');
    t = -t;
  } else if (plusSign && t > 0) {
    outChar('+');
  }
  outUInt(t / 10);
  outChar('.');
  outChar('0' + (t % 10));
}
 
// signed value in sixths of an EV
void outEv(int8_t v) {
  int16_t a = (v < 0) ? -(int16_t)v : (int16_t)v;
  int16_t t = (a * 10 + 3) / 6;
  outTenths((v < 0) ? -t : t, true);
}
 
void outShutter(int8_t code) {
  if (code % 3 != 0 || code < -30 || code > 78) {
    outP(PSTR("Tv?"));
    outInt(code);
    return;
  }
  if (code <= 3) {
    outStr(SEC_NOM[(code + 30) / 3]);
    outChar('"');
  } else {
    outP(PSTR("1/"));
    outUInt(DEN_NOM[(code - 6) / 3]);
  }
}
 
void outAperture(uint8_t code) {
  if (code % 3 == 0 && code >= 6 && code <= 60) {
    outStr(AP_NOM[(code - 6) / 3]);
    return;
  }
  float v = T12[code % 12];
  for (uint8_t i = 0; i < code / 12; i++) v *= 2.0;
  outTenths((int16_t)(v * 10.0 + 0.5), false);
}
 
uint16_t focalNominal(uint8_t code) {
  uint32_t v = (uint32_t)(5U << (code / 24)) * T24[code % 24];
  uint16_t f = (uint16_t)((v + 512) >> 10);
  uint16_t best = f;
  uint16_t bestDiff = 0xFFFF;
  for (uint8_t i = 0; i < sizeof(FOCAL_NOM) / sizeof(FOCAL_NOM[0]); i++) {
    uint16_t nom = FOCAL_NOM[i];
    uint16_t d = (f > nom) ? (f - nom) : (nom - f);
    if (d < bestDiff && (uint32_t)d * 100UL <= (uint32_t)nom * 4UL) {
      bestDiff = d;
      best = nom;
    }
  }
  return best;
}
 
void outFocal(uint8_t code) {
  outUInt(focalNominal(code));
}
 
// Column separator: a tab in tab mode; in screen mode it pads the current column
// with spaces up to its fixed width (always at least one space).
void outSep() {
  if (!screenFormat) {
    outChar('\t');
    return;
  }
  uint8_t pitch = 12;
  if (recSize == 5) {
    if (colIdx < 5) pitch = pgm_read_byte(&COLW_SIMPLE[colIdx]);
  } else {
    if (colIdx < 13) pitch = pgm_read_byte(&COLW_DETAIL[colIdx]);
  }
  uint16_t used = outLen - fieldStart;
  do {
    outChar(' ');
    used++;
  } while (used < pitch);
  colIdx++;
  fieldStart = outLen;
}
 
void startRow() {
  outLen = 0;
  colIdx = 0;
  fieldStart = 0;
}
 
// Ends the row (no trailing spaces in screen mode) and writes it in one go
void finishRow() {
  if (screenFormat) {
    while (outLen > 0 && outBuf[outLen - 1] == ' ') outLen--;
  }
  outChar('\r');
  outChar('\n');
  Serial.write((const uint8_t*)outBuf, outLen);
}
 
// ---- rows and headers ----
void printIso(uint8_t code) {
  float iso = 100.0 * pow(2.0, ((int)code - 13) / 3.0);
  uint16_t best = (uint16_t)(iso + 0.5);
  float bestRatio = 1e9;
  for (uint8_t i = 0; i < sizeof(ISO_NOM) / sizeof(ISO_NOM[0]); i++) {
    float ratio = iso / ISO_NOM[i];
    if (ratio < 1.0) ratio = 1.0 / ratio;
    if (ratio < bestRatio && ratio < 1.06) {
      bestRatio = ratio;
      best = ISO_NOM[i];
    }
  }
  Serial.print(best);
}
 
void printColumnHeader() {
  startRow();
  if (recSize == 5) {
    // simple recording mode: only these fields are stored
    outP(PSTR("Frame"));          outSep();
    outP(PSTR("Shutter Speed"));  outSep();
    outP(PSTR("Aperture"));       outSep();
    outP(PSTR("Focal Length"));   outSep();
    outP(PSTR("Flash Type"));
  } else {
    outP(PSTR("Frame"));                  outSep();
    outP(PSTR("Shutter Speed"));          outSep();
    outP(PSTR("Aperture"));               outSep();
    outP(PSTR("Lens"));                   outSep();
    outP(PSTR("Focal Length"));           outSep();
    outP(PSTR("Max Aperture"));           outSep();
    outP(PSTR("Exposure Value Diff"));    outSep();
    outP(PSTR("Exposure Compensation"));  outSep();
    outP(PSTR("Metering Mode"));          outSep();
    outP(PSTR("Exposure Mode"));          outSep();
    outP(PSTR("Flash Type"));             outSep();
    outP(PSTR("Flash Mode"));             outSep();
    outP(PSTR("Flash Compensation"));
  }
#if SHOW_RAW
  outSep();
  outP(PSTR("Raw"));
#endif
  finishRow();
}
 
void printRollHeader(uint16_t roll, int16_t isoCode) {
  Serial.print(F("Roll "));
  Serial.print(roll);
  Serial.print(screenFormat ? F("  ISO ") : F("\tISO "));
  if (isoCode < 0) Serial.print(F("unknown"));
  else printIso((uint8_t)isoCode);
  Serial.println();
  printColumnHeader();
}
 
// Detailed record (13 bytes):
// r[0] frame, r[1] shutter, r[2] aperture, r[3] focal length used,
// r[4] flash type, r[5]/r[6] lens min/max focal, r[7]/r[8] lens max aperture,
// r[9] exposure value diff, r[10] exposure comp, r[11] flash comp (flash on only),
// r[12] flags: bits 0-1 metering, bits 2-3 exposure mode, bits 4-6 flash mode
void emitRow(const uint8_t* r) {
  bool noLens = (r[5] == 0 && r[6] == 0);
  startRow();
 
  outUInt(r[0]);
  outSep();
  outShutter((int8_t)r[1]);
  outSep();
  if (r[2] == 0x64) {
    outP(PSTR("UNKNOWN"));
  } else {
    outP(PSTR("f/"));
    outAperture(r[2]);
  }
  outSep();
  if (noLens) {
    outChar('-');
  } else {
    outFocal(r[5]);
    if (r[6] != r[5]) {
      outChar('-');
      outFocal(r[6]);
    }
    outP(PSTR("mm"));
  }
  outSep();
  if (r[3] == 0) {
    outChar('-');
  } else {
    outFocal(r[3]);
    outP(PSTR("mm"));
  }
  outSep();
  if (noLens || r[7] == 0x64) {
    outP(PSTR("UNKNOWN"));
  } else {
    outP(PSTR("f/"));
    outAperture(r[7]);
    if (r[8] != r[7]) {
      outChar('-');
      outAperture(r[8]);
    }
  }
  outSep();
  outEv((int8_t)r[9]);
  outSep();
  outEv((int8_t)r[10]);
  outSep();
 
  // metering mode
  switch (r[12] & 0x03) {
    case 0: outP(PSTR("Matrix")); break;
    case 1: outP(PSTR("Spot")); break;
    case 2: outP(PSTR("Center")); break;
    default: outChar('?'); break;
  }
  outSep();
 
  // exposure mode
  switch ((r[12] >> 2) & 0x03) {
    case 0: outP(PSTR("Program")); break;
    case 1: outP(PSTR("Shutter priority")); break;
    case 2: outP(PSTR("Aperture priority")); break;
    default: outP(PSTR("Manual")); break;
  }
  outSep();
 
  // flash type, flash mode, flash compensation
  if (r[4] == 0) {
    outP(PSTR("OFF"));
    outSep();                 // flash mode (empty)
    outSep();                 // flash compensation (empty)
  } else {
    if (r[4] == 1) {
      outP(PSTR("Non-TTL"));
    } else if (r[4] == 3) {
      outP(PSTR("TTL"));
    } else {
      outChar('?');
      outHex2(r[4]);
    }
    outSep();
    switch ((r[12] >> 4) & 0x07) {
      case 0: outP(PSTR("Normal")); break;
      case 1: outP(PSTR("Slow")); break;
      case 2: outP(PSTR("Rear")); break;
      case 3: outP(PSTR("Red-Eye")); break;
      case 4: outP(PSTR("Red-Eye + Slow")); break;
      default: outChar('?'); break;
    }
    outSep();
    outEv((int8_t)r[11]);
  }
#if SHOW_RAW
  outSep();
  for (uint8_t i = 1; i < 13; i++) {
    outHex2(r[i]);
    if (i < 12) outChar(' ');
  }
#endif
  finishRow();
}
 
// Simple record (5 bytes): frame, shutter, aperture, focal length, flash type
void emitRowSimple(const uint8_t* r) {
  startRow();
  outUInt(r[0]);
  outSep();
  outShutter((int8_t)r[1]);
  outSep();
  if (r[2] == 0x64) {
    outP(PSTR("UNKNOWN"));
  } else {
    outP(PSTR("f/"));
    outAperture(r[2]);
  }
  outSep();
  if (r[3] == 0) {
    outChar('-');
  } else {
    outFocal(r[3]);
    outP(PSTR("mm"));
  }
  outSep();
  if (r[4] == 0) {
    outP(PSTR("OFF"));
  } else if (r[4] == 1) {
    outP(PSTR("Non-TTL"));
  } else if (r[4] == 3) {
    outP(PSTR("TTL"));
  } else {
    outChar('?');
    outHex2(r[4]);
  }
#if SHOW_RAW
  outSep();
  for (uint8_t i = 1; i < 5; i++) {
    outHex2(r[i]);
    if (i < 4) outChar(' ');
  }
#endif
  finishRow();
}
 
void printRow(const uint8_t* r) {
  if (recSize == 5) emitRowSimple(r);
  else emitRow(r);
}
 
// ---- camera commands ----
void sendCommand(const uint8_t* cmd, uint8_t len) {
  while (Serial1.available()) Serial1.read();
  Serial1.write((uint8_t)0x00);       // wake byte before every command
  Serial1.flush();
  delay(31);
  Serial1.write(cmd, len);
  Serial1.flush();
}
 
// A sleeping camera ignores the first 00 and needs about 0.6 s to wake.
// An awake camera answers 00 with 00 01 79, or answers the C command.
bool wakeCamera(bool announce) {
  uint8_t buf[8];
  if (announce) Serial.println(F("Connecting to camera..."));
  uint32_t start = millis();
  while (millis() - start < 10000UL) {
    uint32_t left = 10000UL - (millis() - start);
    uint16_t t1 = (left < 1200UL) ? (uint16_t)left : 1200;
    while (Serial1.available()) Serial1.read();
    Serial1.write((uint8_t)0x00);
    Serial1.flush();
    int16_t n = readShort(buf, sizeof(buf), t1);
    if (n == 1 && buf[0] == 0x79) return true;
 
    if (millis() - start >= 10000UL) break;
    left = 10000UL - (millis() - start);
    uint16_t t2 = (left < 1000UL) ? (uint16_t)left : 1000;
    sendCommand(CMD_C, 4);
    n = readShort(buf, sizeof(buf), t2);
    if (n > 0 && buf[0] == 0x61) return true;
    delay(200);
  }
  Serial.println(F("ERROR: camera did not wake within 10 seconds"));
  return false;
}
 
// Reads the settings byte (M).
bool readSettings(int16_t& settings) {
  uint8_t buf[8];
  sendCommand(CMD_M, 4);
  int16_t n = readShort(buf, sizeof(buf), 1000);
  if (n != 2 || buf[0] != 0x61) {
    Serial.println(F("ERROR: could not read the camera status"));
    return false;
  }
  settings = buf[1];
  return true;
}
 
// Reads the stored data length (O).
bool readDataLength(int32_t& dataLen) {
  uint8_t buf[8];
  delay(180);
  sendCommand(CMD_O, 4);
  int16_t n = readShort(buf, sizeof(buf), 1000);
  if (n != 3 || buf[0] != 0x61) {
    Serial.println(F("ERROR: could not read the camera memory status"));
    return false;
  }
  dataLen = ((int32_t)buf[1] << 8) | buf[2];
  return true;
}
 
// Prints an error if Record Shooting Data is switched off.
bool recordingEnabled(int16_t settings) {
  if (settings & 0x02) return true;
  Serial.println(F("ERROR: This command does not work because Record Shooting Data is disabled."));
  Serial.println(F("Enable it first (command e)."));
  return false;
}
 
// Same, for the r and f options.
bool recordingEnabledForOption(int16_t settings) {
  if (settings & 0x02) return true;
  Serial.println(F("ERROR: This option does not work because Record Shooting Data is disabled."));
  Serial.println(F("Shooting data recording has to be enabled (command e) to change it."));
  return false;
}
 
// Used by g and d before their question is shown.
bool checkRecordingEnabled() {
  int16_t settings;
  if (!wakeCamera(true)) return false;
  Serial.println();
  delay(100);
  if (!readSettings(settings)) return false;
  return recordingEnabled(settings);
}
 
// ---- data stream parser ----
void resetParser() {
  ringCount = 0;
  recPos = 0;
  recSize = 13;
  bufCount = 0;
  headerPrinted = false;
  dataError = false;
  rollFrames = 0;
  rolls = 0;
  records = 0;
  cameraCounter = 0;
  fifoHead = 0;
  fifoTail = 0;
  fifoCount = 0;
  fifoOverflow = false;
}
 
void handleRecord() {
  records++;
  rollFrames++;
  if (quietMode) {
    recPos = 0;
    return;
  }
  if (headerPrinted) {
    printRow(rec);
    pollRx();
  } else if (bufCount < MAX_BUFFERED) {
    memcpy(recBuf[bufCount++], rec, 13);
  } else {
    // roll too long to hold: print what we have, the ISO follows at the end
    printRollHeader(rolls, -1);
    pollRx();
    for (uint8_t i = 0; i < bufCount; i++) {
      printRow(recBuf[i]);
      pollRx();
    }
    headerPrinted = true;
    printRow(rec);
    pollRx();
  }
  recPos = 0;
}
 
void emitByte(uint8_t o) {
  rec[recPos++] = o;
  if (recPos == recSize) handleRecord();
}
 
// Called when the previous roll's trailer is known. The first trailer byte is
// that roll's film speed code. "rolls" is still that roll's displayed number.
void finishRoll(uint8_t isoCode) {
  if (rolls == 0) return;
  if (recPos != 0) {
    Serial.println(F("ERROR: incomplete frame record"));
    recPos = 0;
    dataError = true;
  }
  if (quietMode) return;
  if (!headerPrinted) {
    printRollHeader(rolls, (int16_t)isoCode);
    pollRx();
    for (uint8_t i = 0; i < bufCount; i++) {
      printRow(recBuf[i]);
      pollRx();
    }
  } else {
    Serial.print(F("(ISO for roll "));
    Serial.print(rolls);
    Serial.print(F(": "));
    printIso(isoCode);
    Serial.println(')');
  }
  if (rollFrames == 0) Serial.println(F("(no frames)"));
  Serial.println();     // blank line after each roll
  pollRx();
}
 
void feed(uint8_t b) {
  uint8_t out = 0;
  bool haveOut = false;
  if (ringCount == 5) {
    out = ring[0];
    haveOut = true;
    for (uint8_t i = 0; i < 4; i++) ring[i] = ring[i + 1];
    ring[4] = b;
  } else {
    ring[ringCount++] = b;
  }
  // Roll header looks like: xx FD F3 00 NN
  // The first one is 61 MM F3 00 NN, MM = 01 detailed mode, 00 simple mode
  bool isHeader = (ringCount == 5 && ring[2] == 0xF3 && ring[3] == 0x00 &&
                   (ring[1] == 0xFD ||
                    (rolls == 0 && ring[0] == 0x61 &&
                     (ring[1] == 0x00 || ring[1] == 0x01))));
  if (isHeader) {
    if (rolls == 0) recSize = (ring[1] == 0x00) ? 5 : 13;
    if (haveOut) emitByte(out);
    finishRoll(ring[0]);                       // print the previous roll
    if (ring[4] > cameraCounter) cameraCounter = ring[4];
    bufCount = 0;
    headerPrinted = false;
    rollFrames = 0;
    ringCount = 0;
    rolls++;                                   // displayed roll number: 1, 2, 3...
    return;
  }
  if (haveOut) emitByte(out);
}
 
void flushRing() {
  // The last 2 bytes of the stream are the final roll's trailer
  uint8_t keep = (ringCount > 2) ? ringCount - 2 : 0;
  for (uint8_t i = 0; i < keep; i++) emitByte(ring[i]);
  if (ringCount >= 2) finishRoll(ring[keep]);
  ringCount = 0;
}
 
// Receives the data stream after the L command. Returns true if complete.
bool receiveData() {
  int32_t len = readLength(1500);
  if (len < 0) {
    Serial.println(F("ERROR: no reply to the data command"));
    return false;
  }
  resetParser();
  int32_t got = 0;
  lastRxMs = millis();
  while (got < len) {
    pollRx();
    if (fifoCount == 0) {
      if (millis() - lastRxMs > 1500) break;   // camera stopped sending
      continue;
    }
    uint8_t b = fifo[fifoTail++];
    fifoCount--;
    feed(b);
    got++;
  }
  flushRing();
  if (got != len || fifoOverflow || dataError) {
    Serial.print(F("ERROR: data was lost during the transfer (received "));
    Serial.print(got);
    Serial.print(F(" of "));
    Serial.print(len);
    Serial.println(F(" bytes). Run the command again."));
    return false;
  }
  return true;
}
 
// ---- g: get roll data ----
void printCompletion() {
  Serial.println(F("Download complete"));
  Serial.print(F("Downloaded "));
  Serial.print(rolls);
  Serial.print(rolls == 1 ? F(" roll, ") : F(" rolls, "));
  Serial.print(records);
  Serial.println(records == 1 ? F(" frame") : F(" frames"));
  // The roll counter only comes with the roll headers, so it is shown
  // only when there is actual data
  if (rolls > 0) {
    Serial.print(F("Camera Roll Counter: "));
    Serial.print(cameraCounter);
    Serial.println(cameraCounter == 1 ? F(" roll") : F(" rolls"));
  }
}
 
void getRollData() {
  int16_t settings;
  int32_t dataLen;
  if (!wakeCamera(true)) return;
  Serial.println();               // blank line once the camera has woken
  delay(100);
  if (!readSettings(settings) || !recordingEnabled(settings)) return;
  if (!readDataLength(dataLen)) return;
  if (dataLen == 0) {             // camera memory is empty
    rolls = 0;
    records = 0;
    cameraCounter = 0;
    printCompletion();
    return;
  }
  delay(180);
  sendCommand(CMD_L, 4);
  quietMode = false;
  if (receiveData()) printCompletion();
}
 
// ---- d: delete ----
void printPayload(const uint8_t* buf, int16_t n) {
  for (int16_t i = 0; i < n; i++) {
    if (buf[i] < 0x10) Serial.print('0');
    Serial.print(buf[i], HEX);
    if (i < n - 1) Serial.print(' ');
  }
}
 
// Reply payload 61 = OK, 79 = refused (the app blames film in the camera)
void deleteRollData() {
  uint8_t buf[8];
  int16_t settings;
  int32_t dataLen;
  if (!wakeCamera(true)) return;
  Serial.println();
  delay(100);
  if (!readSettings(settings) || !recordingEnabled(settings)) return;
  delay(180);
  sendCommand(CMD_E, 4);
  int16_t n = readShort(buf, sizeof(buf), 1500);
  if (n < 0) {
    Serial.println(F("ERROR: no reply from the camera to the delete command"));
    return;
  }
  if (n == 1 && buf[0] == 0x79) {
    Serial.println(F("ERROR: Delete failed, possible cause: film present in camera."));
    Serial.println(F("Remove the film and try again."));
    return;
  }
  if (!(n == 1 && buf[0] == 0x61)) {
    Serial.print(F("ERROR: unexpected reply to the delete command: "));
    printPayload(buf, n);
    Serial.println();
    return;
  }
  // Check the result as the app does: the data length should now be 0
  delay(100);
  if (!readDataLength(dataLen)) return;
  if (dataLen == 0) {
    Serial.println(F("Roll data deleted. The camera reports no stored data."));
  } else {
    Serial.println(F("WARNING: the camera accepted the delete command but still reports stored data."));
  }
}
 
// ---- m: rolls and frames in camera memory ----
void showMemoryCount() {
  int16_t settings;
  int32_t dataLen;
  if (!wakeCamera(true)) return;
  Serial.println();
  delay(100);
  if (!readSettings(settings) || !recordingEnabled(settings)) return;
  if (!readDataLength(dataLen)) return;
  if (dataLen == 0) {
    rolls = 0;
    records = 0;
  } else {
    // the camera only reports a total size, so read the data and count
    delay(180);
    sendCommand(CMD_L, 4);
    quietMode = true;
    bool ok = receiveData();
    quietMode = false;
    if (!ok) return;
  }
  Serial.print(F("Camera memory contains: "));
  Serial.print(rolls);
  Serial.print(rolls == 1 ? F(" roll ") : F(" rolls "));
  Serial.print(records);
  Serial.println(records == 1 ? F(" frame") : F(" frames"));
}
 
// ---- s: show shooting data mode settings ----
void showSettings() {
  int16_t settings;
  if (!wakeCamera(true)) return;
  Serial.println();
  delay(100);
  if (!readSettings(settings)) return;
  bool enabled = (settings & 0x02) != 0;
  Serial.print(F("Record Shooting Data.: "));
  Serial.println(enabled ? F("ENABLED") : F("DISABLED"));
  Serial.print(F("Recording Mode.......: "));
  if (enabled) Serial.println((settings & 0x08) ? F("FULL") : F("SIMPLE"));
  else Serial.println('-');
  Serial.print(F("Memory Full Action...: "));
  if (enabled) Serial.println((settings & 0x01) ? F("DELETE OLD DATA") : F("STOP SHOOTING"));
  else Serial.println('-');
}
 
// ---- r and f: change a setting (only possible while memory is empty) ----
// Wakes the camera and checks that no shooting data is stored.
bool checkMemoryEmpty(bool announce) {
  int16_t settings;
  int32_t dataLen;
  if (!wakeCamera(announce)) return false;
  if (announce) Serial.println();
  delay(100);
  if (!readSettings(settings) || !recordingEnabledForOption(settings)) return false;
  if (!readDataLength(dataLen)) return false;
  if (dataLen != 0) {
    Serial.println(F("ERROR: This setting can only be changed when the camera memory is empty."));
    Serial.println(F("The camera still holds shooting data. Delete all roll data first (command d)."));
    return false;
  }
  return true;
}
 
// Why Record Shooting Data cannot be changed, and what to do about it.
void printRecordDataLocked(const __FlashStringHelper* advice) {
  Serial.println(F("ERROR: Record Shooting Data cannot be changed while there is a roll in the camera or shooting data in memory."));
  Serial.println(advice);
}
 
// Writes the settings byte with one bit changed, then reads it back to verify.
// "settings" is the byte just read from the camera. Prints errors itself.
bool writeSettingBit(int16_t settings, uint8_t mask, bool on) {
  uint8_t buf[8];
  uint8_t value = (uint8_t)(settings & ~0x10);
  if (on) value |= mask;
  else value &= (uint8_t)~mask;
  uint8_t cmd[5] = {0x4E, 0x50, 0x00, 0x01, value};
  delay(180);
  sendCommand(cmd, 5);
  int16_t n = readShort(buf, sizeof(buf), 1500);
  if (!(n == 1 && buf[0] == 0x61)) {
    // the camera answered but refused: for bit 1 that means film or stored data
    if (mask == 0x02 && n > 0) {
      printRecordDataLocked(F("Remove the roll from the camera and try again."));
    } else {
      Serial.println(F("ERROR: the camera did not accept the setting change"));
    }
    return false;
  }
  delay(150);
  sendCommand(CMD_M, 4);
  n = readShort(buf, sizeof(buf), 1000);
  if (!(n == 2 && buf[0] == 0x61 && (((buf[1] & mask) != 0) == on))) {
    if (mask == 0x02 && n == 2 && buf[0] == 0x61) {   // accepted, but unchanged
      printRecordDataLocked(F("Remove the roll from the camera and try again."));
      return false;
    }
    Serial.println(F("ERROR: the camera did not report the new setting"));
    return false;
  }
  return true;
}
 
// Changes an r or f option: needs recording enabled and an empty memory.
bool changeSetting(uint8_t mask, bool on) {
  int16_t settings;
  int32_t dataLen;
  if (!wakeCamera(false)) return false;
  delay(100);
  if (!readSettings(settings) || !recordingEnabledForOption(settings)) return false;
  if (!readDataLength(dataLen)) return false;
  if (dataLen != 0) {
    Serial.println(F("ERROR: This setting can only be changed when the camera memory is empty."));
    Serial.println(F("The camera still holds shooting data. Delete all roll data first (command d)."));
    return false;
  }
  return writeSettingBit(settings, mask, on);
}
 
// ---- e: enable or disable Record Shooting Data ----
// Reads the settings byte and checks that no shooting data is stored. While
// recording is disabled there can be none, so the memory is not asked then.
// A roll in the camera only shows up when the camera refuses the change.
bool readSettingsForRecordData(int16_t& settings) {
  int32_t dataLen;
  if (!readSettings(settings)) return false;
  if (!(settings & 0x02)) return true;
  if (!readDataLength(dataLen)) return false;
  if (dataLen != 0) {
    printRecordDataLocked(F("Remove the film and delete all roll data first (command d)."));
    return false;
  }
  return true;
}
 
bool promptRecordData() {
  int16_t settings;
  if (!wakeCamera(true)) return false;
  Serial.println();
  delay(100);
  if (!readSettingsForRecordData(settings)) return false;
  Serial.println(F("Record Shooting Data:"));
  Serial.println(F("  1  Enable recording"));
  Serial.println(F("  2  Disable recording"));
  Serial.println(F("Select 1 or 2 and press Enter. Anything else cancels."));
  pending = PEND_RSD;
  return true;
}
 
void applyRecordData(char c) {
  if (c != '1' && c != '2') {
    Serial.println(F("Cancelled. No settings were changed."));
    return;
  }
  bool enable = (c == '1');
  int16_t settings;
  if (!wakeCamera(false)) return;
  delay(100);
  if (!readSettingsForRecordData(settings)) return;
  if (!writeSettingBit(settings, 0x02, enable)) return;
  Serial.print(F("Record Shooting Data set to: "));
  Serial.println(enable ? F("ENABLED") : F("DISABLED"));
}
 
// Returns true if the question was shown and an answer is awaited
bool promptRecordingMode() {
  if (!checkMemoryEmpty(true)) return false;
  Serial.println(F("Set Recording Mode:"));
  Serial.println(F("  1  Simple"));
  Serial.println(F("  2  Detailed"));
  Serial.println(F("Select 1 or 2 and press Enter. Anything else cancels."));
  pending = PEND_REC;
  return true;
}
 
bool promptMemoryFull() {
  if (!checkMemoryEmpty(true)) return false;
  Serial.println(F("Set Memory Full Action:"));
  Serial.println(F("  1  Delete Old Data"));
  Serial.println(F("  2  Stop Shooting"));
  Serial.println(F("Select 1 or 2 and press Enter. Anything else cancels."));
  pending = PEND_FULL;
  return true;
}
 
void applyRecordingMode(char c) {
  if (c != '1' && c != '2') {
    Serial.println(F("Cancelled. No settings were changed."));
    return;
  }
  bool detailed = (c == '2');
  if (!changeSetting(0x08, detailed)) return;
  Serial.print(F("Recording Mode set to: "));
  Serial.println(detailed ? F("DETAILED") : F("SIMPLE"));
}
 
void applyMemoryFull(char c) {
  if (c != '1' && c != '2') {
    Serial.println(F("Cancelled. No settings were changed."));
    return;
  }
  bool deleteOld = (c == '1');
  if (!changeSetting(0x01, deleteOld)) return;
  Serial.print(F("Memory full action set to: "));
  Serial.println(deleteOld ? F("DELETE OLD DATA") : F("STOP SHOOTING"));
}
 
// ---- c: custom settings (CSM) ----
// Labels and option texts live in flash.
const char CL01[] PROGMEM = "Automatic film rewind at the end of film roll";
const char CL02[] PROGMEM = "Change of steps of the exposure values";
const char CL03[] PROGMEM = "Bracketing order";
const char CL04[] PROGMEM = "Autofocus activated when shutter release button lightly pressed";
const char CL05[] PROGMEM = "Warning indications with non-DX-coded film";
const char CL06[] PROGMEM = "Focus area selection changed to continuously in the same direction";
const char CL07[] PROGMEM = "Auto Exposure Lock when shutter release button is lightly pressed";
const char CL08[] PROGMEM = "Film advance with closing the camera back (when power switch is on)";
const char CL09[] PROGMEM = "Dynamic AF Mode with Closest Subject Priority in Single Servo AF";
const char CL10[] PROGMEM = "Dynamic AF Mode with Closest Subject Priority in Continuous Servo AF";
const char CL11[] PROGMEM = "Auto Exposure/Flash Exposure Bracketing options";
const char CL12[] PROGMEM = "Switching Command Dial operations";
const char CL13[] PROGMEM = "Easy Exposure Compensation";
const char CL14[] PROGMEM = "Film advance in multiple exposure";
const char CL15[] PROGMEM = "Delay time for auto meter-switch off";
const char CL16[] PROGMEM = "Delay time for self-timer operation";
const char CL17[] PROGMEM = "LCD illuminator activated by pressing any button";
const char CL18[] PROGMEM = "Data imprint (year/month/day/hour/minute) on frame #0";
const char CL19[] PROGMEM = "Aperture control";
const char CL20[] PROGMEM = "Shutter release confirmation with self-timer LED";
const char CL21[] PROGMEM = "AE-L/AF-L button options";
const char CL22[] PROGMEM = "Aperture setting with lens' aperture ring";
 
const char* const CSM_LABEL[22] PROGMEM = {
  CL01, CL02, CL03, CL04, CL05, CL06, CL07, CL08, CL09, CL10, CL11,
  CL12, CL13, CL14, CL15, CL16, CL17, CL18, CL19, CL20, CL21, CL22
};
 
const char TX_DISI[]  PROGMEM = "Disabled (initial setting)";
const char TX_ENA[]   PROGMEM = "Enabled";
const char TX_ENAI[]  PROGMEM = "Enabled (initial setting)";
const char TX_DIS[]   PROGMEM = "Disabled";
const char TX_02_3[]  PROGMEM = "1/3 steps (initial setting)";
const char TX_02_2[]  PROGMEM = "1/2 steps";
const char TX_02_1[]  PROGMEM = "1 steps";
const char TX_03_0[]  PROGMEM = "Center, Down, Up (initial setting)";
const char TX_03_1[]  PROGMEM = "From negative value to positive value";
const char TX_05_0[]  PROGMEM = "After film is advanced to the first frame (initial setting)";
const char TX_05_1[]  PROGMEM = "When the power switch is on";
const char TX_11_0[]  PROGMEM = "Simultaneous activation of Auto Exposure/Flash Exposure Bracketing (initial setting)";
const char TX_11_1[]  PROGMEM = "Only Auto Exposure Bracketing activated";
const char TX_11_2[]  PROGMEM = "Only Flash Exposure Bracketing activated";
const char TX_14_0[]  PROGMEM = "Single frame shooting (initial setting)";
const char TX_14_1[]  PROGMEM = "Continuous shooting";
const char TX_15_4[]  PROGMEM = "4 sec.";
const char TX_15_6[]  PROGMEM = "6 sec. (initial setting)";
const char TX_15_8[]  PROGMEM = "8 sec.";
const char TX_15_16[] PROGMEM = "16 sec.";
const char TX_16_2[]  PROGMEM = "2 sec.";
const char TX_16_5[]  PROGMEM = "5 sec.";
const char TX_16_10[] PROGMEM = "10 sec. (initial setting)";
const char TX_16_20[] PROGMEM = "20 sec.";
const char TX_19_0[]  PROGMEM = "Aperture value remains (initial setting)";
const char TX_19_1[]  PROGMEM = "Aperture step from the lens' maximum remains unchanged";
const char TX_21_0[]  PROGMEM = "Simultaneous Auto Exposure/autofocus lock operation (initial setting)";
const char TX_21_1[]  PROGMEM = "Auto Exposure lock only";
const char TX_21_2[]  PROGMEM = "Autofocus lock only";
const char TX_21_3[]  PROGMEM = "Auto Exposure lock remains after removing finger from the button";
 
uint8_t csmBit(const uint8_t* b, uint8_t pos) {
  return (b[pos >> 3] >> (pos & 7)) & 1;
}
 
// plain disabled (default) / enabled setting
const char* csmOnOff(uint8_t v) {
  return v ? TX_ENA : TX_DISI;
}
 
// One line: "CSMnn label......: value - option text", colon in column 76
void printCsmLine(uint8_t n, uint8_t value, const char* text) {
  const char* label = (const char*)pgm_read_word(&CSM_LABEL[n - 1]);
  Serial.print(F("CSM"));
  if (n < 10) Serial.print('0');
  Serial.print(n);
  Serial.print(' ');
  Serial.print((const __FlashStringHelper*)label);
  for (uint8_t i = 6 + strlen_P(label); i < 75; i++) Serial.print('.');
  Serial.print(F(": "));
  Serial.print(value);
  if (value < 10) Serial.print(' ');
  Serial.print(F(" - "));
  Serial.println((const __FlashStringHelper*)text);
}
 
// b = the four settings bytes from the camera
void listCsmSettings(const uint8_t* b) {
  for (uint8_t n = 1; n <= 22; n++) {
    uint8_t v = 0;
    const char* t = TX_DISI;
    switch (n) {
      case 1:  v = csmBit(b, 8);  t = csmOnOff(v); break;
      case 2:
        v = csmBit(b, 9) ? (csmBit(b, 10) ? 1 : 2) : 3;
        t = (v == 3) ? TX_02_3 : ((v == 2) ? TX_02_2 : TX_02_1);
        break;
      case 3:  v = csmBit(b, 11); t = v ? TX_03_1 : TX_03_0; break;
      case 4:  v = csmBit(b, 12); t = v ? TX_DIS : TX_ENAI; break;   // 1 = disabled
      case 5:  v = csmBit(b, 20); t = v ? TX_05_1 : TX_05_0; break;
      case 6:  v = csmBit(b, 14); t = csmOnOff(v); break;
      case 7:  v = csmBit(b, 15); t = csmOnOff(v); break;
      case 8:  v = csmBit(b, 0);  t = csmOnOff(v); break;
      case 9:  v = csmBit(b, 21); t = v ? TX_DIS : TX_ENAI; break;   // 1 = disabled
      case 10: v = csmBit(b, 13); t = csmOnOff(v); break;
      case 11:
        v = csmBit(b, 5) ? 1 : (csmBit(b, 6) ? 2 : 0);
        t = (v == 0) ? TX_11_0 : ((v == 1) ? TX_11_1 : TX_11_2);
        break;
      case 12: v = csmBit(b, 7);  t = csmOnOff(v); break;
      case 13: v = csmBit(b, 24); t = csmOnOff(v); break;
      case 14: v = csmBit(b, 30); t = v ? TX_14_1 : TX_14_0; break;
      case 15: {
        uint8_t code = csmBit(b, 25) + 2 * csmBit(b, 26);
        if (code == 0)      { v = 6;  t = TX_15_6; }
        else if (code == 1) { v = 8;  t = TX_15_8; }
        else if (code == 2) { v = 16; t = TX_15_16; }
        else                { v = 4;  t = TX_15_4; }
      } break;
      case 16:
        // bit 27 switches the setting on; then bit 28 = 5 sec, else bit 29 = 20 sec,
        // else 2 sec. Without bit 27 the setting is the initial 10 sec.
        if (!csmBit(b, 27))      { v = 10; t = TX_16_10; }
        else if (csmBit(b, 28))  { v = 5;  t = TX_16_5; }
        else if (csmBit(b, 29))  { v = 20; t = TX_16_20; }
        else                     { v = 2;  t = TX_16_2; }
        break;
      case 17: v = csmBit(b, 31); t = csmOnOff(v); break;
      case 18: v = csmBit(b, 16); t = csmOnOff(v); break;
      case 19: v = csmBit(b, 18); t = v ? TX_19_1 : TX_19_0; break;
      case 20: v = csmBit(b, 19); t = csmOnOff(v); break;
      case 21:
        v = csmBit(b, 1) ? 1 : (csmBit(b, 2) ? 2 : (csmBit(b, 3) ? 3 : 0));
        t = (v == 0) ? TX_21_0 : ((v == 1) ? TX_21_1 : ((v == 2) ? TX_21_2 : TX_21_3));
        break;
      case 22: v = csmBit(b, 4);  t = csmOnOff(v); break;
    }
    printCsmLine(n, v, t);
  }
}
 
void showCsmSettings() {
  uint8_t buf[8];
  if (!wakeCamera(true)) return;
  Serial.println();
  delay(100);
  sendCommand(CMD_C, 4);
  int16_t n = readShort(buf, sizeof(buf), 1000);
  if (n != 5 || buf[0] != 0x61) {
    Serial.println(F("ERROR: could not read the camera custom settings"));
    return;
  }
#if SHOW_CSM_BYTES
  Serial.print(F("Camera settings bytes: "));
  for (uint8_t i = 1; i < 5; i++) {
    if (buf[i] < 0x10) Serial.print('0');
    Serial.print(buf[i], HEX);
    if (i < 4) Serial.print(' ');
  }
  Serial.println();
  Serial.println();
#endif
  listCsmSettings(buf + 1);
}
 
// ---- b and w: the custom settings as raw bytes (not in the menu, for the GUI) ----
// Reads the four custom settings bytes from the camera.
bool readCsmBytes(uint8_t* out) {
  uint8_t buf[8];
  sendCommand(CMD_C, 4);
  int16_t n = readShort(buf, sizeof(buf), 1000);
  if (n != 5 || buf[0] != 0x61) {
    Serial.println(F("ERROR: could not read the camera custom settings"));
    return false;
  }
  memcpy(out, buf + 1, 4);
  return true;
}
 
void printCsmBytes(const uint8_t* b) {
  Serial.print(F("Camera settings bytes: "));
  for (uint8_t i = 0; i < 4; i++) {
    if (b[i] < 0x10) Serial.print('0');
    Serial.print(b[i], HEX);
    if (i < 3) Serial.print(' ');
  }
  Serial.println();
}
 
// b: print the four custom settings bytes
void showCsmBytes() {
  uint8_t b[4];
  if (!wakeCamera(true)) return;
  Serial.println();
  delay(100);
  if (!readCsmBytes(b)) return;
  printCsmBytes(b);
}
 
// w: write four custom settings bytes (D command), then read them back to verify
void writeCsmSettings(const uint8_t* b) {
  uint8_t buf[8];
  uint8_t now[4];
  if (!wakeCamera(true)) return;
  Serial.println();
  delay(100);
  uint8_t cmd[8] = {0x44, 0x50, 0x00, 0x04, b[0], b[1], b[2], b[3]};
  sendCommand(cmd, 8);
  int16_t n = readShort(buf, sizeof(buf), 1500);
  if (!(n == 1 && buf[0] == 0x61)) {
    Serial.println(F("ERROR: the camera did not accept the custom settings"));
    return;
  }
  delay(150);
  if (!readCsmBytes(now)) return;
  if (memcmp(now, b, 4) != 0) {
    Serial.println(F("ERROR: the camera reports different custom settings than were written"));
    printCsmBytes(now);
    return;
  }
  Serial.println(F("Custom settings written."));
  printCsmBytes(now);
}
 
// Answer to the w question: four hex bytes such as "80 0A 01 03"
void answerCsmWrite(char* s) {
  uint8_t b[4];
  uint8_t n = 0;
  bool bad = false;
  char* tok = strtok(s, " ,");
  while (tok && n < 4) {
    char* end;
    long v = strtol(tok, &end, 16);
    if (*end != 0 || v < 0 || v > 255) {
      bad = true;
      break;
    }
    b[n++] = (uint8_t)v;
    tok = strtok(NULL, " ,");
  }
  if (!bad && n == 4 && tok == NULL) writeCsmSettings(b);
  else Serial.println(F("Cancelled. No settings were changed."));
}
 
// ---- menu and command handling ----
void printMenu() {
  Serial.println(F("F100 Data Downloader Commands:"));
  Serial.println(F("  g  Get roll data from camera"));
  Serial.println(F("  d  Delete all roll data from camera"));
  Serial.println(F("  m  Display the number of rolls and frames in the camera memory"));
  Serial.println(F("  s  Display the current shooting data mode settings"));
  Serial.println(F("  e  Enable/Disable Record Shooting Data"));
  Serial.println(F("  r  Set Recording Mode Options (Simple / Detailed)"));
  Serial.println(F("  f  Set Memory Full Action (Delete Old Data / Stop Shooting)"));
  Serial.println(F("  c  List current CSM camera settings"));
}
 
// Layout: menu, one blank line, the operation's output, two blank lines, menu
void handleLine(char* s) {
  while (*s == ' ') s++;
 
  // answer to a question asked by g, d, e, r, f or w (an empty line cancels)
  if (pending != PEND_NONE) {
    uint8_t p = pending;
    pending = PEND_NONE;
    Serial.println();
    if (p == PEND_DELETE) {
      if ((s[0] == 'y' || s[0] == 'Y') && strlen(s) <= 3) {
        deleteRollData();
      } else {
        Serial.println(F("Delete cancelled."));
      }
    } else if (p == PEND_FORMAT) {
      size_t len = strlen(s);
      while (len > 0 && s[len - 1] == ' ') len--;
      char c = s[0];
      if (len == 1 && (c == 's' || c == 'S')) {
        screenFormat = true;
        getRollData();
      } else if (len == 1 && (c == 't' || c == 'T')) {
        screenFormat = false;
        getRollData();
      } else {
        Serial.println(F("Get roll data cancelled."));
      }
    } else if (p == PEND_CSM) {
      answerCsmWrite(s);
    } else if (p == PEND_RSD) {
      applyRecordData(s[0]);
    } else if (p == PEND_REC) {
      applyRecordingMode(s[0]);
    } else {
      applyMemoryFull(s[0]);
    }
    Serial.println();
    Serial.println();
    printMenu();
    return;
  }
 
  if (!*s) return;
  bool known = true;
  switch (s[0]) {
    case 'g':
      Serial.println();
      if (!checkRecordingEnabled()) break;
      Serial.println(F("Type s to output as screen formatted."));
      Serial.println(F("Type t to output tab-delimited."));
      Serial.println(F("Any other input to cancels."));
      pending = PEND_FORMAT;
      return;                     // wait for the answer
    case 'd':
      Serial.println();
      if (!checkRecordingEnabled()) break;
      Serial.println(F("This will permanently delete ALL roll data from the camera."));
      Serial.println(F("Type y and press Enter to confirm. Anything else cancels."));
      pending = PEND_DELETE;
      return;                     // wait for the answer
    case 'm':
      Serial.println();
      showMemoryCount();
      break;
    case 's':
      Serial.println();
      showSettings();
      break;
    case 'e':
      Serial.println();
      if (promptRecordData()) return;
      break;
    case 'r':
      Serial.println();
      if (promptRecordingMode()) return;
      break;
    case 'f':
      Serial.println();
      if (promptMemoryFull()) return;
      break;
    case 'c':
      Serial.println();
      showCsmSettings();
      break;
    case 'b':                     // not in the menu: custom settings bytes (GUI)
      Serial.println();
      showCsmBytes();
      break;
    case 'w':                     // not in the menu: write custom settings bytes (GUI)
      Serial.println();
      Serial.println(F("Enter the four custom settings bytes in hex, for example 80 0A 01 03."));
      Serial.println(F("Anything else cancels."));
      pending = PEND_CSM;
      return;                     // wait for the answer
    default:
      known = false;
      break;
  }
  Serial.println();
  if (known) Serial.println();    // two blank lines after an operation's output
  printMenu();
}
 
void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 3000) {}
  Serial1.begin(9600, SERIAL_8E1);
  printMenu();
}
 
void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      lineBuf[lineLen] = 0;
      handleLine(lineBuf);
      lineLen = 0;
    } else if (lineLen < sizeof(lineBuf) - 1) {
      lineBuf[lineLen++] = c;
    }
  }
}
