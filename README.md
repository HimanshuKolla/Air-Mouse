# Air Mouse

Control your computer's mouse with hand gestures and a regular webcam. Air Mouse tracks your hand in real time with [MediaPipe](https://developers.google.com/mediapipe) and turns finger movements into pointer movement, clicks, drags, scrolling and app switching.

No special hardware is needed, just a webcam and Python.

## Features

- **Pointer control** with your index finger
- **Left and right click** with pinch gestures
- **Click and drag** by holding a pinch (move windows, drag tabs, resize, select text)
- **Scrolling** with two fingers
- **App switching** (Alt+Tab) with an open-palm swipe
- **On-screen status indicator** that follows your pointer, so you always know what the gesture system is doing
- **Low-latency tracking** using a threaded camera reader and a One Euro filter for smooth, responsive movement

## Requirements

- Windows 10 or 11 (recommended; macOS and Linux work with reduced features, see [Platform support](#platform-support))
- Python 3.11, 3.12 or 3.13
- A webcam

## Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/HimanshuKolla/Air-Mouse.git
   cd Air-Mouse
   ```

2. (Optional) Create a virtual environment:

   ```bash
   python -m venv venv
   venv\Scripts\activate        # Windows
   source venv/bin/activate     # macOS / Linux
   ```

3. Install the dependencies:

   ```bash
   pip install -r requirements.txt
   ```

The hand tracking model (`hand_landmarker.task`, about 8 MB) downloads automatically the first time you run the script.

## Usage

```bash
python air_mouse.py
```

A camera preview window opens showing your hand skeleton. Hold one hand up so the camera can see it, keeping it inside the blue rectangle. The rectangle maps to your whole screen.

To quit, press `q` in the preview window (or Ctrl+C in the terminal).

**Emergency stop:** if the pointer ever goes out of control, move your real mouse quickly into any corner of the screen. This triggers the failsafe and stops the script.

## Gestures

| Gesture | Action |
|---|---|
| Point with your index finger (ring and pinky curled) | Move the pointer |
| Quick pinch: thumb + index | Left click |
| Hold pinch: thumb + index for 0.4 s, then move | Click and drag |
| Pinch: thumb + middle | Right click |
| Index + middle fingers extended and touching, move up or down | Scroll |
| Open palm (all fingers extended), swipe left or right | Switch apps |

### Pointer

Point with your index finger and keep your ring and pinky fingers curled. The pointer follows your fingertip. When your thumb gets close to a pinch, the pointer freezes so clicks land exactly where you aimed.

### Clicking

- **Left click:** touch your thumb and index fingertips together and release quickly. The click fires when you release.
- **Right click:** touch your thumb and middle fingertips together. This fires immediately.

You have to open your fingers again before the next click registers, so one pinch always gives one click.

### Click and drag

Pinch your thumb and index finger and **hold** it. The ring around your pointer fills up, and after 0.4 seconds the left mouse button goes down. Move your hand to drag, then open your fingers to drop.

Things you can do with it:

- **Move a window:** hold on the title bar and drag. Dragging to a screen edge triggers Windows Snap.
- **Move a browser tab:** hold on the tab and drag it along the tab bar, or pull it out into its own window.
- **Resize a window:** hover over an edge or corner until the resize arrows appear, then hold and drag.
- Drag files, select text, move sliders.

If tracking drops for a moment mid-drag, the drag continues for 0.3 seconds before releasing, so a brief glitch won't drop what you're holding.

### Scrolling

Extend your index and middle fingers, keep them touching, and curl your ring and pinky. Then move your hand:

- Moving **up** (any angle between 1° and 179°) scrolls up
- Moving **down** (any angle between 181° and 359°) scrolls down
- Moving purely sideways does nothing

The scroll amount follows how far you move vertically, so a slow diagonal scrolls gently and a straight vertical stroke scrolls fastest. The pointer stays frozen while you scroll.

### Switching apps

Open your palm with all four fingers extended, then swipe quickly across the camera:

- **Swipe right:** next app
- **Swipe left:** previous app

This works like holding Alt and pressing Tab. You can swipe several times in a row to move through the list. About one second after your last swipe, the switcher closes and the highlighted app opens.

## Status indicator

A ring and a small label follow your pointer so you can see what's happening without looking at the camera window. Clicks pass straight through it, and it never takes focus or appears in Alt+Tab.

| Ring | Label | Meaning |
|---|---|---|
| Green | Pointer | Tracking your index finger |
| Amber, filling arc | Hold to drag... | Keep holding: a drag starts when the arc is full |
| Amber | Paused (pinch) | Fingers are close to a pinch, so the pointer is frozen on purpose |
| Thick red | Dragging | The left mouse button is held down |
| Orange | Scroll up / Scroll down | Scroll mode |
| Yellow | Swipe to switch apps | Open palm detected |
| Magenta | Left Click, Right Click, Dropped | Flashes when an action fires |
| Grey | No hand | No hand detected (hides after 1.5 s) |

If tracking falls below 15 fps, the label also shows the frame rate (for example `Pointer · 12 fps`), which helps you tell when lag comes from the camera or lighting.

## Tips for best results

- **Lighting matters most.** Face a window or lamp so your hand is evenly lit. Avoid strong light behind you.
- Use a plain background if possible.
- Keep your hand about 40 to 80 cm (1.5 to 2.5 ft) from the camera.
- Make gestures deliberately. Clear finger positions are detected more reliably than relaxed ones.
- Keep your hand inside the blue rectangle in the preview so the whole screen is reachable.

## Configuration

All settings are at the top of `air_mouse.py`.

| Setting | Default | What it does |
|---|---|---|
| `CAMERA_INDEX` | `0` | Which camera to use. Try `1` if the wrong one opens. |
| `CAMERA_MJPG` | `True` | Requests MJPG so most webcams run at 30 fps. Set `False` if the camera fails to open. |
| `SHOW_OVERLAY` | `True` on Windows | Shows the status indicator next to the pointer. |
| `SHOW_PREVIEW` | `True` | Shows the camera window. Turn off to save a little CPU (quit with Ctrl+C). |
| `ACTIVE_MARGIN` | `0.15` | How much of each camera edge to ignore. Raise it if screen edges are hard to reach. |
| `POINTER_MIN_CUTOFF` | `1.5` | Lower = steadier when your hand is still, but slower to start moving. |
| `POINTER_BETA` | `0.005` | Higher = snappier during fast moves, but more jitter. |
| `PINCH_ON` | `0.25` | How close fingers must be to count as a pinch. Raise if clicks don't register, lower if you get accidental clicks. |
| `PINCH_OFF` | `0.38` | How far fingers must open to release a pinch. Raise if drags drop by themselves. |
| `FREEZE_RATIO` | `0.45` | Pointer freezes when fingers get this close to a pinch. Lower it if the pointer pauses too often. |
| `HOLD_TIME` | `0.4` | Seconds to hold a pinch before a drag starts. Raise it if drags start when you meant to click. |
| `DRAG_SPEED` | `1.0` | Pointer speed while dragging. |
| `FINGERS_TOGETHER` | `0.28` | How close index and middle must be for scroll mode. Raise if scrolling won't trigger. |
| `SCROLL_SPEED` | `1` | Scroll notches per step. Raise to scroll faster. |
| `SCROLL_STEP` | `0.015` | Hand movement needed per scroll notch. Lower for more sensitive scrolling. |
| `SWIPE_DISTANCE` | `0.18` | How far your palm must travel for a swipe (fraction of frame width). |
| `SWITCHER_HOLD` | `1.0` | Seconds the app switcher stays open after your last swipe. |
| `MODE_FRAMES` | `3` | Frames a gesture must hold before the mode changes. Raise it if modes flicker. |

## Troubleshooting

| Problem | Fix |
|---|---|
| `Could not open camera` | Close other apps using the camera (Zoom, Teams). Try `CAMERA_INDEX = 1`, or set `CAMERA_MJPG = False`. |
| Pointer is laggy | Improve lighting, close heavy apps, or set `SHOW_PREVIEW = False`. Check the fps shown in the preview. |
| Pointer is jittery | Lower `POINTER_MIN_CUTOFF` to `1.0`. |
| Pointer stops moving at times | Check the indicator. If it says "Paused (pinch)", your thumb is near another finger. Lower `FREEZE_RATIO` to `0.38`. |
| Clicks don't register | Raise `PINCH_ON` to `0.3`. |
| Accidental clicks | Lower `PINCH_ON` to `0.2`. |
| Drags start when you meant to click | Raise `HOLD_TIME` to `0.5` or `0.6`. |
| Scroll mode won't trigger | Raise `FINGERS_TOGETHER` to `0.35` and make sure your ring and pinky are curled. |
| Swipes don't switch apps | Lower `SWIPE_DISTANCE` to `0.15` and swipe faster. |
| Gestures don't work in some windows | Windows blocks simulated input to apps running as administrator (Task Manager, admin terminals). Run the script from an administrator terminal to control those. |
| `SyntaxError` on a `pip install` line | Delete that line from the script. `pip` commands belong in the terminal, not in Python code. |

## Platform support

| Feature | Windows | macOS / Linux |
|---|---|---|
| Pointer, clicks, drag, scroll | Yes | Yes |
| App switching | Yes (Alt+Tab) | Yes (Cmd+Tab on macOS) |
| Status indicator | Yes | No |
| Input via `SendInput` | Yes | Uses pyautogui instead |

On macOS, grant your terminal **Camera** and **Accessibility** permissions in System Settings > Privacy & Security, or the script can't see the camera or move the mouse.

## How it works

Every camera frame goes through a real-time pipeline:

1. **Capture:** a background thread reads the webcam and keeps only the newest frame, so the script never works on stale images.
2. **Hand tracking:** MediaPipe's Hand Landmarker finds 21 landmarks (fingertips, knuckles, wrist) on your hand.
3. **Features:** distances between landmarks are divided by hand size, so gestures work at any distance from the camera.
4. **Gesture recognition:** a rule-based classifier picks the mode (pointer, scroll or palm). A debounced state machine prevents flicker, and pinches use hysteresis so one pinch gives one click.
5. **Smoothing:** a One Euro filter removes jitter when your hand is still while staying responsive during fast movement.
6. **Output:** mouse and keyboard events are sent to the OS. On Windows this uses the Win32 `SendInput` API with hardware scan codes, which apps like the Alt+Tab switcher require.

## Project structure

```
Air-Mouse/
├── air_mouse.py          # main script
├── requirements.txt      # Python dependencies
├── README.md             # this file
└── hand_landmarker.task  # downloaded automatically on first run
```

## Acknowledgements

- [MediaPipe](https://developers.google.com/mediapipe) by Google for hand landmark detection
- [OpenCV](https://opencv.org/) for camera capture and the preview window
- [PyAutoGUI](https://pyautogui.readthedocs.io/) for cross-platform mouse and keyboard control
- Casiez, Roussel and Vogel, ["1€ Filter: A Simple Speed-based Low-pass Filter for Noisy Input in Interactive Systems"](https://gery.casiez.net/1euro/) (CHI 2012)
