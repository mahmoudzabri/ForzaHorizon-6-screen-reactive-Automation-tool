"""
Screen-reactive racing game automation.

This script uses OpenCV template matching to recognize visible UI states, then
performs one keyboard action for each state after a small randomized delay.

"""

from __future__ import annotations

import argparse
import logging
import random
import sys
import threading
import time
from enum import Enum, auto
from pathlib import Path

import cv2
import mss
import numpy as np
import pyautogui
from pynput import keyboard




# Put your cropped template PNG files in this folder.
TEMPLATE_DIR = Path(__file__).parent / "templates"

# Replace these filenames if you use different template names.
# You may add more filenames to a list if one state needs multiple templates.
TEMPLATE_FILES = {
    "menu": ["menu_start_race.png"],
    "countdown": ["countdown.png"],
    "race_active": ["race_active_hud.png"],
    "finished": ["finished.png"],
    "scoreboard": ["scoreboard_restart.png"],
    "retry_confirm": ["retry_confirm_popup.png"],
}

# Tune these confidence thresholds if your matches are too strict or too loose.
THRESHOLDS = {
    "menu": 0.82,
    "countdown": 0.78,
    "race_active": 0.82,
    "finished": 0.82,
    "scoreboard": 0.82,
    "retry_confirm": 0.82,
}

ONE_SHOT_ACTION_GROUPS = ("menu", "scoreboard", "retry_confirm")
RANDOM_DELAY_MIN_SECONDS = 0.1
RANDOM_DELAY_MAX_SECONDS = 1.4
SCAN_INTERVAL_SECONDS = 0.25
STARTUP_COUNTDOWN_SECONDS = 3

# mss monitor index. 1 is usually the primary monitor. Use --monitor to change.
DEFAULT_MONITOR_NUMBER = 1


class State(Enum):
    WAITING_FOR_MENU = auto()
    WAITING_FOR_COUNTDOWN = auto()
    WAITING_FOR_RACE_ACTIVE = auto()
    DRIVING = auto()
    FINISHED = auto()
    SCOREBOARD = auto()
    RETRY_CONFIRM = auto()


class KeyboardController:
    """Small wrapper so debug mode can log actions without pressing keys."""

    def __init__(self, debug_mode: bool):
        self.debug_mode = debug_mode
        self.w_held = False

    def press_once(self, key_name: str) -> None:
        if self.debug_mode:
            logging.info("ACTION skipped in debug mode: press %s once", key_name)
            return

        pyautogui.press(key_name)
        logging.info("ACTION taken: pressed %s once", key_name)

    def hold_w(self) -> None:
        if self.w_held:
            logging.info("ACTION skipped: W is already held")
            return

        if self.debug_mode:
            logging.info("ACTION skipped in debug mode: hold W")
            return

        pyautogui.keyDown("w")
        self.w_held = True
        logging.info("ACTION taken: W down")

    def release_w(self) -> None:
        if self.debug_mode:
            logging.info("ACTION skipped in debug mode: release W")
            return

        if self.w_held:
            pyautogui.keyUp("w")
            self.w_held = False
            logging.info("ACTION taken: W released")
        else:
            # Releasing once more is harmless and protects against uncertain state.
            pyautogui.keyUp("w")
            logging.info("ACTION safety: sent W release even though W was not tracked as held")


def random_delay(reason: str) -> float:
    """Sleep for a new randomized delay every time this function is called."""
    delay = random.uniform(RANDOM_DELAY_MIN_SECONDS, RANDOM_DELAY_MAX_SECONDS)
    logging.info("DELAY %.3fs: %s", delay, reason)
    time.sleep(delay)
    return delay


def load_templates(template_dir: Path) -> dict[str, np.ndarray]:
    """Load every configured template image as grayscale OpenCV arrays."""
    loaded: dict[str, np.ndarray] = {}
    missing: list[Path] = []

    for filenames in TEMPLATE_FILES.values():
        for filename in filenames:
            path = template_dir / filename
            if not path.exists():
                missing.append(path)
                continue

            template = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if template is None:
                raise RuntimeError(f"Could not read template image: {path}")

            loaded[filename] = template

    if missing:
        logging.error("Missing template files:")
        for path in missing:
            logging.error("  %s", path)
        logging.error("Create these cropped PNGs before running detection.")
        sys.exit(2)

    return loaded


def capture_screen_gray(screen_capture: mss.mss, monitor_number: int) -> np.ndarray:
    """Capture the selected monitor and return a grayscale screenshot."""
    if monitor_number >= len(screen_capture.monitors):
        raise ValueError(
            f"Monitor {monitor_number} was requested, but only "
            f"{len(screen_capture.monitors) - 1} monitor(s) were found."
        )

    monitor = screen_capture.monitors[monitor_number]
    raw = np.array(screen_capture.grab(monitor))
    return cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)


def find_template(
    template_name: str,
    threshold: float,
    screen_gray: np.ndarray,
    templates: dict[str, np.ndarray],
) -> tuple[bool, float]:
    """
    Return whether a template was found and the best confidence score.

    Confidence is the highest cv2.matchTemplate score. With TM_CCOEFF_NORMED,
    scores usually range from -1.0 to 1.0, where 1.0 is an exact match.
    """
    template = templates[template_name]
    screen_h, screen_w = screen_gray.shape[:2]
    template_h, template_w = template.shape[:2]

    if template_h > screen_h or template_w > screen_w:
        logging.warning(
            "Template %s is larger than the captured screen; confidence forced to 0.0",
            template_name,
        )
        return False, 0.0

    result = cv2.matchTemplate(screen_gray, template, cv2.TM_CCOEFF_NORMED)
    _, max_score, _, _ = cv2.minMaxLoc(result)
    confidence = float(max_score)
    return confidence >= threshold, confidence


def detect_group(
    group_name: str,
    screen_gray: np.ndarray,
    templates: dict[str, np.ndarray],
) -> tuple[bool, float, str]:
    """Check all templates for one logical state and return the best result."""
    threshold = THRESHOLDS[group_name]
    best_found = False
    best_confidence = -1.0
    best_template = ""

    for template_name in TEMPLATE_FILES[group_name]:
        found, confidence = find_template(template_name, threshold, screen_gray, templates)
        if confidence > best_confidence:
            best_found = found
            best_confidence = confidence
            best_template = template_name

    return best_found, best_confidence, best_template


def log_detection(label: str, found: bool, confidence: float, template_name: str) -> None:
    status = "FOUND" if found else "not found"
    logging.info(
        "STATE check: %-14s %-9s confidence=%.3f template=%s",
        label,
        status,
        confidence,
        template_name,
    )


def refresh_action_locks(
    action_locks: set[str],
    screen_gray: np.ndarray,
    templates: dict[str, np.ndarray],
) -> None:
    """
    Unlock a one-shot action only after its template disappears.

    This prevents repeated Enter/X presses while the same menu or popup remains
    visible across several scan cycles.
    """
    for group_name in ONE_SHOT_ACTION_GROUPS:
        found, _, _ = detect_group(group_name, screen_gray, templates)
        if not found:
            action_locks.discard(group_name)


def choose_debug_state(
    screen_gray: np.ndarray,
    templates: dict[str, np.ndarray],
) -> tuple[str, bool, float, str]:
    """Return the strongest currently visible state for debug-only scanning."""
    best_label = "unknown"
    best_found = False
    best_confidence = -1.0
    best_template = ""

    for group_name in TEMPLATE_FILES:
        found, confidence, template_name = detect_group(group_name, screen_gray, templates)
        if confidence > best_confidence:
            best_label = group_name
            best_found = found
            best_confidence = confidence
            best_template = template_name

    return best_label, best_found, best_confidence, best_template


def start_emergency_listener(stop_event: threading.Event) -> keyboard.Listener:
    """Stop the script when F8 is pressed."""

    def on_press(key: keyboard.Key | keyboard.KeyCode) -> bool | None:
        if key == keyboard.Key.f8:
            logging.warning("Emergency stop hotkey pressed: %s", key)
            stop_event.set()
            return False
        return None

    listener = keyboard.Listener(on_press=on_press)
    listener.daemon = True
    listener.start()
    return listener


def startup_countdown() -> None:
    logging.info("Focus the game window now. Automation starts in %d seconds.", STARTUP_COUNTDOWN_SECONDS)
    for remaining in range(STARTUP_COUNTDOWN_SECONDS, 0, -1):
        logging.info("Starting in %d...", remaining)
        time.sleep(1)


def run_debug_loop(
    templates: dict[str, np.ndarray],
    monitor_number: int,
    stop_event: threading.Event,
) -> None:
    """Detection-only loop. It never presses or holds any key."""
    logging.info("Debug mode is ON. No keyboard actions will be sent.")

    with mss.mss() as screen_capture:
        while not stop_event.is_set():
            screen_gray = capture_screen_gray(screen_capture, monitor_number)
            label, found, confidence, template_name = choose_debug_state(screen_gray, templates)
            log_detection(label, found, confidence, template_name)
            time.sleep(SCAN_INTERVAL_SECONDS)


def run_automation_loop(
    templates: dict[str, np.ndarray],
    monitor_number: int,
    stop_event: threading.Event,
    keys: KeyboardController,
) -> None:
    """Main state machine for the racing loop."""
    state = State.WAITING_FOR_MENU
    action_locks: set[str] = set()
    total_scan_loops = 0
    race_start_appearance_count = 0
    menu_was_visible_last_scan = False
    logging.info("Automation mode is ON. Press F8 for emergency stop.")

    with mss.mss() as screen_capture:
        while not stop_event.is_set():
            total_scan_loops += 1
            screen_gray = capture_screen_gray(screen_capture, monitor_number)
            refresh_action_locks(action_locks, screen_gray, templates)

            if state == State.WAITING_FOR_MENU:
                found, confidence, template_name = detect_group("menu", screen_gray, templates)
                log_detection("menu", found, confidence, template_name)

                if found:
                    if not menu_was_visible_last_scan:
                        race_start_appearance_count += 1
                        logging.info(
                            "COUNTER race start appearances=%d total_scan_loops=%d",
                            race_start_appearance_count,
                            total_scan_loops,
                        )
                    menu_was_visible_last_scan = True

                    if "menu" in action_locks:
                        logging.info("ACTION skipped: menu already handled while still visible")
                    else:
                        random_delay("menu detected; waiting before pressing Enter")
                        keys.press_once("enter")
                        action_locks.add("menu")
                        random_delay("after pressing Enter on menu")
                    state = State.WAITING_FOR_COUNTDOWN
                    continue
                menu_was_visible_last_scan = False

                # If the script starts after the menu, move forward without pressing anything.
                countdown_found, countdown_conf, countdown_template = detect_group("countdown", screen_gray, templates)
                log_detection("countdown", countdown_found, countdown_conf, countdown_template)
                if countdown_found:
                    state = State.WAITING_FOR_RACE_ACTIVE
                    continue

                active_found, active_conf, active_template = detect_group("race_active", screen_gray, templates)
                log_detection("race_active", active_found, active_conf, active_template)
                if active_found:
                    state = State.DRIVING
                    continue

            elif state in (State.WAITING_FOR_COUNTDOWN, State.WAITING_FOR_RACE_ACTIVE):
                active_found, active_conf, active_template = detect_group("race_active", screen_gray, templates)
                log_detection("race_active", active_found, active_conf, active_template)
                if active_found:
                    state = State.DRIVING
                    continue

                countdown_found, countdown_conf, countdown_template = detect_group("countdown", screen_gray, templates)
                log_detection("countdown", countdown_found, countdown_conf, countdown_template)
                if countdown_found:
                    state = State.WAITING_FOR_RACE_ACTIVE
                    time.sleep(SCAN_INTERVAL_SECONDS)
                    continue

                # Some restart flows show a start menu again before countdown.
                menu_found, menu_conf, menu_template = detect_group("menu", screen_gray, templates)
                log_detection("menu", menu_found, menu_conf, menu_template)
                if menu_found:
                    state = State.WAITING_FOR_MENU
                    continue

            elif state == State.DRIVING:
                finished_found, finished_conf, finished_template = detect_group("finished", screen_gray, templates)
                log_detection("finished", finished_found, finished_conf, finished_template)

                if finished_found:
                    state = State.FINISHED
                    continue

                active_found, active_conf, active_template = detect_group("race_active", screen_gray, templates)
                log_detection("race_active", active_found, active_conf, active_template)
                if active_found and not keys.w_held:
                    random_delay("race active detected; waiting before holding W")
                    keys.hold_w()
                elif active_found:
                    logging.info("ACTION maintained: W remains held while race is active")
                else:
                    logging.info("Race HUD not detected this scan; W state unchanged while waiting for Finished")

            elif state == State.FINISHED:
                found, confidence, template_name = detect_group("finished", screen_gray, templates)
                log_detection("finished", found, confidence, template_name)

                if found:
                    random_delay("Finished detected; waiting before releasing W")
                    keys.release_w()
                    random_delay("after releasing W at Finished screen")
                    state = State.SCOREBOARD
                    continue

                # If the state changed before this loop handled it, still avoid leaving W down.
                keys.release_w()
                state = State.SCOREBOARD
                continue

            elif state == State.SCOREBOARD:
                found, confidence, template_name = detect_group("scoreboard", screen_gray, templates)
                log_detection("scoreboard", found, confidence, template_name)

                if found:
                    if "scoreboard" in action_locks:
                        logging.info("ACTION skipped: scoreboard already handled while still visible")
                    else:
                        random_delay("scoreboard detected; waiting before pressing X")
                        keys.press_once("x")
                        action_locks.add("scoreboard")
                        random_delay("after pressing X on scoreboard")
                    state = State.RETRY_CONFIRM
                    continue

                finished_found, finished_conf, finished_template = detect_group("finished", screen_gray, templates)
                log_detection("finished", finished_found, finished_conf, finished_template)
                if finished_found:
                    state = State.FINISHED
                    continue

            elif state == State.RETRY_CONFIRM:
                found, confidence, template_name = detect_group("retry_confirm", screen_gray, templates)
                log_detection("retry_confirm", found, confidence, template_name)

                if found:
                    if "retry_confirm" in action_locks:
                        logging.info("ACTION skipped: retry confirmation already handled while still visible")
                    else:
                        random_delay("retry confirmation detected; waiting before pressing Enter")
                        keys.press_once("enter")
                        action_locks.add("retry_confirm")
                        random_delay("after confirming retry")
                    state = State.WAITING_FOR_MENU
                    continue

            time.sleep(SCAN_INTERVAL_SECONDS)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Screen-reactive racing game automation using OpenCV template matching."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Detection-only mode. Prints detected states without pressing keys.",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=DEFAULT_MONITOR_NUMBER,
        help="mss monitor number to capture. Usually 1 for the primary monitor.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )

    pyautogui.FAILSAFE = True
    stop_event = threading.Event()
    listener = start_emergency_listener(stop_event)
    keys = KeyboardController(debug_mode=args.debug)

    logging.info("Template folder: %s", TEMPLATE_DIR)
    logging.info("Emergency stop: press F8. PyAutoGUI fail-safe is also enabled.")
    templates = load_templates(TEMPLATE_DIR)

    try:
        startup_countdown()
        if args.debug:
            run_debug_loop(templates, args.monitor, stop_event)
        else:
            run_automation_loop(templates, args.monitor, stop_event, keys)
    except KeyboardInterrupt:
        logging.warning("KeyboardInterrupt received; stopping.")
    finally:
        logging.info("Exiting. Releasing W as a safety step.")
        keys.release_w()
        stop_event.set()
        listener.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
