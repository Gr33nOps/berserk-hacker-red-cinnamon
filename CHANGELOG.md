# Changes

## 1.6.0 - 2026-12-31

Laptop performance and stability release. The look is unchanged.

- music widget listens for player changes instead of starting six Python
  processes every second
- icon generator skips its slow theme scan when nothing changed, no longer
  redraws unchanged icons, and stops making every open app reload its icons
- icon safety-net timer runs every 12 hours instead of every 15 minutes; new
  apps are still picked up at once
- Matrix rain pauses while covered or locked and slows its frame rate on battery
- Hidamari click-through helper waits for new windows instead of scanning all
  windows every 3 seconds
- widgets and Conky stay on the desktop layer instead of covering apps after a
  restart
- widgets really appear on every workspace
- Conky shows the name of the app using the most memory
- desktop widgets are supervised and restart if one crashes
- Conky waits for the display at login, uses the primary monitor, follows the
  current network interface on start, and refreshes less often on battery
- temperature uses the CPU sensor instead of the first sensor found
- fixed Cinnamon `box-shadow` rules that logged warnings on every menu open
- replaced 45 unfinished colour placeholders in the Orchis GTK 4 theme
- fixed invalid Orchis GTK 3/4 corner radii and a missing GTK 3 image
- reinstalling keeps Cinnamenu favorites and your own keyboard shortcuts
- uninstalling restores edited app launchers and previously unset settings
- edited launcher copies now follow app updates
- icons fall back to Mint-Y and Adwaita when the Tela red theme is missing

## 1.5.0 - 2026-09-01

- kept the same black and red Cinnamon desktop
- made all app, folder, file and menu icons consistently red
- removed Firefox changes
- removed boot, login and system-theme instructions
- kept the Neofetch terminal welcome and Berserk emblem
- made the installer user-only and simpler
- updated the gallery
- added one shared red palette and a matching btop theme
- added screenshot, clipboard and color-picker helpers
- documented which Cinnamon parts cover the usual rice components
- made Conky restart automatically after Cinnamon/X11 theme refresh crashes
- corrected package guidance, runtime credits and third-party artwork wording
- refreshed troubleshooting and component notes for the supervised Conky setup
- changed Conky values and Matrix leading glyphs from pale red to warm white
- tightened the default Ghostty width around the Neofetch welcome
- refreshed the desktop, terminal, menu and Rofi gallery screenshots
