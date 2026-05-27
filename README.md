# Hailo-8L + Raspberry Pi 5 + Raspberry Pi OS Trixie Full Installation Guide

## Hardware

* Raspberry Pi 5
* Hailo-8L AI Accelerator Module
* Raspberry Pi OS Trixie (64-bit)
* USB Camera / Raspberry Pi Camera

---

# 1. Update System

```bash
sudo apt update
sudo apt full-upgrade -y
sudo reboot
```

---

# 2. Install Basic Dependencies

After reboot:

```bash
sudo apt update

sudo apt install -y \
git \
curl \
wget \
python3-pip \
python3-venv \
python3-full \
dkms \
cmake \
meson \
ninja-build \
build-essential
```

---

# 3. Install Official Hailo Stack

```bash
sudo apt install -y hailo-all
```

This usually installs:

* PCIe Driver
* HailoRT
* Python Bindings
* TAPPAS
* GStreamer Plugins

---

# 4. Reboot

```bash
sudo reboot
```

---

# 5. Verify Hailo Device

## Check Device

```bash
hailortcli fw-control identify
```

Expected output:

```text
Device Architecture: HAILO8L
```

## Check Version

```bash
hailortcli --version
```

---

# 6. Enable PCIe Gen3 (Recommended)

```bash
sudo raspi-config
```

Navigate:

```text
Advanced Options
→ PCIe Speed
→ Gen 3
```

Then reboot.

---

# 7. Clone Hailo Apps Repository

```bash
cd ~

git clone https://github.com/hailo-ai/hailo-apps.git

cd hailo-apps
```

---

# 8. Create Python Virtual Environment

```bash
python3 -m venv venv_hailo_apps --system-site-packages
```

Activate:

```bash
source venv_hailo_apps/bin/activate
```

Expected prompt:

```text
(venv_hailo_apps) pi@raspberrypi:~/hailo-apps $
```

---

# 9. Upgrade Pip Tools

```bash
pip install --upgrade pip wheel setuptools
```

---

# 10. Run Installer

IMPORTANT:

DO NOT use sudo.

```bash
./install.sh
```

---

# 11. If Version Validation Fails

Check installed packages:

```bash
dpkg -l | grep hailo
```

If there is a small version mismatch, bypass TAPPAS validation:

```bash
./install.sh --no-tappas-required
```

---

# 12. Verify Installed Packages

## System Packages

```bash
dpkg -l | grep hailo
```

## Python Packages

```bash
pip list | grep -i hailo
```

Expected packages:

```text
hailort
hailo-tappas-core-python-binding
```

---

# 13. Verify Hailo Device Node

```bash
ls /dev/hailo*
```

Expected:

```text
/dev/hailo0
```

---

# 14. Verify PCIe Detection

```bash
lspci | grep Hailo
```

Expected:

```text
Hailo Technologies Ltd.
```

---

# 15. Install Official Raspberry Pi Examples (Recommended)

```bash
cd ~

git clone https://github.com/hailo-ai/hailo-rpi5-examples.git

cd hailo-rpi5-examples

./install.sh
```

---

# 16. Run YOLO Detection

## Basic Detection

```bash
python basic_pipelines/detection.py
```

---

# 17. Raspberry Pi Camera Detection

```bash
rpicam-hello --post-process-file /usr/share/rpi-camera-assets/hailo_yolov8_inference.json
```

---

# 18. USB Camera OpenCV Test

```python
import cv2

cap = cv2.VideoCapture(0)

while True:
    ret, frame = cap.read()

    if not ret:
        break

    cv2.imshow("USB Cam", frame)

    if cv2.waitKey(1) == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()
```

---

# 19. Useful Commands

## Check Hailo Version

```bash
hailortcli --version
```

## Check Device Information

```bash
hailortcli fw-control identify
```

## Check Installed Hailo Packages

```bash
dpkg -l | grep hailo
```

## Check Python Bindings

```bash
pip list | grep -i hailo
```

---

# 20. Recommended Versions for Trixie

| Component       | Recommended Version |
| --------------- | ------------------- |
| HailoRT         | 4.23.x              |
| TAPPAS          | 5.1.x               |
| Python Bindings | Matching Version    |
| hailo-apps      | Latest              |

---

# 21. Notes

* Always run `./install.sh` without sudo.
* Use virtual environments for Python bindings.
* Raspberry Pi OS Trixie is more compatible with newer Hailo stacks than Bookworm.
* PCIe Gen3 improves inference performance.
* `hailo-rpi5-examples` is recommended for stable Raspberry Pi 5 inference examples.

---

# 22. Troubleshooting

## Missing Python Binding

```bash
pip install <wheel_file>.whl
```

## Broken Dependencies

```bash
sudo apt --fix-broken install -y
```

## Configure Unfinished Packages

```bash
sudo dpkg --configure -a
```

## Verify TAPPAS

```bash
dpkg -l | grep tappas
```

---

# 23. Final Verification

Run:

```bash
hailortcli fw-control identify
```

Expected:

```text
Device Architecture: HAILO8L
```

Then test detection:

```bash
python basic_pipelines/detection.py
```

### Download model
```
curl -L "https://hailo-model-zoo.s3.eu-west-2.amazonaws.com/ModelZoo/Compiled/v2.17.0/hailo8l/yolov8s.hef" \
-o ~/Documents/Python/raspi-hailo-apps/models/yolov8s_h8l.hef
```