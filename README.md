# Universal Tracker Enhanced Add-On

An extension module for the [Universal Tracker](https://github.com/FarisTheAncient/Archipelago) client (created by [FarisTheAncient](https://github.com/FarisTheAncient)) that injects extra UI tabs, quality-of-life features, sound feedback, and logic analysis tools into your tracker window — without modifying the tracker itself.

> Built on top of the [Archipelago](https://archipelago.gg) multiworld randomizer framework.

---

## What It Does

This is **not a playable game**. It is an `.apworld` addon that the Universal Tracker discovers at startup and uses to enhance the tracker UI with additional panels and behaviors. Everything runs live alongside your active multiworld session.

---

## Features

### Hintable Items Tab
- Lists all hintable items in your game, grouped by classification: **Progression**, **Useful**, **Filler**, and **Trap**.
- Shows `(received/total)` counts for shuffled items that have more than one copy in the pool.
- Clicking an item fills the command box with `!hint <name>` and copies the name to your clipboard.
- Includes a filter/search box to quickly find specific items.
- Updates live on every tracker refresh so received counts stay current.

### Location Lookup Tab
- Searchable list of every location in the game with color-coded status:
  - **Green** — In Logic (reachable now)
  - **Red** — Out of Logic (not yet reachable)
  - **Yellow** — Glitched (reachable via glitches)
  - **Gray** — Already Checked
- Clicking a location opens a detail panel showing:
  - Status, the item at that location, who it belongs to, and any hint info.
  - **Logic Path / Requirements** — a full analysis of why a location is or isn't reachable, including which items you currently have that contribute and which items are still needed.
  - For in-logic locations: shows the region path and a "Progression items making this reachable" summary.
  - For out-of-logic locations: shows blocked entrances, missing items/events needed, and items you already have toward that location.
  - Checked locations suppress the logic section entirely.

### Summary Tab
- At-a-glance stats: locations checked, locations in logic, hint cost, hint points, and checks needed for the next hint.
- **BK detection**: when you have 0 in-logic locations and haven't beaten the game, the in-logic count shows `0 — BK` in bold red.
- **Go Mode indicator** with click-to-open details popup:
  - `Complete` (green) — game is finished.
  - `Yes` (blue) — you have everything needed to beat the game right now.
  - `No` (red) — lists the specific items still needed to reach Go Mode, with minimum required counts.
- Slot switcher dropdown to reconnect as a different slot without restarting the tracker.
- Export Details button and Settings panel.

### Tracker Page Search
- Injects a live filter box into the built-in Tracker Page tab.
- Double-click any location to navigate directly to it.

### Sound Feedback
- **Check sound** plays when you check a new location (with a 3-second cooldown).
- **Goal fanfare** plays only when you transition into game completion — not on reconnect to an already-finished slot, and not just for entering Go Mode.
- Sounds do not fire for pre-existing checks when you connect or switch slots.

### Toast Notifications
- Pop-up notifications for newly checked locations and received Progression/Useful items during your session.

---

## Settings

All settings are found in the **Settings panel** inside the Summary tab.

| Setting | Description |
|---|---|
| Check Sound | Enable/disable the location check sound. |
| Check Sound Volume | Volume slider (0–100%) for the check sound. |
| Goal Fanfare | Enable/disable the goal completion fanfare. |
| Fanfare Volume | Volume slider (0–100%) for the fanfare. |
| Custom Export Path | Set a specific file path for the auto-export output. Leave blank to use the default export folder. |

Settings are saved automatically to `tracker_addons_settings.ini` next to your Archipelago install and restored on every session.

---

## Auto-Export

On every tracker update, the addon writes a plaintext report of your current tracker state to disk.

- By default, the file is saved to the `tracker_addons_export` folder next to your Archipelago install.
- You can set a custom path in the Settings panel.
- You can also trigger a manual export at any time using the slash command:
  ```
  /export_tracker [optional filepath]
  ```

---

## Installation

1. Build or download `tracker_addons.apworld`.
2. Make sure [Universal Tracker](https://github.com/FarisTheAncient/Archipelago) (`tracker.apworld`) is installed first — this addon will not work without it.
3. Place it in the `custom_worlds/` folder of your Archipelago install.
4. Fully restart the tracker — the addon is loaded once at startup.

> Note: structural changes (new tabs, layout changes) require a full tracker restart. Reconnecting alone is not enough.

---

## Requirements

- [Archipelago](https://github.com/ArchipelagoMW/Archipelago) 0.6.2 or newer.
- [Universal Tracker](https://github.com/FarisTheAncient/Archipelago) (tested with v0.3.2).
- Kivy / KivyMD (bundled with the Archipelago client).

---

## Known Limitations

- **Opaque game logic**: some games define rules as plain code with no text explanation. For those, the logic tooltip may show `(condition not met — item names not available)` and item lists fall back to brute-force detection. This is a framework limitation.
- **`finished_game` flag**: the Universal Tracker does not always set this flag (it's a tracker, not the game client). Completion detection falls back to checking whether all locations are checked.
- **Sound format**: only standard PCM WAV files are supported by Kivy's audio system. Non-PCM formats (ADPCM, GSM) will fail silently.
- **Tab structure changes** require a full tracker restart to take effect.
