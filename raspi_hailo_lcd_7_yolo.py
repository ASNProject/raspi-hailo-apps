#!/usr/bin/env python3
"""
=====================================
Raspberry Pi Soil Monitoring System
v4.2 - GPS + Camera + ESP32 + AS7265x
3 Column Layout + Control Buttons
=====================================

Features:
- 3 Column Layout (Soil/GPS/Battery | AS7265x | Camera)
- ESP32 UART Data Reception (INCLUDING AS7265x data)
- ArduCam IMX519 Live Stream
- AS7265x Spectral Data from ESP32 (not direct I2C)
- Push Buttons to send commands to ESP32
- Optimized for 7" LCD Display (800x480)
"""

import sys
import serial
import re
import time
import numpy as np
from datetime import datetime
from threading import Thread, Lock
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk
import cv2
import numpy as np

from hailo_platform import (
    HEF,
    VDevice,
    HailoStreamInterface,
    InferVStreams,
    ConfigureParams,
    InputVStreamParams,
    OutputVStreamParams,
    FormatType
)
import os
import signal
signal.signal = lambda *args, **kwargs: None

import hailo
import gi

gi.require_version('Gst', '1.0')

from gi.repository import Gst

from hailo_apps.python.core.gstreamer.gstreamer_app import (
    app_callback_class
)

from hailo_apps.python.pipeline_apps.detection_simple.detection_simple_pipeline import (
    GStreamerDetectionSimpleApp
)

# ==================== Import Libraries ====================
#try:
    #from picamera2 import Picamera2
   # from libcamera import controls
   # PICAMERA2_AVAILABLE = True
#except ImportError:
#    print("[WARNING] picamera2 not installed. Camera will not work.")
#    PICAMERA2_AVAILABLE = False

# ==================== BATTERY CALIBRATION SETTINGS ====================
ADC_MAX = 4095.0
ADC_VREF = 3.3
VOLTAGE_DIVIDER_R1 = 30.0
VOLTAGE_DIVIDER_R2 = 7.5
VOLTAGE_MULTIPLIER = (VOLTAGE_DIVIDER_R1 + VOLTAGE_DIVIDER_R2) / VOLTAGE_DIVIDER_R2
BATTERY_MIN_VOLTAGE = 3.3
BATTERY_MAX_VOLTAGE = 4.0
VOLTAGE_OFFSET = 0.9

def adc_to_voltage(adc_raw):
    voltage = (adc_raw / ADC_MAX) * ADC_VREF
    voltage = voltage * VOLTAGE_MULTIPLIER
    voltage = voltage + VOLTAGE_OFFSET
    return voltage

def voltage_to_percentage(voltage):
    percentage = ((voltage - BATTERY_MIN_VOLTAGE) /
                  (BATTERY_MAX_VOLTAGE - BATTERY_MIN_VOLTAGE)) * 100.0
    return max(0, min(100, percentage))

# ==================== ESP32 Communication Handler ====================
class ESP32Handler:
    def __init__(self, port='/dev/ttyAMA0', baudrate=115200):
        self.port = port
        self.baudrate = baudrate
        self.serial = None
        self.running = False
        self.lock = Lock()
        self.data = {
            'soil': {}, 'water': {}, 'gps': {}, 'voltage': {}, 'spectral': {}, 'meta': {},
            'count': 0, 'spectral_count': 0, 'last_time': None
        }

    def connect(self):
        try:
            self.serial = serial.Serial(self.port, self.baudrate, timeout=1)
            time.sleep(2)
            self.running = True
            Thread(target=self.read_loop, daemon=True).start()
            print(f"[OK] Connected to ESP32 on {self.port}")
            return True
        except Exception as e:
            print(f"[ERROR] Serial connection failed: {e}")
            return False

    def disconnect(self):
        self.running = False
        if self.serial and self.serial.is_open:
            self.serial.close()

    def send_command(self, cmd: str):
        """Send command string to ESP32."""
        try:
            if self.serial and self.serial.is_open:
                self.serial.write(cmd.encode('utf-8'))
                print(f"[CMD SENT] {cmd.strip()}")
            else:
                print("[ERROR] Serial not connected")
        except Exception as e:
            print(f"[ERROR] Failed to send command: {e}")

    def read_loop(self):
        buffer = ""
        while self.running:
            try:
                if self.serial.in_waiting > 0:
                    buffer += self.serial.read(self.serial.in_waiting).decode('utf-8', errors='ignore')
                    while '<END>' in buffer:
                        packet, buffer = buffer.split('<END>', 1)
                        packet = packet.strip()
                        if packet.startswith('<PKT>'):
                            self.parse_packet(packet)
                time.sleep(0.01)
            except Exception as e:
                print(f"[ERROR] Read loop: {e}")
                time.sleep(1)

    def parse_packet(self, packet):
        if not packet.startswith('<PKT>'):
            return
        
        # Parse WATER SENSOR
        m = re.search(r'WATER\[(.*?)\]', packet)

        if m and m.group(1) != 'INVALID':

            water_data = m.group(1)

            for param in water_data.split('|'):

                if ':' in param:

                    k, v = param.split(':', 1)

                    try:

                        if k == 'PHA':
                            water['pha'] = float(v)

                    except ValueError:
                        pass

        soil, water, gps, voltage, spectral, meta = {}, {}, {}, {}, {}, {}
        try:
            m = re.search(r'SEQ:(\d+)', packet)
            if m: meta['seq'] = int(m.group(1))

            m = re.search(r'TIME:(\d+)', packet)
            if m: meta['uptime'] = int(m.group(1))

            # Parse SOIL data
            m = re.search(r'SOIL\[(.*?)\]', packet)
            if m and m.group(1) != 'INVALID':
                soil_data = m.group(1)
                for param in soil_data.split('|'):
                    if ':' in param:
                        k, v = param.split(':', 1)
                        mapping = {
                            'HUM': 'humidity', 'TEMP': 'temperature', 'COND': 'conductivity',
                            'PH': 'ph', 'N': 'nitrogen', 'P': 'phosphorus', 'K': 'potassium'
                        }
                        key = mapping.get(k, k.lower())
                        try:
                            val = float(v)
                            if val != -999.0 and val != -999:
                                soil[key] = val
                        except ValueError:
                            pass

            # Parse GPS data
            m = re.search(r'GPS\[(.*?)\]', packet)
            if m and m.group(1) != 'INVALID':
                gps_data = m.group(1)
                for param in gps_data.split('|'):
                    if ':' in param:
                        k, v = param.split(':', 1)
                        try:
                            if k == 'LAT': gps['latitude'] = float(v)
                            elif k == 'LON': gps['longitude'] = float(v)
                            elif k == 'ALT': gps['altitude'] = float(v)
                            elif k == 'SAT': gps['satellites'] = int(v)
                        except ValueError:
                            pass

            # Parse ADC/Voltage data
            m = re.search(r'ADC\[(\d+)\]', packet)
            if m:
                try:
                    adc_raw = int(m.group(1))
                    voltage['adc_raw'] = adc_raw
                    voltage['voltage'] = adc_to_voltage(adc_raw)
                    voltage['percentage'] = voltage_to_percentage(voltage['voltage'])
                except ValueError:
                    pass

            # Parse SPECTRAL data (SPC)
            m = re.search(r'SPC\[(.*?)\]', packet)
            if m and m.group(1) != 'INVALID':
                spectral_data = m.group(1)
                spectral_values = []
                spectral_dict = {}

                for param in spectral_data.split('|'):
                    if ':' in param:
                        k, v = param.split(':', 1)
                        try:
                            val = float(v)
                            spectral_dict[k] = val
                        except ValueError:
                            pass

                channel_mapping = {
                    'A': '410nm', 'B': '435nm', 'C': '460nm', 'D': '485nm', 'E': '510nm', 'F': '535nm',
                    'G': '560nm', 'H': '585nm', 'R': '610nm', 'I': '645nm', 'S': '680nm', 'J': '705nm',
                    'T': '730nm', 'U': '760nm', 'V': '810nm', 'W': '860nm', 'K': '900nm', 'L': '940nm'
                }

                for channel in ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'R', 'I', 'S', 'J', 'T', 'U', 'V', 'W', 'K', 'L']:
                    spectral_values.append(spectral_dict.get(channel, 0))

                spectral['data'] = spectral_values
                spectral['valid'] = True
                print(f"[SPECTRAL] Received {len(spectral_values)} channels")

            with self.lock:
                if soil: self.data['soil'] = soil
                if water: self.data['water'] = water
                if gps: self.data['gps'] = gps
                if voltage: self.data['voltage'] = voltage
                if spectral:
                    self.data['spectral'] = spectral
                    self.data['spectral_count'] += 1
                if meta: self.data['meta'] = meta
                self.data['count'] += 1
                self.data['last_time'] = datetime.now()
        except Exception as e:
            print(f"[PARSE ERROR] {e}")

    def get_data(self):
        with self.lock:
            return {
                'soil': self.data['soil'].copy(),
                'water': self.data['water'].copy(),
                'gps': self.data['gps'].copy(),
                'voltage': self.data['voltage'].copy(),
                'spectral': self.data['spectral'].copy(),
                'meta': self.data['meta'].copy(),
                'count': self.data['count'],
                'spectral_count': self.data['spectral_count'],
                'last_time': self.data['last_time']
            }

# ==================== CAMERA HANDLER ====================

class UserData():

    def __init__(self):

        super().__init__()

        self.latest_frame = None

        self.lock = Lock()


def app_callback(element, buffer, user_data):

    if buffer is None:
        return Gst.PadProbeReturn.OK

    try:

        # ================= DETECTION =================

        roi = hailo.get_roi_from_buffer(buffer)

        detections = roi.get_objects_typed(
            hailo.HAILO_DETECTION
        )

        print("====================================")
        print(f"Frame Count : {user_data.get_count()}")
        print(f"Detections  : {len(detections)}")

        for detection in detections:

            label = detection.get_label()

            confidence = detection.get_confidence()

            print(
                f"Label: {label} | "
                f"Confidence: {confidence:.2f}"
            )

        # ================= FRAME EXTRACTION =================

        success, map_info = buffer.map(
            Gst.MapFlags.READ
        )

        if not success:
            return Gst.PadProbeReturn.OK

        caps = element.get_static_pad(
            "sink"
        ).get_current_caps()

        structure = caps.get_structure(0)

        width = structure.get_value("width")

        height = structure.get_value("height")

        frame = np.ndarray(
            (
                height,
                width,
                3
            ),
            dtype=np.uint8,
            buffer=map_info.data
        )

        frame = frame.copy()

        with user_data.lock:

            user_data.latest_frame = frame

        buffer.unmap(map_info)

    except Exception as e:

        print(f"[ERROR] Callback: {e}")

    return Gst.PadProbeReturn.OK


class CameraHandler:

    def __init__(self):

        self.user_data = UserData()

        self.is_running = False

        self.pipeline = None

    def start_camera(self):

        try:

            print("[INFO] Starting Custom Hailo Pipeline...")

            Gst.init(None)

            pipeline_str = f"""
            v4l2src device=/dev/video0 !
            video/x-raw,width=640,height=480,framerate=30/1 !
            videoconvert !
            videoscale !
            video/x-raw,format=RGB,width=640,height=640 !
            hailonet hef-path=/home/pi/Unduhan/models/yolov8s_h8l.hef force-writable=true !
            hailofilter so-path=/usr/lib/aarch64-linux-gnu/hailo/tappas/post_processes/libyolo_hailortpp_post.so !
            videoconvert !
            appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false
            """

            self.pipeline = Gst.parse_launch(
                pipeline_str
            )

            appsink = self.pipeline.get_by_name(
                "sink"
            )

            appsink.connect(
                "new-sample",
                self.on_new_sample
            )

            self.pipeline.set_state(
                Gst.State.PLAYING
            )

            self.is_running = True

            print("[SUCCESS] Hailo Pipeline Started")

            return True

        except Exception as e:

            print(f"[ERROR] Camera Init: {e}")

            return False

    def on_new_sample(self, sink):

        sample = sink.emit("pull-sample")

        if sample is None:
            return Gst.FlowReturn.ERROR

        buffer = sample.get_buffer()

        caps = sample.get_caps()

        structure = caps.get_structure(0)

        width = structure.get_value("width")

        height = structure.get_value("height")

        success, map_info = buffer.map(
            Gst.MapFlags.READ
        )

        if not success:
            return Gst.FlowReturn.ERROR

        try:

            frame = np.ndarray(
                (
                    height,
                    width,
                    3
                ),
                dtype=np.uint8,
                buffer=map_info.data
            )

            frame = frame.copy()

            # ===============================
            # HAILO DETECTION
            # ===============================

            try:

                roi = hailo.get_roi_from_buffer(
                    buffer
                )

                detections = roi.get_objects_typed(
                    hailo.HAILO_DETECTION
                )

                for detection in detections:

                    label = detection.get_label()

                    confidence = detection.get_confidence()

                    bbox = detection.get_bbox()

                    x1 = int(bbox.xmin() * width)
                    y1 = int(bbox.ymin() * height)
                    x2 = int(bbox.xmax() * width)
                    y2 = int(bbox.ymax() * height)

                    cv2.rectangle(
                        frame,
                        (x1, y1),
                        (x2, y2),
                        (0,255,0),
                        2
                    )

                    cv2.putText(
                        frame,
                        f"{label} {confidence:.2f}",
                        (x1, y1 - 10),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.5,
                        (0,255,0),
                        2
                    )

            except Exception as e:

                print(f"[DETECTION ERROR] {e}")

            with self.user_data.lock:

                self.user_data.latest_frame = frame

        finally:

            buffer.unmap(map_info)

        return Gst.FlowReturn.OK

    def get_frame(self):

        with self.user_data.lock:

            if self.user_data.latest_frame is not None:

                return (
                    True,
                    self.user_data.latest_frame.copy()
                )

        return False, None

    def stop_camera(self):

        self.is_running = False

        if self.pipeline:

            self.pipeline.set_state(
                Gst.State.NULL
            )

    def isOpened(self):

        return self.is_running
# ==================== GUI ====================
class SoilMonitorGUI:
    def __init__(self, root, port):
        self.root = root
        self.root.title("Soil Monitor v4.2 - ESP32 Spectral + Buttons")
        self.root.geometry("1024x600")
        self.root.configure(bg='#1e1e1e')
        self.root.bind('<Escape>', lambda e: self.on_closing())

        self.esp32 = ESP32Handler(port=port)
        self.camera_handler = CameraHandler()

        self.channel_names = [
            "410nm", "435nm", "460nm", "485nm", "510nm", "535nm",
            "560nm", "585nm", "610nm", "645nm", "680nm", "705nm",
            "730nm", "760nm", "810nm", "860nm", "900nm", "940nm"
        ]

        self.setup_gui()
        self.connect_esp32()

        if self.camera_handler.start_camera():
            self.camera_status_label.config(text="✓ Active", foreground="green")
        else:
            self.camera_status_label.config(text="✗ Failed", foreground="red")

        self.frame_count = 0
        self.fps_start_time = time.time()
        self.update_gui()

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    # ---------------- GUI SETUP ----------------
    def setup_gui(self):
        main = tk.Frame(self.root, bg='#1e1e1e')
        main.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # LEFT COLUMN (Sensor + Buttons)
        left_frame = tk.Frame(main, bg='#2d2d2d', width=260)
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, padx=2, pady=2)
        left_frame.pack_propagate(False)

        tk.Label(left_frame, text="SENSOR DATA", font=("Arial", 10, "bold"),
                 bg='#2d2d2d', fg='#00ff00').pack(pady=2)

        # Status Row
        status = tk.Frame(left_frame, bg='#2d2d2d')
        status.pack(fill=tk.X, pady=2)
        self.status_lbl = tk.Label(status, text="ESP32: Init", font=("Arial", 7),
                                   bg='#2d2d2d', fg='yellow')
        self.status_lbl.pack(side=tk.LEFT, padx=5)
        self.pkt_lbl = tk.Label(status, text="PKT: 0", font=("Arial", 7),
                                bg='#2d2d2d', fg='white')
        self.pkt_lbl.pack(side=tk.RIGHT, padx=5)

        # Soil Frame
        soil_frame = tk.LabelFrame(left_frame, text=" Soil ", font=("Arial", 8, "bold"),
                                   bg='#2d2d2d', fg='#00ff00', bd=1)
        soil_frame.pack(fill=tk.X, padx=3, pady=2)
        self.soil_labels = {}
        soil_params = [
            ("Hum", "%", 'humidity'), ("Temp", "°C", 'temperature'),
            ("Cond", "µS/cm", 'conductivity'), ("pH", "", 'ph'),
            ("N", "mg/kg", 'nitrogen'), ("P", "mg/kg", 'phosphorus'),
            ("K", "mg/kg", 'potassium')
        ]
        for name, unit, key in soil_params:
            row = tk.Frame(soil_frame, bg='#2d2d2d')
            row.pack(fill=tk.X, padx=3, pady=0)
            tk.Label(row, text=f"{name}:", font=("Arial", 7), bg='#2d2d2d',
                     fg='#aaa', width=6, anchor='w').pack(side=tk.LEFT)
            val_lbl = tk.Label(row, text=f"-- {unit}", font=("Arial", 7, "bold"),
                               bg='#2d2d2d', fg='#0f0', width=15, anchor='w')
            val_lbl.pack(side=tk.LEFT)
            self.soil_labels[key] = (val_lbl, unit)

        # GPS
        gps_frame = tk.LabelFrame(left_frame, text=" GPS ", font=("Arial", 8, "bold"),
                                  bg='#2d2d2d', fg='#0ff', bd=1)
        gps_frame.pack(fill=tk.X, padx=3, pady=2)
        self.gps_labels = {}
        gps_params = [
            ("Lat", "°", 'latitude'), ("Lon", "°", 'longitude'),
            ("Alt", "m", 'altitude'), ("Sat", "", 'satellites')
        ]
        for name, unit, key in gps_params:
            row = tk.Frame(gps_frame, bg='#2d2d2d')
            row.pack(fill=tk.X, padx=3, pady=0)
            tk.Label(row, text=f"{name}:", font=("Arial", 7), bg='#2d2d2d',
                     fg='#aaa', width=6, anchor='w').pack(side=tk.LEFT)
            val_lbl = tk.Label(row, text=f"-- {unit}", font=("Arial", 7, "bold"),
                               bg='#2d2d2d', fg='#0ff', width=15, anchor='w')
            val_lbl.pack(side=tk.LEFT)
            self.gps_labels[key] = (val_lbl, unit)
        
        #WATER
        water_frame = tk.LabelFrame(
            left_frame,
            text="Water ",
            font=("Arial", 8, "bold"),
            bg='#2d2d2d',
            fg='#00ffff',
            bd=1
            )
        water_frame.pack(fill=tk.X, padx=3, pady=2)
        
        self.water_labels = {}
        
        water_params = [
            ("pHa", "", 'pha')    
        ]
        
        for name, unit, key in water_params:
            
            row = tk.Frame(
                water_frame,
                bg='#2d2d2d'
                )
            row.pack(fill=tk.X, padx=3, pady=0)
            
            tk.Label(
                row,
                text=f"{name}:",
                font=("Arial", 7),
                bg='#2d2d2d',
                fg='#aaa',
                width=6,
                anchor='w'
            ).pack(side=tk.LEFT)

            val_lbl = tk.Label(
                row,
                text=f"-- {unit}",
                font=("Arial", 7, "bold"),
                bg='#2d2d2d',
                fg='#0ff',
                width=15,
                anchor='w'
            )

            val_lbl.pack(side=tk.LEFT)

            self.water_labels[key] = (
                val_lbl,
                unit
            )

        # Battery
        batt_frame = tk.LabelFrame(left_frame, text=" Battery ", font=("Arial", 8, "bold"),
                                   bg='#2d2d2d', fg='#ff0', bd=1)
        batt_frame.pack(fill=tk.X, padx=3, pady=2)
        row = tk.Frame(batt_frame, bg='#2d2d2d')
        row.pack(fill=tk.X, padx=3)
        tk.Label(row, text="Volt:", font=("Arial", 7), bg='#2d2d2d', fg='#aaa').pack(side=tk.LEFT)
        self.voltage_lbl = tk.Label(row, text="-- V", font=("Arial", 7, "bold"),
                                    bg='#2d2d2d', fg='#ff0')
        self.voltage_lbl.pack(side=tk.LEFT, padx=5)
        self.battery_canvas = tk.Canvas(batt_frame, width=240, height=18,
                                        bg='#2d2d2d', highlightthickness=0)
        self.battery_canvas.pack(padx=3, pady=2)
        self.percentage_lbl = tk.Label(batt_frame, text="-- %", font=("Arial", 8, "bold"),
                                       bg='#2d2d2d', fg='#ff0')
        self.percentage_lbl.pack(pady=1)


        # CONTROL BUTTONS
        control_frame = tk.LabelFrame(left_frame, text=" Controls ", font=("Arial", 8, "bold"),
                                      bg='#2d2d2d', fg='#ffa500', bd=1)
        control_frame.pack(fill=tk.X, padx=3, pady=4)

        btns = [
            ("RESET", "<RESET>", "#ff4040"),
            ("LED ON", "<LEDON>", "#00ff00"),
            ("LED OFF", "<LEDOFF>", "#ff8000"),
            ("IR ON", "<IRON>", "#00ffff"),
            ("IR OFF", "<IROFF>", "#ff00ff"),
            ("SET", "<SET>", "#ffaa00"),
            ("CAL", "<CAL>", "#ffffff")
        ]
        for name, cmd, color in btns:
            b = tk.Button(control_frame, text=name, bg=color, fg="black",
                          font=("Arial", 8, "bold"),
                          command=lambda c=cmd: self.send_serial_command(c))
            b.pack(fill=tk.X, padx=5, pady=2)

        # MIDDLE & RIGHT columns tetap sama seperti sebelumnya ↓↓↓
        # ================= MIDDLE COLUMN =================

        mid_frame = tk.Frame(
            main,
            bg='#2d2d2d',
            width=240
        )

        mid_frame.pack(
            side=tk.LEFT,
            fill=tk.BOTH,
            padx=2,
            pady=2
        )

        mid_frame.pack_propagate(False)

        # ============================================
        # AS7265x TITLE
        # ============================================

        tk.Label(
            mid_frame,
            text="AS7265x (ESP32)",
            font=("Arial", 10, "bold"),
            bg='#2d2d2d',
            fg='#f0f'
        ).pack(pady=2)

        # ============================================
        # SOURCE STATUS
        # ============================================

        status_row = tk.Frame(
            mid_frame,
            bg='#2d2d2d'
        )

        status_row.pack(
            fill=tk.X,
            pady=2
        )

        tk.Label(
            status_row,
            text="Source:",
            font=("Arial", 7),
            bg='#2d2d2d',
            fg='#aaa'
        ).pack(
            side=tk.LEFT,
            padx=5
        )

        self.spectral_status_label = tk.Label(
            status_row,
            text="ESP32 Serial",
            font=("Arial", 7),
            bg='#2d2d2d',
            fg='#0f0'
        )

        self.spectral_status_label.pack(
            side=tk.LEFT
        )

        # ============================================
        # PACKET COUNT
        # ============================================

        self.spectral_count_label = tk.Label(
            mid_frame,
            text="Packets: 0",
            font=("Arial", 7),
            bg='#2d2d2d',
            fg='#0f0'
        )

        self.spectral_count_label.pack(
            pady=1
        )

        # ============================================
        # SPECTRAL SCROLL AREA
        # ============================================

        canvas_frame = tk.Frame(
            mid_frame,
            bg='#2d2d2d'
        )

        canvas_frame.pack(
            fill=tk.BOTH,
            expand=True,
            padx=3,
            pady=2
        )

        spectral_canvas = tk.Canvas(
            canvas_frame,
            bg='#2d2d2d',
            highlightthickness=0
        )

        scrollbar = ttk.Scrollbar(
            canvas_frame,
            orient="vertical",
            command=spectral_canvas.yview
        )

        spectral_scrollable = tk.Frame(
            spectral_canvas,
            bg='#2d2d2d'
        )

        spectral_scrollable.bind(
            "<Configure>",
            lambda e: spectral_canvas.configure(
                scrollregion=spectral_canvas.bbox("all")
            )
        )

        spectral_canvas.create_window(
            (0, 0),
            window=spectral_scrollable,
            anchor="nw"
        )

        spectral_canvas.configure(
            yscrollcommand=scrollbar.set
        )

        spectral_canvas.pack(
            side="left",
            fill="both",
            expand=True
        )

        scrollbar.pack(
            side="right",
            fill="y"
        )

        # ============================================
        # SPECTRAL CHANNELS
        # ============================================

        self.spectral_labels = []

        for i, name in enumerate(self.channel_names):

            row = tk.Frame(
                spectral_scrollable,
                bg='#2d2d2d'
            )

            row.pack(
                fill=tk.X,
                padx=3,
                pady=1
            )

            tk.Label(
                row,
                text=f"{name}:",
                font=("Arial", 7),
                bg='#2d2d2d',
                fg='#aaa',
                width=8,
                anchor='w'
            ).pack(side=tk.LEFT)

            val_lbl = tk.Label(
                row,
                text="----",
                font=("Arial", 7, "bold"),
                bg='#2d2d2d',
                fg='#f0f',
                width=10,
                anchor='w'
            )

            val_lbl.pack(side=tk.LEFT)

            self.spectral_labels.append(val_lbl)

        # ============================================
        # STATUS
        # ============================================

        status_frame = tk.LabelFrame(
            mid_frame,
            text=" Status ",
            font=("Arial", 8, "bold"),
            bg='#2d2d2d',
            fg='#00ff00',
            bd=1
        )

        status_frame.pack(
            fill=tk.X,
            padx=3,
            pady=2
        )

        self.system_status_label = tk.Label(
            status_frame,
            text="RUNNING",
            font=("Arial", 8, "bold"),
            bg='#2d2d2d',
            fg='#00ff00'
        )

        self.system_status_label.pack(
            pady=3
        )

        right_frame = tk.Frame(main, bg='#2d2d2d')
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=2, pady=2)
        tk.Label(right_frame, text="CAMERA LIVE", font=("Arial", 10, "bold"),
                 bg='#2d2d2d', fg='white').pack(pady=2)
        self.camera_label = tk.Label(right_frame, bg='black')
        self.camera_label.pack(expand=True, fill=tk.BOTH, padx=2, pady=2)
        info = tk.Frame(right_frame, bg='#2d2d2d')
        info.pack(fill=tk.X, pady=2)
        self.fps_label = tk.Label(info, text="FPS: --", font=("Arial", 7),
                                  bg='#2d2d2d', fg='#0f0')
        self.fps_label.pack(side=tk.LEFT, padx=5)
        self.camera_status_label = tk.Label(info, text="Init...", font=("Arial", 7),
                                            bg='#2d2d2d', fg='yellow')
        self.camera_status_label.pack(side=tk.RIGHT, padx=5)

    # ---------------- SUPPORT FUNCTIONS ----------------
    def send_serial_command(self, cmd):
        self.esp32.send_command(cmd + "\n")

    def connect_esp32(self):
        self.status_lbl.config(text="Connecting...", fg='yellow')
        self.root.update()
        self.esp32.disconnect()
        time.sleep(0.5)
        if self.esp32.connect():
            self.status_lbl.config(text="✓ Connected", fg='#0f0')
        else:
            self.status_lbl.config(text="✗ Failed", fg='red')

    def draw_battery_bar(self, percentage):
        c = self.battery_canvas
        c.delete("all")
        c.create_rectangle(5, 3, 230, 15, outline='#666', width=2)
        c.create_rectangle(230, 5, 238, 13, fill='#666', outline='')
        color = '#0f0' if percentage >= 70 else '#fa0' if percentage >= 30 else '#f00'
        fill_width = int((percentage / 100) * 220)
        if fill_width > 0:
            c.create_rectangle(7, 5, 7 + fill_width, 13, fill=color, outline='')

    # ---------------- GUI UPDATE LOOP ----------------
    def update_gui(self):
        d = self.esp32.get_data()
        for key, (lbl, unit) in self.soil_labels.items():
            if key in d['soil']:
                val = d['soil'][key]
                lbl.config(text=f"{val:.1f} {unit}")
            else:
                lbl.config(text=f"-- {unit}")
                
        for key, (lbl, unit) in self.water_labels.items():

            if key in d['water']:

                val = d['water'][key]

                lbl.config(
                    text=f"{val:.2f} {unit}"
                )

            else:

                lbl.config(
                    text=f"-- {unit}"
                )

        for key, (lbl, unit) in self.gps_labels.items():
            if key in d['gps']:
                val = d['gps'][key]
                if key == 'satellites':
                    lbl.config(text=f"{int(val)} {unit}")
                elif key in ['latitude', 'longitude']:
                    lbl.config(text=f"{val:.6f} {unit}")
                else:
                    lbl.config(text=f"{val:.1f} {unit}")
            else:
                lbl.config(text=f"-- {unit}")

        if d['voltage']:
            voltage = d['voltage'].get('voltage', 0)
            perc = d['voltage'].get('percentage', 0)
            self.voltage_lbl.config(text=f"{voltage:.2f} V")
            self.percentage_lbl.config(text=f"{perc:.0f} %")
            self.draw_battery_bar(perc)
        else:
            self.draw_battery_bar(0)

        self.pkt_lbl.config(text=f"PKT: {d['count']}")
        if d['spectral'] and d['spectral'].get('valid', False):
            vals = d['spectral'].get('data', [])
            if vals:
                for i, v in enumerate(vals):
                    self.spectral_labels[i].config(text=f"{v:.2f}")
                self.spectral_count_label.config(text=f"Packets: {d['spectral_count']}")
        else:
            for lbl in self.spectral_labels:
                lbl.config(text="----")

        # CAMERA
        if self.camera_handler.isOpened():
            ret, frame = self.camera_handler.get_frame()
            if ret:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = Image.fromarray(frame.astype(np.uint8))
                img = img.resize((450, 360), Image.LANCZOS)
                imgtk = ImageTk.PhotoImage(img)
                self.camera_label.imgtk = imgtk
                self.camera_label.config(image=imgtk)
                self.frame_count += 1
                elapsed = time.time() - self.fps_start_time
                if elapsed >= 1.0:
                    fps = self.frame_count / elapsed
                    self.fps_label.config(text=f"FPS: {fps:.1f}")
                    self.frame_count = 0
                    self.fps_start_time = time.time()
        self.root.after(100, self.update_gui)

    def on_closing(self):
        print("\n[INFO] Shutting down...")
        self.esp32.disconnect()
        self.camera_handler.stop_camera()
        time.sleep(0.3)
        self.root.destroy()
        print("[INFO] Goodbye!")

# ==================== MAIN ====================
def main():
    print("=" * 60)
    print("  SOIL MONITORING SYSTEM v4.2 - ESP32 CONTROL BUTTONS")
    print("=" * 60)
    port = '/dev/ttyAMA0'
    print(f"[INFO] UART Port: {port}")
    root = tk.Tk()
    app = SoilMonitorGUI(root, port)
    print("[INFO] GUI started! Press ESC to exit.\n")
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.on_closing()

if __name__ == "__main__":
    main()

