Project: Mi Ambient — Custom Smart Lighting Desktop Application

Act as a senior Python developer, desktop application architect, and IoT engineer.

Build a complete, functional Windows desktop application called Mi Ambient that controls my Xiaomi smart LED bulb and provides PC-based ambient lighting effects.

This is a real software project. Do not create a UI prototype with dummy controls. All implemented controls must work, and unsupported features must be clearly identified.

1. Hardware

My smart bulb:

- Product: Mi LED Smart Color Bulb (B22)
- Model: MJDPL02YL
- Device identifier reported for this model: "yeelink.light.color7"
- RGB colour support.
- Adjustable warm/cool white temperature.
- Wi-Fi connectivity.
- Currently paired with Xiaomi Home and Google Home.

My computer:

- Windows 10/11.
- Python available.
- NVIDIA RTX 3070 laptop GPU.
- Connected to the same home Wi-Fi network as the bulb.

My phone:

- Google Pixel 10.
- Android.
- Uses the phone's normal alarm application.

Important: Verify the exact bulb's supported protocol and capabilities before implementing the communication layer. Do not assume that every Xiaomi bulb supports Yeelight LAN control.

2. Technology stack

Prefer:

- Python 3.11+
- PySide6 for the desktop GUI.
- python-miio for compatible Xiaomi local device communication.
- Yeelight Python library if the bulb supports that protocol.
- OpenCV or NumPy for image and screen colour processing.
- Asyncio or QThread for background operations.
- SQLite for application settings and saved presets.

Use a modular architecture with separate services for bulb communication, screen capture, effects, alarm handling, and UI.

Choose the correct protocol based on verified compatibility.

3. Main application interface

Create a modern, premium-looking Windows desktop application.

Design direction:

- Dark theme.
- Clean, minimal interface.
- Modern gaming/ambient lighting aesthetic.
- Smooth animations and transitions.
- Rounded panels and controls.
- Clear typography.
- Responsive layout.
- No excessive visual clutter.

Application name: Mi Ambient.

Create these main navigation sections:

1. Dashboard
2. Lighting
3. Screen Sync
4. Music Sync
5. Alarm
6. Presets
7. Settings

The application should feel like a finished commercial desktop product.

4. Device connection

Implement a proper device discovery and connection system.

Requirements:

- Discover compatible Xiaomi devices on the local network.
- Allow manual IP address entry.
- Allow the user to configure device credentials securely.
- Show connection status.
- Show bulb online/offline status.
- Handle connection timeouts.
- Handle reconnection automatically.
- Provide useful error messages.
- Allow testing the connection.

Never hardcode authentication tokens or credentials.

Store sensitive credentials securely using Windows Credential Manager or another suitable secure storage mechanism.

If local control is unsupported, investigate the official Xiaomi/Home Assistant integration or other legitimate supported alternatives.

Do not claim a connection is successful until an actual command has been verified.

5. Lighting controls

Implement the following actual controls:

Power

- Turn bulb ON.
- Turn bulb OFF.
- Display current power state.

RGB

- Full RGB colour picker.
- HEX colour input.
- RGB input.
- Live colour preview.
- Apply selected colour to bulb.

Brightness

- Brightness slider from 1–100%.
- Smooth brightness adjustment.

Colour temperature

- Adjustable warm-to-cool white temperature.
- Display temperature in Kelvin.
- Respect actual device-supported limits.

Effects

- Breathing.
- Flash.
- Smooth colour transitions.
- Colour cycling.
- Static colour.
- Custom user-defined sequences.

Avoid sending excessive commands to the bulb. Implement rate limiting and command batching where appropriate.

6. Presets

Create predefined lighting profiles:

- Gaming
- Movie
- Relax
- Study
- Focus
- Night
- Warm White
- Cool White

Allow users to:

- Create custom presets.
- Rename presets.
- Delete presets.
- Save RGB colour, brightness, and temperature.
- Apply presets instantly.

Store presets locally in SQLite.

7. PC screen synchronization

This is one of the application's most important features.

Build a real-time screen colour synchronization engine.

Requirements:

1. Capture the selected Windows monitor.
2. Analyse the dominant colours of the captured frame.
3. Calculate a representative ambient colour.
4. Send the colour to the bulb.
5. Repeat continuously.

Include these modes:

- Average screen colour.
- Dominant colour.
- Centre-screen colour.
- Multiple-region sampling.

Settings:

- Update frequency.
- Colour smoothing.
- Sensitivity.
- Brightness multiplier.
- Minimum colour-change threshold.
- Monitor selection.
- Start/stop synchronization.

Use efficient image sampling rather than unnecessarily processing full-resolution frames.

Implement adaptive update intervals and avoid overwhelming the bulb with commands.

Important: The bulb's actual response speed will limit synchronization quality. Make the experience smooth without pretending it is equivalent to dedicated high-speed addressable RGB hardware.

8. Music synchronization

Implement music-reactive lighting.

Requirements:

- Capture Windows system audio using an appropriate WASAPI loopback method.
- Analyse audio volume and frequency bands.
- Create reactive lighting effects.

Modes:

- Bass reactive.
- Beat reactive.
- Frequency-based colours.
- Smooth music ambience.

Allow sensitivity and effect-speed adjustments.

Do not require the user to upload music files. Capture system audio directly when permitted.

9. Android alarm integration

I want the bulb to react automatically whenever my Pixel 10's normal morning alarm starts ringing.

Build this as a separate Android companion application or a reliable Android notification-listener integration.

Requirements:

- Detect alarm notifications from the selected alarm application.
- Allow the user to select the alarm app.
- Send an alarm event to the Windows application over the local network.
- Authenticate communication between the phone and PC.
- Support automatic PC discovery or manual PC IP configuration.
- Include a connection test.

When an alarm event is received:

1. Turn on the bulb.
2. Start a custom multicolour flashing sequence.
3. Gradually increase brightness.
4. Switch to bright white after the configured duration.
5. Stop the effect when the alarm is dismissed, if dismissal can be reliably detected.

Provide settings for:

- Flashing duration.
- Flashing speed.
- Colour sequence.
- Brightness.
- Wake-up schedule.
- Optional gradual sunrise mode.

Important:
Android notification access must be explicitly granted by the user. Notification detection and dismissal detection must not be falsely advertised as universally supported. If the chosen alarm app does not expose suitable events, provide a documented alternative integration.

The alarm must continue to work reliably even when the desktop application is minimized.

10. Sunrise mode

Add an optional gradual wake-up mode.

Example:

- 10 minutes before alarm: bulb slowly turns on.
- 5 minutes before alarm: gradually increase brightness.
- At alarm time: begin the selected alarm effect.
- After alarm dismissal: switch to warm or bright white.

Allow custom timing and brightness curves.

11. Windows background operation

Implement:

- Minimize to system tray.
- Continue synchronization while minimized.
- Start with Windows option.
- Automatic reconnection.
- Background service architecture.
- Proper shutdown handling.
- Persistent user settings.

Avoid opening multiple application instances.

12. Architecture and code quality

Use a modular folder structure similar to:

MiAmbient/
main.py
requirements.txt
README.md
app/
ui/
services/
devices/
effects/
sync/
alarm/
database/
utils/
android_companion/
tests/
assets/

You may modify this structure if a better architecture is justified.

Requirements:

- Type hints.
- Clear class and function names.
- Proper exception handling.
- Logging.
- Separation of UI and hardware communication.
- Background tasks for slow operations.
- Unit tests for core functionality.
- No blocking operations on the GUI thread.
- No unnecessary dependencies.
- No hardcoded device credentials.

13. Hardware compatibility and fallback

Before implementing the full system:

1. Identify the actual communication protocol supported by MJDPL02YL.
2. Verify the required authentication method.
3. Determine whether local LAN control is supported.
4. Test power, RGB, brightness, and temperature commands.
5. Document any unsupported operations.

If direct communication cannot be established, do not fake it. Implement a clean abstraction layer so a supported Home Assistant or cloud integration can be added.

Do not require resetting the bulb or removing it from Xiaomi Home unless absolutely necessary and explicitly explained.

Preserve existing Xiaomi Home and Google Home functionality wherever possible.

14. Testing

Create a dedicated hardware connection test.

Test:

- Discovery.
- Connection.
- Power on/off.
- RGB colour change.
- Brightness.
- Colour temperature.
- Reconnection after network interruption.
- Screen synchronization.
- Audio capture.
- Alarm event reception.

Clearly separate simulated testing from real hardware testing.

Never report simulated tests as successful physical bulb tests.

15. Development approach

Build the application in stages:

Phase 1:
Get the actual bulb connected and implement working basic lighting controls.

Phase 2:
Build the complete desktop interface and presets.

Phase 3:
Implement screen colour synchronization.

Phase 4:
Implement music synchronization.

Phase 5:
Implement Android alarm integration and sunrise mode.

Phase 6:
Polish the application, test it, and package it as a Windows executable.

Do not skip Phase 1 to build a beautiful but nonfunctional interface.

Create a working project with all necessary source files.

Install dependencies where possible, run tests, fix errors, and provide exact instructions for launching the application.

16. Final expectations

I want a real, extensible, polished application that I can use every day.

Prioritize:

1. Actual bulb connectivity.
2. Reliable hardware controls.
3. Smooth screen synchronization.
4. Reliable alarm integration.
5. Excellent user interface.

Do not leave important features as placeholder buttons.

If any feature requires additional hardware, Android permissions, credentials, or third-party services, explain exactly what is needed.

Start by inspecting the development environment, verifying the bulb communication protocol, and implementing Phase 1. Continue with the remaining phases after the foundation is working.

Project name: Mi Ambient.

Goal: Turn my existing Xiaomi smart bulb into a PC-controlled ambient lighting system with screen sync, music sync, and automatic morning alarm lighting.