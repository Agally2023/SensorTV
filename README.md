# SensorTV

Android app (Android 8+) with four tabs:

- **Camera**: motion detection by frame differencing.
- **WiFi**: rough motion estimate from signal-strength changes.
- **Internet TV**: plays channels from an M3U playlist (needs internet). Only use streams you have the right to watch.
- **Tuner**: identifies a USB DVB-T2 tuner. No video yet: that needs a driver for the specific model.

## Get the APK on your phone
1. Open the repo's **Actions** tab and the latest **Build APK** run.
2. Download the **SensorTV-apk** artifact (sign in to GitHub), unzip it, and open `app-debug.apk`.
3. Allow installs from your browser or file manager when Android asks.

Each build is signed with a temporary debug key, so uninstall the old version before installing a new one.

## Optional: log motion events to Supabase
Run `supabase/schema.sql` in your project. For local builds, add `SUPABASE_URL` and `SUPABASE_KEY`
(publishable or anon key, never the service role key) to `local.properties`.
The GitHub build has logging off.

## Windows
Download the **SensorTV-windows** artifact from the latest **Build Windows app** run in the Actions tab.
Install 64-bit [VLC](https://www.videolan.org); SensorTV uses it for its built-in player. Broadcast TV needs a DVB-T2 tuner; radio needs an
RTL-SDR dongle and SDR software. Connect only to networks and devices you own or may use.

Windows builds are also published under **Releases**; the app's Update tab checks there.

Since build 7 the Windows zip includes VLC. Extract the whole zip and keep the `vlc` folder beside `SensorTV.exe`.

## Android releases
Android builds are published under Releases as `android-N` with `SensorTV-android.zip`. Uninstall the old version before updating.
