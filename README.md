# virtmic

Virtual microphone with real-time voice effects for **PulseAudio/PipeWire**.  
Includes hot-reloadable profiles, interactive TUI, and a systemd service for background operation.

---

## Features
- 🎤 Create a **virtual microphone** (`virtmic_source`) connected to a virtual sink.
- 🔊 Apply **pitch/tempo/FX** transformations in real time using GStreamer.
- ⚡ **Hot-reload** config and profiles without restarting.
- 🖥️ **Interactive TUI** for selecting source, category, profile, intensity, and volume.
- 🔄 **Systemd integration**: run as a background service.

---

## Requirements
- Linux with **PulseAudio** or **PipeWire** (with PulseAudio compatibility).
- GStreamer with `gst-plugins-base`, `gst-plugins-good`, `gst-plugins-bad`.
- Python 3.8+ with `gi` (GObject Introspection).

On Debian/Ubuntu:
```bash
sudo apt update
sudo apt install -y \
  python3 python3-gi python3-pip \
  gstreamer1.0-tools gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  pulseaudio-utils
````

---

## Installation

Clone and install with the setup utility:

```bash
git clone https://github.com/<your-user>/virtmic.git
cd virtmic
./setup.sh install
```

This will:

* Install dependencies.
* Copy the app to `/opt/virtmic` with a `virtmic` binary in `/usr/local/bin`.
* Install system/user profiles (`/etc/virtmic/profiles.json`, `~/.config/virtmic/profiles.json`).
* Install a user systemd unit (`~/.config/systemd/user/virtmic.service`).
* Enable + start the service.

---

## Usage

### Interactive TUI

```bash
virtmic
```

Navigate with arrows, Tab to switch focus, **S** to save, **R** to reload.

### Service (systemd)

Check service status:

```bash
systemctl --user status virtmic.service
```

Reload after config/profile changes:

```bash
systemctl --user reload virtmic.service
```

Stop/start service:

```bash
systemctl --user stop virtmic.service
systemctl --user start virtmic.service
```

---

## Configuration

* Base profiles: `/etc/virtmic/profiles.json`
* User override: `~/.config/virtmic/profiles.json`
* User config: `~/.config/virtmic/config.json`

Example profile snippet:

```json
{
  "Funny": {
    "Squirrel": {
      "pitch_base": 1.3,
      "pitch_range": 0.9,
      "tempo_base": 1.05,
      "tempo_range": 0.15,
      "fx": []
    }
  }
}
```

---

## Development

Upgrade or reinstall during development:

```bash
./setup.sh upgrade
./setup.sh reinstall
```

Uninstall:

```bash
./setup.sh uninstall
```

---

## License

This project is licensed under the [MIT License](LICENSE).  
You are free to use, modify, and distribute this software with proper attribution.
