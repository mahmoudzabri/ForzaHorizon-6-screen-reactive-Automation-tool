# Screen-Reactive Racing FH6

This folder contains a beginner-friendly Python script that watches the game screen with OpenCV template matching and reacts to visible UI states. It is meant for private/offline testing only and does not include anti-cheat bypass, hiding, or detection-avoidance behavior.

## Install

From this folder:

```powershell
python -m pip install -r requirements.txt
```

Or install the packages directly:

```powershell
python -m pip install opencv-python mss numpy pyautogui pynput
```

## Folder Structure

```text
project_folder/
  main.py
  requirements.txt
  templates/
    menu_start_race.png
    countdown.png
    race_active_hud.png
    finished.png
    scoreboard_restart.png
    retry_confirm_popup.png
```

The `templates` folder currently only contains a placeholder. Add your own cropped PNG template files there before running the script.

## How To Crop Templates

Do not use full screenshots as templates. Full screenshots are fragile because lighting, camera angle, and car position can change.

Use small, stable UI crops:

- `menu_start_race.png`: only the selected `Start Race Event` area or green highlighted box.
- `countdown.png`: the big countdown number area or stable countdown UI.
- `race_active_hud.png`: the top-left Progress/Time HUD, speedometer, or another stable driving HUD element.
- `finished.png`: only the large `Finished` text.
- `scoreboard_restart.png`: the bottom `X Restart` controls or a stable scoreboard header.
- `retry_confirm_popup.png`: the retry confirmation popup text or selected confirmation button.

A good starting template crop is usually 100-500 pixels wide, depending on the UI element. Keep the crop tight around the unique part of the UI.

## Run Debug Mode First

Debug mode only detects and prints states. It does not press keys.

```powershell
python main.py --debug
```

If your game is on a different monitor, try:

```powershell
python main.py --debug --monitor 2
```

Focus the game window before the startup countdown finishes. Press `F8` to stop.

## Tune Thresholds

Open `main.py` and edit the `THRESHOLDS` dictionary near the top.

Start around `0.80` to `0.85`.

- If a real state is not detected, lower that state's threshold slightly, such as from `0.82` to `0.78`.
- If the wrong state is detected, raise that state's threshold, such as from `0.82` to `0.88`.
- If one template is unreliable, crop a smaller and more stable UI element.

Watch the debug output. A strong match is often `0.85+`, but this depends on your game resolution, scaling, and crop quality.

## Run Full Automation

After debug mode correctly recognizes the states:

```powershell
python main.py
```

Behavior summary:

- Every wait chooses a new random value between 0.1 and 1.4 seconds. The same delay is not reused for every action.
- When the race-start menu appears, the log prints `COUNTER race start appearances=N total_scan_loops=N`.
- Menu detected: waits 0.1-1.4 seconds, presses `Enter` once, waits again.
- Countdown detected: waits for the driving HUD without pressing `W`.
- Race HUD detected: waits 0.1-1.4 seconds, holds `W`, and keeps checking.
- Finished detected: waits 0.1-1.4 seconds, releases `W`, waits again.
- Scoreboard detected: waits 0.1-1.4 seconds, presses `X` once, waits again.
- Retry popup detected: waits 0.1-1.4 seconds, presses `Enter` once, waits again.

The script releases `W` in a `finally` block if it stops or crashes.

## Emergency Stop

Press `F8` at any time. PyAutoGUI fail-safe is also enabled, so moving the mouse to a screen corner can interrupt PyAutoGUI actions.
