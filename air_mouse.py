"""
Air Mouse: control your computer with hand gestures using a webcam.

Gestures
  Point with index finger              -> move the pointer
  Quick pinch thumb + index            -> left click
  Hold pinch thumb + index, then move  -> click and drag (move windows, tabs, files, resize edges)
  Pinch thumb + middle                 -> right click
  Index + middle together, move hand   -> scroll (moving up = scroll up, moving down = scroll down)
  Open palm, swipe left or right       -> switch between open apps
  Press q in the preview               -> quit

A small status ring and label follow your mouse pointer (Windows), so you can see what the
gesture system is doing without looking at the camera window.

Install:  pip install mediapipe opencv-contrib-python numpy pyautogui
Run:      python air_mouse.py
"""

import math
import os
import sys
import threading
import time
import urllib.request
from collections import deque

import cv2
import mediapipe as mp
import numpy as np
import pyautogui
from mediapipe.tasks import python as mp_tasks
from mediapipe.tasks.python import vision

# ---------------- Settings (tweak these) ----------------
CAMERA_INDEX = 0          # try 1 if you have more than one camera
FRAME_W, FRAME_H = 640, 480
MIN_CONFIDENCE = 0.6
CAMERA_MJPG = True        # ask the webcam for MJPG, which lets most webcams deliver 30 fps; set False if the camera fails to open
MODE_FRAMES = 3           # a gesture must hold this many frames before the mode switches (stops flicker)
SHOW_OVERLAY = os.name == "nt"   # status ring + label that follows the pointer (Windows only)
SHOW_PREVIEW = True       # the camera window; turning it off saves a little CPU
LOW_FPS_WARNING = 15      # the status label shows the fps when tracking drops below this

# Pointer and clicks
ACTIVE_MARGIN = 0.15      # ignore this fraction of each camera edge, so screen edges are easy to reach
# Pointer smoothing uses a One Euro filter: heavy smoothing when your hand is still (no jitter),
# light smoothing when it moves fast (no lag).
POINTER_MIN_CUTOFF = 1.5  # lower = steadier when still, but slower to start moving
POINTER_BETA = 0.005      # higher = snappier during fast moves, but more jitter
PINCH_ON = 0.25           # pinch ratio below this starts a click
PINCH_OFF = 0.38          # ratio must rise above this before the next click (prevents double clicks)
FREEZE_RATIO = 0.45       # freeze the pointer while fingers approach a pinch, so it doesn't jump when clicking
CLICK_COOLDOWN = 0.3      # minimum seconds between clicks

# Hold to drag
HOLD_TIME = 0.4           # hold the thumb + index pinch this long to start a drag instead of a click
DRAG_SPEED = 1.0          # pointer speed while dragging (1.0 = same as normal pointing)
DRAG_LOST_GRACE = 0.3     # seconds the hand can vanish mid-drag before the button is released

# Scrolling
FINGERS_TOGETHER = 0.28   # index-middle tip gap / hand size below this counts as "together"
SCROLL_STEP = 0.015       # vertical hand movement (fraction of frame height) per scroll notch
SCROLL_SPEED = 1          # notches sent per step; raise to scroll faster
SCROLL_UNIT = 120 if os.name == "nt" else 1   # one wheel notch is 120 units on Windows

# App switching
SWIPE_DISTANCE = 0.18     # fraction of frame width the palm must travel...
SWIPE_WINDOW = 0.5        # ...within this many seconds
SWIPE_COOLDOWN = 0.6      # seconds before another swipe can register
SWITCHER_HOLD = 1.0       # seconds after the last swipe before the app switcher closes and opens the app
SWITCH_KEY = "command" if sys.platform == "darwin" else "alt"

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/1/hand_landmarker.task")
MODEL_PATH = "hand_landmarker.task"

pyautogui.PAUSE = 0       # pyautogui waits 0.1 s after every call by default, which makes everything laggy
pyautogui.FAILSAFE = True # slamming the real mouse into a screen corner stops the script
SCREEN_W, SCREEN_H = pyautogui.size()
HAND_CONNECTIONS = [(c.start, c.end) for c in vision.HandLandmarksConnections.HAND_CONNECTIONS]
FINGERS = {"index": (8, 6), "middle": (12, 10), "ring": (16, 14), "pinky": (20, 18)}  # (tip, PIP joint)


# ---------------- Keyboard helpers ----------------
# pyautogui sends keys on Windows without hardware scan codes, and the Alt+Tab switcher
# can ignore those. On Windows we use SendInput with real scan codes instead.
if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _INPUT_KEYBOARD, _KEYEVENTF_KEYUP = 1, 0x0002
    _VK = {"alt": 0x12, "shift": 0x10, "tab": 0x09}

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", wintypes.WPARAM)]

    class _MOUSEINPUT(ctypes.Structure):  # only here so the union has the size Windows expects
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", wintypes.WPARAM)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    def _send_key(name, up):
        vk = _VK[name]
        scan = _user32.MapVirtualKeyW(vk, 0)
        ki = _KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=_KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
        inp = _INPUT(type=_INPUT_KEYBOARD, u=_INPUTUNION(ki=ki))
        if _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)) != 1:
            print(f"SendInput failed for {name} (error {ctypes.get_last_error()})")

    def key_down(name):
        _send_key(name, up=False)

    def key_up(name):
        _send_key(name, up=True)
else:
    def key_down(name):
        pyautogui.keyDown(SWITCH_KEY if name == "alt" else name)

    def key_up(name):
        pyautogui.keyUp(SWITCH_KEY if name == "alt" else name)


def tap(name):
    key_down(name)
    time.sleep(0.03)
    key_up(name)


# ---------------- Mouse helpers for dragging ----------------
# Some Windows apps ignore pyautogui's cursor jumps while a button is held, so on Windows
# drag movement and button presses go through SendInput, like a real mouse.
if os.name == "nt":
    _INPUT_MOUSE = 0
    _MOUSE_MOVE, _MOUSE_ABSOLUTE = 0x0001, 0x8000
    _MOUSE_LEFTDOWN, _MOUSE_LEFTUP = 0x0002, 0x0004

    def _send_mouse(flags, dx=0, dy=0):
        mi = _MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
        inp = _INPUT(type=_INPUT_MOUSE, u=_INPUTUNION(mi=mi))
        _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def mouse_move(x, y):
        # absolute coordinates are 0-65535 across the primary screen
        _send_mouse(_MOUSE_MOVE | _MOUSE_ABSOLUTE,
                    int(x * 65535 / max(SCREEN_W - 1, 1)), int(y * 65535 / max(SCREEN_H - 1, 1)))

    def mouse_down():
        _send_mouse(_MOUSE_LEFTDOWN)

    def mouse_up():
        _send_mouse(_MOUSE_LEFTUP)
else:
    def mouse_move(x, y):
        pyautogui.moveTo(x, y)

    def mouse_down():
        pyautogui.mouseDown()

    def mouse_up():
        pyautogui.mouseUp()


# ---------------- Gesture helpers ----------------
def is_extended(points, tip, pip):
    """A finger is extended when its tip is clearly farther from the wrist than its middle joint."""
    wrist = points[0]
    return np.linalg.norm(points[tip] - wrist) > 1.15 * np.linalg.norm(points[pip] - wrist)


def classify(points, hand_size):
    """Return 'palm', 'scroll' or 'pointer' for the current hand pose."""
    ext = {name: is_extended(points, *joints) for name, joints in FINGERS.items()}
    if all(ext.values()):
        return "palm"
    gap = np.linalg.norm(points[8] - points[12]) / hand_size
    if ext["index"] and ext["middle"] and not ext["ring"] and not ext["pinky"] and gap < FINGERS_TOGETHER:
        return "scroll"
    return "pointer"


class Pinch:
    """Tracks one pinch gesture with hysteresis so a single pinch gives a single click."""

    def __init__(self, on, off):
        self.on, self.off = on, off
        self.active = False

    def update(self, ratio):
        """Returns True only on the frame where the pinch starts."""
        if ratio is None:
            self.active = False
            return False
        if not self.active and ratio < self.on:
            self.active = True
            return True
        if self.active and ratio > self.off:
            self.active = False
        return False


class HoldPinch:
    """Thumb + index pinch that tells a quick click apart from a press-and-hold drag.

    States: idle -> pressed (timing the hold) -> dragging.
    A pinch released before HOLD_TIME is a click. A pinch held longer presses the left
    button down and keeps it down until the fingers open, which is a drag.
    """

    def __init__(self):
        self.state, self.start = "idle", 0.0

    def update(self, ratio, now):
        """Returns 'click', 'drag_start', 'drag_end' or None."""
        if ratio is None:   # hand lost or mode changed
            event = "drag_end" if self.state == "dragging" else None
            self.state = "idle"
            return event
        if self.state == "idle":
            if ratio < PINCH_ON:
                self.state, self.start = "pressed", now
            return None
        if ratio > PINCH_OFF:   # fingers opened
            event = "drag_end" if self.state == "dragging" else "click"
            self.state = "idle"
            return event
        if self.state == "pressed" and now - self.start >= HOLD_TIME:
            self.state = "dragging"
            return "drag_start"
        return None


class Scroller:
    """Turns movement of the two-finger point into scroll notches.

    The movement direction is measured as an angle on a circle (0 = right, 90 = up,
    180 = left, 270 = down). 1-179 degrees has an upward component, so it scrolls up;
    181-359 degrees has a downward component, so it scrolls down. Exactly 0 or 180
    (pure sideways) does nothing. The scroll amount follows the vertical part of the movement.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.prev, self.acc, self.angle = None, 0.0, None

    def update(self, x, y, frame_h):
        if self.prev is None:
            self.prev = (x, y)
            return 0
        dx = x - self.prev[0]
        dy_up = self.prev[1] - y          # image y grows downward, so flip it: positive = moving up
        self.prev = (x, y)
        if math.hypot(dx, dy_up) > 1.0:   # ignore sub-pixel jitter when reporting the angle
            self.angle = math.degrees(math.atan2(dy_up, dx)) % 360
        self.acc += dy_up / frame_h
        notches = int(self.acc / SCROLL_STEP)   # int() truncates toward zero, so it works both ways
        self.acc -= notches * SCROLL_STEP
        return notches


class SwipeDetector:
    """Detects a fast horizontal movement of the whole hand."""

    def __init__(self):
        self.history = deque()
        self.cooldown_until = 0.0

    def reset(self):
        self.history.clear()

    def update(self, now, x, y):
        """x, y are normalized palm-centre coordinates. Returns +1 (right), -1 (left) or 0."""
        self.history.append((now, x, y))
        while self.history and now - self.history[0][0] > SWIPE_WINDOW:
            self.history.popleft()
        if now < self.cooldown_until or len(self.history) < 2:
            return 0
        _, x0, y0 = self.history[0]
        dx, dy = x - x0, y - y0
        if abs(dx) > SWIPE_DISTANCE and abs(dx) > 2 * abs(dy):   # far enough and mostly sideways
            self.history.clear()
            self.cooldown_until = now + SWIPE_COOLDOWN
            return 1 if dx > 0 else -1
        return 0


class AppSwitcher:
    """Holds Alt (Cmd on Mac) open like a real Alt+Tab, so several swipes can walk through apps."""

    def __init__(self):
        self.open = False
        self.last = 0.0

    def swipe(self, direction):
        print(f"Swipe detected: {'right (next app)' if direction > 0 else 'left (previous app)'}")
        if not self.open:
            key_down("alt")
            time.sleep(0.05)   # Windows needs Alt registered before Tab, or the switcher never opens
            self.open = True
        if direction > 0:
            tap("tab")
        else:
            key_down("shift")
            time.sleep(0.02)
            tap("tab")
            key_up("shift")
        self.last = time.time()

    def tick(self):
        if self.open and time.time() - self.last > SWITCHER_HOLD:
            self.close()

    def close(self):
        if self.open:
            key_up("alt")   # releasing Alt opens the selected app
            self.open = False


# ---------------- Setup ----------------
def create_landmarker():
    if not os.path.exists(MODEL_PATH):
        print("Downloading hand landmark model...")
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
    options = vision.HandLandmarkerOptions(
        base_options=mp_tasks.BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=MIN_CONFIDENCE,
        min_hand_presence_confidence=MIN_CONFIDENCE,
        min_tracking_confidence=MIN_CONFIDENCE,
    )
    return vision.HandLandmarker.create_from_options(options)


def open_camera():
    backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY  # DirectShow opens much faster on Windows
    cap = cv2.VideoCapture(CAMERA_INDEX, backend)
    if CAMERA_MJPG:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_H)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # keep at most one old frame waiting
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera {CAMERA_INDEX}. Try CAMERA_INDEX = 1.")
    return cap


def to_screen(nx, ny):
    """Map a normalized point inside the active region to screen pixels."""
    span = 1 - 2 * ACTIVE_MARGIN
    sx = np.clip((nx - ACTIVE_MARGIN) / span, 0, 1) * SCREEN_W
    sy = np.clip((ny - ACTIVE_MARGIN) / span, 0, 1) * SCREEN_H
    return np.array([sx, sy])


class CameraStream:
    """Reads the webcam on a background thread and keeps only the newest frame.

    Without this, OpenCV queues frames while the hand model runs, so the script works on
    frames that are already a few hundred milliseconds old. That queue is the main source of lag.
    """

    def __init__(self):
        self.cap = open_camera()
        self.frame, self.frame_id = None, 0
        self.cond = threading.Condition()
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        while self.running:
            ok, frame = self.cap.read()
            if not ok:
                time.sleep(0.01)
                continue
            with self.cond:
                self.frame, self.frame_id = frame, self.frame_id + 1
                self.cond.notify()

    def read(self, last_id):
        """Wait for a frame newer than last_id. Returns (frame, id), or (None, last_id) on timeout."""
        with self.cond:
            self.cond.wait_for(lambda: self.frame_id != last_id, timeout=1.0)
            if self.frame_id == last_id:
                return None, last_id
            return self.frame, self.frame_id

    def release(self):
        self.running = False
        self.thread.join(timeout=1.0)
        self.cap.release()


class OneEuroFilter:
    """Adaptive low-pass filter (Casiez et al., 2012), widely used for pointer input.

    The cutoff frequency rises with speed: slow movements get heavy smoothing to remove
    jitter, fast movements get light smoothing so the pointer keeps up with your hand.
    """

    def __init__(self, min_cutoff, beta, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.x_prev = self.dx_prev = self.t_prev = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        x = np.asarray(x, dtype=float)
        if self.x_prev is None:
            self.x_prev, self.dx_prev, self.t_prev = x, np.zeros_like(x), t
            return x
        dt = max(t - self.t_prev, 1e-3)
        dx = (x - self.x_prev) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1 - a_d) * self.dx_prev
        cutoff = self.min_cutoff + self.beta * np.linalg.norm(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1 - a) * self.x_prev
        self.x_prev, self.dx_prev, self.t_prev = x_hat, dx_hat, t
        return x_hat


def bgr_to_hex(color):
    b, g, r = color
    return f"#{r:02x}{g:02x}{b:02x}"


class StatusOverlay:
    """A ring around the pointer plus a small label, drawn in an always-on-top window.

    The window is click-through, never takes focus and stays out of Alt+Tab, so it shows
    what the gestures are doing without getting in the way of the apps underneath.
    """

    KEY = "#010203"          # this colour is made fully transparent
    W, H = 300, 90           # overlay window size
    CX, CY = 30, 30          # where the pointer sits inside the overlay window
    R = 16                   # ring radius
    HIDE_AFTER = 1.5         # seconds of "No hand" before the overlay hides itself

    def __init__(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.config(bg=self.KEY)
        self.root.attributes("-transparentcolor", self.KEY)
        self.root.geometry(f"{self.W}x{self.H}+0+0")
        c = self.canvas = tk.Canvas(self.root, width=self.W, height=self.H, bg=self.KEY,
                                    highlightthickness=0, bd=0)
        c.pack()
        cx, cy, r = self.CX, self.CY, self.R
        self.ring = c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#00c800", width=3)
        self.arc = c.create_arc(cx - r - 5, cy - r - 5, cx + r + 5, cy + r + 5, start=90, extent=0,
                                style="arc", outline="#ffc800", width=4)
        self.pill = c.create_rectangle(cx + 20, cy + 14, cx + 120, cy + 40, fill="#1e1e1e", outline="")
        self.bar = c.create_rectangle(cx + 20, cy + 14, cx + 25, cy + 40, fill="#00c800", outline="")
        self.text = c.create_text(cx + 32, cy + 27, anchor="w", text="", fill="white",
                                  font=("Segoe UI", 10, "bold"))
        self.root.update_idletasks()
        self._make_click_through()
        self.last_geom, self.no_hand_since, self.visible = None, None, True

    def _make_click_through(self):
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self.root.winfo_id())
        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT, WS_EX_LAYERED = 0x20, 0x80000
        WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              style | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

    def _set_visible(self, visible):
        if visible != self.visible:
            state = "normal" if visible else "hidden"
            for item in (self.ring, self.arc, self.pill, self.bar, self.text):
                self.canvas.itemconfigure(item, state=state)
            self.visible = visible

    def update(self, x, y, text, color, progress=None, dragging=False, hand=True):
        now = time.time()
        if hand:
            self.no_hand_since = None
            self._set_visible(True)
        else:
            self.no_hand_since = self.no_hand_since or now
            self._set_visible(now - self.no_hand_since < self.HIDE_AFTER)

        if self.visible:
            col = bgr_to_hex(color)
            c = self.canvas
            c.itemconfigure(self.ring, outline=col, width=6 if dragging else 3)
            c.itemconfigure(self.arc, extent=-360 * progress if progress else 0)
            c.itemconfigure(self.bar, fill=col)
            c.itemconfigure(self.text, text=text)
            x1, _, x2, _ = c.bbox(self.text)
            c.coords(self.pill, self.CX + 20, self.CY + 14, x2 + 10, self.CY + 40)

        geom = f"+{int(x) - self.CX}+{int(y) - self.CY}"
        if geom != self.last_geom:
            self.root.geometry(geom)
            self.last_geom = geom
        self.root.update()

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


def draw_preview(frame, points, mode, status, color, fps):
    h, w = frame.shape[:2]
    m = ACTIVE_MARGIN
    cv2.rectangle(frame, (int(m * w), int(m * h)), (int((1 - m) * w), int((1 - m) * h)), (255, 200, 0), 2)
    if points is not None:
        pts = points.astype(int)
        for a, b in HAND_CONNECTIONS:
            cv2.line(frame, tuple(pts[a]), tuple(pts[b]), (255, 255, 255), 2, cv2.LINE_AA)
        for p in pts:
            cv2.circle(frame, tuple(p), 4, (0, 0, 255), -1, cv2.LINE_AA)
        if mode == "scroll":
            mid = tuple(((pts[8] + pts[12]) // 2))
            cv2.circle(frame, mid, 14, color, 3, cv2.LINE_AA)
        elif mode == "palm":
            cv2.circle(frame, tuple(pts[[0, 5, 9, 13, 17]].mean(axis=0).astype(int)), 20, color, 3, cv2.LINE_AA)
        else:
            cv2.circle(frame, tuple(pts[8]), 12, color, 3, cv2.LINE_AA)
    cv2.putText(frame, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(frame, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2, cv2.LINE_AA)
    cv2.putText(frame, f"{fps:.0f} fps | q to quit", (10, h - 12),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)


# ---------------- Main loop ----------------
GREEN, AMBER, RED, MAGENTA = (0, 200, 0), (0, 200, 255), (0, 0, 255), (255, 0, 255)
ORANGE, YELLOW, GREY = (255, 150, 0), (0, 255, 255), (160, 160, 160)


def main():
    camera = CameraStream()
    overlay = None
    if SHOW_OVERLAY:
        try:
            overlay = StatusOverlay()
        except Exception as e:
            print(f"Status overlay disabled: {e}")

    left, right = HoldPinch(), Pinch(PINCH_ON, PINCH_OFF)
    pointer_filter = OneEuroFilter(POINTER_MIN_CUTOFF, POINTER_BETA)
    drag_filter = OneEuroFilter(POINTER_MIN_CUTOFF, POINTER_BETA)
    drag_anchor = drag_base = None   # cursor and pinch positions when the drag began
    hand_lost_since = None
    scroller, swipes, switcher = Scroller(), SwipeDetector(), AppSwitcher()
    mode, candidate, candidate_frames = "pointer", "pointer", 0
    last_click, last_ts, frame_id = 0.0, -1, 0
    flash_text, flash_until = "", 0.0
    prev_time, fps = time.time(), 0.0

    print(f"Screen {SCREEN_W}x{SCREEN_H}. Show one hand to the camera. Press q in the preview to quit.")
    try:
        with create_landmarker() as landmarker:
            while True:
                frame, frame_id = camera.read(frame_id)
                if frame is None:
                    print("Waiting for camera...")
                    continue
                frame = cv2.flip(frame, 1)  # mirror, so moving your hand right moves things right
                h, w = frame.shape[:2]

                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB,
                                    data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                ts = max(int(time.monotonic() * 1000), last_ts + 1)  # VIDEO mode needs increasing timestamps
                last_ts = ts
                result = landmarker.detect_for_video(mp_image, ts)

                now = time.time()
                switcher.tick()
                points, status, color = None, "No hand", GREY
                label, progress = "No hand", None   # what the pointer overlay shows

                if result.hand_landmarks:
                    lm = result.hand_landmarks[0]
                    points = np.array([[p.x * w, p.y * h] for p in lm])
                    hand_size = max(np.linalg.norm(points[0] - points[9]), 1.0)  # wrist to middle knuckle
                    hand_lost_since = None

                    # Debounced mode switching
                    pose = classify(points, hand_size)
                    if pose == candidate:
                        candidate_frames += 1
                    else:
                        candidate, candidate_frames = pose, 1
                    dragging = left.state == "dragging"
                    # The mode is locked while dragging, so a pinched hand can't flip into scroll or palm
                    if not dragging and candidate != mode and candidate_frames >= MODE_FRAMES:
                        mode = candidate
                        scroller.reset()
                        pointer_filter.reset()
                        left.update(None, now)
                        right.update(None)

                    # Swipes are checked on every open-palm frame, not only after the mode settles,
                    # because a fast swipe is over in a few frames and often blurs the fingers.
                    if pose == "palm" and not dragging:
                        centre = points[[0, 5, 9, 13, 17]].mean(axis=0)
                        direction = swipes.update(now, centre[0] / w, centre[1] / h)
                        if direction:
                            switcher.swipe(direction)
                            flash_text = "NEXT APP >>" if direction > 0 else "<< PREVIOUS APP"
                            flash_until = now + 0.5

                    if mode == "pointer":
                        left_ratio = np.linalg.norm(points[4] - points[8]) / hand_size
                        right_ratio = np.linalg.norm(points[4] - points[12]) / hand_size
                        pinch_point = (points[4] + points[8]) / 2   # stays steady while pinched

                        if left.state == "dragging":
                            # Move relative to where the drag began, so the cursor doesn't jump
                            span_px = np.array([w, h]) * (1 - 2 * ACTIVE_MARGIN)
                            scale = np.array([SCREEN_W, SCREEN_H]) / span_px * DRAG_SPEED
                            target = drag_anchor + (pinch_point - drag_base) * scale
                            pos = drag_filter(target, now)
                            mouse_move(int(np.clip(pos[0], 1, SCREEN_W - 2)), int(np.clip(pos[1], 1, SCREEN_H - 2)))
                            status, color, label = "DRAGGING (open fingers to drop)", RED, "Dragging"
                        elif min(left_ratio, right_ratio) > FREEZE_RATIO:
                            pos = pointer_filter(to_screen(lm[8].x, lm[8].y), now)
                            # stay off the exact corners so the failsafe isn't tripped
                            mouse_move(int(np.clip(pos[0], 1, SCREEN_W - 2)), int(np.clip(pos[1], 1, SCREEN_H - 2)))
                            status, color, label = "Moving", GREEN, "Pointer"
                        elif left.state == "pressed":
                            progress = min((now - left.start) / HOLD_TIME, 1.0)
                            status, color = f"Hold to drag {int(progress * 100)}%", AMBER
                            label = "Hold to drag..."
                        else:
                            pointer_filter.reset()   # restart cleanly when the pointer unfreezes
                            status, color, label = "Pinch...", AMBER, "Paused (pinch)"

                        event = left.update(left_ratio, now)
                        if event == "drag_start":
                            cx, cy = pyautogui.position()
                            drag_anchor = np.array([cx, cy], dtype=float)
                            drag_base = pinch_point.copy()
                            drag_filter.reset()
                            mouse_down()
                            flash_text, flash_until = "DRAG START", now + 0.4
                        elif event == "drag_end":
                            mouse_up()
                            pointer_filter.reset()
                            last_click, flash_text, flash_until = now, "DROPPED", now + 0.4
                        elif event == "click" and now - last_click > CLICK_COOLDOWN:
                            pyautogui.click()
                            last_click, flash_text, flash_until = now, "LEFT CLICK", now + 0.4

                        # Right click stays instant, but not while the left pinch is busy
                        right_start = right.update(right_ratio)
                        if right_start and left.state == "idle" and now - last_click > CLICK_COOLDOWN:
                            pyautogui.rightClick()
                            last_click, flash_text, flash_until = now, "RIGHT CLICK", now + 0.4

                    elif mode == "scroll":
                        mid = (points[8] + points[12]) / 2
                        notches = scroller.update(mid[0], mid[1], h)
                        if notches:
                            pyautogui.scroll(notches * SCROLL_SPEED * SCROLL_UNIT)
                        angle = "" if scroller.angle is None else f" {scroller.angle:.0f} deg"
                        status, color = f"Scroll{angle}", ORANGE
                        if notches > 0:
                            label = "Scroll up \u2191"
                        elif notches < 0:
                            label = "Scroll down \u2193"
                        else:
                            label = "Scroll"

                    elif mode == "palm":
                        status = "App switcher open" if switcher.open else "Palm: swipe to switch apps"
                        label = "App switcher open" if switcher.open else "Swipe to switch apps"
                        color = YELLOW
                else:
                    if left.state == "dragging":
                        # Tracking can drop for a frame or two mid-drag, so wait before dropping
                        hand_lost_since = hand_lost_since or now
                        if now - hand_lost_since > DRAG_LOST_GRACE:
                            left.update(None, now)
                            mouse_up()
                            flash_text, flash_until = "DROPPED (hand lost)", now + 0.6
                        else:
                            status, color = "DRAGGING (hand lost...)", RED
                            label = "Hand lost, still dragging"
                    else:
                        left.update(None, now)
                    right.update(None)
                    scroller.reset()   # swipe history is kept: old points expire on their own
                    pointer_filter.reset()
                    candidate_frames = 0

                if now < flash_until:
                    status, color = flash_text, MAGENTA
                    label = flash_text.title().replace("<< ", "\u25c0 ").replace(" >>", " \u25b6")

                fps = 0.9 * fps + 0.1 / max(now - prev_time, 1e-6)
                prev_time = now
                if 0 < fps < LOW_FPS_WARNING and points is not None:
                    label += f"  \u00b7 {fps:.0f} fps"

                if overlay:
                    cx, cy = pyautogui.position()
                    overlay.update(cx, cy, label, color, progress=progress,
                                   dragging=left.state == "dragging", hand=points is not None)
                if SHOW_PREVIEW:
                    draw_preview(frame, points, mode, status, color, fps)
                    cv2.imshow("Air Mouse", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
    except KeyboardInterrupt:
        pass
    finally:
        switcher.close()   # never leave Alt stuck down
        if left.state == "dragging":
            mouse_up()     # never leave the left button stuck down
        if overlay:
            overlay.close()
        camera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    try:
        main()
    except pyautogui.FailSafeException:
        print("Stopped by failsafe (mouse moved to a screen corner).")
