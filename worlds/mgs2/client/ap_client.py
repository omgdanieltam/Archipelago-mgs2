"""
Archipelago client for MGS2 (Normal). ap_patch.py turns Tanker and Plant
pickups into markers and both chapters' rewards into flags.

Lives in worlds/mgs2/client of the Archipelago checkout. Needs the game
patched: the ASI plugin (asi/ in the dev repo; needs MGSHDFix) swaps in the stage
scripts `/patch` (`python ap_patch.py --apply`) builds into plugins/MGS2Archipelago/gcx
(markers, empty start kit, Olga flag). In a checkout, ap_patch.py also writes
ap_manifest.json next to this file.

What it does every tick (CLIENT_DESIGN.md §2.2, §5, §6):
    - keeps the Razor (the marker item) at max 999 / count 0
    - chapter: from the stage code (w0x = Tanker, w1x and up = Plant). The
      save's chapter is kept at varbuf 0x2FA; checks, story checks and
      victory only count for that chapter.
    - new game: fingerprint at varbuf 0x2FC is 0 and the patched title script set
      the Archipelago save mark (varbuf 0x2F6) -> zero the ammo stash, write this
      seed's fingerprint and the chapter. A different non-zero fingerprint means a
      save from another seed, and no fingerprint and no mark a normal MGS2 save: the
      client does nothing to either, and says so in the client and in game.
    - checks: every manifest flag >= 0x80 is sent as a location check
    - grants: items_received[N:] are applied, N (varbuf 0x2F8) advances
      after each one. Items for the other chapter are skipped, so each new
      Tanker or Plant game gets every item of its own chapter. A save that
      moves Tanker -> Plant restarts N at 0. Ammo for an unowned gun goes to
      its max field (the stash) and is added when the gun arrives.
    - story checks: locations with no flag (Guard Rush, Tanker Complete, Plant
      Complete) are sent once the story counter passes them. Boss rewards, Ames and
      the President have flags the patch sets where the event happens.
    - victory (Tanker): story counter (varbuf 0x6) >= 46 -> CLIENT_GOAL

Players start it from the Archipelago Launcher ("MGS2 Archipelago Client"); /patch builds the plugin's scripts.
In a checkout it also runs as a script, from the Archipelago root:
    venv\\Scripts\\python.exe worlds\\mgs2\\client\\ap_client.py --name DanielMGS2 localhost:38281
    add --nogui for a console-only client, --debug for detail messages.

Client commands: /patch, /unpatch, /mgs2 (state dump), /debug
"""

import asyncio
import importlib.util
import json
import os
import pkgutil
import random
import re
import struct
import sys
import time
import zlib

ROOT = os.path.dirname(os.path.abspath(__file__))
# Loaded as worlds.mgs2.client.ap_client (Launcher, installed .apworld) or run as a script.
PACKAGED = bool(__package__)
if not PACKAGED:
    AP_ROOT = os.path.abspath(os.path.join(ROOT, "..", "..", ".."))   # client -> mgs2 -> worlds -> root
    sys.path.insert(0, AP_ROOT)
    sys.path.insert(1, ROOT)

import Utils  # noqa: E402

# Inside an installed .apworld (a zip) nothing next to this file is writable, so runtime
# files go to Archipelago's user folder there; in a checkout they stay next to the client.
WRITABLE_HERE = os.path.isdir(ROOT) and os.access(ROOT, os.W_OK)


def runtime_dir(name: str) -> str:
    return os.path.join(ROOT, name) if WRITABLE_HERE else Utils.user_path("mgs2_client", name)


def read_resource(name: str) -> bytes:
    """A data file shipped next to this module: a plain file in a checkout, or read from
    inside the .apworld zip when installed."""
    try:
        with open(os.path.join(ROOT, name), "rb") as f:
            return f.read()
    except OSError:
        data = pkgutil.get_data(__package__, name) if PACKAGED else None
        if data is None:
            raise
        return data


LOG_DIR = os.path.join(ROOT, "logs")   # checkout only; installed, logs stay in Archipelago's logs/
KEEP_LOGS = 20


def move_log_file(folder: str) -> None:
    """Utils.init_logging always writes to Archipelago's own logs/ folder. Swap its file
    handler for an identical one in `folder`, and keep only the newest KEEP_LOGS there."""
    import glob
    import logging
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        if not isinstance(handler, logging.FileHandler):
            continue
        old = handler.baseFilename
        root_logger.removeHandler(handler)
        handler.close()
        try:                            # carry over what init_logging already wrote (its first line)
            with open(old, encoding="utf-8-sig") as f:
                written = f.read()
            os.remove(old)
        except OSError:
            written = ""
        os.makedirs(folder, exist_ok=True)
        moved = logging.FileHandler(os.path.join(folder, os.path.basename(old)), "w", encoding="utf-8-sig")
        moved.setFormatter(handler.formatter)
        for f in handler.filters:
            moved.addFilter(f)
        if written:
            moved.stream.write(written)
            moved.flush()
        root_logger.addHandler(moved)
    logs = sorted(glob.glob(os.path.join(folder, "MGS2Client_*.txt")), key=os.path.getmtime)
    for path in logs[:-KEEP_LOGS]:
        try:
            os.remove(path)
        except OSError:
            pass


def setup_logging() -> None:
    """Archipelago's client log, moved next to the client in a checkout. Called by launch()
    after every import (importing the GUI resets the root level, hence the setLevel)."""
    import logging
    Utils.init_logging("MGS2Client", exception_logger="Client")
    if WRITABLE_HERE:
        move_log_file(LOG_DIR)
    logging.getLogger().setLevel(logging.INFO)


from CommonClient import (ClientCommandProcessor, CommonContext, get_base_parser, gui_enabled,  # noqa: E402
                          handle_url_arg, logger, server_loop)
import logging  # noqa: E402

# Detail messages (checks, grants, stage changes...) always go to the log file
# (Archipelago's logs/MGS2Client_<date>.txt). The window and terminal only show them
# with --debug or after /debug. "MGS2" isn't one of the loggers the GUI displays, and
# NoStream keeps it off the terminal; the file handler takes everything.
detail_logger = logging.getLogger("MGS2")
DEBUG = False


def detail(msg: str) -> None:
    if DEBUG:
        logger.info(msg)
    else:
        detail_logger.info(msg, extra={"NoStream": True})


def file_only(msg: str) -> None:
    """Log file only, even with --debug (the seed info and spoiler: never on screen)."""
    detail_logger.info(msg, extra={"NoStream": True})
from NetUtils import ClientStatus, NetworkItem  # noqa: E402

if PACKAGED:
    from . import ap_patch, looks, mgs2mem, plugin_link, shortcuts  # noqa: E402
    from ..Config import Config as _config  # noqa: E402
else:
    import ap_patch  # noqa: E402
    import looks  # noqa: E402
    import mgs2mem  # noqa: E402
    import plugin_link  # noqa: E402
    import shortcuts  # noqa: E402

    def _load_world_config():
        """worlds/mgs2/Config/Config.py, loaded by path: importing worlds.mgs2 as a script would
        load every world."""
        spec = importlib.util.spec_from_file_location("mgs2_world_config",
                                                      os.path.join(ROOT, "..", "Config", "Config.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    _config = _load_world_config()

GAME = _config.GAME
APWORLD_VERSION = _config.APWORLD_VERSION  # the seed's slot_data must be from the same 0.x series


def minor_series(version) -> str:
    """'0.2.3' -> '0.2.x': the versions whose seeds this client accepts."""
    return ".".join(str(version).split(".")[:2]) + ".x"


def same_minor_version(seed_version, client_version: str) -> bool:
    """Whether a seed made with apworld `seed_version` works with this client. Locations,
    items, logic, options and slot data only change in a minor (0.x.0) release; a patch
    release (0.x.y) only changes the client/plugin, so it keeps the seeds of its series."""
    if not isinstance(seed_version, str):
        return False
    seed, client = seed_version.split("."), client_version.split(".")
    return len(seed) >= 2 and seed[:2] == client[:2]

MANIFEST = os.path.join(ROOT, "ap_manifest.json")

POLL_SECONDS = 0.25
STABLE_SECONDS = 2.0                # stage must be unchanged this long before we write
VARBUF_SPAN = 0x1600                 # Plant flags reach 0x14C0
STORY = 0x6                         # u16 story counter (Tanker)
PLANT_STORY = 0x68                  # u16 story counter the Plant scripts compare
N_SLOT = 0x2F8                      # u16 received-items processed (this save, this chapter)
CHAPTER_SLOT = 0x2FA                # u8 chapter N belongs to; a change resets N
SAVE_ID_SLOT = 0x2FB                # u8 random id per game (1-255), keys this save's local-grant record
FINGERPRINT = 0x2FC                 # u32 seed fingerprint
AP_SAVE_SLOT = 0x2F6                # u8 set to 1 by the patched title script on a new game (ap_patch.AP_SAVE_MARK)
LOAD_COUNTER = 0x4CA                # player struct: area-load counter, what a pickup stores in its flag
LOCAL_GRANTS_DIR = runtime_dir("local_grants")
VICTORY_STORY = 46                  # first reached in d12t after the RAY photos
PLANT_CLEAR_STORY = 0x1D6           # w61a sets it when the Solidus fight ends, then loads d082p01
# The goal is every chapter in the seed cleared (slot_data "chapters", 0.5.0+). Each clear is a
# location the client sends from the story counter (STORY_CHECKS); the goal goes out once the
# server has them all, so they can come from different saves.
# A seed without these locations keeps the old goal: Tanker story >= VICTORY_STORY.
COMPLETION_CHECKS = ("Tanker Complete", "Plant Complete")
CHAPTER_GOALS = {"tanker": COMPLETION_CHECKS[:1], "plant": COMPLETION_CHECKS[1:], "both": COMPLETION_CHECKS}

RAZOR = "Unknown Item"
REMOTE_NAME = "ARCHIPELAGO ITEM"     # what a spot holding another player's item is called in game
REMOTE_PREFIX = "AP ITEM: "          # ... when we know whose it is: "AP ITEM: <PLAYER>"
PICKUP_NAME_MAX = plugin_link.NAME_ENTRY - 3   # longest name the plugin's table holds (45 ASCII chars)
RAZOR_MAX = 999
NOT_HELD = 0xFFFF
ANTI_CLAMP_MAX = 300                # owned gun max and ammo cap; a max >= this means "stash already flushed"
# Consumable caps (50, like WEAPON_CAP for grenades): the max is raised to this on a new
# game and on every grant, and grants stop there (2026-12-05: grants used to raise the max
# to fit; Rations had reached 35).
ITEM_MAX = {"Ration": 50, "Bandage": 50, "Pentazemin": 50, "Cold Medicine": 50}
# A spot hidden because it was already checked (in another save, or before a reload): any
# non-zero value stops its marker spawning (the spawn needs varbuf[flag] == 0), and 0x01 is
# below the 0x80 a real pickup writes, so a hidden spot is never mistaken for one picked up
# in this save. The plugin writes the same value (pickups.cpp kHidden).
HIDDEN = 0x01
SETUP_WARN_SECONDS = 60              # how often a setup problem is repeated in the game's item feed

# Each chapter is its own save with its own inventory. A save only receives its
# chapter's items; the rest are skipped (N still advances) and land in the
# other chapter's save, which replays the whole list from N = 0.
TANKER, PLANT = 1, 2
CHAPTER_NAME = {TANKER: "Tanker", PLANT: "Plant"}
CHAPTER_STAGE = {TANKER: re.compile(r"^w0\d[a-z]$"), PLANT: re.compile(r"^w[1-9]\d[a-z]$")}

# No physical spot: sent automatically once a save of that chapter carries this seed's fingerprint (§2.2).
# ap_patch.py empties both start kits.
START_CHECKS = {
    TANKER: ["Tanker Start - Starting Item 1", "Tanker Start - Starting Item 2", "Tanker Start - Starting Item 3", "Tanker Start - Starting Item 4"],
    PLANT: ["Plant Start - Starting Item 1", "Plant Start - Starting Item 2"],
}
# No flag and no spawn: sent once a save of that chapter has its story counter at the value or past it
# (Tanker varbuf 0x6, Plant 0x68; CLIENT_DESIGN.md §8 item 4). Names not in the seed are ignored.
# Boss rewards, Ames and the President are flags now, set by the patch where the event really
# happens (ap_patch.EVENT_FLAGS, 2026-12-05): a skipped boss sends nothing. These can't be
# skipped that way, so they stay story checks.
STORY_CHECKS = {
    # 34 is what d10t (the cutscene after the rush) showed; lower it once the end-of-rush value is measured.
    TANKER: {"Deck 2 - Guard Rush Defeated (Reward)": 34,
             "Tanker Complete": VICTORY_STORY},
    PLANT: {
        "Plant Complete": PLANT_CLEAR_STORY,              # Solidus: w61a sets 0x1D6, then d082
    },
}

# AP item name -> (kind, game slot name, amount), per chapter. CLIENT_DESIGN.md §3.1.
# Kinds: weapon (count is ammo), tool (weapon slot without ammo), ammo, unique item, stack item.
GRANTS = {
    TANKER: {
        "M9 (Snake)": ("weapon", "M9", 16),
        "USP": ("weapon", "USP", 16),
        "Grenade (Tanker)": ("weapon", "Grenade", 3),
        "Stun Grenade (Tanker)": ("weapon", "Stun Grenade", 3),
        "Chaff Grenade (Tanker)": ("weapon", "Chaff Grenade", 3),
        "M9 Ammo (Tanker)": ("ammo", "M9", 16),
        "USP Ammo": ("ammo", "USP", 16),
        "Camera": ("unique", "Camera", 1),
        "Cigarettes (Tanker)": ("unique", "Cigarettes", 1),
        "A.P. Sensor (Tanker)": ("unique", "A.P. Sensor", 1),
        "Thermal Goggles (Tanker)": ("unique", "Thermal Goggles", 1),
        "USP Suppressor": ("unique", "U.S.P. Suppressor", 1),
        "Box": ("unique", "Box 1", 1),
        "Wet Box": ("unique", "Wet Box", 1),
        "Ration (Tanker)": ("stack", "Ration", 2),
        "Bandage (Tanker)": ("stack", "Bandage", 5),
        "Pentazemin (Tanker)": ("stack", "Pentazemin", 5),
        "Cold Medicine (Tanker)": ("stack", "Cold Medicine", 1),
    },
    # Plant amounts are provisional (untested in game).
    PLANT: {
        "M9 (Raiden)": ("weapon", "M9", 16),
        "SOCOM": ("weapon", "SOCOM", 12),
        "PSG1": ("weapon", "PSG1", 10),
        "PSG1-T": ("weapon", "PSG1-T", 10),
        "M4": ("weapon", "M4", 30),
        "AKS-74u": ("weapon", "AKS-74u", 30),
        "Stinger": ("weapon", "Stinger", 4),
        "RGB6": ("weapon", "RGB-6", 6),
        "Nikita": ("weapon", "Nikita", 4),
        "Claymore": ("weapon", "Claymore", 2),
        "C4": ("weapon", "C4", 2),
        "Grenade (Plant)": ("weapon", "Grenade", 3),
        "Stun Grenade (Plant)": ("weapon", "Stun Grenade", 3),
        "Chaff Grenade (Plant)": ("weapon", "Chaff Grenade", 3),
        "HF Blade": ("tool", "High Frequency Blade", 1),
        "Coolant": ("tool", "Coolant Spray", 1),
        "D. Mic": ("tool", "Directional Microphone", 1),
        "Book": ("tool", "Book", 1),
        "M9 Ammo (Plant)": ("ammo", "M9", 16),
        "SOCOM Ammo": ("ammo", "SOCOM", 12),
        "PSG1 Ammo": ("ammo", "PSG1", 10),
        "PSG1-T Ammo": ("ammo", "PSG1-T", 10),
        "M4 Ammo": ("ammo", "M4", 30),
        "AKS-74u Ammo": ("ammo", "AKS-74u", 30),
        "Stinger Ammo": ("ammo", "Stinger", 4),
        "RGB6 Ammo": ("ammo", "RGB-6", 6),
        "Nikita Ammo": ("ammo", "Nikita", 4),
        "Cigarettes (Plant)": ("unique", "Cigarettes", 1),
        "A.P. Sensor (Plant)": ("unique", "A.P. Sensor", 1),
        "Thermal Goggles (Plant)": ("unique", "Thermal Goggles", 1),
        "Box 1": ("unique", "Box 1", 1),
        "Box 2": ("unique", "Box 2", 1),
        "Box 3": ("unique", "Box 3", 1),
        "Box 4": ("unique", "Box 4", 1),
        "Sensor A": ("unique", "Sensor A", 1),
        "Sensor B": ("unique", "Sensor B", 1),
        "BDU": ("unique", "B.D.U.", 1),
        "Mine Detector": ("unique", "Mine Detector", 1),
        "Digital Camera": ("unique", "Digital Camera", 1),
        "AKS-74u Suppressor": ("unique", "AK Suppressor", 1),
        "SOCOM Suppressor": ("unique", "SOCOM Suppressor", 1),
        "Body Armor": ("unique", "Body Armor", 1),
        "NVG": ("unique", "N.V.G.", 1),
        "Binoculars": ("unique", "Scope2", 1),
        "Box 5": ("unique", "Box 5", 1),
        "Phone": ("unique", "Phone", 1),
        "M.O. DISC": ("unique", "M.O. Disc", 1),
        # Card level = the number of Progressive Cards received so far (5 in the pool: levels 1-5;
        # the KL bridge scene waits for Card 5 instead of giving it). A grant never lowers a level.
        "Progressive Card": ("card", "Card", 1),
        "Ration (Plant)": ("stack", "Ration", 2),
        "Bandage (Plant)": ("stack", "Bandage", 5),
        "Pentazemin (Plant)": ("stack", "Pentazemin", 5),
        "Cold Medicine (Plant)": ("stack", "Cold Medicine", 1),
    },
}
# An item name may carry its chapter as a suffix ("Box 5 (Plant)", "USP (Tanker)"); the table is
# keyed by the name without it, or by the full name where both chapters have the item.
CHAPTER_SUFFIX = {" (Tanker)": TANKER, " (Plant)": PLANT}
GRANTS[TANKER]["M9"] = GRANTS[TANKER]["M9 (Snake)"]      # "M9 (Tanker)"
GRANTS[PLANT]["M9"] = GRANTS[PLANT]["M9 (Raiden)"]       # "M9 (Plant)"


def grant_entry(item_name: str) -> tuple[int, str, str, int] | None:
    """(chapter, kind, slot, amount) for an AP item name, or None if it has no grant."""
    for chapter, table in GRANTS.items():
        if item_name in table:
            return (chapter, *table[item_name])
    for suffix, chapter in CHAPTER_SUFFIX.items():
        if item_name.endswith(suffix) and item_name[:-len(suffix)] in GRANTS[chapter]:
            return (chapter, *GRANTS[chapter][item_name[:-len(suffix)]])
    return None
# Guns that have AP ammo items: ammo received before the gun waits in the gun's max field.
STASH_WEAPONS = {chapter: tuple(dict.fromkeys(slot for kind, slot, _ in table.values() if kind == "ammo"))
                 for chapter, table in GRANTS.items()}
# Weapons that are their own ammo (grenades, Claymores, C4) have no stash, so they don't
# need ANTI_CLAMP_MAX: their max is WEAPON_CAP, and grants stop there.
WEAPON_CAP = 50
# Arsenal Gear: w41a takes Raiden's gear, w43a gives it back at story 0x17E (not on arrival:
# a grant on entering w43a found the Stinger "not held" and its max read as a stash,
# 2026-12-03). Grants wait while it's gone.
CONFISCATION_STAGES = {"w41a", "w42a"}
GEAR_BACK = ("w43a", 0x17E)


def confiscated(frame) -> bool:
    """Raiden's gear is taken (Arsenal Gear, before w43a hands it back)."""
    return frame.stage in CONFISCATION_STAGES or (frame.stage == GEAR_BACK[0] and frame.plant_story < GEAR_BACK[1])
CAPPED_WEAPONS = {chapter: tuple(dict.fromkeys(slot for kind, slot, _ in table.values()
                                               if kind == "weapon" and slot not in STASH_WEAPONS[chapter]))
                  for chapter, table in GRANTS.items()}


def chapter_of(stage: str) -> int | None:
    """The chapter a gameplay stage belongs to; None for menus and cutscenes."""
    for chapter, pattern in CHAPTER_STAGE.items():
        if pattern.match(stage or ""):
            return chapter
    return None


# --------------------------------------------------------------------------- memory

class Game:
    """Thin wrapper over mgs2mem that (re)attaches lazily and never raises SystemExit."""

    def __init__(self):
        self.mem: mgs2mem.Mgs2 | None = None
        self.next_attach = 0.0
        self.razor: mgs2mem.RazorName | None = None   # the pickup name; None if it couldn't be set up
        # Safe grants (ASI plugin, #5): while the plugin applies grant batches, writes are
        # queued and commit() hands them over as one batch, applied at one point in the
        # game's frame. Reads made while building a batch are sent along as the values the
        # writes expect; reads of an address the batch already writes return the queued
        # value, as direct writes would.
        self.link: "plugin_link.PluginLink | None" = None
        self.stage = ""
        self.install: str | None = None   # the running game's folder (for the setup check)
        self.ops: list[tuple[int, int, int, int, int | None]] = []
        self.overlay: dict[tuple[int, int], int] = {}
        self.reads: dict[tuple[int, int], int] = {}
        self.pending_id: int | None = None

    def attached(self) -> bool:
        if self.mem is None and time.time() >= self.next_attach:
            try:
                self.mem = mgs2mem.Mgs2()
                logger.info("Attached to MGS2.")
            except BaseException:  # mgs2mem raises SystemExit when the game isn't running
                self.next_attach = time.time() + 3
                return False
            try:
                self.razor = mgs2mem.RazorName(self.mem.pm, self.mem.module_base)
            except Exception as e:
                self.razor = None
                logger.warning(f"Pickup names disabled (every AP spot will say Razor): {e}")
            try:                    # the running game's folder: plugin and patched scripts in place?
                exe = mgs2mem.winmodules.main_module_path(self.mem.pm.process_handle)
                self.install = os.path.dirname(exe) if exe else None
                for problem in (ap_patch.setup_problems(self.install) if self.install else []):
                    logger.warning(problem)
            except Exception:
                self.install = None
        return self.mem is not None

    def detach(self) -> None:
        if self.mem is not None:
            logger.info("Lost the game process; will retry.")
        self.mem = None
        self.razor = None              # its buffer died with the process
        self.next_attach = time.time() + 3
        self.discard()
        self.pending_id = None

    def release_name(self) -> None:
        """Client closing: give the game its own RAZOR name back."""
        if self.razor is not None:
            try:
                self.razor.restore()
            except Exception:
                pass
            self.razor = None

    # varbuf
    def varbuf_bytes(self) -> tuple[int, bytes]:
        pointer = self.mem.varbuf()
        return pointer, self.mem.pm.read_bytes(pointer, VARBUF_SPAN)

    def write_varbuf(self, offset: int, fmt: str, value: int) -> None:
        data = struct.pack(fmt, value)
        if self.batching():
            self._queue(plugin_link.BASE_VARBUF, offset, len(data), value)
            return
        self.mem.pm.write_bytes(self.mem.varbuf() + offset, data, len(data))

    def mark_collected(self, flag: int) -> int:
        """Mark a spot as had in this save (>= 0x80, like a pickup) without picking it up.
        A pickup writes the area-load counter | 0x80; this flips bit 6 of that, so a marker
        that still spawns there (after a Continue) and is picked up changes the value, and
        the client can say it was already collected (2026-12-05: it was silent). Returns the
        value written."""
        value = (self.mem.pm.read_bytes(self.mem.player_struct() + LOAD_COUNTER, 1)[0] | 0x80) ^ 0x40
        self.write_varbuf(flag, "<B", value)
        return value

    def mark_hidden(self, flag: int) -> None:
        """Stop an already-checked spot's marker spawning, without it counting as picked up here."""
        self.write_varbuf(flag, "<B", HIDDEN)

    # inventory (offsets from the inventory struct, as mgs2mem computes its addresses)
    @staticmethod
    def _inventory_offset(name: str, weapon: bool, maximum: bool) -> int:
        o = mgs2mem.offsets
        table, base = (o.WEAPONS, o.BASE_WEAPON_OFFSET) if weapon else (o.ITEMS, o.BASE_ITEM_OFFSET)
        return base + table[name] + ((o.WEAPON_MAX_DIFF if weapon else o.ITEM_MAX_DIFF) if maximum else 0)

    def _read16(self, name: str, weapon: bool, maximum: bool) -> int:
        value = self.mem.get_max(name, weapon) if maximum else self.mem.get_count(name, weapon)
        if self.batching():
            key = (plugin_link.BASE_INVENTORY, self._inventory_offset(name, weapon, maximum))
            if key in self.overlay:
                return self.overlay[key]
            self.reads[key] = value
        return value

    def _write16(self, name: str, value: int, weapon: bool, maximum: bool) -> None:
        if self.batching():
            self._queue(plugin_link.BASE_INVENTORY, self._inventory_offset(name, weapon, maximum), 2, value)
        elif maximum:
            self.mem.set_max(name, value, weapon)
        else:
            self.mem.set_count(name, value, weapon)

    def count(self, name: str, weapon: bool) -> int:
        return self._read16(name, weapon, False)

    def set_count(self, name: str, value: int, weapon: bool) -> None:
        self._write16(name, value, weapon, False)

    def max(self, name: str, weapon: bool) -> int:
        return self._read16(name, weapon, True)

    def set_max(self, name: str, value: int, weapon: bool) -> None:
        self._write16(name, value, weapon, True)

    # batches (safe grants)
    def batching(self) -> bool:
        return self.link is not None

    def _queue(self, base: int, offset: int, size: int, value: int) -> None:
        key = (base, offset)
        expected = None if key in self.overlay else self.reads.get(key)
        self.ops.append((base, offset, size, value, expected))
        self.overlay[key] = value

    def discard(self) -> None:
        """Drop writes queued but not committed (a tick that ended early)."""
        self.ops, self.overlay, self.reads = [], {}, {}

    async def commit(self) -> bool:
        """Apply the queued writes. Directly-written (no plugin) or nothing queued: True.
        With the plugin: True once it applied the batch; False if it rejected it (a value
        changed or the area did: redo it next tick) or it's still pending after a while
        (pending_id stays set, and nothing more is written until it resolves)."""
        if not self.batching() or not self.ops:
            self.discard()
            return True
        ops = self.ops
        self.discard()
        batch_id = self.link.submit(ops, self.stage)
        if batch_id is None:
            return False
        self.pending_id = batch_id
        deadline = time.time() + 1.5
        while time.time() < deadline:
            status = self.link.batch_status(batch_id)
            if status != "pending":
                self.pending_id = None
                if status == "rejected":
                    detail(f"  (game write batch {batch_id} not applied; redoing it)")
                return status == "applied"
            await asyncio.sleep(0.01)
        return False


class Frame:
    """One consistent read: stage + varbuf, with the pointer re-checked afterwards."""

    def __init__(self, game: Game):
        self.stage = game.mem.current_stage()
        pointer, self.varbuf = game.varbuf_bytes()
        self.consistent = game.mem.varbuf() == pointer and game.mem.current_stage() == self.stage
        self.story = struct.unpack_from("<H", self.varbuf, STORY)[0]
        self.plant_story = struct.unpack_from("<H", self.varbuf, PLANT_STORY)[0]
        self.n = struct.unpack_from("<H", self.varbuf, N_SLOT)[0]
        self.save_chapter = self.varbuf[CHAPTER_SLOT]     # 0 until the client claims the save
        self.chapter = chapter_of(self.stage)               # None outside gameplay stages
        self.fingerprint = struct.unpack_from("<I", self.varbuf, FINGERPRINT)[0]
        self.save_id = self.varbuf[SAVE_ID_SLOT]          # 0 on saves from before local grants
        self.ap_save = self.varbuf[AP_SAVE_SLOT] != 0       # started as an Archipelago new game

    def save_kind(self, fingerprint: int) -> str:
        """'ours' (this seed's), 'new' (an Archipelago new game the client hasn't stamped
        yet), 'other' (another seed's) or 'vanilla' (a normal MGS2 save: no fingerprint and
        no Archipelago save mark, so it was made on the unpatched game)."""
        if self.fingerprint == fingerprint:
            return "ours"
        if self.fingerprint:
            return "other"
        return "new" if self.ap_save else "vanilla"

    def flag(self, offset: int) -> bool:
        """Picked up in this save (a hidden spot, HIDDEN, doesn't count)."""
        return self.varbuf[offset] >= 0x80


# --------------------------------------------------------------------------- death link

class HpReading:
    """The player's HP values (FEATURE_IDEAS.md #3). Fields are None where a read failed."""

    def __init__(self):
        self.stage: str | None = None
        self.hp: int | None = None            # read-only copy in the player struct
        self.max_hp: int | None = None
        self.continues: int | None = None
        self.equipped: int | None = None      # equipped item slot (1 = Ration)
        self.rations: int | None = None
        self.writable: int | None = None      # address of the HP the game uses
        self.writable_hp: int | None = None
        self.dead: int | None = None          # DEAD_FLAG: 1 from the death until the area reloads
        self.error = ""



def read_hp(game: Game) -> HpReading:
    r = HpReading()
    mem, o = game.mem, mgs2mem.offsets
    try:
        r.dead = mem.pm.read_bytes(mem.module_base + o.DEAD_FLAG_RVA, 1)[0]
    except Exception as e:
        r.error = f"death flags: {e}"
    try:
        r.stage = mem.current_stage()
        player = mem.player_struct()
        r.hp, r.max_hp = struct.unpack("<HH", mem.pm.read_bytes(player + o.PLAYER_HP_OFFSET, 4))
        r.continues = struct.unpack("<h", mem.pm.read_bytes(player + o.PLAYER_CONTINUES_OFFSET, 2))[0]
        r.equipped = struct.unpack("<H", mem.pm.read_bytes(player + o.PLAYER_EQUIPPED_ITEM_OFFSET, 2))[0]
        r.rations = mem.get_count("Ration")
    except Exception as e:
        r.error = f"player struct: {e}"
    try:
        pointer = struct.unpack("<Q", mem.pm.read_bytes(mem.module_base + o.MODIFIABLE_HP_POINTER_RVA, 8))[0]
        if pointer:
            r.writable = pointer + o.MODIFIABLE_HP_OFFSET
            r.writable_hp = struct.unpack("<H", mem.pm.read_bytes(r.writable, 2))[0]
    except Exception as e:
        r.writable = r.writable_hp = None
        r.error = (r.error + "; " if r.error else "") + f"writable HP: {e}"
    return r


async def kill_player(game: Game, out=logger.info) -> bool:
    """Kill the player; True once the death has started (the dead flag turns 1). A received
    death always kills (owner's rule, 2026-12-08), so:
    - At 0 HP an equipped Ration is eaten instead of a death; unequipping it (+0x106) doesn't
      stop the first one (the game checks a live copy), but HP that comes back is written to
      0 again. Rations eaten here aren't lost: a Continue restores the checkpoint.
    - The game may be frozen (codec call, pause or item menu, a cutscene): the 0 HP sits
      until it runs again, so there's no time limit; an item menu closing still eats a Ration.
    - If the area changes first (a cutscene that loads the next area resets the HP, e.g.
      Pliskin's on the Plant) or the game goes away, returns False so the death is held
      again and applied in the next area."""
    o = mgs2mem.offsets
    first = read_hp(game)
    if first.writable is None:
        return False
    writes = 0
    while True:
        if game.mem is None:
            return False
        reading = read_hp(game)
        if reading.stage != first.stage or reading.writable != first.writable:
            out(f"Kill: the area changed before the death (now {reading.stage or '?'}); holding it again.")
            return False
        if reading.dead == 1:
            out(f"Kill: dead (wrote 0 HP {writes} time(s)).")
            return True
        if reading.writable_hp:                     # HP above 0: (re)kill
            try:
                if reading.equipped == o.RATION_SLOT:
                    game.mem.pm.write_bytes(game.mem.player_struct() + o.PLAYER_EQUIPPED_ITEM_OFFSET,
                                            struct.pack("<H", 0), 2)
                game.mem.pm.write_bytes(first.writable, struct.pack("<H", 0), 2)
            except Exception as e:
                out(f"Kill: write failed: {e}")
                return False
            writes += 1
            if writes > 1:
                out(f"Kill: HP came back ({reading.writable_hp}, rations {reading.rations}); wrote 0 again.")
        await asyncio.sleep(0.05)


def killable(game: Game, reading: HpReading, since: float) -> str:
    """Why a held death can't be applied yet ("" when it can). Gameplay stages only (not the
    title or cutscene stages), the area settled for STABLE_SECONDS like grants (a Continue
    reloads the same stage: the writable HP moving counts as a reload), the player alive
    (dead flag 0: not dying or on the game over screen) with the writable HP above 0."""
    if reading.stage is None or chapter_of(reading.stage) is None:
        return f"not in gameplay (stage {reading.stage or '?'})"
    if reading.writable is None or reading.writable_hp is None:
        return "no writable HP"
    if time.time() - since < STABLE_SECONDS:
        return "area still loading"
    if reading.writable_hp == 0:
        return "HP already 0"
    return ""


def dead_in_gameplay(reading: HpReading) -> bool:
    """Dying or on the game over screen (the dead flag is stale on the title, so gameplay only)."""
    return (reading.stage is not None and chapter_of(reading.stage) is not None
            and reading.writable is not None and reading.dead == 1)


async def deathlink_receiver(ctx: "MGS2Context") -> None:
    """Apply a held death (ctx.pending_death) as soon as the player can be killed. Owner's
    rules (2026-12-08): held through the title, cutscene stages, codec calls and menus, then
    killed; at most one death is ever held (more just keep it); and a death while the player
    is already dead (dying, game over / continue screen) is dropped, so an away player isn't
    chain-killed by everyone else's deaths."""
    game = ctx.game_mem
    area, since, last_reason = None, time.time(), None
    was_dead: bool | None = None        # dead flag in gameplay last tick (None: unknown, e.g. just attached)
    while not ctx.exit_event.is_set():
        await asyncio.sleep(0.1)
        if game.mem is None:
            area, was_dead = None, None
            continue
        reading = read_hp(game)
        if (reading.stage, reading.writable) != area:
            area, since = (reading.stage, reading.writable), time.time()
        # Send: the dead flag turning 1 in gameplay is a death of any kind (HP, a fall, an
        # alert or timer game over), whether the player then picks Continue or Exit.
        in_gameplay = (reading.stage is not None and chapter_of(reading.stage) is not None
                       and reading.writable is not None and reading.dead is not None)
        dead = reading.dead == 1 if in_gameplay else None
        if dead is not None and was_dead is False and dead:
            if ctx.caused_death:
                detail("Death Link: died from a received death; not sending it back.")
            elif ctx.save_problem:
                detail("Death Link: died on a save that isn't this seed's; not sending it.")
            elif ctx.ready and "DeathLink" in ctx.tags:
                name = ctx.player_names.get(ctx.slot, "Someone") if ctx.slot is not None else "Someone"
                chapter = CHAPTER_NAME.get(chapter_of(reading.stage), "MGS2")
                await ctx.send_death(f"{name} died ({chapter}).")
        if dead is False:
            ctx.caused_death = False
        if dead is not None:
            was_dead = dead
        if ctx.pending_death is None:
            last_reason = None
            continue
        if dead_in_gameplay(reading):
            logger.info(f"Death Link: dropped the death from {ctx.pending_death} (already dead).")
            ctx.pending_death = None
            last_reason = None
            continue
        # Another seed's save or a normal MGS2 one: the client leaves it alone, Death Link too.
        reason = "this save isn't this seed's" if ctx.save_problem else killable(game, reading, since)
        if reason:
            if reason != last_reason:
                detail(f"Death Link: holding the death from {ctx.pending_death}: {reason}.")
                last_reason = reason
            continue
        source, ctx.pending_death = ctx.pending_death, None
        if await kill_player(game, detail):
            ctx.caused_death = True
            logger.info(f"Death Link: killed by {source}.")
            try:                                        # say why in the game's item feed
                c = plugin_link.colour
                ctx.plugin_link.push_message(c("trap") + "Death Link" + c("text") + " - killed by "
                                             + c("player") + source)
            except Exception:
                pass
        elif ctx.pending_death is None:
            ctx.pending_death = source                 # not applied: hold it again
        last_reason = None









# --------------------------------------------------------------------------- grants

def reset_stash(game: Game, chapter: int) -> None:
    """Empty the stash of every unowned gun (new game or chapter switch: the max may hold anything)."""
    for w in STASH_WEAPONS[chapter]:
        if game.count(w, True) == NOT_HELD:
            game.set_max(w, 0, True)
    for item, value in ITEM_MAX.items():
        if game.max(item, False) < value:
            game.set_max(item, value, False)


def flush_stash(game: Game, chapter: int) -> None:
    """A gun that just became owned gets the ammo stashed in its max."""
    for w in STASH_WEAPONS[chapter]:
        current = game.count(w, True)
        if current == NOT_HELD:
            continue
        stash = game.max(w, True)          # read before writing current
        if stash >= ANTI_CLAMP_MAX:        # a stash is always below it (asserted when stashing)
            if stash > ANTI_CLAMP_MAX:     # saves from before the cap: max raised to fit (SOCOM 348)
                game.set_max(w, ANTI_CLAMP_MAX, True)
                if current > ANTI_CLAMP_MAX:
                    game.set_count(w, ANTI_CLAMP_MAX, True)
            continue
        new = min(current + stash, ANTI_CLAMP_MAX)
        game.set_max(w, ANTI_CLAMP_MAX, True)
        game.set_count(w, new, True)
        detail(f"  {w}: now owned, added {stash} stashed rounds -> {new}")
    # Saves from before WEAPON_CAP carry a max of 300 on these; bring them down.
    for w in CAPPED_WEAPONS[chapter]:
        if game.max(w, True) > WEAPON_CAP:
            game.set_max(w, WEAPON_CAP, True)
            current = game.count(w, True)
            if current != NOT_HELD and current > WEAPON_CAP:
                game.set_count(w, WEAPON_CAP, True)


def apply_grant(game: Game, item_name: str, chapter: int, copies: int = 1) -> str:
    """Write one AP item into the inventory; returns a log line. `copies` is how many of this
    item have been received up to and including this one (used by progressive items)."""
    entry = grant_entry(item_name)
    if entry is None:
        return f"{item_name}: no mapping, skipped"
    item_chapter, kind, slot, amount = entry
    if item_chapter != chapter:
        return f"for the {CHAPTER_NAME[item_chapter]} save, skipped here"

    if kind == "card":
        current = game.count(slot, False)
        current = 0 if current == NOT_HELD else current
        level = max(current, copies * amount)
        if game.max(slot, False) < level:
            game.set_max(slot, level, False)
        game.set_count(slot, level, False)
        return f"{slot}: level {current} -> {level}"

    if kind == "tool":
        if game.count(slot, True) in (0, NOT_HELD):
            if game.max(slot, True) < amount:
                game.set_max(slot, amount, True)
            game.set_count(slot, amount, True)
            return f"{slot}: granted"
        return f"{slot}: already held"

    if kind == "weapon" and slot in CAPPED_WEAPONS[chapter]:
        current = game.count(slot, True)
        held = 0 if current == NOT_HELD else current
        new = min(held + amount, WEAPON_CAP)
        game.set_max(slot, WEAPON_CAP, True)
        game.set_count(slot, new, True)
        capped = " (at the cap)" if held + amount > WEAPON_CAP else ""
        return f"{slot}: {'granted' if current == NOT_HELD else f'{held} ->'} {new}{capped}"

    if kind == "weapon":
        current = game.count(slot, True)
        if current == NOT_HELD:
            # A max >= ANTI_CLAMP_MAX is a real max (an owned gun's), not ammo waiting for it.
            stash = game.max(slot, True) if slot in STASH_WEAPONS[chapter] else 0
            stash = stash if stash < ANTI_CLAMP_MAX else 0
            game.set_max(slot, ANTI_CLAMP_MAX, True)
            game.set_count(slot, min(amount + stash, ANTI_CLAMP_MAX), True)
            return f"{slot}: granted with {amount}" + (f" + {stash} stashed" if stash else "")
        new, capped = add_ammo(game, slot, current, amount)
        return f"{slot}: already held, +{amount} -> {new}{capped}"

    if kind == "ammo":
        current = game.count(slot, True)
        if current == NOT_HELD:
            stash = game.max(slot, True) + amount
            if stash >= ANTI_CLAMP_MAX:
                return f"{slot} ammo: stash would reach {stash}, skipped"
            game.set_max(slot, stash, True)
            return f"{slot} ammo: weapon not held, stashed -> {stash} pending"
        new, capped = add_ammo(game, slot, current, amount)
        return f"{slot} ammo: +{amount} -> {new}{capped}"

    current = game.count(slot, False)
    if current == NOT_HELD:
        current = 0
    cap = ITEM_MAX.get(slot)
    if kind == "unique":
        new = max(current, amount)
    else:
        new = current + amount if cap is None else min(current + amount, cap)
    wanted = new if cap is None else cap
    if game.max(slot, False) < wanted or (cap is not None and game.max(slot, False) > cap):
        game.set_max(slot, wanted, False)
    game.set_count(slot, new, False)
    return f"{slot}: {current} -> {new}" + (" (at the cap)" if cap is not None and current + amount > cap else "")


def add_ammo(game: Game, slot: str, current: int, amount: int) -> tuple[int, str]:
    """Add rounds to an owned gun, up to ANTI_CLAMP_MAX (which is also its max). Returns the
    new count and a note if the cap cut it. Before 2026-12-05 the max was raised to fit, so
    an older save can be above the cap: the next grant brings it back down."""
    new = min(current + amount, ANTI_CLAMP_MAX)
    if game.max(slot, True) != ANTI_CLAMP_MAX:
        game.set_max(slot, ANTI_CLAMP_MAX, True)
    game.set_count(slot, new, True)
    return new, " (at the cap)" if current + amount > ANTI_CLAMP_MAX else ""


class MGS2CommandProcessor(ClientCommandProcessor):
    def _cmd_patch(self, folder: str = "") -> bool:
        """Prepare MGS2 for Archipelago: install the plugin and its patched scripts (close the game first). Optionally give the MGS2 folder."""
        return self._run_patcher("apply", folder)

    def _cmd_unpatch(self, folder: str = "") -> bool:
        """Remove the plugin's patched scripts so MGS2 plays unpatched (close the game first). Optionally give the MGS2 folder."""
        return self._run_patcher("restore", folder)

    # Take the rest of the line as typed: the default parsing treats backslashes in a
    # Windows path as escapes.
    _cmd_patch.raw_text = True
    _cmd_unpatch.raw_text = True

    def _run_patcher(self, mode: str, folder: str) -> bool:
        ctx: MGS2Context = self.ctx
        if ctx.game_mem.attached():
            self.output("Close MGS2 first: the plugin reads its patched scripts when the game starts.")
            return True
        install = folder.strip().strip('"') or ap_patch.find_install()
        if not install:
            self.output("Couldn't find MGS2 through Steam. Give its folder, e.g. "
                        r'/patch C:\Program Files (x86)\Steam\steamapps\common\MGS2')
            return True
        self.output(("Building the plugin's patched scripts" if mode == "apply" else "Removing them")
                    + f" in {install}...")
        try:
            # The bundled manifest is what the client reads; only a checkout regenerates it.
            summary = ap_patch.run(mode, install, write_manifest=False, out=file_only)
        except BaseException as e:                      # the patcher raises SystemExit on problems
            self.output(f"{'Patching' if mode == 'apply' else 'Restoring'} failed: {e}")
            return True
        self.output(summary)
        if mode == "apply":
            problems = ap_patch.setup_problems(install)
            for problem in problems:
                logger.warning(problem)
            if not problems:
                self.output("Start MGS2 now.")
        return True

    def _cmd_extract_asi(self, folder: str = "") -> bool:
        """Save the Archipelago plugin (MGS2Archipelago.asi) that came with this client to a folder, to copy into MGS2's plugins folder yourself. /patch normally installs it."""
        data = ap_patch.bundled_plugin()
        if data is None:
            self.output("No plugin is bundled with this client (a development checkout without a build).")
            return True
        target = folder.strip().strip('"') or runtime_dir("plugin")
        path = os.path.join(target, ap_patch.BUNDLED_ASI)
        try:
            os.makedirs(target, exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            self.output(f"Couldn't write {path}: {e}")
            return True
        self.output(f"Saved the plugin to {path}. With MGS2 closed, copy it into the plugins folder inside the "
                    r"MGS2 folder (usually C:\Program Files (x86)\Steam\steamapps\common\MGS2\plugins).")
        try:
            os.startfile(target)                        # open the folder (Windows)
        except (AttributeError, OSError):
            pass
        return True

    _cmd_extract_asi.raw_text = True

    def _cmd_debug(self) -> bool:
        """Toggle showing detail messages (checks, grants, stage changes) here. They always go to the log file."""
        global DEBUG
        DEBUG = not DEBUG
        self.output(f"Detail messages {'shown' if DEBUG else 'hidden (still written to the log file)'}.")
        return True

    def _cmd_mgs2(self) -> bool:
        """Show the game-side state the client sees."""
        ctx: MGS2Context = self.ctx
        game = ctx.game_mem
        if not game.attached():
            self.output("Game not attached.")
            return True
        try:
            frame = Frame(game)
            own = {"ours": "this seed", "new": "empty (new game)",
                   "vanilla": "empty, NORMAL MGS2 SAVE (no Archipelago mark)"}.get(
                frame.save_kind(ctx.fingerprint), f"OTHER SEED ({frame.fingerprint:#010x})")
            save = CHAPTER_NAME.get(frame.save_chapter, "unclaimed")
            self.output(f"stage {frame.stage}, story {frame.story}, plant story {frame.plant_story:#x}, "
                        f"{save} save, N {frame.n} of "
                        f"{len(ctx.items_received)} received, fingerprint {own}")
            got = [m["location"] for m in ctx.manifest
                   if m["chapter"] == frame.save_chapter and frame.flag(m["flag"])]
            self.output(f"{len(got)} manifest flags set; {len(ctx.checked_locations)} checked on the server")
            for w in STASH_WEAPONS.get(frame.save_chapter, ()):
                self.output(f"  {w}: count {game.count(w, True)}, max {game.max(w, True)}")
        except Exception as e:
            self.output(f"read failed: {e}")
        return True



class MGS2Context(CommonContext):
    game = GAME
    items_handling = 0b111
    command_processor = MGS2CommandProcessor

    def __init__(self, server_address, password, ignore_version: bool):
        super().__init__(server_address, password)
        self.ignore_version = ignore_version
        self.game_mem = Game()
        self.pending_death: str | None = None   # who sent the death being held (deathlink_receiver)
        self.caused_death = False                # the current death is one we applied: don't send it back
        self.manifest = [m for m in json.loads(read_resource("ap_manifest.json")) if m["normal"]]
        for m in self.manifest:
            m["chapter"] = chapter_of(m["stage"])   # a flag is only read in a save of its chapter
        self.ready = False                    # connected + version ok + ids mapped
        self.seed_version_blocked: str | None = None   # seed's apworld version when the client refused it
        self.plugin_link = plugin_link.PluginLink()     # status and item messages for the ASI plugin's overlay
        self.plugin_names: dict[int, str] | None = None  # last pickup-name table sent to the plugin
        self.plugin_looks: dict[int, tuple[int, int, int]] | None = None   # last pickup-look table sent
        self.plugin_checked: list[tuple[int, int]] | None = None   # last checked-spot list sent
        self.feed_items_seen: int | None = None         # items_received already shown (None: next packet is the baseline)
        self.feed_hints_seen: set[tuple[int, int, int]] = set()   # (receiver, finder, location) shown this connection
        self.last_item_sound = 0.0
        self.fingerprint = 0
        self.save_problem = 0                   # plugin_link.OTHER_SEED_SAVE / VANILLA_SAVE for the loaded save, else 0
        self.location_id: dict[str, int] = {}  # manifest location -> AP id
        self.start_ids: dict[int, list[int]] = {}   # chapter -> AP ids of its Start checks
        self.story_ids: dict[int, tuple[int, int]] = {}   # AP id -> (chapter, story value that sends it)
        self.completion_ids: list[int] = []     # AP ids of the seed's COMPLETION_CHECKS; empty = old Tanker-only goal
        self.goal_text = "Tanker and Plant"     # the chapters to clear, for messages
        self.seed_chapters = 0                  # plugin_link.CHAPTER_BITS of the seed, for the New Game menu
        self.local_items: dict[int, int] = {}   # own-world location id -> own item id (slot_data); rest is remote
        self.remote_items: dict[int, int] = {}  # own-world location id -> the slot whose item it holds (slot_data)
        self.location_row: dict[int, dict] = {} # AP location id -> its manifest row (flag, chapter)
        self._local_grants: dict[str, set[int]] | None = None   # save id -> location ids granted at pickup
        self.spoiler_logged_for: str | None = None   # seed the spoiler was written for (once per session)
        self.spoiler_pending = False
        self.warned: set[str] = set()
        # Chapter shortcuts (shortcuts.py): table from shortcuts.json, unlocks in data storage.
        try:
            self.shortcut_table = shortcuts.parse(read_resource("shortcuts.json"))
        except (OSError, ValueError, KeyError) as e:
            logger.warning(f"Chapter shortcuts unavailable: shortcuts.json couldn't be read ({e}).")
            self.shortcut_table = []
        self.shortcuts_on = False               # this seed has them (slot_data chapter_shortcuts)
        self.shortcut_key: str | None = None    # data storage key for this slot
        self.shortcut_mask = 0                  # unlocked bits, as far as we know
        self.shortcut_published: tuple[int, int] | None = None   # (mask, fingerprint) last written to the link
        self.snapshot_written: tuple[int, int] | None = None     # (fingerprint, bit) in the link's snapshot block
        self.shortcut_checks_seen = 0           # len(checked_locations) at the last event-check look
        self.script_crcs: dict[str, int] = {}   # cutscene stage -> its original script CRC

    # Local grants (CLIENT_DESIGN.md, step 5): own items are given at pickup, even offline,
    # and the server's copy is skipped when this save already got it.
    def local_grant_name(self, code: int, chapter: int) -> str | None:
        """The item name if location `code` holds one of our own items that can be granted
        straight away in a `chapter` save; None otherwise. Progressive Cards stay
        server-granted (their level counts every card received)."""
        item = self.local_items.get(code)
        if item is None:
            return None
        name = self.item_names.lookup_in_game(item, GAME)
        entry = grant_entry(name)
        if entry is None or entry[0] != chapter or entry[1] == "card":
            return None
        return name

    def _grants_file(self) -> str:
        return os.path.join(LOCAL_GRANTS_DIR, f"{self.fingerprint:08x}.json")

    def granted_locally(self, save_id: int) -> set[int]:
        """Location ids this save (by its save id) was given at pickup, for this seed."""
        if self._local_grants is None:
            try:
                with open(self._grants_file(), encoding="utf-8") as f:
                    self._local_grants = {k: set(v) for k, v in json.load(f).items()}
            except (OSError, ValueError):
                self._local_grants = {}
        return self._local_grants.setdefault(str(save_id), set())

    def received_index(self, code: int) -> int | None:
        """Where our own item from location `code` is in the received list (None: not there,
        e.g. another player's item, or offline with the list empty)."""
        for index, item in enumerate(self.items_received):
            if item.location == code and item.player == self.slot:
                return index
        return None

    def record_local_grant(self, save_id: int, code: int) -> None:
        self.granted_locally(save_id).add(code)
        os.makedirs(LOCAL_GRANTS_DIR, exist_ok=True)
        with open(self._grants_file(), "w", encoding="utf-8") as f:
            json.dump({k: sorted(v) for k, v in self._local_grants.items()}, f)

    def server_live(self) -> bool:
        """The server connection is open right now (the check CommonContext.send_msgs uses).
        `ready` alone stays True through an outage; this doesn't."""
        return bool(self.server and self.server.socket.open and not self.server.socket.closed)

    def pickup_name(self, m: dict) -> str:
        """What the Razor should say for this manifest spot: the item's name in capitals
        if it's one of ours, AP ITEM: <PLAYER> for another player's (the game's pickup names
        are capitals), else ARCHIPELAGO ITEM (unknown, e.g. a seed from before 0.2.0)."""
        code = self.location_id.get(m["location"], -1)
        item = self.local_items.get(code)
        if item is not None:
            return self.item_names.lookup_in_game(item, GAME).upper()
        owner = self.player_names.get(self.remote_items.get(code, -1))
        if not owner:
            return REMOTE_NAME
        # Slot names are at most 16 characters, so this fits; cut the name, not the prefix,
        # if a longer one ever turns up (the plugin link would cut it anywhere).
        owner = owner.upper().encode("ascii", "replace").decode("ascii")
        return REMOTE_PREFIX + owner[:PICKUP_NAME_MAX - len(REMOTE_PREFIX)]

    def pickup_look(self, m: dict) -> tuple[int, int, int] | None:
        """The models this manifest spot should show (looks.py): our item's own, or the
        Archipelago logo for another player's. None keeps the spot's vanilla look."""
        item = self.local_items.get(self.location_id.get(m["location"], -1))
        return looks.look_hashes(None if item is None else self.item_names.lookup_in_game(item, GAME))

    async def server_auth(self, password_requested: bool = False):
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    async def disconnect(self, allow_autoreconnect: bool = False):
        self.ready = False
        self.seed_version_blocked = None
        await super().disconnect(allow_autoreconnect)

    def log_spoiler(self) -> None:
        """Write every location of this world and what it holds to the log file (testing aid)."""
        order = {self.location_id[m["location"]]: i for i, m in enumerate(self.manifest)
                 if m["location"] in self.location_id}
        rows = []
        for code in sorted(self.server_locations, key=lambda c: (order.get(c, len(order)), c)):
            info = self.locations_info.get(code)
            location = self.location_names.lookup_in_game(code, GAME)
            if info is None:
                rows.append(f"  {location:62}  (not scouted)")
                continue
            item = self.item_names.lookup_in_slot(info.item, info.player)
            owner = "yours" if info.player == self.slot else f"for {self.player_names.get(info.player, info.player)}"
            mark = "*" if info.flags & 0b001 else " "        # * = progression
            rows.append(f"  {location:62} {mark} {item}  ({owner})")
        file_only(f"=== Spoiler: {len(rows)} locations in this world (* = progression) ===\n" + "\n".join(rows))

    @property
    def room_seed_name(self) -> str | None:
        """The seed name the server reported in RoomInfo. Newer CommonClient keeps it in
        server_seed_name; released Archipelago (0.6.7) only sets seed_name."""
        return getattr(self, "server_seed_name", None) or self.seed_name

    def on_print_json(self, args: dict):
        super().on_print_json(args)
        try:
            lines = self.feed_lines(args)
        except Exception:   # never let an overlay message break the client
            lines = []
        for line in lines:
            self.plugin_link.push_message(line)

    # Server messages in the feed (planning/FEATURE_IDEAS.md #8). The client window shows
    # every message as before; the plugin's [feed] switches (plugin_link.FEED_*) decide what
    # also goes to the feed. Left out entirely: Tutorial, CommandResult, AdminCommandResult,
    # TagsChanged, ItemCheat (the "Received" line covers cheats), and items between other
    # players.
    CHAT_WIDTH = 80          # characters per feed line for chat
    CHAT_LINES = 3           # then "..."

    def feed_lines(self, args: dict) -> list[str]:
        kind = args.get("type")
        if kind == "ItemSend":
            line = self.found_message(args)
            return [line] if line else []
        if self.slot is None:
            return []
        groups = self.plugin_link.feed_groups()
        c = plugin_link.colour
        if kind == "Hint":
            return self.hint_lines(args, groups)
        if kind in ("Goal", "Release", "Collect"):
            if not groups & (plugin_link.FEED_GOALS if kind == "Goal" else plugin_link.FEED_RELEASE_COLLECT):
                return []
            slot = args.get("slot")
            if slot is None or args.get("team", self.team) != self.team:
                return []
            you = slot == self.slot
            who = c("me") + "You" if you else self._player_text(slot)
            if kind == "Goal":
                text = " completed your goal!" if you else " completed their goal"
            elif kind == "Release":
                text = " released your remaining items" if you else " released their remaining items"
            else:
                text = " collected your remaining items" if you else " collected their remaining items"
            return [who + c("text") + text]
        if kind == "Countdown":
            if not groups & plugin_link.FEED_COUNTDOWN:
                return []
            count = args.get("countdown")
            text = self.plain_text(args)
            if text.startswith("Starting countdown"):
                return [c("text") + "Countdown: " + c("location") + f"{count}s"]
            return [c("location") + ("GO!" if count == 0 else str(count))]
        if kind == "ServerChat":
            if not groups & plugin_link.FEED_SERVER:
                return []
            return self.wrapped(c("player") + "Server" + c("text") + ": ", str(args.get("message", "")))
        if kind in ("Join", "Part"):
            if not groups & plugin_link.FEED_JOINS:
                return []
            slot = args.get("slot")
            if slot is None or slot == self.slot or args.get("team", self.team) != self.team:
                return []
            if kind == "Join" and set(args.get("tags") or ()) & {"Tracker", "TextOnly", "HintGame"}:
                return []
            return [self._player_text(slot) + c("text") + (" joined" if kind == "Join" else " left")]
        if kind == "Chat":
            if not groups & plugin_link.FEED_CHAT:
                return []
            slot = args.get("slot")
            if slot is None or args.get("team", self.team) != self.team:
                return []
            return self.wrapped(self._player_text(slot) + c("text") + ": ", str(args.get("message", "")))
        return []

    def hint_lines(self, args: dict, groups: int) -> list[str]:
        """A hint that involves this slot, not found yet, shown once per connection (a bare
        !hint makes the server send every hint again)."""
        if args.get("found"):
            return []
        item = args.get("item")
        receiver = args.get("receiving")
        if item is None or receiver is None:
            return []
        if isinstance(item, dict):
            item = NetworkItem(item["item"], item["location"], item["player"], item.get("flags", 0))
        finder = item.player
        for_you, in_your_world = receiver == self.slot, finder == self.slot
        if not (for_you and groups & plugin_link.FEED_HINTS_FOR_YOU
                or in_your_world and groups & plugin_link.FEED_HINTS_IN_YOUR_WORLD):
            return []
        key = (receiver, finder, item.location)
        if key in self.feed_hints_seen:
            return []
        self.feed_hints_seen.add(key)
        c = plugin_link.colour
        owner = c("me") + "your " if for_you else self._player_text(receiver) + c("text") + "'s "
        place = (c("me") + "your " if in_your_world else self._player_text(finder) + c("text") + "'s ")
        location = self.location_names.lookup_in_slot(item.location, finder)
        return [c("text") + "Hint: " + owner + self._item_text(item, receiver) + c("text") + " is at "
                + place + c("location") + location]

    @staticmethod
    def plain_text(args: dict) -> str:
        """A PrintJSON's text without the server's "[Server]: " prefix."""
        text = "".join(str(part.get("text", "")) for part in args.get("data") or () if isinstance(part, dict))
        return text.removeprefix("[Server]: ")

    def wrapped(self, prefix: str, message: str) -> list[str]:
        """prefix + message over feed lines of about CHAT_WIDTH characters, split at spaces,
        at most CHAT_LINES (the last ends in "..." when cut)."""
        c = plugin_link.colour
        words, lines, current = message.split(), [], ""
        for word in words:
            while len(word) > self.CHAT_WIDTH:            # one very long word: hard split
                if current:
                    lines.append(current)
                current = ""
                lines.append(word[:self.CHAT_WIDTH])
                word = word[self.CHAT_WIDTH:]
            if current and len(current) + 1 + len(word) > self.CHAT_WIDTH:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}" if current else word
        if current or not lines:
            lines.append(current)
        if len(lines) > self.CHAT_LINES:
            lines = lines[:self.CHAT_LINES]
            lines[-1] = lines[-1][:self.CHAT_WIDTH - 3].rstrip() + "..."
        return [prefix + c("text") + lines[0]] + ["  " + c("text") + line for line in lines[1:]]

    # On-screen item feed (plugin_link). Found/sent lines come from the server's ItemSend
    # messages; received lines come from ReceivedItems, which every item arrives through
    # (the server console's /send only broadcasts plain text, no ItemSend).

    def _item_text(self, item: NetworkItem, receiver: int) -> str:
        c = plugin_link.colour
        return c(plugin_link.item_colour(item.flags)) + self.item_names.lookup_in_slot(item.item, receiver)

    def _player_text(self, slot: int) -> str:
        c = plugin_link.colour
        return c("me" if slot == self.slot else "player") + self.player_names.get(slot, f"Player {slot}")

    def _location_text(self, item: NetworkItem) -> str:
        """ " (location)" in the finder's world, or "" (cheats and starting items have none)."""
        if item.location is None or item.location < 0 or item.player <= 0:
            return ""
        c = plugin_link.colour
        return (c("text") + " (" + c("location") + self.location_names.lookup_in_slot(item.location, item.player)
                + c("text") + ")")

    def found_message(self, args: dict) -> str | None:
        """Line for an ItemSend where this slot found the item (its own or another
        player's). None for everything else; received items are ReceivedItems' job."""
        if args.get("type") != "ItemSend" or self.slot is None:
            return None
        item = args.get("item")
        if item is None:
            return None
        if isinstance(item, dict):
            item = NetworkItem(item["item"], item["location"], item["player"], item.get("flags", 0))
        receiver = args.get("receiving")
        if item.player != self.slot:
            return None
        c = plugin_link.colour
        if receiver == self.slot:
            return c("text") + "You found your " + self._item_text(item, receiver) + self._location_text(item)
        return (c("text") + "Sent " + self._item_text(item, receiver) + c("text") + " to "
                + self._player_text(receiver) + self._location_text(item))

    def received_message(self, item: NetworkItem) -> str:
        c = plugin_link.colour
        return (c("text") + "Received " + self._item_text(item, self.slot) + c("text") + " from "
                + self._player_text(item.player) + self._location_text(item))

    def feed_received_items(self) -> None:
        """After a ReceivedItems packet: a line for each item new since the last one, except
        our own finds (found_message has those). The first packet of a connection is the
        full list so far: it only sets the baseline, so old items aren't replayed."""
        count = len(self.items_received)
        if self.feed_items_seen is None or count < self.feed_items_seen:
            self.feed_items_seen = count
            return
        new = [item for item in self.items_received[self.feed_items_seen:count] if item.player != self.slot]
        for item in new:
            self.plugin_link.push_message(self.received_message(item))
        self.feed_items_seen = count
        self.maybe_item_sound(new)

    # Item-received sound (plugin, sound.cpp): for items from other players (and /send) of
    # the classes set in the plugin's INI ([sound] classes, default progression + useful);
    # our own pickups already make the game's pickup sound. At most one per
    # ITEM_SOUND_COOLDOWN seconds, so a release or collect plays one, not dozens.
    ITEM_SOUND_COOLDOWN = 1.5

    def maybe_item_sound(self, items) -> None:
        wanted = self.plugin_link.item_sound_classes()
        if wanted is None or not items:
            return
        if wanted and not any(item.flags & wanted for item in items):
            return
        now = time.time()
        if now - self.last_item_sound < self.ITEM_SOUND_COOLDOWN:
            return
        self.last_item_sound = now
        self.plugin_link.play_sound()

    def on_deathlink(self, data: dict) -> None:
        """Another player died: hold the death until this player can be killed (deathlink_receiver)."""
        super().on_deathlink(data)
        source = str(data.get("source") or "another player")
        if self.pending_death is None:
            self.pending_death = source

    def on_package(self, cmd: str, args: dict):
        if cmd == "LocationInfo" and self.spoiler_pending:
            self.spoiler_pending = False
            self.log_spoiler()
            return
        if cmd == "ReceivedItems":
            try:
                self.feed_received_items()
            except Exception:   # never let an overlay message break the client
                pass
            return
        if cmd == "Retrieved" and self.shortcut_key:
            value = (args.get("keys") or {}).get(self.shortcut_key)
            if value is not None:
                self.shortcut_mask |= int(value)
            return
        if cmd == "SetReply" and self.shortcut_key and args.get("key") == self.shortcut_key:
            self.shortcut_mask |= int(args.get("value") or 0)
            return
        if cmd != "Connected":
            return
        if self.plugin_link.plugin_mode() == plugin_link.MODE_VANILLA:
            self.warn_red("MGS2 is running without its Archipelago patch, so the client won't change the game "
                          "and nothing you do in it counts. Close the game, type /patch, and start it again.")
        self.ready = False
        self.seed_version_blocked = None
        self.feed_items_seen = None   # the next ReceivedItems is the full list: baseline only
        self.feed_hints_seen = set()
        slot_data = args.get("slot_data") or {}
        version = slot_data.get("apworld_version")
        if not same_minor_version(version, APWORLD_VERSION):
            msg = (f"apworld version mismatch: seed has {version!r}, client expects "
                   f"{minor_series(APWORLD_VERSION)}. Use the client from the apworld the seed was "
                   "generated with, or regenerate the seed with the current apworld.")
            if not self.ignore_version:
                logger.error(msg + " Client will not touch the game. (--ignore-version to override)")
                self.seed_version_blocked = str(version)
                return
            logger.warning(msg + " Continuing because of --ignore-version.")
        death_link = bool(slot_data.get("death_link"))
        asyncio.create_task(self.update_death_link(death_link))
        if death_link:
            logger.info("Death Link is on for this seed: when you die, everyone with Death Link dies, "
                        "and the other way round.")

        names = self.location_names[GAME]         # id -> name, from the server's data package
        by_name = {name: code for code, name in names.items()}
        self.location_id = {}
        for m in self.manifest:
            if m["location"] in by_name:
                self.location_id[m["location"]] = by_name[m["location"]]
            else:
                detail(f"Manifest location not in this seed: {m['location']}")
        self.start_ids = {chapter: [by_name[n] for n in names if n in by_name]
                          for chapter, names in START_CHECKS.items()}
        self.story_ids = {by_name[n]: (chapter, story) for chapter, checks in STORY_CHECKS.items()
                          for n, story in checks.items() if n in by_name}
        goals = CHAPTER_GOALS.get(slot_data.get("chapters"), COMPLETION_CHECKS)
        self.completion_ids = [by_name[n] for n in goals] if all(n in by_name for n in goals) else []
        self.goal_text = " and ".join(n.removesuffix(" Complete") for n in goals)
        self.seed_chapters = plugin_link.CHAPTER_BITS.get(slot_data.get("chapters"), plugin_link.CHAPTER_BITS["both"])
        unmapped = ({code for code in names if code > 0} - set(self.location_id.values())
                    - {code for ids in self.start_ids.values() for code in ids} - set(self.story_ids))
        for code in sorted(unmapped):
            detail(f"Seed location with no flag in the manifest: {names[code]}")
        for code, name in sorted(self.item_names[GAME].items()):
            if code > 0 and grant_entry(name) is None:
                detail(f"Seed item the client can't grant: {name}")

        # Which spots hold our own items (apworld 0.0.3+). Missing on an older seed: every
        # spot is then treated as remote and named ARCHIPELAGO ITEM.
        self.local_items = {int(code): int(item) for code, item in (slot_data.get("local_items") or {}).items()}
        # Whose item each other spot holds (apworld 0.2.0+); missing: ARCHIPELAGO ITEM.
        self.remote_items = {int(code): int(slot) for code, slot in (slot_data.get("remote_items") or {}).items()}
        self.location_row = {self.location_id[m["location"]]: m for m in self.manifest
                             if m["location"] in self.location_id}
        self._local_grants = None                  # reloaded for this seed's fingerprint on first use

        seed = f"{self.room_seed_name}|{self.team}|{self.slot}"
        self.fingerprint = (zlib.crc32(seed.encode()) & 0xFFFFFFFF) or 1
        logger.info(f"Ready: {len(self.location_id)} locations, {len(self.local_items)} of them hold your own items.")
        detail(f"  seed fingerprint {self.fingerprint:#010x}")
        self.warned.clear()
        self.ready = True
        self.connect_shortcuts(slot_data)

        # Seed info and spoiler, to the log file only (kept for the beta: helps with bug reports).
        file_only(f"Seed info: seed {self.room_seed_name}, slot {self.username!r} (#{self.slot}), "
                  f"team {self.team}, fingerprint {self.fingerprint:#010x}, apworld {version}, "
                  f"{len(self.server_locations)} locations, {len(self.local_items)} hold own items")
        if self.spoiler_logged_for != seed:
            self.spoiler_logged_for = seed
            self.spoiler_pending = True
            asyncio.create_task(self.send_msgs([{"cmd": "LocationScouts", "create_as_hint": 0,
                                                 "locations": sorted(self.server_locations)}]))

    # Chapter shortcuts (planning/FEATURE_IDEAS.md #7).

    def connect_shortcuts(self, slot_data: dict) -> None:
        """On Connected: read and follow this slot's unlocks, and set the ones whose event
        checks are already done (seeds in progress before the client tracked them)."""
        self.shortcut_mask = 0
        self.snapshot_written = None
        # They all start in the Plant, so a Tanker-only seed has none.
        self.shortcuts_on = (bool(slot_data.get("chapter_shortcuts")) and bool(self.shortcut_table)
                             and slot_data.get("chapters") != "tanker")
        if not self.shortcuts_on:
            self.shortcut_key = None
            return
        self.shortcut_key = shortcuts.storage_key(self.team, self.slot)
        self.shortcut_checks_seen = len(self.checked_locations)
        done = shortcuts.from_checks(self.checked_names())
        msgs = [{"cmd": "Get", "keys": [self.shortcut_key]},
                {"cmd": "SetNotify", "keys": [self.shortcut_key]}]
        if done:
            msgs.append(self._shortcut_set(done))
            self.shortcut_mask |= done
        asyncio.create_task(self.send_msgs(msgs))

    def checked_names(self) -> set[str]:
        names = self.location_names[GAME]
        return {names[code] for code in self.checked_locations if code in names}

    def check_shortcuts(self) -> None:
        """Every tick: an event check done since the last look (ours, or sent from the server)
        unlocks its shortcut."""
        if not self.shortcuts_on or len(self.checked_locations) == self.shortcut_checks_seen:
            return
        self.shortcut_checks_seen = len(self.checked_locations)
        self.unlock_shortcuts(shortcuts.from_checks(self.checked_names()))

    def _shortcut_set(self, bits: int) -> dict:
        return {"cmd": "Set", "key": self.shortcut_key, "default": 0, "want_reply": True,
                "operations": [{"operation": "or", "value": bits}]}

    def unlock_shortcuts(self, bits: int) -> None:
        """These shortcuts' points were passed (event checks, or a save's story value for
        Arsenal Gear): OR them into data storage."""
        new = bits & ~self.shortcut_mask
        if not new or not self.shortcuts_on or not self.server_live():
            return
        self.shortcut_mask |= new
        asyncio.create_task(self.send_msgs([self._shortcut_set(new)]))
        for s in self.shortcut_table:
            if new >> s.bit & 1:
                logger.info(f"Chapter shortcut unlocked: {s.name}. Pick it on the New Game story screen "
                            f"(the SHORTCUT row) to start a Plant game there.")
                c = plugin_link.colour
                self.plugin_link.push_message(c("text") + "Shortcut unlocked: " + c("progression") + s.name)

    def script_crc(self, stage: str) -> int | None:
        """The original script CRC of a cutscene stage (the plugin matches the load on it)."""
        if stage not in self.script_crcs:
            install = ap_patch.find_install()
            if not install:
                return None
            with open(ap_patch.stage_path(install, stage), "rb") as f:
                self.script_crcs[stage] = ap_patch.g.script_crc(f.read())
        return self.script_crcs[stage]

    def sync_shortcuts(self) -> None:
        """Every tick: publish the unlocked mask for the connected seed, and keep the
        snapshot block on the shortcut the plugin's menu row shows."""
        live = self.ready and self.shortcuts_on and self.server_live()
        if live:
            self.check_shortcuts()
        mask = self.shortcut_mask if live else 0
        fingerprint = self.fingerprint if mask else 0
        if (mask, fingerprint) != self.shortcut_published:
            self.plugin_link.write_shortcuts(mask, fingerprint)
            self.shortcut_published = (mask, fingerprint)
            if mask:
                detail(f"Shortcuts for the plugin: {mask:#x}.")
        selected = self.plugin_link.shortcut_selected() if mask else None
        if selected is None or not mask >> selected & 1 or selected >= len(self.shortcut_table):
            return
        if self.snapshot_written == (fingerprint, selected):
            return
        s = self.shortcut_table[selected]
        crc = self.script_crc(s.stage)
        if crc is None:
            self.warn_once("shortcut-crc", "Couldn't find MGS2's game files, so chapter shortcuts can't start.")
            return
        self.plugin_link.write_snapshot(fingerprint, s.bit, crc, s.image, s.mask)
        self.snapshot_written = (fingerprint, selected)
        detail(f"Shortcut snapshot for the plugin: {s.name} ({s.stage}, script {crc:08X}).")

    def warn_once(self, key: str, msg: str, red: bool = False) -> None:
        if key not in self.warned:
            self.warned.add(key)
            if red:
                self.warn_red(msg)
            else:
                logger.warning(msg)

    def warn_red(self, msg: str) -> None:
        """A warning in red in the client window (plain log lines can't carry colour; the
        UI's print_json can), and in the log file as usual."""
        if self.ui:
            logger.warning(msg, extra={"NoStream": True})
            self.ui.print_json([{"text": msg, "type": "color", "color": "red"}])
        else:
            logger.warning(msg)

    def make_gui(self):
        ui = super().make_gui()
        ui.base_title = "MGS2 Archipelago Client"
        return ui


# --------------------------------------------------------------------------- the loop

# Real items the game hands out that are not locations (resupplies, scripted supplies, mines):
# (stages, inventory names or None for any, Plant story range or None, where they come from).
# Anything else that arrives from the game is logged as an enemy drop or supply box.
# (stages, item names or None for any, plant story range or None, log label, in-game label).
# The in-game label, if any, also puts a line in the game's item feed, so a refill isn't
# taken for an AP item (user's request, 2026-12-05). None for the Arsenal (the gear coming
# back is a burst of lines) and the bridge Claymores (picked up one by one).
GAME_SUPPLIES = [
    ({"w11c"}, None, None, "the Fortune fight's resupply", "Fortune fight resupply"),
    ({"w20b", "w20c", "w20d"}, None, (0x76, 0x76), "the Fatman fight's supplies", "Fatman fight supplies"),
    ({"w31f"}, None, None, "the Vamp fight's supplies", "Vamp fight supplies"),
    ({"w31c"}, None, (0, 0x101), "the Vamp fight's supplies", "Vamp fight supplies"),
    ({"w32a", "w32b"}, None, None, "the Strut L sniping supplies", "sniping supplies"),
    ({"w25a"}, None, None, "the Harrier fight's supplies", "Harrier fight supplies"),
    ({"w31a"}, {"Nikita (weapon)"}, None, "the Shell 2 Core Nikita Ammo resupply", "Nikita Ammo refill"),
    # Deck 2 Port: 15 USP rounds placed in the stage, respawned by a trap while you have
    # fewer than 15 (not a spawn call, so not a location; 2026-12-04 run).
    ({"w03a"}, {"USP (weapon)"}, None, "the Deck 2 Port USP Ammo resupply", "USP Ammo refill"),
    ({"w24d"}, {"Book (weapon)"}, None, "the books that fall off the locker", None),
    ({"w21a", "w12c"}, {"Claymore (weapon)"}, None, "the Claymores placed on the bridge", None),
    ({"w41a", "w42a", "w43a", "w44a", "w45a", "w46a", "w51a", "w61a"}, None, None,
     "Arsenal Gear (your inventory coming back, or its supplies)", None),
]


def report_game_items(frame: Frame, before: dict[str, int], after: dict[str, int],
                      link: "plugin_link.PluginLink | None" = None) -> None:
    """Log every item the game itself added since the last tick, so a supply isn't taken for a
    missed location; known refills also say so in the game's item feed."""
    for name, count in after.items():
        old = before.get(name)
        if name == RAZOR or old is None or count == NOT_HELD:
            continue
        if old == NOT_HELD:
            what = f"{name.replace(' (weapon)', '')} (now held, {count})"
        elif count > old:
            what = f"{name.replace(' (weapon)', '')} +{count - old}"
        else:
            continue
        source, in_game = next(((label, shown) for stages, names, story, label, shown in GAME_SUPPLIES
                                if frame.stage in stages and (names is None or name in names)
                                and (story is None or story[0] <= frame.plant_story <= story[1])),
                               ("an enemy drop or a supply box", None))
        logger.info(f"Found {what} from {source}: a normal game item, not an Archipelago check.")
        if in_game and link is not None:
            c = plugin_link.colour
            link.push_message(c("filler") + what + c("text") + f" - {in_game}, not an Archipelago item")


async def game_loop(ctx: MGS2Context) -> None:
    game = ctx.game_mem
    last_stage = None
    stable_since = 0.0
    flag_state: dict[str, bool] = {}    # manifest location -> its flag last tick (None before the first read)
    flag_value: dict[str, int] = {}     # manifest location -> its raw flag byte last tick
    # A save loaded from the title screen: items it gets in its first grant pass are ones it
    # was missing (received after it was made, or found in another save); say so once done.
    loaded_save = False
    caught_up = 0
    first_frame = True
    from_gameplay = False               # this stage was entered from another game stage (not the title / a save load)
    last_inventory: dict[str, int] | None = None   # inventory at the end of the last tick, after our own writes
    link = ctx.plugin_link              # status for the ASI plugin's on-screen label

    def heartbeat() -> None:
        """Connection state and heartbeat for the plugin. The plugin takes 3 s without one as
        "client not running", so long loops call it too (a full replay of ~200 items took
        4 s and flashed the "connect the client" notice, 2026-12-04)."""
        live = ctx.server_live()
        if live and ctx.ready:
            link.update(APWORLD_VERSION, ctx.save_problem or plugin_link.CONNECTED, ctx.username or "",
                        fingerprint=ctx.fingerprint, chapters=ctx.seed_chapters)
        elif live and ctx.seed_version_blocked is not None:
            link.update(APWORLD_VERSION, plugin_link.SEED_MISMATCH, ctx.username or "", ctx.seed_version_blocked)
        else:
            link.update(APWORLD_VERSION, plugin_link.NOT_CONNECTED, "")

    next_setup_check = 0.0

    while not ctx.exit_event.is_set():
        await asyncio.sleep(POLL_SECONDS)
        heartbeat()
        # Setup problems (e.g. patched scripts from another apworld version) also go to the
        # game's item feed, every minute while they last: the player may not be looking at
        # the client (user's request, 2026-12-06).
        if game.mem is not None and game.install and time.time() >= next_setup_check:
            next_setup_check = time.time() + SETUP_WARN_SECONDS
            try:
                problems = ap_patch.setup_problems(game.install)
                if any("/patch" in p for p in problems):     # short: one feed line
                    ctx.plugin_link.push_message(plugin_link.colour("trap") + "This game needs a new patch"
                                                 + plugin_link.colour("text")
                                                 + " - close it and type /patch in the MGS2 Archipelago Client")
            except Exception:
                pass
        if not game.attached():
            ctx.save_problem = 0
            continue
        try:
            frame = Frame(game)
        except mgs2mem.Mgs2NotReady:
            continue
        except Exception:
            if not _process_alive(game):
                game.detach()
            continue
        if not frame.consistent:
            continue

        now = time.time()
        if frame.stage != last_stage:
            from_gameplay = not (last_stage is None or last_stage == "" or last_stage.startswith("n_"))
            if not from_gameplay:
                loaded_save, caught_up = True, 0        # from the title screen (or the client just started)
                ctx.warned -= {"other-seed", "vanilla-save"}   # say it again for each save loaded
            # The Tanker and the Plant keep separate story counters: show the one this save uses.
            if PLANT in (frame.chapter, frame.save_chapter):
                detail(f"[stage {frame.stage}] plant story {frame.plant_story:#x}")
            else:
                detail(f"[stage {frame.stage}] story {frame.story}")
            last_stage, stable_since = frame.stage, now
        gameplay = frame.chapter is not None
        stable = gameplay and now - stable_since >= STABLE_SECONDS
        # Boss/event flags are written only when the event happens (not as an area loads), so
        # they count from the first tick after a stage change, unless the stage came from the
        # title screen (a save loading). Olga's gift runs ~1.3 s into w00c, inside STABLE_SECONDS
        # (2026-12-06: refighting her said nothing).
        event_live = stable or (gameplay and from_gameplay and now > stable_since)
        # The loaded save, for the plugin's status line (only in game, on the patched game:
        # an unpatched game is normal MGS2 on purpose).
        kind = frame.save_kind(ctx.fingerprint) if gameplay and ctx.ready else "ours"
        if ctx.plugin_link.plugin_mode() != plugin_link.MODE_ARCHIPELAGO:
            kind = "ours"
        ctx.save_problem = {"other": plugin_link.OTHER_SEED_SAVE, "vanilla": plugin_link.VANILLA_SAVE}.get(kind, 0)
        if not stable:
            last_inventory = None   # stage loads, saves loading, Arsenal confiscation: start a fresh baseline

        # Pickup name, which doubles as a connection light: ARCHIPELAGO ITEM only while the
        # server connection is live and this save belongs to the connected seed; otherwise
        # the game's own RAZOR. It's exe data, not stage data, so writing it during loads
        # is fine.
        # Exact pickup names (ASI plugin): each marker gets its location's name as it spawns,
        # from this table (flag -> name). Sent as soon as the client is connected, title
        # screen included, for this seed's saves and brand-new ones (fingerprint 0: a new
        # game only gets its fingerprint a few seconds into the first area, after that
        # area's pickups spawned; 0.9.0 test). A save from another seed clears it, and the
        # plugin then leaves the pickups on the Razor name below (RAZOR = not connected).
        try:
            names_ok = ctx.ready and ctx.server_live() and frame.save_kind(ctx.fingerprint) in ("ours", "new")
            done = ctx.checked_locations | ctx.locations_checked
            # Already-checked spots keep their plain name (a "COLLECTED:" prefix was tried and
            # dropped, 2026-12-05): picking one up again says so in the item feed instead.
            names = ({m["flag"]: ctx.pickup_name(m)
                      for m in ctx.manifest
                      if m.get("razor") and m["location"] in ctx.location_id} if names_ok else {})
            if names != ctx.plugin_names:
                ctx.plugin_link.write_names(names)
                ctx.plugin_names = names
                if names:
                    detail(f"Sent {len(names)} pickup names to the plugin.")
            # And each spot's look, the same way: the box and label of the item it holds.
            spot_looks = ({m["flag"]: look for m in ctx.manifest
                           if m.get("razor") and m["location"] in ctx.location_id and (look := ctx.pickup_look(m))}
                          if names_ok else {})
            if spot_looks != ctx.plugin_looks:
                ctx.plugin_link.write_looks(spot_looks)
                ctx.plugin_looks = spot_looks
            # Spots already checked: the plugin hides them as each area loads, so they don't
            # spawn in a new playthrough, first area included (the spot-hiding step below is
            # the fallback, from the next area load on).
            checked = (sorted((m["flag"], m["chapter"]) for m in ctx.manifest
                              if m.get("razor") and m["chapter"] and ctx.location_id.get(m["location"]) in done)
                       if names_ok else [])
            if checked != ctx.plugin_checked:
                ctx.plugin_link.write_checked(ctx.fingerprint, checked)
                ctx.plugin_checked = checked
        except Exception as e:
            ctx.warn_once(f"plugin-names-{type(e).__name__}", f"pickup names for the plugin failed ({e})")
        try:
            ctx.sync_shortcuts()
        except Exception as e:
            ctx.warn_once(f"shortcuts-{type(e).__name__}", f"chapter shortcuts for the plugin failed ({e})")

        # Unpatched game (the plugin says normal MGS2, or isn't running): change nothing in
        # it. Otherwise a normal playthrough would get this seed's fingerprint and its items.
        mode = ctx.plugin_link.plugin_mode()
        if mode != plugin_link.MODE_ARCHIPELAGO:
            if mode == plugin_link.MODE_VANILLA:    # 0: starting up, or no plugin (warned at attach)
                ctx.warn_once("not-patched", "The game isn't patched for Archipelago, so the client won't change "
                              "it. Close the game, type /patch, and start it again.", red=True)
            if game.razor is not None:
                try:
                    game.razor.restore()        # its own RAZOR name, as in an unmodified game
                except Exception:
                    pass
            last_inventory = None
            continue
        ctx.warned.discard("not-patched")    # warn again if it happens again later

        if game.razor is not None:
            try:
                linked = ctx.ready and ctx.server_live() and frame.fingerprint == ctx.fingerprint
                if not linked:
                    # Only report the connection itself; another seed's save has its own warning.
                    if game.razor.restore() and not (ctx.ready and ctx.server_live()):
                        logger.info("Not connected to Archipelago. Pickups are kept and sent when you reconnect.")
                elif game.razor.set(REMOTE_NAME):
                    # The shared name; the plugin gives each marker its exact name as it spawns.
                    logger.info("Connected to Archipelago.")
            except Exception as e:
                ctx.warn_once(f"name-{type(e).__name__}", f"pickup name update failed ({e}); retrying")

        # Safe grants: queue writes for the plugin while it applies them (else write directly).
        game.discard()
        game.link = ctx.plugin_link if ctx.plugin_link.grants_capable() else None
        game.stage = frame.stage
        if game.pending_id is not None:
            status = ctx.plugin_link.batch_status(game.pending_id)
            if status == "pending":
                last_inventory = None       # it may land between our reads: fresh baseline after
                continue
            game.pending_id = None

        try:
            # Items the game handed out since the last tick (our own writes are in the baseline).
            if stable and ctx.ready and last_inventory is not None and frame.fingerprint == ctx.fingerprint:
                report_game_items(frame, last_inventory, game.mem.snapshot(), ctx.plugin_link)

            # The patch already resets the Razor on pickup (max 50); this only tops up old
            # saves. Never write mid-load: a write during a transition is a crash suspect.
            if stable:
                if game.max(RAZOR, False) < RAZOR_MAX:
                    game.set_max(RAZOR, RAZOR_MAX, False)
                if 0 < game.count(RAZOR, False) < NOT_HELD:
                    game.set_count(RAZOR, 0, False)
                if not await game.commit():
                    last_inventory = None
                    continue

            if not ctx.ready:
                continue

            # --- seed guard / new game
            if frame.fingerprint != ctx.fingerprint:
                if frame.fingerprint != 0:
                    if "other-seed" not in ctx.warned:
                        ctx.warn_once("other-seed", f"This save belongs to a different seed (fingerprint "
                                      f"{frame.fingerprint:#010x}), so the client won't touch it: nothing is "
                                      f"sent or given. Load a save from this seed, or start a new game.", red=True)
                        ctx.plugin_link.push_message(plugin_link.colour("trap") + "This save is from another seed"
                                                     + plugin_link.colour("text")
                                                     + " - load this seed's save, or start a new game")
                    continue
                if not frame.ap_save:
                    # Only in game: the startup screens run the new-game setup unpatched first.
                    if stable and "vanilla-save" not in ctx.warned:
                        ctx.warn_once("vanilla-save", "This is a normal MGS2 save, not an Archipelago one, so the "
                                      "client won't touch it: nothing is sent or given. Start a new game "
                                      "to play Archipelago.", red=True)
                        ctx.plugin_link.push_message(plugin_link.colour("trap") + "Not an Archipelago save"
                                                     + plugin_link.colour("text")
                                                     + " - start a new game to play Archipelago")
                    continue
                if not stable:
                    continue
                reset_stash(game, frame.chapter)
                game.write_varbuf(CHAPTER_SLOT, "<B", frame.chapter)
                game.write_varbuf(FINGERPRINT, "<I", ctx.fingerprint)
                if not await game.commit():
                    continue
                logger.info(f"New {CHAPTER_NAME[frame.chapter]} game started on this seed. "
                            f"Save after entering another area to keep it.")
                detail(f"  fingerprint written, N = {frame.n}.")
                continue                                    # re-read next tick

            # --- chapter shortcuts without an event check (Arsenal): this seed's save reached the point
            if stable and frame.chapter == PLANT and ctx.shortcuts_on:
                ctx.unlock_shortcuts(shortcuts.reached(ctx.shortcut_table, frame.plant_story))

            # --- chapter switch: Tanker -> Plant in one save (or a save from before chapters existed)
            if stable and frame.save_chapter != frame.chapter:
                if frame.save_chapter == 0:                 # older client: N is already this chapter's
                    game.write_varbuf(CHAPTER_SLOT, "<B", frame.chapter)
                    await game.commit()
                    continue
                reset_stash(game, frame.chapter)
                game.write_varbuf(N_SLOT, "<H", 0)
                game.write_varbuf(CHAPTER_SLOT, "<B", frame.chapter)
                if not await game.commit():
                    continue
                logger.info(f"Save moved from the {CHAPTER_NAME.get(frame.save_chapter, '?')} to the "
                            f"{CHAPTER_NAME[frame.chapter]}: replaying received items for it.")
                continue

            # --- save id: keys this save's record of items given at pickup (local grants)
            if frame.save_id == 0:
                if stable:
                    save_id = random.randint(1, 255)
                    game.write_varbuf(SAVE_ID_SLOT, "<B", save_id)
                    if not await game.commit():
                        continue
                    detail(f"Save id {save_id} assigned (used to avoid granting an item twice).")
                continue                                    # re-read next tick

            # --- spots already checked (in another save of this chapter, or before a reload):
            # hide them in this save so their markers don't spawn again (from the next area
            # load: markers already in this area stay). The plugin does the same as each area
            # loads; this is the fallback. HIDDEN, not a pickup's value: the item still comes
            # from the server's copy if this save hasn't had it (2026-12-04: an older save had
            # its later finds hidden as "picked up" and never got them, e.g. the Nikita).
            if stable and not confiscated(frame):
                done = ctx.checked_locations | ctx.locations_checked
                hide = [m for m in ctx.manifest
                        if m["chapter"] == frame.save_chapter and m.get("razor")
                        and ctx.location_id.get(m["location"]) in done and frame.varbuf[m["flag"]] == 0]
                if hide:
                    hidden = 0
                    for start in range(0, len(hide), 60):      # a grant batch holds up to 64 writes
                        chunk = hide[start:start + 60]
                        for m in chunk:
                            game.mark_hidden(m["flag"])
                        if not await game.commit():
                            last_inventory = None
                            break
                        for m in chunk:
                            flag_state[m["location"]] = False   # hidden is not picked up
                        hidden += len(chunk)
                    if hidden:
                        detail(f"{hidden} spot(s) already checked hidden in this save "
                               f"(their markers won't spawn again).")
                    continue                                    # re-read next tick

            # --- checks (only for the chapter this save is in)
            tanker = frame.save_chapter == TANKER
            new_ids = [code for code in ctx.start_ids.get(frame.save_chapter, [])
                       if code not in ctx.locations_checked]
            for code, (chapter, story) in ctx.story_ids.items():
                current = frame.story if chapter == TANKER else frame.plant_story
                if frame.save_chapter == chapter and current >= story and code not in ctx.locations_checked:
                    detail(f"CHECK {ctx.location_names.lookup_in_game(code, GAME)} (story {current:#x})")
                    new_ids.append(code)
            for m in ctx.manifest:
                if m["chapter"] != frame.save_chapter or m["location"] not in ctx.location_id:
                    continue
                now_set = frame.flag(m["flag"])
                was_set = flag_state.get(m["location"])
                flag_state[m["location"]] = now_set
                raw = frame.varbuf[m["flag"]]
                old_raw = flag_value.get(m["location"])
                flag_value[m["location"]] = raw
                if not now_set:
                    continue
                code = ctx.location_id[m["location"]]
                already = code in ctx.locations_checked or code in ctx.checked_locations
                live = stable if m.get("razor") else event_live
                if (was_set and old_raw is not None and old_raw >= 0x80
                        and raw != old_raw and live and not first_frame and already):
                    # A marker for a spot this save already has (it respawned after a
                    # Continue) was picked up, or a boss/event this save already has (the
                    # grants marked its flag) happened again (an older save, refought):
                    # its flag is only written when the event happens. Nothing to give, but
                    # say so.
                    logger.info(f"Already checked: {m['location']} "
                                + ("(picked up again)" if m.get("razor") else "(happened again)")
                                + ", nothing given again.")
                    c = plugin_link.colour
                    ctx.plugin_link.push_message(
                        c("text") + "Already collected " + c("location") + m["location"]
                        + c("text") + " - not granted again")
                    continue
                # Picked up just now. An already-checked spot only counts while stable: the
                # plugin marks those collected as an area loads, which isn't a pickup (their
                # items come from the server's copy either way). New spots always count.
                if not first_frame and was_set is False and (live or not already):
                    give_now = True
                    if already:
                        # Spots hidden as an area loads can still spawn after a Continue (it
                        # restores the save data from before the area loaded) or if they were
                        # already out. Give the item only if this save hasn't had the server's
                        # copy yet (its index is at or past N); otherwise it's already in the
                        # inventory. Unknown (offline): the grants section gives it later.
                        index = ctx.received_index(code)
                        # An item for the other chapter never comes to this save (its save
                        # gets it), so for this save it's "not granted again" too.
                        item = ctx.local_items.get(code)
                        entry = grant_entry(ctx.item_names.lookup_in_game(item, GAME)) if item is not None else None
                        other_chapter = entry is not None and entry[0] != frame.save_chapter
                        give_now = index is not None and index >= frame.n and not other_chapter
                        logger.info(f"Already checked: {m['location']} "
                                    + ("(picked up again)" if m.get("razor") else "(happened again)")
                                    + (": this save didn't have its item yet, so it's given now." if give_now
                                       else ", nothing given again."))
                        if not give_now:
                            c = plugin_link.colour
                            ctx.plugin_link.push_message(
                                c("text") + "Already collected " + c("location") + m["location"]
                                + c("text") + " - not granted again")
                    else:
                        detail(f"CHECK {m['location']}")
                    # One of our own items: give it now, even offline. (After a reload the
                    # save rolled back, N too, so the server's copy is processed again and
                    # skipped by the rule in the grants section.)
                    name = ctx.local_grant_name(code, frame.save_chapter) if give_now else None
                    if name and stable and not confiscated(frame):
                        line = apply_grant(game, name, frame.save_chapter)
                        if await game.commit():
                            ctx.record_local_grant(frame.save_id, code)
                            detail(f"LOCAL GRANT {name}: {line}")
                        else:
                            # Not recorded as given at pickup, so the grants section gives
                            # it from the server's copy instead.
                            detail(f"LOCAL GRANT {name}: deferred to the server's copy")
                            last_inventory = None
                elif first_frame and not already:
                    # Set before the client started: picked up while it was closed. The
                    # item comes from the server (nothing was given at pickup).
                    detail(f"CHECK {m['location']} (found while the client was closed)")
                if not already:
                    new_ids.append(code)
            if new_ids:
                ctx.locations_checked.update(new_ids)
                await ctx.check_locations(new_ids)
            first_frame = False

            # --- victory: both chapter clears checked on the server (or, for an older seed, the Tanker's ending)
            if not ctx.finished_game:
                if ctx.completion_ids:
                    done = ctx.checked_locations | ctx.locations_checked
                    won = all(code in done for code in ctx.completion_ids)
                else:
                    won = tanker and frame.story >= VICTORY_STORY
                if won:
                    ctx.finished_game = True
                    await ctx.send_msgs([{"cmd": "StatusUpdate", "status": ClientStatus.CLIENT_GOAL}])
                    logger.info("Goal complete: " + (f"{ctx.goal_text} cleared." if ctx.completion_ids
                                                     else "Tanker cleared.") + " Sent to the server.")

            # --- grants
            if not stable:
                continue
            received = ctx.items_received
            n = frame.n
            if n > len(received):
                # Normal while disconnected (the received list is emptied until reconnect).
                if ctx.server_live():
                    ctx.warn_once(f"n-ahead-{n}", f"Game says {n} items processed but the server has sent "
                                  f"{len(received)}. Waiting.")
                last_inventory = game.mem.snapshot()
                continue
            chapter = frame.chapter                         # stable, so it equals the save's chapter
            if n < len(received) and confiscated(frame):
                # Raiden has no gear here; items wait (N doesn't move) until w43a hands it back.
                ctx.warn_once(f"arsenal-hold-{len(received)}", f"Holding {len(received) - n} item(s) until "
                              f"the Arsenal gives your gear back.")
                last_inventory = game.mem.snapshot()
                continue
            flush_stash(game, chapter)
            if not await game.commit():
                last_inventory = None
                continue
            skipped = 0
            replay_from_start = n == 0 and len(received) > 0   # new game, or a save moved to the other chapter
            grant_failed = False
            while n < len(received):
                heartbeat()
                item = received[n]
                name = ctx.item_names.lookup_in_game(item.item, GAME)
                sender = ctx.player_names.get(item.player, f"player {item.player}")
                copies = sum(1 for earlier in received[:n + 1] if earlier.item == item.item)
                # One of our own items from a spot in this chapter: the flag says whether this
                # save has the spot; the record says whether it was given at pickup.
                row = ctx.location_row.get(item.location) if item.player == ctx.slot else None
                marked = None
                if row is not None and row["chapter"] == chapter and ctx.local_grant_name(item.location, chapter):
                    if frame.flag(row["flag"]) and item.location in ctx.granted_locally(frame.save_id):
                        line = "already given at pickup, skipped"
                    else:
                        line = apply_grant(game, name, chapter, copies)
                        if not frame.flag(row["flag"]):
                            marked_value = game.mark_collected(row["flag"])    # so the spot can't give it again
                            marked = row["location"]
                            line += "; spot marked collected"
                else:
                    line = apply_grant(game, name, chapter, copies)
                game.write_varbuf(N_SLOT, "<H", n + 1)      # item and counter in one batch
                if not await game.commit():
                    last_inventory = None
                    grant_failed = True
                    break                                   # redo from this item next tick
                n += 1
                if marked is not None:
                    # Our own write, not a pickup: without this the checks loop sees the
                    # flag go unset -> set next tick and grants the item again
                    # (2026-11-27: every replayed item in a fresh Plant game doubled).
                    flag_state[marked] = True
                    flag_value[marked] = marked_value
                entry = grant_entry(name)
                if entry is None or entry[0] == chapter:
                    detail(f"GRANT #{n} {name} (from {sender}): {line}")
                    if loaded_save and not replay_from_start and not line.startswith("already given"):
                        caught_up += 1
                else:
                    skipped += 1
            if grant_failed:
                continue
            if skipped:
                detail(f"  {skipped} item(s) for the other chapter skipped; its save gets them.")
            if replay_from_start and n == len(received):
                given = len(received) - skipped
                other = CHAPTER_NAME[PLANT if chapter == TANKER else TANKER]
                logger.info(f"Gave this {CHAPTER_NAME[chapter]} save the {given} item(s) received so far"
                            + (f" ({skipped} more are for your {other} save)." if skipped else "."))
                if given:   # also in the game's item feed
                    c = plugin_link.colour
                    ctx.plugin_link.push_message(
                        c("text") + f"Gave this {CHAPTER_NAME[chapter]} save the {given} item(s) received so far"
                        + (f" ({skipped} more for your {other} save)" if skipped else ""))
            if loaded_save and n == len(received):
                if caught_up:
                    logger.info(f"Gave this save the {caught_up} item(s) it was missing "
                                f"(received after it was saved, or found in another save).")
                    c = plugin_link.colour
                    ctx.plugin_link.push_message(
                        c("text") + f"Gave this save the {caught_up} item(s) it was missing since it was saved")
                loaded_save, caught_up = False, 0
            flush_stash(game, chapter)
            if not await game.commit():
                last_inventory = None
                continue
            last_inventory = game.mem.snapshot()   # baseline includes our own grants
        except mgs2mem.Mgs2NotReady:
            continue
        except Exception as e:
            if not _process_alive(game):
                game.detach()
            else:
                ctx.warn_once(f"err-{type(e).__name__}", f"tick failed ({type(e).__name__}: {e}); retrying")

    game.release_name()        # client closing: the game says Razor again


def _process_alive(game: Game) -> bool:
    try:
        game.mem.pm.read_bytes(game.mem.module_base, 2)
        return True
    except Exception:
        return False


async def main(args) -> None:
    ctx = MGS2Context(args.connect, args.password, args.ignore_version)
    ctx.auth = args.name
    ctx.server_task = asyncio.create_task(server_loop(ctx), name="server loop")
    loop_task = asyncio.create_task(game_loop(ctx), name="game loop")
    deathlink_task = asyncio.create_task(deathlink_receiver(ctx), name="death link")
    if gui_enabled:
        ctx.run_gui()
    ctx.run_cli()

    await ctx.exit_event.wait()
    ctx.server_address = None
    loop_task.cancel()
    deathlink_task.cancel()
    await ctx.shutdown()


def launch(*launch_args: str) -> None:
    """Entry point for the Archipelago Launcher (worlds/mgs2/__init__.py) and the script."""
    import colorama
    global DEBUG

    setup_logging()
    parser = get_base_parser(description="MGS2 Archipelago client")
    parser.add_argument("--name", default=None, help="Slot name to connect as.")
    parser.add_argument("--ignore-version", action="store_true", help="Run even if the apworld version differs.")
    parser.add_argument("--debug", action="store_true",
                        help="Show detail messages (checks, grants, stage changes) in the window too. "
                             "They always go to the log file.")
    parser.add_argument("url", nargs="?", help="Archipelago connection url")
    args = handle_url_arg(parser.parse_args(launch_args), parser=parser)
    DEBUG = args.debug
    colorama.just_fix_windows_console()
    asyncio.run(main(args))
    colorama.deinit()


if __name__ == "__main__":
    launch(*sys.argv[1:])
