"""
tracker_addons — custom extensions for the Universal Tracker client.

This module is discovered automatically by TrackerClient.py at startup.
Add functions to UT_FUNCTIONS to expose them as slash-commands in the tracker.

  Key                    What it does
  ---------------------  --------------------------------------------------
  UT_FUNCTIONS           dict[str, Callable] – slash-commands added to the
                         TrackerCommandProcessor.  Each key becomes the
                         command name (e.g. "export_tracker" → /export_tracker).
                         Each function receives (self: TrackerCommandProcessor,
                         *args) as arguments, just like a normal command method.

  UT_ADDONS_VERSION      str – shown in the tracker UI so you can tell which
                         addon version is loaded.

  ADDONS_ERRORS          list[str] – any load-time error messages shown via /help.
"""

import datetime
import inspect
import logging
import os
import re

from MultiServer import mark_raw

logger = logging.getLogger("Client")

# ── Version shown in the tracker UI ──────────────────────────────────────────
_build_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
UT_ADDONS_VERSION: str = f"1.4.1 ({_build_time})"

# ── Any errors that occurred while loading this module ───────────────────────
ADDONS_ERRORS: list[str] = []

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

EXPORT_FOLDER_NAME = "Universal Tracker Export"
SETTINGS_FILENAME  = "tracker_addons_settings.ini"

# ─────────────────────────────────────────────────────────────────────────────
# Toast notification system
# ─────────────────────────────────────────────────────────────────────────────

def _show_toast(message: str, color: str = "FFFFFF") -> None:
    """Show a small toast notification in the bottom-right corner of the window."""
    try:
        from kivy.core.window import Window
        from kivy.uix.floatlayout import FloatLayout
        from kivy.uix.boxlayout import BoxLayout
        from kivy.metrics import dp
        from kivy.animation import Animation
        from kivy.graphics import Color, RoundedRectangle
        from kivymd.uix.label import MDLabel
        from kivymd.uix.button import MDIconButton

        TOAST_W  = dp(280)
        TOAST_H  = dp(60)
        MARGIN   = dp(12)
        GAP      = dp(4)

        # Calculate next Y position based on how many toasts are currently showing
        existing = [t for t in getattr(Window, "_ap_toasts", []) if t.parent]
        next_y = MARGIN + len(existing) * (TOAST_H + GAP)

        container = FloatLayout(
            size=(TOAST_W, TOAST_H),
            size_hint=(None, None),
            pos=(Window.width - TOAST_W - MARGIN, next_y),
            opacity=0,
        )

        # Background
        with container.canvas.before:
            Color(0.15, 0.15, 0.15, 0.92)
            bg = RoundedRectangle(size=container.size, pos=container.pos, radius=[dp(8)])
        container.bind(
            size=lambda inst, v: setattr(bg, "size", v),
            pos=lambda inst, v: setattr(bg, "pos", v),
        )

        row = BoxLayout(
            orientation="horizontal",
            size_hint=(1, 1),
            pos=container.pos,
            padding=(dp(8), dp(4)),
            spacing=dp(4),
        )
        container.bind(pos=lambda inst, v: setattr(row, "pos", v))

        msg_lbl = MDLabel(
            text=f"[color={color}]{message.replace('[', chr(91))}[/color]",
            size_hint=(1, None),
            height=TOAST_H - dp(8),
            halign="left",
            valign="middle",
            markup=True,
            text_size=(TOAST_W - dp(48), None),
        )

        close_btn = MDIconButton(
            icon="close",
            size_hint=(None, None),
            size=(dp(32), dp(32)),
            pos_hint={"center_y": 0.5},
        )

        def _dismiss(dt=None):
            if container.parent:
                anim = Animation(opacity=0, duration=0.2)
                anim.bind(on_complete=lambda *a: _remove())
                anim.start(container)

        def _remove():
            if container.parent:
                Window.remove_widget(container)
            toasts = getattr(Window, "_ap_toasts", [])
            if container in toasts:
                toasts.remove(container)
            # Re-stack remaining toasts from bottom up
            remaining = [t for t in toasts if t.parent]
            for i, t in enumerate(remaining):
                target_y = MARGIN + i * (TOAST_H + GAP)
                Animation(pos=(t.x, target_y), duration=0.15).start(t)

        close_btn.bind(on_release=lambda inst: _dismiss())

        row.add_widget(msg_lbl)
        row.add_widget(close_btn)
        container.add_widget(row)

        Window.add_widget(container)
        toasts = getattr(Window, "_ap_toasts", [])
        toasts.append(container)
        Window._ap_toasts = toasts

        # Fade in — auto-dismiss after 3 seconds
        Animation(opacity=1, duration=0.2).start(container)
        from kivy.clock import Clock
        Clock.schedule_once(_dismiss, 3.0)

    except Exception as exc:
        logger.debug(f"tracker_addons: toast error: {exc}")

# ─────────────────────────────────────────────────────────────────────────────
# Settings persistence (tracker_addons_settings.ini)
# ─────────────────────────────────────────────────────────────────────────────

def _get_settings_path() -> str:
    try:
        from Utils import local_path
        return local_path(SETTINGS_FILENAME)
    except Exception:
        return os.path.join(os.getcwd(), SETTINGS_FILENAME)


def _load_settings() -> dict:
    """Load settings from ini file. Returns a dict with defaults if not found."""
    import configparser
    cfg = configparser.ConfigParser()
    defaults = {
        "check_sound_enabled":   "true",
        "fanfare_sound_enabled": "true",
        "custom_export_path":    "",
    }
    path = _get_settings_path()
    if os.path.exists(path):
        try:
            cfg.read(path, encoding="utf-8")
            if cfg.has_section("tracker_addons"):
                for key in defaults:
                    if cfg.has_option("tracker_addons", key):
                        defaults[key] = cfg.get("tracker_addons", key)
        except Exception:
            pass
    return defaults


def _save_settings(settings: dict) -> None:
    """Save settings dict to ini file."""
    import configparser
    cfg = configparser.ConfigParser()
    cfg["tracker_addons"] = settings
    path = _get_settings_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            cfg.write(f)
    except Exception as exc:
        logger.error(f"tracker_addons: could not save settings: {exc}")

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

_KIVY_COLOR_RE = re.compile(r"\[/?color(?:=[^\]]+)?\]")

def _strip_markup(text: str) -> str:
    return _KIVY_COLOR_RE.sub("", text)


def _strip_all_markup(text: str) -> str:
    """Strip all Kivy markup tags including partially-escaped forms."""
    import re
    # Remove \[tag] (escaped open, normal close)
    text = re.sub(r'\\\[/?[a-zA-Z][^\]]*\]', '', text)
    # Remove [tag] (normal form)
    text = re.sub(r'\[/?[a-zA-Z][^\]]*\]', '', text)
    # Remove any remaining \[ or \] escape artifacts
    text = text.replace('\\[', '').replace('\\]', '')
    return text


def _get_export_folder() -> str:
    try:
        from Utils import local_path
        folder = local_path(EXPORT_FOLDER_NAME)
    except Exception:
        folder = os.path.join(os.getcwd(), EXPORT_FOLDER_NAME)
    os.makedirs(folder, exist_ok=True)
    return folder


def _get_auto_export_path(ctx) -> str:
    # Use custom path if set
    custom = getattr(ctx, "_custom_export_path", "").strip()
    if custom:
        try:
            custom = os.path.expandvars(os.path.expanduser(custom))
            # If custom path is a directory, append a default filename
            if os.path.isdir(custom) or (not os.path.exists(custom) and not custom.endswith(('.txt', '.log'))):
                # Treat as directory
                tracker_core = ctx.tracker_core
                game = tracker_core.game or ""
                slot = tracker_core.slot_name or ""
                if game and slot:
                    safe = re.sub(r'[\\/:*?"<>|]', "_", f"{game} - {slot}")
                    filename = f"{safe}.txt"
                else:
                    filename = "tracker_export.txt"
                return os.path.join(custom, filename)
            else:
                # Treat as file path
                os.makedirs(os.path.dirname(os.path.abspath(custom)), exist_ok=True)
                return custom
        except Exception as exc:
            logger.debug(f"_get_auto_export_path: could not use custom path - {exc}")
    
    folder = _get_export_folder()
    tracker_core = ctx.tracker_core
    game = tracker_core.game or ""
    slot = tracker_core.slot_name or ""
    if game and slot:
        safe = re.sub(r'[\\/:*?"<>|]', "_", f"{game} - {slot}")
        filename = f"{safe}.txt"
    else:
        filename = "tracker_export.txt"
    return os.path.join(folder, filename)


def _build_export_lines(ctx, current_state) -> list[str]:
    """Build export text from a CurrentTrackerState that has already been
    computed — never calls updateTracker() to avoid recursion."""
    tracker_core = ctx.tracker_core

    lines: list[str] = []

    game  = tracker_core.game      or "Unknown Game"
    slot  = tracker_core.slot_name or str(tracker_core.slot or "?")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")

    # ── Header ────────────────────────────────────────────────────────────────
    lines.append("=" * 60)
    lines.append("Universal Tracker Export")
    lines.append(f"Game      : {game}")
    lines.append(f"Slot      : {slot}")
    lines.append(f"Exported  : {stamp}")
    lines.append("=" * 60)
    lines.append("")

    # ── Build each section separately so we can order them freely ─────────────
    summary_lines  = []
    hints_lines    = []
    checks_lines   = []

    # ── Summary ───────────────────────────────────────────────────────────────
    total_locs   = len(getattr(ctx, "server_locations", []))
    checked_locs = len(getattr(ctx, "checked_locations", set()))
    in_logic     = len(current_state.in_logic_locations)
    glitched     = len(current_state.glitched_locations)
    hinted       = len(current_state.hinted_locations)

    summary_lines.append("=" * 60)
    summary_lines.append("Summary")
    summary_lines.append("=" * 60)
    summary_lines.append(f"Locations checked : {checked_locs} / {total_locs}")
    summary_lines.append(f"In logic          : {in_logic}")
    if glitched:
        summary_lines.append(f"Glitched logic    : {glitched}")
    if hinted:
        summary_lines.append(f"Hinted            : {hinted}")
    summary_lines.append("")

    hint_cost_pct = getattr(ctx, "hint_cost", None)
    hint_points   = getattr(ctx, "hint_points", None)
    check_points  = getattr(ctx, "check_points", 1)
    if hint_cost_pct is not None and total_locs > 0:
        if hint_cost_pct == 0:
            summary_lines.append("Hint cost         : Free")
        else:
            cost_per_hint = max(1, int(hint_cost_pct * 0.01 * total_locs))
            summary_lines.append(f"Hint cost         : {cost_per_hint} points"
                                 f"  ({hint_cost_pct}% of {total_locs} locations)")
            if hint_points is not None:
                can_afford = hint_points // cost_per_hint
                summary_lines.append(f"Hint points       : {hint_points}"
                                     f"  (can afford {can_afford} hint{'s' if can_afford != 1 else ''})")
            if check_points:
                checks_needed = max(0, cost_per_hint - (hint_points or 0))
                if checks_needed > 0:
                    locs_for_next = -(-checks_needed // check_points)
                    summary_lines.append(f"Checks for next hint: {locs_for_next}"
                                         f"  ({check_points} point{'s' if check_points != 1 else ''} per check)")
        summary_lines.append("")

    current_world = tracker_core.get_current_world()
    if current_world and current_state.state:
        mw = tracker_core.multiworld
        if mw.has_beaten_game(current_state.state, current_world.player):
            go_mode = "Yes"
        elif current_state.glitches_state and mw.has_beaten_game(current_state.glitches_state, current_world.player):
            go_mode = "Glitched"
        else:
            go_mode = "No"
        summary_lines.append(f"Go mode           : {go_mode}")
        summary_lines.append("")

    # ── Hintable items (grouped by classification) ───────────────────────────
    if current_world:
        from BaseClasses import ItemClassification
        all_item_names = sorted(current_world.item_name_to_id.keys())
        blacklist      = getattr(current_world, "hint_blacklist", frozenset())

        # Bucket each hintable item by its classification
        progression = []
        useful      = []
        filler      = []
        trap        = []

        for name in all_item_names:
            if name in blacklist:
                continue
            try:
                item = current_world.create_item(name)
                if ItemClassification.progression in item.classification:
                    progression.append(name)
                elif ItemClassification.trap in item.classification:
                    trap.append(name)
                elif ItemClassification.useful in item.classification:
                    useful.append(name)
                else:
                    filler.append(name)
            except Exception:
                filler.append(name)  # fallback if create_item fails

        total_hintable = len(progression) + len(useful) + len(filler) + len(trap)
        if total_hintable:
            summary_lines.append(f"Hintable items ({total_hintable}):")
            summary_lines.append("  Use: !hint <item name>  in the AP text client")
            summary_lines.append("")

            for section_name, bucket in [
                ("Progression", progression),
                ("Useful",      useful),
                ("Filler",      filler),
                ("Trap",        trap),
            ]:
                if bucket:
                    summary_lines.append(f"  -- {section_name} ({len(bucket)}) " + "-" * max(0, 43 - len(section_name)))
                    for name in bucket:
                        summary_lines.append(f"    {name}")
                    summary_lines.append("")

        if blacklist:
            summary_lines.append(f"  Non-hintable ({len(blacklist)} items excluded by the game world):")
            for name in sorted(blacklist):
                summary_lines.append(f"    {name}")
            summary_lines.append("")

    if current_state.all_items:
        summary_lines.append("Items Received:")
        for name, count in sorted(current_state.all_items.items()):
            if name not in current_state.prog_items:
                summary_lines.append(f"  {count}x  {name}")
        summary_lines.append("")

    if current_state.prog_items:
        summary_lines.append("Progression Items Received:")
        for name, count in sorted(current_state.prog_items.items()):
            summary_lines.append(f"  {count}x  {name}")
        summary_lines.append("")

    if current_state.events:
        summary_lines.append("Events reached:")
        for ev in sorted(current_state.events):
            summary_lines.append(f"  {ev}")
        summary_lines.append("")

    # ── Hints ─────────────────────────────────────────────────────────────────
    hint_key  = f"_read_hints_{getattr(ctx, 'team', None)}_{getattr(ctx, 'slot', None)}"
    raw_hints = ctx.stored_data.get(hint_key, [])
    if raw_hints:
        from NetUtils import HintStatus

        STATUS_LABEL = {
            HintStatus.HINT_FOUND:       "Found",
            HintStatus.HINT_UNSPECIFIED: "Unspecified",
            HintStatus.HINT_NO_PRIORITY: "No Priority",
            HintStatus.HINT_AVOID:       "Avoid",
            HintStatus.HINT_PRIORITY:    "Priority",
        }

        hints_lines.append("=" * 60)
        hints_lines.append("Hints")
        hints_lines.append("=" * 60)

        in_logic_ids = set(ctx.tracker_core.locations_available
                           if getattr(ctx, "tracker_core", None) else [])

        for hint in raw_hints:
            recv_player = ctx.player_names.get(hint["receiving_player"],
                                               str(hint["receiving_player"]))
            find_player = ctx.player_names.get(hint["finding_player"],
                                               str(hint["finding_player"]))

            recv_game = ctx.slot_info.get(hint["receiving_player"])
            recv_game = recv_game.game if recv_game else ctx.game
            item_name = ctx.item_names.lookup_in_game(hint["item"], recv_game)

            find_game = ctx.slot_info.get(hint["finding_player"])
            find_game = find_game.game if find_game else ctx.game
            loc_name  = ctx.location_names.lookup_in_game(hint["location"], find_game)

            status_val = hint.get("status")
            if not status_val:
                status_val = (HintStatus.HINT_FOUND if hint.get("found")
                              else HintStatus.HINT_UNSPECIFIED)
            status_str    = STATUS_LABEL.get(status_val, "Unknown")
            in_logic_str  = ("Found" if status_val == HintStatus.HINT_FOUND
                             else "In Logic" if hint["location"] in in_logic_ids
                             else "Not Found")

            hints_lines.append(f"{recv_player}'s {item_name} is in {find_player}'s "
                                f"{loc_name} as {status_str} ({in_logic_str})")

        hints_lines.append("")

    # ── Checks ────────────────────────────────────────────────────────────────
    from worlds.tracker.TrackerCore import TrackerLogLineGroup

    GROUP_HEADING: dict = {
        TrackerLogLineGroup.DEFAULT:           "In Logic",
        TrackerLogLineGroup.HINTED:            "Hinted (In Logic)",
        TrackerLogLineGroup.GLITCHED:          "Glitched Logic",
        TrackerLogLineGroup.HINTED_GLITCHED:   "Hinted (Glitched Logic)",
        TrackerLogLineGroup.EXCLUDED:          "Excluded",
        TrackerLogLineGroup.EXCLUDED_GLITCHED: "Excluded (Glitched)",
        TrackerLogLineGroup.UNCONNECTED:       "Unconnected Entrances",
        TrackerLogLineGroup.UT_ERROR:          "Errors",
        TrackerLogLineGroup.UT_STATUS:         "Status",
    }

    checks_lines.append("=" * 60)
    checks_lines.append("Checks")
    checks_lines.append("=" * 60)
    checks_lines.append("")

    written_any = False
    for priority in sorted(tracker_core.log_lines.keys()):
        group_lines = tracker_core.log_lines[priority]
        if not group_lines:
            continue
        group   = group_lines[0].group
        heading = GROUP_HEADING.get(group, str(group))
        checks_lines.append(f"-- {heading} ({len(group_lines)}) " + "-" * max(0, 47 - len(heading)))
        seen_regions: set[str] = set()
        for log_line in group_lines:
            clean = _strip_markup(tracker_core.log_line_to_readable_string(log_line))
            if tracker_core.output_format == "Region":
                if log_line.region_label in seen_regions:
                    continue
                seen_regions.add(log_line.region_label)
            checks_lines.append(f"  {clean}")
            written_any = True
        checks_lines.append("")

    if not written_any:
        checks_lines.append("(No locations to display - all accessible locations may already be checked.)")
        checks_lines.append("")

    # ── Completed Checks ──────────────────────────────────────────────────────
    completed = sorted(
        ctx.location_names.lookup_in_game(loc_id)
        for loc_id in getattr(ctx, "checked_locations", set())
    )
    if completed:
        checks_lines.append(f"-- Completed Checks ({len(completed)}) " + "-" * 28)
        for name in completed:
            checks_lines.append(f"  {name}")
        checks_lines.append("")

    # ── Assemble in order: Summary → Hints → Checks ───────────────────────────
    lines += summary_lines
    lines += hints_lines
    lines += checks_lines

    # ── Easter egg ────────────────────────────────────────────────────────────
    if "nichi" in slot.lower():
        lines.append("I love you <3 (This is an easter egg only for my wife Nichi)")
        lines.append("")

    lines.append("=" * 60)
    lines.append("End of export")
    lines.append("=" * 60)
    return lines


def _write_export(out_path: str, lines: list[str]) -> None:
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        logger.debug(f"Tracker auto-exported to: {out_path}")
    except OSError as exc:
        logger.error(f"export_tracker: could not write file - {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# Auto-export patch
#
# We need to wrap ctx.updateTracker() on the live context instance.
# The only guaranteed moment when both (a) everything is loaded and (b) we
# have access to the ctx instance is inside TrackerCommandProcessor.__init__,
# which does:
#
#   for name, function in UT_FUNCTIONS.items():   ← iterates our dict
#       ...register command...
#
# We subclass dict so that .items() runs our patch as a side-effect, pulling
# the ctx instance out of the caller's local variables via the call stack.
# ─────────────────────────────────────────────────────────────────────────────

def _get_players_folder() -> str:
    """Return the tracker's configured Players folder path."""
    try:
        from worlds.tracker import TrackerWorld
        return str(TrackerWorld.settings.player_files_path)
    except Exception:
        return "Players"


def _get_history_path() -> str:
    # Use .ini extension so the AP generator skips it when scanning the Players folder
    return os.path.join(_get_players_folder(), "History.ini")


def _read_history() -> list[str]:
    """Return slot names recorded in History.txt."""
    path = _get_history_path()
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return [line.strip() for line in f if line.strip()]
    except Exception:
        pass
    return []


def _record_to_history(slot_name: str) -> None:
    """Append slot_name to History.txt if not already present."""
    if not slot_name or slot_name == "Archipelago":
        return
    existing = _read_history()
    if slot_name in existing:
        return
    try:
        path = _get_history_path()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(slot_name + "\n")
        logger.debug(f"tracker_addons: recorded '{slot_name}' to History.txt")
    except Exception as exc:
        logger.error(f"tracker_addons: could not write History.txt - {exc}")


def _build_hintable_data(current_world):
    """Build progression/useful/filler/trap item buckets from current world."""
    from BaseClasses import ItemClassification
    
    blacklist = getattr(current_world, "hint_blacklist", frozenset()) if current_world else frozenset()
    progression, useful, filler, trap = [], [], [], []
    
    if current_world:
        for name in sorted(current_world.item_name_to_id.keys()):
            if name in blacklist:
                continue
            try:
                item = current_world.create_item(name)
                if ItemClassification.progression in item.classification:
                    progression.append(name)
                elif ItemClassification.trap in item.classification:
                    trap.append(name)
                elif ItemClassification.useful in item.classification:
                    useful.append(name)
                else:
                    filler.append(name)
            except Exception:
                filler.append(name)
    
    return progression, useful, filler, trap


def _count_hintable_items(ctx, current_state=None, all_items_list=None):
    """Count received and total items for display in hintable tab.
    
    Args:
        ctx: Tracker context
        current_state: Optional CurrentTrackerState from updateTracker (has all_items counter)
        all_items_list: Optional list of all items to count totals (progression + useful + filler + trap)
    
    Returns:
        tuple: (received_counts dict, total_counts dict) where keys are item names
    """
    from collections import Counter
    
    received_counts = Counter()
    total_counts = Counter()
    
    # Use current_state.all_items which is what the export uses for received items
    if current_state and hasattr(current_state, 'all_items'):
        try:
            # all_items is already a Counter of received items
            received_counts = Counter(current_state.all_items)
            logger.info(f"_count_hintable_items: Got {len(received_counts)} received item counts. Sample: {dict(list(received_counts.items())[:5])}")
        except Exception as e:
            logger.debug(f"_count_hintable_items: error reading all_items: {e}")
    
    # PRIMARY: Get total counts from the item pool using player slot
    # Note: Try multiple ways to get player_id since tracker context may not be fully initialized
    try:
        player_id = None
        
        # Try different sources for player_id
        if hasattr(ctx, 'slot') and ctx.slot is not None:
            player_id = ctx.slot
            logger.info(f"_count_hintable_items: Got player_id from ctx.slot = {player_id}")
        elif hasattr(ctx, 'items_received') and ctx.items_received:
            try:
                player_id = ctx.items_received[0].player
                logger.info(f"_count_hintable_items: Got player_id from items_received[0].player = {player_id}")
            except:
                pass
        
        launch_mw = getattr(ctx.tracker_core, 'launch_multiworld', None)
        mw = getattr(ctx.tracker_core, 'multiworld', None)
        
        logger.info(f"_count_hintable_items: Trying itempool - launch_mw={launch_mw is not None}, mw={mw is not None}, player_id={player_id}")
        
        # Try launch_multiworld first
        if launch_mw and player_id and hasattr(launch_mw, 'itempool'):
            for item in launch_mw.itempool:
                if item.player == player_id:
                    total_counts[item.name] += 1
            if len(total_counts) > 0:
                logger.info(f"_count_hintable_items: Got {len(total_counts)} total from launch_multiworld.itempool")
                return received_counts, total_counts
        # Fallback: try multiworld
        if mw and player_id and hasattr(mw, 'itempool'):
            for item in mw.itempool:
                if item.player == player_id:
                    total_counts[item.name] += 1
            if len(total_counts) > 0:
                logger.info(f"_count_hintable_items: Got {len(total_counts)} total from multiworld.itempool")
                return received_counts, total_counts
    except Exception as e:
        logger.info(f"_count_hintable_items: error counting from itempool: {e}")
    
    # FALLBACK: Use all_items_list (from progression + useful + filler + trap)
    if all_items_list:
        for item_name in all_items_list:
            total_counts[item_name] += 1
        logger.info(f"_count_hintable_items: Using all_items_list - got {len(total_counts)} total items")
    
    logger.info(f"_count_hintable_items: Final - received={len(received_counts)}, total={len(total_counts)}")
    
    return received_counts, total_counts


def _build_hintable_display_data(progression, useful, filler, trap, received_counts=None, total_counts=None):
    """Build display data with section headers and items, showing count of received items.
    
    For Progression and Useful items, shows [received] count. Items not received show [0].
    """
    _SECTION_COLORS = {
        "Progression": "AF99EF",
        "Useful":      "6D8BE8",
        "Filler":      "00EEEE",
        "Trap":        "FA8072",
    }
    
    data = []
    for section_name, bucket in [
        ("Progression", progression),
        ("Useful",      useful),
        ("Filler",      filler),
        ("Trap",        trap),
    ]:
        if bucket:
            color = _SECTION_COLORS.get(section_name, "FFFFFF")
            data.append({"text": f"[color={color}][b]-- {section_name} ({len(bucket)})[/b][/color]", "is_header": True})
            for name in bucket:
                # Show counts for Progression and Useful items
                show_counts = section_name in ("Progression", "Useful")
                
                if show_counts:
                    recv = received_counts.get(name, 0) if received_counts else 0
                    display_text = f"{name} [{recv}]"
                else:
                    display_text = name
                    
                data.append({"text": display_text, "is_header": False, "item_name": name})
            data.append({"text": "", "is_header": True})
    
    if not data:
        data = [{"text": "Connect to a game to see hintable items.", "is_header": True}]
    
    return data


def _refresh_hintable_tab(ctx, current_state=None) -> None:
    """Rebuild the hintable items list when new data arrives (called from update loop).
    
    Args:
        ctx: Tracker context
        current_state: CurrentTrackerState from updateTracker (has pre-computed all_items counts)
    """
    rv = getattr(ctx, "_hintable_rv", None)
    header = getattr(ctx, "_hintable_header", None)
    
    if rv is None or header is None:
        return
    
    try:
        # Get current world and items
        current_world = ctx.tracker_core.get_current_world()
        progression, useful, filler, trap = _build_hintable_data(current_world)
        
        # Use provided current_state or get new one (avoid infinite recursion)
        if current_state is None:
            current_state = getattr(ctx, '_last_tracker_state', None)
        
        # Build complete list of all items for total counts
        all_items_list = list(progression) + list(useful) + list(filler) + list(trap)
        
        # Count items - pass all_items_list so we can build total_counts from it
        received_counts, total_counts = _count_hintable_items(ctx, current_state=current_state, all_items_list=all_items_list)
        
        # Build display data
        data = _build_hintable_display_data(progression, useful, filler, trap, received_counts, total_counts)
        
        total = len(progression) + len(useful) + len(filler) + len(trap)
        
        if not data:
            data = [{"text": "No hintable items found"}]
        
        # Update the RecycleView
        ctx._hintable_full_data = list(data)
        
        # Reapply search filter if active
        search = getattr(ctx, "_hintable_search", None)
        query = search.text.strip().lower() if search else ""
        if query:
            rv.data = [
                r for r in ctx._hintable_full_data
                if query in r.get("text", "").lower()
            ]
        else:
            rv.data = data
        
        # Update header
        header.text = f"Hintable Items ({total})  —  use: !hint <item name>"
        logger.debug(f"tracker_addons: Hintable Items tab refreshed ({total} items, {len(received_counts)} received)")
    except Exception as exc:
        logger.debug(f"tracker_addons: hintable tab refresh error: {exc}")


# Inject refresh into the main update loop
_original_update_tracker = None


def _install_hintable_patch(ctx) -> None:
    """Install the hintable tab refresh into the update loop."""
    global _original_update_tracker
    
    if _original_update_tracker is None and hasattr(ctx, 'updateTracker'):
        _original_update_tracker = ctx.updateTracker
        # Create a closure that captures ctx
        def wrapper():
            result = _original_update_tracker()
            ctx._last_tracker_state = result
            try:
                if hasattr(ctx, '_hintable_rv') and ctx._hintable_rv:
                    _refresh_hintable_tab(ctx, current_state=result)
            except Exception as e:
                logger.debug(f"Error refreshing hintable tab after update: {e}")
            return result
        ctx.updateTracker = wrapper
        logger.debug("tracker_addons: installed hintable tab patch on ctx.updateTracker")


def _add_hintable_tab(ctx) -> None:
    """Build and add a 'Hintable Items' tab to the tracker UI."""
    logger.debug("tracker_addons: _add_hintable_tab START")
    
    import time
    from kivy.uix.boxlayout import BoxLayout
    from kivy.metrics import dp
    from kivy.lang import Builder
    from kvui import MDLabel, MDRecycleView, SelectableLabel, SelectableRecycleBoxLayout, MDTextField
    from kivymd.app import MDApp

    current_world = ctx.tracker_core.get_current_world()
    progression, useful, filler, trap = _build_hintable_data(current_world)

    total = len(progression) + len(useful) + len(filler) + len(trap)
    logger.debug(f"tracker_addons: _add_hintable_tab building data - total items: {total}")

    # Compute item counts - no current_state available on initial creation
    logger.debug("tracker_addons: _add_hintable_tab calling _count_hintable_items")
    received_counts, total_counts = _count_hintable_items(ctx, current_state=None)
    
    logger.debug(f"tracker_addons: _add_hintable_tab computed {len(received_counts)} received, {len(total_counts)} total item counts")

    # Build data list with section headers interleaved (now with counts)
    data = _build_hintable_display_data(progression, useful, filler, trap, received_counts, total_counts)

    # Load the KV rule once — mirrors TrackerView exactly, but uses
    # HintableLabel as viewclass so we can override click behaviour.
    if not hasattr(_add_hintable_tab, "_kv_loaded"):
        Builder.load_string("""
<HintableItemsView>:
    viewclass: 'HintableLabel'
    scroll_y: 1
    scroll_type: ["content", "bars"]
    bar_width: dp(12)
    effect_cls: "ScrollEffect"
    SelectableRecycleBoxLayout:
        default_size: None, dp(20)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
        spacing: dp(3)
<HintableLabel>:
    size_hint: 1, None
    markup: True
    theme_text_color: "Custom"
    text_color: 1, 1, 1, 1
    canvas.before:
        Color:
            rgba: (self.theme_cls.primaryColor[0], self.theme_cls.primaryColor[1], self.theme_cls.primaryColor[2], .3) if self.selected else self.theme_cls.surfaceContainerLowestColor
        Rectangle:
            size: self.size
            pos: self.pos
""")
        _add_hintable_tab._kv_loaded = True

    class HintableLabel(SelectableLabel):
        """SelectableLabel that sends hint command on double-click."""

        def on_touch_down(self, touch):
            if not self.collide_point(*touch.pos):
                return super().on_touch_down(touch)
            
            # Strip markup to get plain text
            try:
                from kivy.core.text.markup import MarkupLabel as ML
                temp = ML(text=self.text).markup
                plain = "".join(p for p in temp if not p.startswith("["))
            except Exception:
                plain = self.text
            plain = plain.replace("&amp;", "&").replace("&bl;", "[").replace("&br;", "]").strip()
            
            # If there are counts in format "ItemName (recv/total)", extract just the item name
            if " (" in plain and plain.endswith(")"):
                plain = plain.rsplit(" (", 1)[0].strip()

            # Skip header rows (section titles start with "--")
            if plain.startswith("--") or not plain:
                return super().on_touch_down(touch)

            # Check for double-click
            now = time.time()
            last_touch_time = getattr(self, '_last_touch_time', 0)
            last_touch_pos = getattr(self, '_last_touch_pos', None)
            
            is_double_click = (now - last_touch_time < 0.3 and 
                               last_touch_pos and
                               abs(touch.x - last_touch_pos[0]) < 20 and
                               abs(touch.y - last_touch_pos[1]) < 20)
            
            self._last_touch_time = now
            self._last_touch_pos = (touch.x, touch.y)
            
            if is_double_click:
                # Double-click detected - send hint command
                try:
                    app = MDApp.get_running_app()
                    
                    # Submit the hint command directly via the command processor
                    hint_command = f"!hint {plain}"
                    app.commandprocessor(hint_command)
                    
                    _show_toast(f"Hinting for: {plain}", "00FF7F")
                    return True
                except Exception as exc:
                    logger.debug(f"Double-click hint error: {exc}")
                    _show_toast(f"Hint failed: {str(exc)[:40]}", "FF6B6B")
                    return True
            else:
                # Single click - just highlight the row (no fill/copy)
                if self.selected:
                    self.parent.clear_selection()
                else:
                    self.parent.select_with_touch(self.index, touch)
                return True

    class HintableItemsView(MDRecycleView):
        pass

    layout = BoxLayout(orientation="vertical")

    header = MDLabel(
        text=f"Hintable Items ({total if total else '—'})  —  use: !hint <item name>",
        size_hint_y=None,
        height=dp(30),
        halign="center",
    )

    rv = HintableItemsView()
    rv.data = data
    ctx._hintable_full_data = list(data)  # unfiltered copy

    # Search box at the bottom of the tab
    hintable_search = MDTextField(
        hint_text="Filter items...",
        size_hint_y=None,
        height=dp(36),
    )

    def on_hintable_search(instance, value):
        query = value.strip().lower()
        rv.data = (
            [r for r in ctx._hintable_full_data
             if query in _strip_markup(r["text"]).lower()]
            if query else list(ctx._hintable_full_data)
        )

    hintable_search.bind(text=on_hintable_search)
    ctx._hintable_search = hintable_search

    layout.add_widget(header)
    layout.add_widget(rv)
    layout.add_widget(hintable_search)

    ctx._hintable_rv     = rv
    ctx._hintable_header = header
    ctx.ui.add_client_tab("Hintable Items", layout)
    logger.debug("tracker_addons: Hintable Items tab added.")
    
    # Install the patch to refresh hintable tab whenever updateTracker is called
    _install_hintable_patch(ctx)





def _add_summary_tab(ctx) -> None:
    """Build and add a live-updating Summary tab to the tracker UI."""
    from kivy.uix.boxlayout import BoxLayout
    from kivy.uix.gridlayout import GridLayout
    from kivy.uix.anchorlayout import AnchorLayout
    from kivy.metrics import dp
    from kvui import MDLabel
    from kivymd.uix.button import MDButton, MDButtonText
    from kivymd.uix.menu import MDDropdownMenu
    from kivymd.uix.dropdownitem import MDDropDownItem, MDDropDownItemText

    layout = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))

    # Each row: left label (key) + right label (value)
    grid = GridLayout(cols=2, spacing=(dp(8), dp(6)), size_hint_y=None)
    grid.bind(minimum_height=grid.setter("height"))

    def make_key(text):
        lbl = MDLabel(
            text=text,
            size_hint_y=None,
            height=dp(28),
            halign="right",
            bold=True,
        )
        return lbl

    def make_val(text="—"):
        lbl = MDLabel(
            text=text,
            size_hint_y=None,
            height=dp(28),
            halign="left",
            markup=True,
        )
        return lbl

    lbl_checked    = make_val()
    lbl_in_logic   = make_val()
    lbl_hint_cost  = make_val()
    lbl_hint_pts   = make_val()
    lbl_next_hint  = make_val()
    lbl_go_mode    = make_val()

    for key, val in [
        ("Locations checked :", lbl_checked),
        ("In logic :",          lbl_in_logic),
        ("Hint cost :",         lbl_hint_cost),
        ("Hint points :",       lbl_hint_pts),
        ("Checks for next hint :", lbl_next_hint),
        ("Go mode :",           lbl_go_mode),
    ]:
        grid.add_widget(make_key(key))
        grid.add_widget(val)

    layout.add_widget(grid)

    # Export Details button — wrapped in AnchorLayout to centre it
    from kivymd.uix.button import MDButton, MDButtonText
    from kivy.uix.anchorlayout import AnchorLayout
    from kivy.metrics import dp as _dp

    def on_export(instance):
        try:
            current_state = ctx.updateTracker()
            _write_export(_get_auto_export_path(ctx), _build_export_lines(ctx, current_state))
            out = _get_auto_export_path(ctx)
            logger.info(f"Exported to: {out}")
        except Exception as exc:
            logger.error(f"Export Details error: {exc}")

    export_btn = MDButton(
        MDButtonText(text="Export Details"),
        style="filled",
        size_hint=(None, None),
        size=(_dp(160), _dp(40)),
    )
    export_btn.bind(on_release=on_export)

    anchor = AnchorLayout(
        anchor_x="center",
        anchor_y="top",
        size_hint_y=None,
        height=_dp(56),
        padding=[0, _dp(8), 0, 0],
    )
    anchor.add_widget(export_btn)

    # Settings button
    settings_btn = MDButton(
        MDButtonText(text="Settings"),
        style="outlined",
        size_hint=(None, None),
        size=(_dp(160), _dp(40)),
    )

    settings_anchor = AnchorLayout(
        anchor_x="center",
        anchor_y="top",
        size_hint_y=None,
        height=_dp(56),
        padding=[0, 0, 0, 0],
    )
    settings_anchor.add_widget(settings_btn)
    layout.add_widget(anchor)
    layout.add_widget(settings_anchor)

    # ── Settings overlay panel (same pattern as Location Lookup detail) ────────
    from kivy.uix.floatlayout import FloatLayout
    from kivy.graphics import Color as _Color, Rectangle as _Rect
    from kivymd.uix.selectioncontrol import MDCheckbox
    from kivymd.uix.button import MDIconButton

    # The summary tab root needs to be a FloatLayout so the overlay can cover it
    wrapper = FloatLayout()

    layout.size_hint = (1, 1)
    layout.pos_hint = {"x": 0, "y": 0}
    wrapper.add_widget(layout)

    # Ensure wrapper always matches its parent size so hit-testing is correct
    def _sync_wrapper_size(inst, val):
        wrapper.size = val
    def _sync_wrapper_pos(inst, val):
        wrapper.pos = val

    # Settings panel
    settings_panel = BoxLayout(
        orientation="vertical",
        size_hint=(1, 1),
        pos_hint={"x": 0, "y": 0},
        padding=(_dp(12), _dp(8)),
        spacing=_dp(10),
    )
    with settings_panel.canvas.before:
        _Color(0.1, 0.1, 0.1, 1)
        _settings_bg = _Rect(size=settings_panel.size, pos=settings_panel.pos)
    settings_panel.bind(
        size=lambda inst, val: setattr(_settings_bg, "size", val),
        pos=lambda inst, val: setattr(_settings_bg, "pos", val),
    )

    # Header: "Settings" title + X close button
    settings_header = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=_dp(36),
    )
    settings_title = MDLabel(
        text="[b]Settings[/b]",
        size_hint=(1, None),
        height=_dp(36),
        halign="left",
        markup=True,
    )
    settings_close = MDIconButton(
        icon="close",
        size_hint=(None, None),
        size=(_dp(36), _dp(36)),
    )
    settings_header.add_widget(settings_title)
    settings_header.add_widget(settings_close)
    settings_panel.add_widget(settings_header)

    from kivymd.uix.divider import MDDivider
    settings_panel.add_widget(MDDivider(size_hint_y=None, height=_dp(1)))

    # ── Sound rows — one per bundled sound ──
    from kivy.uix.button import Button as _PlainButton

    # MDButton subclass with hover effect disabled
    class _NoHoverMDButton(MDButton):
        def on_enter(self, *args): pass
        def on_leave(self, *args): pass

    def _make_test_btn(on_press_fn):
        btn = _NoHoverMDButton(
            MDButtonText(text="▶ Test"),
            style="filled",
            size_hint=(None, None),
            size=(_dp(80), _dp(36)),
        )
        btn.bind(on_release=on_press_fn)
        return btn

    def _make_sound_row(label_text, sound_attr):
        """Build a row: Label | ▶ Test button"""
        row = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=_dp(40),
            spacing=_dp(6),
        )
        lbl = MDLabel(
            text=label_text,
            size_hint=(1, None),
            height=_dp(40),
            halign="left",
        )
        def _play_test(inst, attr=sound_attr):
            snd = getattr(ctx, attr, None)
            if snd:
                try:
                    snd.stop()
                    snd.play()
                except Exception:
                    pass
        row.add_widget(lbl)
        row.add_widget(_make_test_btn(_play_test))
        return row

    # Check sound (with toggle)
    sound_row = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=_dp(40),
        spacing=_dp(6),
    )
    sound_label = MDLabel(
        text="Check sound",
        size_hint=(1, None),
        height=_dp(40),
        halign="left",
    )
    sound_checkbox = MDCheckbox(
        active=getattr(ctx, "_check_sound_enabled", True),
        size_hint=(None, None),
        size=(_dp(40), _dp(40)),
    )

    def on_sound_toggle(instance, value):
        ctx._check_sound_enabled = value
        _save_settings({
            "check_sound_enabled":   str(value).lower(),
            "fanfare_sound_enabled": str(getattr(ctx, "_fanfare_sound_enabled", True)).lower(),
            "custom_export_path":    getattr(ctx, "_custom_export_path", ""),
        })

    sound_checkbox.bind(active=on_sound_toggle)
    ctx._check_sound_enabled = getattr(ctx, "_check_sound_enabled", True)

    def _play_check_test(inst):
        snd = getattr(ctx, "_check_sound", None)
        if snd:
            try: snd.stop(); snd.play()
            except Exception: pass

    sound_row.add_widget(sound_label)
    sound_row.add_widget(sound_checkbox)
    sound_row.add_widget(_make_test_btn(_play_check_test))
    settings_panel.add_widget(sound_row)

    # Goal fanfare (with toggle + test button)
    fanfare_row = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=_dp(40),
        spacing=_dp(6),
    )
    fanfare_label = MDLabel(
        text="Goal fanfare",
        size_hint=(1, None),
        height=_dp(40),
        halign="left",
    )
    fanfare_checkbox = MDCheckbox(
        active=getattr(ctx, "_fanfare_sound_enabled", True),
        size_hint=(None, None),
        size=(_dp(40), _dp(40)),
    )

    def on_fanfare_toggle(instance, value):
        ctx._fanfare_sound_enabled = value
        _save_settings({
            "check_sound_enabled":   str(getattr(ctx, "_check_sound_enabled", True)).lower(),
            "fanfare_sound_enabled": str(value).lower(),
            "custom_export_path":    getattr(ctx, "_custom_export_path", ""),
        })

    fanfare_checkbox.bind(active=on_fanfare_toggle)
    ctx._fanfare_sound_enabled = getattr(ctx, "_fanfare_sound_enabled", True)

    def _play_fanfare_test(inst):
        snd = getattr(ctx, "_fanfare_sound", None)
        if snd:
            try: snd.stop(); snd.play()
            except Exception: pass

    fanfare_row.add_widget(fanfare_label)
    fanfare_row.add_widget(fanfare_checkbox)
    fanfare_row.add_widget(_make_test_btn(_play_fanfare_test))
    settings_panel.add_widget(fanfare_row)

    # ── Custom export path row ──
    from kvui import MDTextField
    export_path_label = MDLabel(
        text="Custom Export Report Path:",
        size_hint_y=None,
        height=_dp(24),
        halign="left",
        bold=True,
    )
    export_path_row = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=_dp(40),
        spacing=_dp(6),
    )
    export_path_input = MDTextField(
        text=getattr(ctx, "_custom_export_path", ""),
        hint_text="Leave empty to use default folder...",
        size_hint=(1, None),
        height=_dp(40),
    )
    save_path_btn = _NoHoverMDButton(
        MDButtonText(text="Save"),
        style="filled",
        size_hint=(None, None),
        size=(_dp(70), _dp(40)),
    )

    def on_save_path(instance):
        path = export_path_input.text.strip()
        ctx._custom_export_path = path
        _save_settings({
            "check_sound_enabled":   str(getattr(ctx, "_check_sound_enabled", True)).lower(),
            "fanfare_sound_enabled": str(getattr(ctx, "_fanfare_sound_enabled", True)).lower(),
            "custom_export_path":    path,
        })
        logger.info(f"tracker_addons: custom export path set to: {path or '(default)'}")

    save_path_btn.bind(on_release=on_save_path)
    export_path_row.add_widget(export_path_input)
    export_path_row.add_widget(save_path_btn)

    settings_panel.add_widget(export_path_label)
    settings_panel.add_widget(export_path_row)

    # Spacer
    settings_panel.add_widget(BoxLayout())

    def _open_settings(instance=None):
        if not settings_panel.parent:
            wrapper.add_widget(settings_panel)
            layout.disabled = True

    def _close_settings(instance=None):
        if settings_panel.parent:
            wrapper.remove_widget(settings_panel)
            layout.disabled = False

    settings_btn.bind(on_release=_open_settings)
    settings_close.bind(on_release=_close_settings)

    # ── Slot switcher ─────────────────────────────────────────────────────────
    selected_slot = {"name": None}

    switcher_label = MDLabel(
        text="Switch Slot:",
        size_hint_y=None,
        height=_dp(24),
        halign="left",
        bold=True,
        padding=[_dp(12), 0],
    )

    switcher_row = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=_dp(44),
        spacing=_dp(8),
        padding=[_dp(12), _dp(4)],
    )

    slot_dropdown_item = MDDropDownItem(size_hint_x=1)
    slot_dropdown_item_text = MDDropDownItemText(text="Select slot...")
    slot_dropdown_item.add_widget(slot_dropdown_item_text)

    slot_menu = MDDropdownMenu(caller=slot_dropdown_item, width_mult=4)

    def open_slot_menu(instance):
        # Read slot names from YAML files in the tracker's Players folder
        yaml_names: set[str] = set()
        try:
            import os
            players_path = _get_players_folder()
            if os.path.isdir(players_path):
                import yaml as _yaml
                for fname in os.listdir(players_path):
                    if fname.lower().endswith((".yaml", ".yml")):
                        try:
                            with open(os.path.join(players_path, fname), encoding="utf-8") as f:
                                doc = _yaml.safe_load(f)
                            if isinstance(doc, dict) and "name" in doc:
                                name = str(doc["name"]).strip()
                                if name:
                                    yaml_names.add(name)
                        except Exception:
                            pass
        except Exception:
            pass

        # Also include names from History.txt
        history_names: set[str] = set(_read_history())
        known_names = yaml_names | history_names

        from NetUtils import SlotType
        slots = []
        if ctx.slot_info:
            for slot_id, slot_data in ctx.slot_info.items():
                if hasattr(slot_data, "type") and slot_data.type == SlotType.spectator:
                    continue
                name = slot_data.name if hasattr(slot_data, "name") else str(slot_data[0])
                game = slot_data.game if hasattr(slot_data, "game") else str(slot_data[1])
                if name and name != "Archipelago":
                    # Include if YAML or history match (or no known names at all)
                    if not known_names or name in known_names:
                        # Tag history-only entries so the user knows
                        tag = " [history]" if name in history_names and name not in yaml_names else ""
                        slots.append((name, game, tag))
        if not slots:
            slots = [("No matching slots found", "", "")]

        menu_items = []
        for name, game, tag in sorted(slots):
            label = f"{name}  [{game}]{tag}" if game else f"{name}{tag}"
            menu_items.append({
                "text": label,
                "on_release": lambda n=name, lbl=label: (
                    selected_slot.update({"name": n}),
                    slot_dropdown_item_text.__setattr__("text", lbl),
                    slot_menu.dismiss(),
                ),
            })
        slot_menu.items = menu_items
        slot_menu.open()

    slot_dropdown_item.bind(on_release=open_slot_menu)

    def on_switch(instance):
        new_slot = selected_slot.get("name")
        if not new_slot:
            logger.info("Select a slot first.")
            return
        if not ctx.server:
            logger.info("Not connected to a server.")
            return

        # Get the bare host:port the user originally typed in the connect bar.
        # ctx.server_connect_bar.text is the most reliable source — it's what
        # the user typed and is not modified by our code.
        raw_bar = ""
        try:
            if ctx.ui and hasattr(ctx.ui, "server_connect_bar"):
                raw_bar = ctx.ui.server_connect_bar.text.strip()
        except Exception:
            pass

        # Strip any existing SlotName@ or SlotName:password@ prefix
        if "@" in raw_bar:
            host_part = raw_bar.split("@", 1)[1]
        else:
            host_part = raw_bar

        # Also strip wss:// / ws:// if present
        for prefix in ("wss://", "ws://"):
            if host_part.startswith(prefix):
                host_part = host_part[len(prefix):]
                break

        if not host_part:
            # Fallback: extract from server_address
            addr = getattr(ctx, "server_address", "") or ""
            if "@" in addr:
                host_part = addr.split("@", 1)[1]
            else:
                host_part = addr
            for prefix in ("wss://", "ws://"):
                if host_part.startswith(prefix):
                    host_part = host_part[len(prefix):]
                    break

        logger.info(f"Switching to slot: {new_slot} @ {host_part}")
        from Utils import async_start

        async def _switch():
            # Reset toast state before switching
            ctx._toast_initialized      = False
            ctx._toast_prev_checked     = set()
            ctx._toast_prev_items_count = 0
            await ctx.disconnect(allow_autoreconnect=True)
            # After disconnect, reset_server_state has cleared items_received and checked_locations
            # Re-zero the counts so the Connected/ReceivedItems seed starts from 0
            ctx._toast_prev_checked     = set()
            ctx._toast_prev_items_count = 0
            # Set auth/username so get_username() uses these without prompting
            ctx.username = new_slot
            ctx.auth     = new_slot
            # Keep the connect bar showing the bare host:port
            try:
                if ctx.ui and hasattr(ctx.ui, "server_connect_bar"):
                    ctx.ui.server_connect_bar.text = host_part
            except Exception:
                pass
            await ctx.connect(host_part)

        async_start(_switch())

    switch_btn = MDButton(
        MDButtonText(text="Switch"),
        style="filled",
        size_hint=(None, None),
        size=(_dp(90), _dp(36)),
    )
    switch_btn.bind(on_release=on_switch)

    switcher_row.add_widget(slot_dropdown_item)
    switcher_row.add_widget(switch_btn)

    layout.add_widget(MDLabel(size_hint_y=None, height=_dp(4)))
    layout.add_widget(switcher_label)
    layout.add_widget(switcher_row)

    hint_text = ("** Only YAMLs in the Players folder and previously connected slots will appear. "
                 "If you do not see the slot you want, either connect to it manually or install "
                 "the YAML file in the Players folder in your Archipelago installation folder.")
    hint_label = MDLabel(
        text=hint_text,
        size_hint_y=None,
        height=_dp(56),
        halign="left",
        theme_text_color="Custom",
        text_color=(0.6, 0.6, 0.6, 1),
        padding=[_dp(12), _dp(4)],
    )
    hint_label.markup = True
    layout.add_widget(hint_label)
    layout.add_widget(BoxLayout())  # spacer fills rest of tab

    # Store references for refresh
    ctx._summary_labels = {
        "checked":   lbl_checked,
        "in_logic":  lbl_in_logic,
        "hint_cost": lbl_hint_cost,
        "hint_pts":  lbl_hint_pts,
        "next_hint": lbl_next_hint,
        "go_mode":   lbl_go_mode,
    }

    ctx.ui.add_client_tab("Summary", wrapper)

    # Sync wrapper size to parent so layout fills correctly
    from kivy.clock import Clock as _Clock
    def _bind_wrapper_size(dt):
        parent = wrapper.parent
        if parent:
            parent.bind(size=lambda inst, val: setattr(wrapper, "size", val))
            wrapper.size = parent.size
    _Clock.schedule_once(_bind_wrapper_size, 0.5)
    logger.debug("tracker_addons: Summary tab added.")


def _refresh_summary_tab(ctx, current_state) -> None:
    """Update the Summary tab labels with current tracker state."""
    labels = getattr(ctx, "_summary_labels", None)
    if not labels:
        return

    total_locs   = len(getattr(ctx, "server_locations", []))
    checked_locs = len(getattr(ctx, "checked_locations", set()))
    in_logic     = len(current_state.in_logic_locations)

    labels["checked"].text  = f"{checked_locs} / {total_locs}"
    labels["in_logic"].text = str(in_logic)

    hint_cost_pct = getattr(ctx, "hint_cost", None)
    hint_points   = getattr(ctx, "hint_points", None)
    check_points  = getattr(ctx, "check_points", 1)

    if hint_cost_pct is None or total_locs == 0:
        labels["hint_cost"].text = "—"
        labels["hint_pts"].text  = "—"
        labels["next_hint"].text = "—"
    elif hint_cost_pct == 0:
        labels["hint_cost"].text = "Free"
        labels["hint_pts"].text  = str(hint_points) if hint_points is not None else "—"
        labels["next_hint"].text = "—"
    else:
        cost_per_hint = max(1, int(hint_cost_pct * 0.01 * total_locs))
        labels["hint_cost"].text = f"{cost_per_hint} pts  ({hint_cost_pct}% of {total_locs})"

        if hint_points is not None:
            can_afford = hint_points // cost_per_hint
            labels["hint_pts"].text = f"{hint_points}  (can afford {can_afford})"
            checks_needed = max(0, cost_per_hint - hint_points)
            if checks_needed > 0 and check_points:
                locs_for_next = -(-checks_needed // check_points)
                labels["next_hint"].text = str(locs_for_next)
            else:
                labels["next_hint"].text = "0  (you can hint now!)"
        else:
            labels["hint_pts"].text  = "—"
            labels["next_hint"].text = "—"

    # Go mode — red for No, light blue for Yes, yellow for Glitched
    tracker_core  = ctx.tracker_core
    current_world = tracker_core.get_current_world()
    if current_world and current_state.state:
        mw = tracker_core.multiworld
        if mw.has_beaten_game(current_state.state, current_world.player):
            labels["go_mode"].text = "[color=00BFFF]Yes[/color]"
        elif (current_state.glitches_state and
              mw.has_beaten_game(current_state.glitches_state, current_world.player)):
            labels["go_mode"].text = "[color=FFFF00]Glitched[/color]"
        else:
            labels["go_mode"].text = "[color=FF3030]No[/color]"
    else:
        labels["go_mode"].text = "—"


def _add_tracker_page_search(ctx) -> None:
    """Inject a search box and double-click navigation into the Tracker Page tab."""
    from kivy.metrics import dp
    from kvui import MDTextField, SelectableLabel
    from kivy.lang import Builder

    tracker_page = ctx.tracker_page
    if tracker_page is None:
        return

    # --- Double-click label for Tracker Page rows ---
    if not hasattr(_add_tracker_page_search, "_kv_loaded"):
        Builder.load_string("""
<TrackerRowLabel>:
    size_hint: 1, None
    markup: True
    theme_text_color: "Custom"
    text_color: 1, 1, 1, 1
    canvas.before:
        Color:
            rgba: (self.theme_cls.primaryColor[0], self.theme_cls.primaryColor[1], self.theme_cls.primaryColor[2], .3) if self.selected else self.theme_cls.surfaceContainerLowestColor
        Rectangle:
            size: self.size
            pos: self.pos
""")
        _add_tracker_page_search._kv_loaded = True

    class TrackerRowLabel(SelectableLabel):
        _last_tap_time = 0

        def on_touch_down(self, touch):
            if self.collide_point(*touch.pos):
                import time
                now = time.time()
                if now - self._last_tap_time < 0.35:
                    # Double-click detected — navigate to Location Lookup
                    try:
                        _navigate_to_location_lookup(self.text, ctx)
                    except Exception:
                        pass
                    self._last_tap_time = 0
                    return True
                self._last_tap_time = now
            return super().on_touch_down(touch)

    # Swap the viewclass on the tracker RecycleView
    tracker_page.viewclass = TrackerRowLabel

    # Patch refresh_from_data so updateTracker reapplies the filter
    _original_refresh = tracker_page.refresh_from_data

    def _filtered_refresh(*args, **kwargs):
        _original_refresh(*args, **kwargs)
        ctx._tracker_full_data = list(tracker_page.data)
        search = getattr(ctx, "_tracker_search", None)
        if search:
            query = search.text.strip().lower()
            if query:
                tracker_page.data = [
                    row for row in ctx._tracker_full_data
                    if query in _strip_markup(row.get("text", "")).lower()
                ]

    tracker_page.refresh_from_data = _filtered_refresh
    ctx._tracker_full_data = list(tracker_page.data)

    search = MDTextField(
        hint_text="Filter locations...",
        size_hint_y=None,
        height=dp(36),
    )

    def on_tracker_search(instance, value):
        query = value.strip().lower()
        full = ctx._tracker_full_data
        tracker_page.data = (
            [r for r in full if query in _strip_markup(r.get("text", "")).lower()]
            if query else list(full)
        )

    search.bind(text=on_tracker_search)
    ctx._tracker_search = search

    # Add to the bottom of TrackerLayout (tracker_page's parent)
    parent = tracker_page.parent
    if parent is not None:
        parent.add_widget(search)

    logger.debug("tracker_addons: Tracker Page search box added.")


def _navigate_to_location_lookup(row_text: str, ctx) -> None:
    """Switch to the Location Lookup tab and open the detail for the given location."""
    plain = _strip_markup(row_text)
    # Tracker rows can be "Region | Location" or just "Location"
    if " | " in plain:
        plain = plain.split(" | ", 1)[1]
    location_name = plain.strip()
    if not location_name:
        return

    # Verify the location exists in the current world
    current_world = ctx.tracker_core.get_current_world()
    if not current_world:
        return
    if location_name not in current_world.location_name_to_id:
        # Strip alias suffix "(alias)" if present
        if "(" in location_name:
            location_name = location_name[:location_name.rfind("(")].strip()
        if location_name not in current_world.location_name_to_id:
            return

    show_fn = getattr(ctx, "_show_location_detail", None)
    if not show_fn:
        return

    from kivy.clock import Clock

    def _do_navigate(dt):
        try:
            ui = ctx.ui
            if ui is None:
                return
            # Switch to Location Lookup tab — both screen and highlight
            for tab in ui.tabs.children:
                if hasattr(tab, "text") and tab.text == "Location Lookup":
                    # Deactivate current tab
                    try:
                        if ui.screens.current_tab:
                            ui.screens.current_tab.active = False
                    except Exception:
                        pass
                    ui.screens.switch_screens(tab)
                    tab.active = True
                    break
        except Exception:
            pass
        # Open the detail panel for this location
        show_fn(location_name)

    Clock.schedule_once(_do_navigate, 0.05)


def _json_to_markup_satisfied(parts: list, state=None) -> str:
    """Convert explain_json parts for in-logic display — green for satisfied, white for structure."""
    out = []
    for part in parts:
        raw_text = str(part.get("text", ""))
        ptype    = part.get("type", "text")
        color    = part.get("color", None)

        clean = _strip_all_markup(raw_text)
        safe  = clean.replace("[", "\\[")

        if ptype == "color" and color:
            if color == "green":
                out.append(f"[color=00FF7F]{safe}[/color]")
            else:
                out.append(safe)
        else:
            tl = clean.strip().lower()
            if tl == "true":
                out.append(f"[color=00FF7F]{safe}[/color]")
            elif tl == "false":
                out.append(f"[color=EE2020]{safe}[/color]")
            else:
                out.append(safe)
    return "".join(out)


def _json_to_markup(parts: list) -> str:
    """Convert a list[JSONMessagePart] to Kivy markup, highlighting True/False/Missing."""
    _COLOR_MAP = {
        "green":     "00FF7F",
        "red":       "EE2020",
        "yellow":    "EEE820",
        "blue":      "6495ED",
        "magenta":   "EE00EE",
        "cyan":      "00EEEE",
        "white":     "FFFFFF",
        "orange":    "FF7700",
        "plum":      "AF99EF",
        "slateblue": "6D8BE8",
        "salmon":    "FA8072",
    }
    out = []
    for part in parts:
        text = str(part.get("text", ""))
        ptype = part.get("type", "text")
        color = part.get("color", None)

        if ptype == "color" and color:
            hex_col = _COLOR_MAP.get(color, "FFFFFF")
            out.append(f"[color={hex_col}]{text}[/color]")
        else:
            tl = text.strip().lower()
            if tl == "true":
                out.append(f"[color=888888]{text}[/color]")
            elif tl == "false" or text.startswith("Missing "):
                out.append(f"[color=EE2020]{text}[/color]")
            else:
                out.append(text)
    return "".join(out)


def _plain_to_markup(text: str) -> str:
    """Convert a plain explain_str string to Kivy markup by highlighting Missing/True/False/Found."""
    import re
    # Strip all Kivy markup tags first
    text = _strip_all_markup(text)
    # Also remove any remaining [...] bracket groups that aren't our content
    # (Cuphead uses [Has some of (...)] syntax which confuses Kivy markup)
    text = re.sub(r'\[[^\]]*\]', '', text)
    result = []
    pattern = re.compile(
        r'\bMissing\b[^,);]*'
        r'|\bFound:[^,);]*'
        r'|\bTrue\b(?!\s*\()'
        r'|\bFalse\b'
    )
    last = 0
    for m in pattern.finditer(text):
        result.append(text[last:m.start()])
        token = m.group(0)
        tl = token.strip().lower()
        if tl == "true" or token.strip().startswith("Found:"):
            result.append(f"[color=888888]{token}[/color]")
        else:
            result.append(f"[color=EE2020]{token}[/color]")
        last = m.end()
    result.append(text[last:])
    return "".join(result)


def _plain_to_markup_satisfied(text: str) -> str:
    """Like _plain_to_markup but for in-logic — highlights satisfied conditions green."""
    import re
    text = _strip_all_markup(text)
    text = re.sub(r'\[[^\]]*\]', '', text)
    result = []
    pattern = re.compile(
        r'\bMissing\b[^,);]*'
        r'|\bFound:[^,);]*'
        r'|\bTrue\b(?!\s*\()'
        r'|\bFalse\b'
    )
    last = 0
    for m in pattern.finditer(text):
        result.append(text[last:m.start()])
        token = m.group(0)
        tl = token.strip().lower()
        if tl == "true" or token.strip().startswith("Found:"):
            result.append(f"[color=00FF7F]{token}[/color]")
        else:
            result.append(f"[color=888888]{token}[/color]")
        last = m.end()
    result.append(text[last:])
    return "".join(result)


def _find_unlocking_items(rule, state, mw, pid) -> list:
    """Brute-force: find which items from the world's item pool would make this rule pass.
    Tests each item by temporarily adding it to a copy of the state."""
    try:
        from BaseClasses import CollectionState
        found = []
        item_id_to_name = mw.worlds[pid].item_id_to_name
        # Get unique item names already in state so we don't list things already held
        already_have = set(state.prog_items[pid].keys()) | set(state.prog_items[pid].keys())
        tested = set()
        for item_id, item_name in item_id_to_name.items():
            if item_name in tested or item_name in already_have:
                continue
            tested.add(item_name)
            try:
                test_state = state.copy()
                world_item = mw.create_item(item_name, pid)
                test_state.collect(world_item, True)
                if rule(test_state):
                    found.append(item_name)
            except Exception:
                continue
        return found[:8]  # cap at 8 to avoid wall of text
    except Exception:
        return []


def _load_check_sound() -> object:
    """Extract and load the bundled check sound. Returns a SoundLoader sound or None."""
    return _load_bundled_sound("emotion_success.wav")


def _load_fanfare_sound() -> object:
    """Extract and load the bundled goal fanfare. Returns a SoundLoader sound or None."""
    return _load_bundled_sound("SMW_Course_Clear_Fanfare.wav")


def _load_bundled_sound(filename: str) -> object:
    """Extract a bundled sound file from the apworld and load it. Returns a SoundLoader sound or None."""
    try:
        import zipfile, tempfile, os
        from kivy.core.audio import SoundLoader

        apworld_path = None
        import worlds.tracker_addons as _self_mod
        mod_file = getattr(_self_mod, "__file__", None)
        if mod_file and ".apworld" in mod_file:
            apworld_path = mod_file.split(".apworld")[0] + ".apworld"

        if not apworld_path or not os.path.exists(apworld_path):
            return None

        tmp_dir = os.path.join(tempfile.gettempdir(), "ap_tracker_addons")
        os.makedirs(tmp_dir, exist_ok=True)
        out_path = os.path.join(tmp_dir, filename)

        with zipfile.ZipFile(apworld_path, "r") as zf:
            for name in zf.namelist():
                if name.endswith(filename):
                    with zf.open(name) as src, open(out_path, "wb") as dst:
                        dst.write(src.read())
                    break

        if os.path.exists(out_path):
            return SoundLoader.load(out_path)
    except Exception as exc:
        logger.debug(f"tracker_addons: could not load sound {filename}: {exc}")
    return None


def _build_location_data(ctx) -> list:
    """Build the full location list data for the Location Lookup RecycleView."""
    current_world = ctx.tracker_core.get_current_world()
    if not current_world:
        return [{"text": "[color=888888]Connect to a game to see locations.[/color]"}]

    in_logic_ids  = set(ctx.tracker_core.locations_available)
    glitched_ids  = set(ctx.tracker_core.glitched_locations)

    # Status color per location ID
    def _status_color(loc_id):
        if loc_id in ctx.checked_locations:
            return "888888"  # checked — gray
        if loc_id in in_logic_ids:
            return "20EE20"  # in logic — green
        if loc_id in glitched_ids:
            return "EEE820"  # glitched — yellow
        return "EE2020"      # out of logic — red

    data = []
    for name in sorted(current_world.location_name_to_id.keys()):
        loc_id = current_world.location_name_to_id[name]
        # Only show locations actually present in this seed
        if loc_id not in ctx.server_locations:
            continue
        sc = _status_color(loc_id)

        # Build suffix with item/receiver if known from hints, scouts, or local placement
        # No suffix in the list — item info is shown in the detail panel only
        suffix = ""

        data.append({"text": f"[color={sc}]●[/color]  {name}{suffix}", "_location_name": name, "_status_color": sc})

    return data


def _add_location_lookup_tab(ctx) -> None:
    """Build and add a Location Lookup tab to the tracker UI."""
    from kivy.uix.boxlayout import BoxLayout
    from kivy.metrics import dp
    from kivymd.uix.label import MDLabel
    from kvui import MDTextField, SelectableLabel, SelectableRecycleBoxLayout, MDRecycleView
    from kivy.lang import Builder
    from NetUtils import HintStatus

    _ITEM_COLORS = {
        0b001: "AF99EF",  # progression — plum
        0b010: "6D8BE8",  # useful — slateblue
        0b100: "FA8072",  # trap — salmon
    }

    def _item_color(flags):
        if flags is None:
            return "FFFFFF"
        if flags & 0b001: return _ITEM_COLORS[0b001]
        if flags & 0b010: return _ITEM_COLORS[0b010]
        if flags & 0b100: return _ITEM_COLORS[0b100]
        return "00EEEE"  # filler — cyan

    # Define LocationLabel BEFORE loading KV so Factory can find it
    class LocationLabel(SelectableLabel):
        def on_touch_down(self, touch):
            if not self.collide_point(*touch.pos):
                return super().on_touch_down(touch)
            # Use the stored plain name directly — no text parsing needed
            name = getattr(self, "_location_name", None)
            if not name:
                # fallback: strip markup manually
                plain = _strip_markup(self.text)
                if "→" in plain:
                    plain = plain.split("→")[0]
                name = plain.replace("●", "").strip()
            if name:
                show_fn = getattr(ctx, "_show_location_detail", None)
                if show_fn:
                    show_fn(name)
            return super().on_touch_down(touch)

    class LocationLookupView(MDRecycleView):
        pass

    if not hasattr(_add_location_lookup_tab, "_kv_loaded"):
        Builder.load_string("""
<LocationLookupView>:
    viewclass: 'LocationLabel'
    scroll_y: 1
    scroll_type: ["content", "bars"]
    bar_width: dp(12)
    effect_cls: "ScrollEffect"
    SelectableRecycleBoxLayout:
        default_size: None, dp(20)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
        spacing: dp(3)
<LocationLabel>:
    size_hint: 1, None
    markup: True
    theme_text_color: "Custom"
    text_color: 1, 1, 1, 1
    canvas.before:
        Color:
            rgba: (self.theme_cls.primaryColor[0], self.theme_cls.primaryColor[1], self.theme_cls.primaryColor[2], .3) if self.selected else self.theme_cls.surfaceContainerLowestColor
        Rectangle:
            size: self.size
            pos: self.pos
""")
        _add_location_lookup_tab._kv_loaded = True

    # --- Layout: search + legend + list (flex) + divider + detail panel (fixed) ---
    layout = BoxLayout(orientation="vertical", padding=dp(6), spacing=dp(4))

    search = MDTextField(
        hint_text="Filter locations...",
        size_hint_y=None,
        height=dp(40),
    )

    # --- Legend filter toggle buttons ---
    from kivy.uix.behaviors import ButtonBehavior

    # Track which statuses are active (None = all shown)
    # Keys match the status_color values used in _build_location_data
    ctx._location_filter_active = set()  # empty = show all

    legend_row = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=dp(30),
        spacing=dp(4),
        padding=(dp(4), 0),
    )

    _FILTER_DEFS = [
        ("In Logic",      "20EE20"),
        ("Out of Logic",  "EE2020"),
        ("Glitched",      "EEE820"),
        ("Checked",       "888888"),
    ]

    def _apply_filter():
        query = search.text.strip().lower()
        active = ctx._location_filter_active
        full = ctx._location_lookup_full_data
        def _matches(row):
            if query and query not in _strip_markup(row["text"]).lower():
                return False
            if active:
                sc = row.get("_status_color", "")
                return sc in active
            return True
        rv.data = [r for r in full if _matches(r)]

    class _FilterBtn(ButtonBehavior, MDLabel):
        def __init__(self, label, color, **kwargs):
            super().__init__(**kwargs)
            self._filter_color = color
            self._filter_label = label
            self._on = False
            self._refresh()

        def _refresh(self):
            if self._on:
                self.text = f"[b][color={self._filter_color}]● {self._filter_label}[/color][/b]"
            else:
                self.text = f"[color={self._filter_color}]●[/color] [color=888888]{self._filter_label}[/color]"

        def on_release(self):
            self._on = not self._on
            self._refresh()
            if self._on:
                ctx._location_filter_active.add(self._filter_color)
            else:
                ctx._location_filter_active.discard(self._filter_color)
            _apply_filter()

    for label, color in _FILTER_DEFS:
        btn = _FilterBtn(
            label=label,
            color=color,
            size_hint=(1, None),
            height=dp(28),
            halign="left",
            markup=True,
        )
        legend_row.add_widget(btn)

    rv = LocationLookupView(size_hint=(1, 1))
    data = _build_location_data(ctx)
    rv.data = data
    ctx._location_lookup_full_data = list(data)

    # --- Detail panel (overlays list when a location is clicked) ---
    from kivy.uix.scrollview import ScrollView
    from kivymd.uix.button import MDIconButton

    detail_panel = BoxLayout(
        orientation="vertical",
        size_hint=(1, 1),
        padding=(dp(8), dp(4)),
        spacing=dp(2),
    )
    # Solid background so it fully covers the list beneath
    from kivy.graphics import Color, Rectangle
    with detail_panel.canvas.before:
        Color(0.1, 0.1, 0.1, 1)
        _detail_bg = Rectangle(size=detail_panel.size, pos=detail_panel.pos)
    detail_panel.bind(
        size=lambda inst, val: setattr(_detail_bg, 'size', val),
        pos=lambda inst, val: setattr(_detail_bg, 'pos', val),
    )
    detail_panel.opacity = 1
    detail_panel.disabled = False

    def _make_detail_lbl(text=""):
        return MDLabel(
            text=text,
            size_hint_y=None,
            height=dp(22),
            halign="left",
            markup=True,
        )

    # Header row: location name + X close button
    header_row = BoxLayout(
        orientation="horizontal",
        size_hint_y=None,
        height=dp(32),
        spacing=dp(4),
    )
    d_name = MDLabel(
        text="",
        size_hint=(1, None),
        height=dp(32),
        halign="left",
        markup=True,
        bold=True,
    )
    close_btn = MDIconButton(
        icon="close",
        size_hint=(None, None),
        size=(dp(32), dp(32)),
    )

    def _close_detail(instance=None):
        if detail_panel.parent:
            content_area.remove_widget(detail_panel)
        if not rv.parent:
            content_area.add_widget(rv)
        ctx._location_detail_current = None

    close_btn.bind(on_release=_close_detail)
    header_row.add_widget(d_name)
    header_row.add_widget(close_btn)
    detail_panel.add_widget(header_row)

    d_status   = _make_detail_lbl()
    d_item     = _make_detail_lbl()
    d_receiver = _make_detail_lbl()
    d_hint     = _make_detail_lbl()

    # Logic path: header + scrollable text
    d_logic_header = _make_detail_lbl("[color=888888]Logic Path / Requirements:[/color]")

    logic_scroll = ScrollView(size_hint=(1, 1))
    d_logic_text = MDLabel(
        text="",
        size_hint_y=None,
        halign="left",
        markup=True,
    )
    d_logic_text.bind(texture_size=lambda inst, val: setattr(inst, 'height', max(val[1], dp(20))))
    logic_scroll.add_widget(d_logic_text)

    for lbl in [d_status, d_item, d_receiver, d_hint, d_logic_header]:
        detail_panel.add_widget(lbl)
    detail_panel.add_widget(logic_scroll)

    # Store refs for refresh
    ctx._location_detail_labels = (d_name, d_status, d_item, d_receiver, d_hint)
    ctx._location_detail_panel = detail_panel
    ctx._location_detail_current = None  # stores the plain name currently shown

    # Container: FloatLayout so rv and detail_panel fully overlap and we toggle between them
    from kivy.uix.floatlayout import FloatLayout
    content_area = FloatLayout(size_hint=(1, 1))
    rv.size_hint = (1, 1)
    rv.pos_hint = {"x": 0, "y": 0}
    detail_panel.size_hint = (1, 1)
    detail_panel.pos_hint = {"x": 0, "y": 0}
    content_area.add_widget(rv)
    # detail_panel starts detached — added on demand

    def _show_detail(location_name):
        """Populate detail panel and switch to it."""
        ctx._location_detail_current = location_name
        if rv.parent:
            content_area.remove_widget(rv)
        if not detail_panel.parent:
            content_area.add_widget(detail_panel)
        current_world = ctx.tracker_core.get_current_world()
        if not current_world:
            return

        loc_id = current_world.location_name_to_id.get(location_name)
        if loc_id is None:
            d_name.text = f"[color=EE2020]Not found:[/color] {location_name}"
            d_status.text = d_item.text = d_receiver.text = d_hint.text = ""
            d_logic_text.text = ""
            return

        in_logic_ids = set(ctx.tracker_core.locations_available)
        glitched_ids = set(ctx.tracker_core.glitched_locations)

        if loc_id in ctx.checked_locations:
            status, sc = "Checked",        "888888"
        elif loc_id in in_logic_ids:
            status, sc = "In Logic",       "20EE20"
        elif loc_id in glitched_ids:
            status, sc = "Glitched Logic", "EEE820"
        else:
            status, sc = "Out of Logic",   "EE2020"

        d_name.text   = f"[b]{location_name}[/b]"
        d_status.text = f"  Status : [color={sc}][b]{status}[/b][/color]"

        item_name = receiver = hint_txt = None
        item_flags = None

        if loc_id in ctx.locations_info:
            net_item   = ctx.locations_info[loc_id]
            item_flags = net_item.flags
            try:
                item_name = ctx.item_names.lookup_in_slot(net_item.item, net_item.player)
            except Exception:
                item_name = f"Item #{net_item.item}"
            receiver = ctx.player_names.get(net_item.player, f"Player {net_item.player}")

        # For checked locations: check items_received for a match on location ID
        # (covers items sent to your own slot from your own world)
        if item_name is None and loc_id in ctx.checked_locations:
            for net_item in ctx.items_received:
                if net_item.location == loc_id and net_item.player == ctx.slot:
                    item_flags = net_item.flags
                    try:
                        item_name = ctx.item_names.lookup_in_slot(net_item.item, ctx.slot)
                    except Exception:
                        item_name = f"Item #{net_item.item}"
                    receiver = ctx.player_names.get(ctx.slot, f"Player {ctx.slot}")
                    break

        # Last resort for checked locations: trigger a scout request so future clicks work
        if item_name is None and loc_id in ctx.checked_locations:
            try:
                if loc_id not in ctx.locations_info:
                    import asyncio
                    from CommonClient import async_start
                    async_start(ctx.send_msgs([{"cmd": "LocationScouts",
                                                "locations": [loc_id],
                                                "create_as_hint": 0}]))
                    d_item.text = "  Item   : [color=888888](scouting... click again shortly)[/color]"
                    d_receiver.text = ""
                    d_hint.text = ""
                    return
            except Exception:
                pass

        raw_hints = ctx.stored_data.get(f"_read_hints_{ctx.team}_{ctx.slot}", [])
        for h in raw_hints:
            if h.get("location") == loc_id:
                if item_name is None:
                    item_flags  = h.get("item_flags", 0)
                    recv_player = h.get("receiving_player")
                    try:
                        item_name = ctx.item_names.lookup_in_slot(h.get("item"), recv_player)
                    except Exception:
                        item_name = f"Item #{h.get('item')}"
                    receiver = ctx.player_names.get(recv_player, f"Player {recv_player}")
                try:
                    hs = HintStatus(h.get("status"))
                    hint_txt = hs.name.replace("HINT_", "").replace("_", " ").title()
                except Exception:
                    hint_txt = str(h.get("status"))
                break

        if item_name:
            ic = _item_color(item_flags)
            d_item.text = f"  Item   : [color={ic}]{item_name}[/color]"
        else:
            d_item.text = "  Item   : [color=888888](not yet known)[/color]"

        d_receiver.text = f"  For    : {receiver}" if receiver else ""
        d_hint.text     = f"  Hint   : {hint_txt}" if hint_txt else ""

        # --- Logic path ---
        try:
            tracker_struct = getattr(ctx, "_last_tracker_state", None)
            if tracker_struct is None or tracker_struct.state is None:
                raise Exception("no state")
            state = tracker_struct.state

            mw = ctx.tracker_core.multiworld
            pid = ctx.tracker_core.player_id
            current_world = ctx.tracker_core.get_current_world()

            location_names_set = set(mw.regions.location_cache[pid])
            if location_name not in location_names_set:
                # Fall back: try location_name_to_id to confirm it's a known location
                if location_name not in current_world.location_name_to_id:
                    raise Exception("location not in world")
                # It's in the data package but not placed — no logic available
                d_logic_header.text = "[color=888888]Logic Path / Requirements:[/color]"
                d_logic_text.text = "[color=888888](location exists but has no placement in this seed)[/color]"
                return

            location = mw.get_location(location_name, pid)
            path_lines = []

            def _rule_str(rule, st):
                """Get human-readable Kivy markup string for an access rule."""
                if hasattr(rule, "explain_str"):
                    txt = rule.explain_str(st)
                    if txt:
                        return _plain_to_markup(txt)
                if hasattr(rule, "explain_json"):
                    try:
                        return _json_to_markup(rule.explain_json(st))
                    except Exception:
                        pass
                return None

            def _rule_str_satisfied(rule, st):
                """For in-logic: try explain_json, fall back to plain stripped text, or None."""
                if hasattr(rule, "explain_json"):
                    try:
                        parts = rule.explain_json(st)
                        all_text = "".join(str(p.get("text","")) for p in parts)
                        if "[color=" not in all_text and "\\[" not in all_text:
                            return _json_to_markup_satisfied(parts, st)
                    except Exception:
                        pass
                if hasattr(rule, "explain_str"):
                    txt = rule.explain_str(st)
                    if txt:
                        txt = _strip_all_markup(txt)
                        if "[" in txt or "\\[" in txt:
                            return None
                        return _plain_to_markup_satisfied(txt)
                return None

            def _safe(s):
                return s.replace("[", "\\[") if s else s

            # --- REACHABLE: check against tracker_core's authoritative in-logic set ---
            in_logic_ids = set(ctx.tracker_core.locations_available)
            glitched_ids = set(ctx.tracker_core.glitched_locations)

            use_state = None
            if loc_id in in_logic_ids:
                use_state = state
            elif loc_id in glitched_ids and tracker_struct.glitches_state:
                use_state = tracker_struct.glitches_state
                path_lines.append("[color=EEE820]Using Glitched Logic[/color]")

            if use_state is not None:
                from itertools import zip_longest

                def flist_to_iter(path_value):
                    while path_value:
                        node, path_value = path_value
                        yield node

                parent_region = location.parent_region
                reversed_path = use_state.path.get(parent_region, (str(parent_region), None))
                flat = list(reversed(list(map(str, flist_to_iter(reversed_path)))))
                pathiter = iter(flat)
                pairs = list(zip_longest(pathiter, pathiter))

                for _region_name, entrance_name in pairs:
                    if entrance_name:
                        # Strip any markup embedded in the entrance name itself
                        clean_entrance_name = _strip_all_markup(entrance_name)
                        try:
                            ent = current_world.get_entrance(entrance_name)
                            rule_txt = _rule_str_satisfied(ent.access_rule, use_state)
                            line = f"[color=6495ED]{_safe(clean_entrance_name)}[/color]"
                            if rule_txt:
                                line += f": {rule_txt}"
                            path_lines.append(line)
                        except Exception:
                            path_lines.append(f"[color=6495ED]{_safe(clean_entrance_name)}[/color]")

                # Location's own rule
                rule_txt = _rule_str_satisfied(location.access_rule, use_state)
                safe_loc = _safe(location_name)
                if rule_txt:
                    path_lines.append(f"[color=00FF7F]→ {safe_loc}[/color]: {rule_txt}")
                else:
                    path_lines.append(f"[color=00FF7F]→ {safe_loc}[/color]")

            else:
                # --- NOT REACHABLE: show what's needed ---
                path_lines.append("[color=EE2020]Not reachable — missing requirements:[/color]")

                def _rule_text(rule, st):
                    """Best available human-readable description of a rule, as Kivy markup."""
                    # Prefer explain_str — gives clean plain text we can colour ourselves
                    if hasattr(rule, "explain_str"):
                        txt = rule.explain_str(st)
                        if txt:
                            return _plain_to_markup(txt)
                    # Fall back to explain_json only if explain_str unavailable
                    if hasattr(rule, "explain_json"):
                        try:
                            parts = rule.explain_json(st)
                            return _json_to_markup(parts)
                        except Exception:
                            pass
                    return None

                # Check the location's own rule first — most specific
                parent = location.parent_region
                loc_rule_shown = False
                if not location.access_rule(state):
                    rule_txt = _rule_text(location.access_rule, state)
                    safe_loc = _safe(location_name)
                    if rule_txt:
                        path_lines.append(f"  [color=EE2020]✗[/color] {safe_loc}: {rule_txt}")
                        loc_rule_shown = True
                    else:
                        # Rule is a plain lambda — try to discover which items unlock it
                        unlocking = _find_unlocking_items(location.access_rule, state, mw, pid)
                        if unlocking:
                            items_str = ", ".join(f"[color=EE2020]{_safe(i)}[/color]" for i in unlocking)
                            path_lines.append(f"  [color=EE2020]✗[/color] {safe_loc}: needs {items_str}")
                        else:
                            path_lines.append(f"  [color=EE2020]✗[/color] {safe_loc}: [color=888888](condition not met — item names not available)[/color]")
                        loc_rule_shown = True

                # Find the specific entrances blocking access to this location's region.
                # Do a reverse BFS: find all regions that can reach the target region,
                # then identify which entrances on that path are currently blocked.
                from collections import deque

                target_region = location.parent_region
                reachable_now = set(state.reachable_regions[pid])

                # Forward BFS with the target items — find which entrances block the path
                # to this specific region by doing a BFS that tracks "which blocked entrance
                # is the closest barrier between reachable_now and target_region"

                # Build a map of region -> set of entrances leading into it
                region_to_entrances = {}
                for region in mw.regions.region_cache[pid].values():
                    for ent in region.exits:
                        if ent.connected_region:
                            dest = ent.connected_region
                            if dest not in region_to_entrances:
                                region_to_entrances[dest] = []
                            region_to_entrances[dest].append(ent)

                # BFS backwards from target region to find which regions can reach it
                can_reach_target = set()
                bq = deque([target_region])
                can_reach_target.add(target_region)
                while bq:
                    r = bq.popleft()
                    for ent in region_to_entrances.get(r, []):
                        src = ent.parent_region
                        if src and src not in can_reach_target:
                            can_reach_target.add(src)
                            bq.append(src)

                # Now find entrances that:
                # 1. Start in a currently reachable region
                # 2. Lead toward the target (connected region is in can_reach_target)
                # 3. Are currently blocked
                blocking = []
                seen_ent = set()
                for region in reachable_now:
                    for ent in region.exits:
                        if ent.name in seen_ent:
                            continue
                        connected = ent.connected_region
                        if connected is None or connected.player != pid:
                            continue
                        if connected not in can_reach_target:
                            continue  # this entrance doesn't lead toward our target
                        if not ent.access_rule(state):
                            seen_ent.add(ent.name)
                            rule_txt = _rule_text(ent.access_rule, state)
                            if not rule_txt:
                                unlocking = _find_unlocking_items(ent.access_rule, state, mw, pid)
                                if unlocking:
                                    rule_txt = "needs " + ", ".join(f"[color=EE2020]{_safe(i)}[/color]" for i in unlocking)
                            blocking.append((ent.name, rule_txt))

                if blocking:
                    for ent_name, rule_txt in blocking:
                        line = f"  [color=EE2020]✗[/color] [color=6495ED]{_safe(_strip_all_markup(ent_name))}[/color]"
                        if rule_txt:
                            line += f": {rule_txt}"
                        path_lines.append(line)
                elif not loc_rule_shown:
                    # No blocked entrance found — check if the parent region itself is unreachable
                    parent_region = location.parent_region
                    if parent_region and parent_region not in reachable_now:
                        path_lines.append(f"  [color=EE2020]✗[/color] Region [color=6495ED]{_safe(parent_region.name)}[/color] is not reachable")
                        # Try brute-force on the region's entrances
                        hints = []
                        for ent in parent_region.entrances:
                            if not ent.access_rule(state):
                                rule_txt = _rule_text(ent.access_rule, state)
                                if not rule_txt:
                                    unlocking = _find_unlocking_items(ent.access_rule, state, mw, pid)
                                    if unlocking:
                                        rule_txt = "needs " + ", ".join(f"[color=EE2020]{_safe(i)}[/color]" for i in unlocking)
                                line = f"    [color=EE2020]✗[/color] [color=6495ED]{_safe(_strip_all_markup(ent.name))}[/color]"
                                if rule_txt:
                                    line += f": {rule_txt}"
                                hints.append(line)
                        path_lines.extend(hints)
                        if not hints:
                            path_lines.append(f"  [color=888888]  (all entrances pass their rules — may need key items or events)[/color]")
                    else:
                        path_lines.append("  [color=888888](no specific rule found — game may use dynamic logic)[/color]")

            d_logic_header.text = "[color=888888]Logic Path / Requirements:[/color]"
            d_logic_text.text = "\n".join(path_lines) if path_lines else "[color=888888](no info)[/color]"

        except Exception as exc:
            msg = str(exc)
            d_logic_header.text = "[color=888888]Logic Path / Requirements:[/color]"
            if "no state" in msg:
                d_logic_text.text = "[color=888888](connect to a game first)[/color]"
            else:
                d_logic_text.text = f"[color=EE2020](error: {msg})[/color]"

    ctx._show_location_detail = _show_detail

    def on_lookup_search(instance, value):
        _apply_filter()

    search.bind(text=on_lookup_search)
    ctx._location_lookup_search = search
    ctx._location_lookup_apply_filter = _apply_filter
    ctx._location_lookup_close_detail = _close_detail

    layout.add_widget(legend_row)
    layout.add_widget(content_area)
    layout.add_widget(search)

    ctx.ui.add_client_tab("Location Lookup", layout)
    ctx._location_lookup_rv = rv
    ctx._location_lookup_tab_installed = True
    logger.debug("tracker_addons: Location Lookup tab added.")


def _install_patch_on_ctx(ctx) -> None:
    """Wrap updateTracker and build_gui on this ctx instance."""
    if getattr(ctx, "_auto_export_patched", False):
        return

    _original = ctx.updateTracker  # capture the bound method

    def _patched(*args, **kwargs):
        result = _original(*args, **kwargs)
        # Cache the last tracker state for UI use without re-running updateTracker
        ctx._last_tracker_state = result
        # --- Check sound: play when a location that was in-logic gets checked ---
        # Cooldown prevents spam when auto-collect fires many checks at once
        try:
            if getattr(ctx, "_check_sound_enabled", True):
                sound = getattr(ctx, "_check_sound", None)
                prev_checked = getattr(ctx, "_prev_checked_locations", set())
                new_checked = ctx.checked_locations - prev_checked
                if new_checked:
                    # Only play if at least one newly checked location was previously in-logic
                    prev_in_logic = getattr(ctx, "_prev_in_logic_ids", set())
                    if new_checked & prev_in_logic:
                        import time
                        now = time.time()
                        last_played = getattr(ctx, "_check_sound_last_played", 0)
                        if now - last_played >= 3.0:  # 3 second cooldown
                            if sound:
                                try:
                                    sound.stop()
                                    sound.play()
                                except Exception:
                                    pass
                            ctx._check_sound_last_played = now
                ctx._prev_checked_locations = set(ctx.checked_locations)
                ctx._prev_in_logic_ids = set(ctx.tracker_core.locations_available)
        except Exception:
            pass

        # --- Toast: show notification for completed checks ---
        try:
            if not getattr(ctx, "_toast_initialized", False):
                pass  # not ready yet — on_package Connected+ReceivedItems will seed and set flag
            else:
                prev_checked = getattr(ctx, "_toast_prev_checked", set())
                new_checked = ctx.checked_locations - prev_checked
                if new_checked:
                    current_world = ctx.tracker_core.get_current_world()
                    if current_world:
                        loc_id_to_name = {v: k for k, v in current_world.location_name_to_id.items()}
                        for loc_id in sorted(new_checked)[:3]:
                            loc_name = loc_id_to_name.get(loc_id, f"Location #{loc_id}")
                            _show_toast(f"✓ {loc_name}", color="20EE20")
                ctx._toast_prev_checked = set(ctx.checked_locations)

                # --- Toast: received progression/useful items ---
                prev_count = getattr(ctx, "_toast_prev_items_count", 0)
                new_items = ctx.items_received[prev_count:]
                if new_items:
                    for net_item in new_items[:3]:
                        flags = net_item.flags
                        is_prog = bool(flags & 0b001)
                        if is_prog:
                            item_name = None
                            # Try network data package first
                            try:
                                name = ctx.item_names.lookup_in_slot(net_item.item, net_item.player)
                                if not name.startswith("Unknown"):
                                    item_name = name
                            except Exception:
                                pass
                            # Fall back to local multiworld item table
                            if not item_name:
                                try:
                                    mw = ctx.tracker_core.multiworld
                                    pid = ctx.tracker_core.player_id
                                    if mw and pid:
                                        item_name = mw.worlds[pid].item_id_to_name.get(net_item.item)
                                except Exception:
                                    pass
                            if not item_name:
                                item_name = f"Item #{net_item.item}"
                            sender = ctx.player_names.get(net_item.player, f"Player {net_item.player}")
                            _show_toast(f"⬆ {item_name}\nfrom {sender}", color="AF99EF")
                ctx._toast_prev_items_count = len(ctx.items_received)
                
                # --- Refresh Hintable Items tab when new items received ---
                if getattr(ctx, "_hintable_tab_installed", False):
                    try:
                        _refresh_hintable_tab(ctx, result)
                    except Exception as exc:
                        logger.debug(f"hintable tab refresh on items error: {exc}")
        except Exception:
            pass

        # --- Goal fanfare: play once when all locations cleared and goal reached ---
        try:
            if getattr(ctx, "_fanfare_sound_enabled", True):
                fanfare = getattr(ctx, "_fanfare_sound", None)
                if fanfare and not getattr(ctx, "_fanfare_played", False):
                    all_clear = len(ctx.missing_locations) == 0 and len(ctx.server_locations) > 0
                    goal_reached = getattr(ctx, "finished_game", False)
                    if all_clear and goal_reached:
                        try:
                            fanfare.stop()
                            fanfare.play()
                        except Exception:
                            pass
                        ctx._fanfare_played = True
        except Exception:
            pass
        # Opportunistically scout checked locations so Location Lookup can show items
        try:
            unknown = [loc for loc in ctx.checked_locations if loc not in ctx.locations_info]
            if unknown:
                from CommonClient import async_start
                async_start(ctx.send_msgs([{"cmd": "LocationScouts",
                                            "locations": unknown[:50],
                                            "create_as_hint": 0}]))
        except Exception:
            pass
        # Auto-export every update
        if ctx.tracker_core.player_id is not None and ctx.tracker_core.multiworld is not None:
            try:
                _write_export(_get_auto_export_path(ctx), _build_export_lines(ctx, result))
            except Exception as exc:
                logger.error(f"auto-export error: {exc}")
            # Record current slot to history whenever we're connected
            try:
                slot_name = ctx.tracker_core.slot_name
                if slot_name:
                    _record_to_history(slot_name)
            except Exception:
                pass
        # Refresh Hintable Items when items received or game/slot changes
        if getattr(ctx, "_hintable_tab_installed", False):
            try:
                _refresh_hintable_tab(ctx, result)
            except Exception as exc:
                logger.debug(f"hintable tab refresh error: {exc}")
        # Refresh Summary every update
        if getattr(ctx, "_summary_tab_installed", False):
            try:
                _refresh_summary_tab(ctx, result)
            except Exception as exc:
                logger.error(f"summary tab refresh error: {exc}")
        # Refresh Location Lookup list on every update
        if getattr(ctx, "_location_lookup_tab_installed", False):
            try:
                rv = getattr(ctx, "_location_lookup_rv", None)
                if rv is not None:
                    data = _build_location_data(ctx)
                    ctx._location_lookup_full_data = data
                    apply_fn = getattr(ctx, "_location_lookup_apply_filter", None)
                    if apply_fn:
                        apply_fn()
                    else:
                        rv.data = list(data)
                    # Re-show detail panel for currently selected location, or close if gone
                    detail_panel_ref = getattr(ctx, "_location_detail_panel", None)
                    if detail_panel_ref and detail_panel_ref.parent:
                        loc_name = getattr(ctx, "_location_detail_current", None)
                        if loc_name:
                            show_fn = getattr(ctx, "_show_location_detail", None)
                            if show_fn:
                                show_fn(loc_name)
            except Exception as exc:
                logger.error(f"location lookup refresh error: {exc}")
        return result

    ctx.updateTracker = _patched
    ctx._auto_export_patched = True

    # Load persistent settings
    try:
        _settings = _load_settings()
        ctx._check_sound_enabled = _settings.get("check_sound_enabled", "true").lower() == "true"
        ctx._fanfare_sound_enabled = _settings.get("fanfare_sound_enabled", "true").lower() == "true"
        ctx._custom_export_path  = _settings.get("custom_export_path", "")
    except Exception:
        ctx._check_sound_enabled = True
        ctx._custom_export_path  = ""

    # Load check sound
    try:
        ctx._check_sound = _load_check_sound()
        if ctx._check_sound:
            logger.debug("tracker_addons: check sound loaded.")
    except Exception:
        ctx._check_sound = None

    # Load goal fanfare
    try:
        ctx._fanfare_sound = _load_fanfare_sound()
        if ctx._fanfare_sound:
            logger.debug("tracker_addons: fanfare sound loaded.")
    except Exception:
        ctx._fanfare_sound = None
    ctx._fanfare_played = False
    ctx._toast_prev_checked = set()
    ctx._toast_prev_items_count = 0

    # Patch on_package to seed toast counts after the initial ReceivedItems batch,
    # avoiding false notifications for pre-existing items on login.
    _original_on_package = ctx.on_package

    def _patched_on_package(cmd: str, args: dict):
        _original_on_package(cmd, args)
        if cmd == "ReceivedItems" and args.get("index", -1) == 0:
            # Full item list resend on connect — seed after processing
            from kivy.clock import Clock
            def _seed_toasts(dt):
                ctx._toast_prev_items_count = len(ctx.items_received)
                ctx._toast_prev_checked     = set(ctx.checked_locations)
                ctx._toast_initialized      = True
            Clock.schedule_once(_seed_toasts, 0.2)
        elif cmd == "Connected":
            # Reset initialized flag so we re-seed on every connect
            ctx._toast_initialized = False
            # Seed checks and items after a delay — if no ReceivedItems comes (zero items)
            # this fallback ensures we eventually enable toasts
            from kivy.clock import Clock
            def _seed_connected(dt):
                if not getattr(ctx, "_toast_initialized", False):
                    ctx._toast_prev_items_count = len(ctx.items_received)
                    ctx._toast_prev_checked     = set(ctx.checked_locations)
                    ctx._toast_initialized      = True
            Clock.schedule_once(_seed_connected, 1.0)

    ctx.on_package = _patched_on_package

    # Schedule tab creation for after the UI is built, without touching build_gui.
    # Clock.schedule_once fires on the next Kivy frame after the UI is ready.
    def _add_tabs_once(dt):
        if (getattr(ctx, "_hintable_tab_installed", False)
                and getattr(ctx, "_summary_tab_installed", False)
                and getattr(ctx, "_location_lookup_tab_installed", False)):
            return
        if ctx.ui is None:
            return
        if not getattr(ctx, "_hintable_tab_installed", False):
            try:
                _add_hintable_tab(ctx)
                ctx._hintable_tab_installed = True
                ctx._hintable_last_game = ctx.tracker_core.game
            except Exception as exc:
                logger.error(f"hintable tab error: {exc}")
        if not getattr(ctx, "_location_lookup_tab_installed", False):
            try:
                _add_location_lookup_tab(ctx)
            except Exception as exc:
                logger.error(f"location lookup tab error: {exc}")
        if not getattr(ctx, "_summary_tab_installed", False):
            try:
                _add_summary_tab(ctx)
                ctx._summary_tab_installed = True
            except Exception as exc:
                logger.error(f"summary tab error: {exc}")
        # Add search box to Tracker Page once
        if not getattr(ctx, "_tracker_search_installed", False) and ctx.tracker_page is not None:
            try:
                _add_tracker_page_search(ctx)
                ctx._tracker_search_installed = True
            except Exception as exc:
                logger.error(f"tracker search error: {exc}")

    try:
        from kivy.clock import Clock
        Clock.schedule_interval(_add_tabs_once, 0.5)
    except Exception:
        pass  # no Kivy (headless mode), tabs will be added via updateTracker instead

    logger.debug("tracker_addons: patches installed.")


class _UTFunctionsDict(dict):
    """dict subclass whose .items() patches the ctx instance as a side-effect
    when TrackerCommandProcessor.__init__ iterates us."""

    def items(self):
        # Inspect the caller's frame to get the ctx being constructed.
        frame = inspect.currentframe()
        try:
            caller = frame.f_back if frame else None
            if caller is not None:
                ctx = caller.f_locals.get("ctx")
                if ctx is not None:
                    _install_patch_on_ctx(ctx)
        except Exception:
            pass
        finally:
            del frame
        return super().items()


# ─────────────────────────────────────────────────────────────────────────────
# /export_tracker  [filepath]
# ─────────────────────────────────────────────────────────────────────────────

@mark_raw
def _cmd_export_tracker(self, filepath: str = "") -> None:
    """Export the current Tracker Page contents to a plain-text file.

    Usage: /export_tracker [filepath]
      filepath  – optional path for the output file.
                  Defaults to the auto-export folder beside the AP installation.
                  Windows paths with backslashes work fine:
                    /export_tracker D:\\my\\folder\\output.txt

    The file is also written automatically on every tracker update.
    """
    ctx = self.ctx
    logger.info(f"export_tracker: command called with filepath={filepath}")

    if ctx.tracker_core.player_id is None or ctx.tracker_core.multiworld is None:
        logger.info("export_tracker: not yet connected to a game - nothing to export.")
        return

    # Ensure auto-export is hooked in (in case something unusual happened)
    _install_patch_on_ctx(ctx)
    logger.info("export_tracker: patch installed")

    out_path = filepath.strip() if filepath.strip() else _get_auto_export_path(ctx)
    out_path = os.path.expandvars(os.path.expanduser(out_path))
    logger.info(f"export_tracker: out_path = {out_path}")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    logger.info(f"export_tracker: directory created")

    # For an on-demand export we call updateTracker() for a fresh snapshot.
    # The patch will handle writing, but we override the path if a custom one
    # was given — so we build+write separately in that case.
    if filepath.strip():
        # Custom path: get a fresh state without triggering the auto-export path
        logger.info("export_tracker: custom path, calling updateTracker()")
        current_state = ctx.updateTracker()
        logger.info(f"export_tracker: updateTracker returned, calling _write_export")
        _write_export(out_path, _build_export_lines(ctx, current_state))
        logger.info(f"export_tracker: wrote to {out_path}")
    else:
        # Default path: just trigger updateTracker, the patch will write it
        logger.info("export_tracker: default path, calling updateTracker()")
        ctx.updateTracker()
        logger.info(f"export_tracker: wrote to {_get_auto_export_path(ctx)}")


# ─────────────────────────────────────────────────────────────────────────────
# Base helper functions from Universal Tracker v0.1.4
# ─────────────────────────────────────────────────────────────────────────────

def stupid_thing(self: "TrackerCommandProcessor"):
    """Find the most 'Shallow' locations"""
    if not self.ctx.game:
        logger.info("Not yet loaded into a game")
        return
    struct = self.ctx.updateTracker()
    multiworld = self.ctx.tracker_core.multiworld
    if multiworld is None:
        logger.info("You broke it somehow, don't do that")
        return
    tracked_world = self.ctx.tracker_core.get_current_world()
    assert tracked_world
    assert struct.state
    from BaseClasses import Region, CollectionState
    from typing import Iterator
    from itertools import zip_longest

    def flist_to_iter(path_value) -> Iterator[str]:
        while path_value:
            region_or_entrance, path_value = path_value
            yield region_or_entrance

    def get_path(state: CollectionState, region: Region) -> int:
        reversed_path_as_flist = state.path.get(region, (str(region), None))
        string_path_flat = reversed(list(map(str, flist_to_iter(reversed_path_as_flist))))
        # Now we combine the flat string list into (region, exit) pairs
        pathsiter = iter(string_path_flat)
        pathpairs = zip_longest(pathsiter, pathsiter)
        return len(list(pathpairs))
    
    from collections import defaultdict
    temp_dict: defaultdict[int, list[Region]] = defaultdict(list)
    regions = [tracked_world.get_region(region) for region in struct.in_logic_regions]
    for region in regions:
        temp_dict[get_path(struct.state, region)].append(region)
    if len(temp_dict) < 1:
        logger.error("No regions?")
        return
    lowest_steps = temp_dict[sorted(temp_dict.keys())[0]]

    for region in lowest_steps:
        for location in region.locations:
            if location.address is not None and location.name in struct.in_logic_locations and location.can_reach(struct.state):
                logger.info(location.name)


def next_progression(self: "TrackerCommandProcessor"):
    """Finds all items that will unlock a check immediately when collected, and a best guess of how many new checks they will unlock."""
    from collections import Counter
    self.ctx.updateTracker()
    if self.ctx.tracker_core is None or self.ctx.tracker_core.multiworld is None or self.ctx.tracker_core.player_id is None:
        return
    baseLocs = len(self.ctx.tracker_core.locations_available)
    counter = Counter()
    goal_items = []
    items_to_check = {item.name for item in self.ctx.tracker_core.multiworld.get_items() if item.player == self.ctx.tracker_core.player_id and item.advancement}
    for item in items_to_check:
        self.ctx.tracker_core.manual_items.append(item)
        update_ret = self.ctx.updateTracker()
        assert update_ret.state
        newlocs = len(self.ctx.tracker_core.locations_available) - baseLocs
        if newlocs:
            counter[item] = newlocs
        if self.ctx.tracker_core.multiworld.completion_condition[self.ctx.tracker_core.player_id](update_ret.state):
            goal_items.append(item)
        self.ctx.tracker_core.manual_items.pop()
    if not counter:
        logger.info("No item will unlock any checks right now.")
    for (item, count) in counter.most_common():
        logger.info(f"{item} unlocks {count} check{'s' if count > 1 else ''}{' (and goal)' if item in goal_items else ''}.")
    self.ctx.updateTracker()


@mark_raw
def glp(self: "TrackerCommandProcessor", dest_name: str = ""):
    """Alias for get_logical_path"""
    self.commands["get_logical_path"](self, dest_name)


# ─────────────────────────────────────────────────────────────────────────────
# Register commands — use _UTFunctionsDict so .items() installs the patch
# ─────────────────────────────────────────────────────────────────────────────

UT_FUNCTIONS: _UTFunctionsDict = _UTFunctionsDict({
    "export_tracker": _cmd_export_tracker,
    "stupid_thing": stupid_thing,
    "next_progression": next_progression,
    "glp": glp,
})

