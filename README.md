Data Downloader for the Nikon F100 Camera
=========================================

Full details on how to make a cable for the Nikon F100 camera, and build Arduino, USB-TTL and MAX232 based circuits to connect to the camera are available on my web page: 

https://www.astroturtle.com/arduino-data-downloader-for-the-nikon-f100-camera/

The F100 Data Downloader allows you to: 

- Get roll data from camera
- Delete all roll data from camera
- Display the number of rolls and frames in the camera memory
- Enable / Disable recording of shooting data
- Display the current shooting data mode settings
- Set Recording Mode Options (Simple / Detailed)
- Set Memory Full Action (Delete Old Data / Stop Shooting)
- List current CSM camera settings (The Python version allows changing settings)

The Arduino .ino version of the F100 Data downloader outputs everything to the serial monitor. Setup the serial monitor at 115200 baud and use Newline. After loading the sketch, the serial monitor will display the the options menu. To see the Options Menu, send any character that isn’t used by the menu and it will be re-listed. 

The Python version of the F100 Data Downloader provides an easy to use graphical interface for the Arduino sketch. For the app to work, the sketch must first be loaded into the Arduino. The Python program does not talk directly to the camera. It opens the Arduino’s USB serial port at 115200 baud, as the Arduino Serial Monitor does, sends the sketch’s text commands, and turns the text the sketch outputs into tables, drop-downs and files.
