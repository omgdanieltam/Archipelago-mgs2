"""
Patcher: turn every Tanker and Plant world pickup into an AP marker.

For each spawn in spawn_fields.json, the stage script's spawn call

    proc_<vanilla award> (<spawn id>, x, y, z, r, ...)

is redirected (same length, only the 3-byte proc id changes) to a new proc
built by gcxpatch.marker_proc:

    if (varbuf[flag] == 0) {
        item actor with the vanilla item's look, awards 1 Razor,
        on pickup: varbuf[flag] = area-load counter (>= 0x80)
    }

`flag` is the location's byte from FLAG_MAP.md: the collected field the game
reserved for the spawn where there is one (its vanilla guard keeps working),
otherwise one of our bytes at varbuf 0x280+.

The vanilla award proc is no longer called, so its own conditions (difficulty
inside the proc, "holds no Wet Box", ...) and its callback no longer apply.
Conditions *around* the spawn call stay, except:

    - "Snake/Raiden holds no item N" around a spawn (w01d pantry Box, the
      Plant's backup Thermals, Mine Detector, ...) becomes varbuf[flag] == 0,
      so an AP grant can't hide the marker.
    - w04a LeftLadder2 (a backup Thermal Goggles, not an AP location) is
      redirected to an empty proc so it can never hand out vanilla Thermals.

Difficulty and NG+ gates around spawn calls are kept, so on Normal the
NOT_ON_NORMAL spots simply never appear. A spawn the catalogue lists twice
(same spawn id) is one location; ALIAS spawns share another spawn's flag.
"Variant" rows (gen_fields.STAGE_FAMILIES) are the same pickup in a sibling
stage file of the same area (e.g. w16b, the Dining Hall after Stillman): their
call is patched to the same marker and flag, and they add no location.

Beyond the world spawns (EXTRA below, all same-length byte edits):

    - n_title: the Tanker start kit is emptied in all 5 initialize arrays
      (M9 -> not held; Cigarettes, Camera, A.P. Sensor -> 0).
    - w00a: the two Camera writes (Camera = 0 on arrival from the intro,
      Camera = 1 at story 14) now write Razor = 0, which is harmless; and
      the pad-demo menu no longer equips the M9 / Cigarettes / Cutscene
      Camera (the randomizer's FixW00aDemoBug).
    - n_title: Raiden's start kit (Binoculars, A.P. Sensor) is emptied the
      same way; the client sends the Plant Start checks.
    - n_title: a new game sets the "Archipelago save" mark (varbuf 0x2F6 = 1,
      AP_SAVE_MARK), so a normal MGS2 save can't be taken over by the client.

Scripted rewards (REWARDS below): each item write in the reward script
becomes a call to a new proc that sets the reward's flag and gives nothing:
Olga's USP, the Plant's SOCOM (+ Pliskin's Cigarettes), Coolant, Sensor A,
B.D.U., Phone, M.O. Disc and the five card levels.

Exploring early ("exploring early" below): Shell 1 Core (w24a, w24b), the Harrier's bridge
(w25a) and Strut C (w16a, w16b) can be entered before their story point without the story
jumping forward.

Writes ap_manifest.json (location -> stage, flag) for the client.

Usage (from a checkout; players use the client's /patch and /unpatch instead):
    python ap_patch.py --dry-run          # build everything, write nothing to the game
    python ap_patch.py --apply            # close the game first
    python ap_patch.py --restore          # put every vanilla stage file back
    add --install "<MGS2 folder>" if it isn't found through Steam
"""

import argparse
import functools
import hashlib
import json
import os
import pkgutil
import re
import shutil
import struct

try:                                    # as worlds.mgs2.client (Launcher / installed .apworld)
    from . import gcxpatch as g
    from . import looks
except ImportError:                     # as a script from a checkout
    import gcxpatch as g
    import looks

DEFAULT_INSTALL = r"C:\Program Files (x86)\Steam\steamapps\common\MGS2"
GAME_EXE = "METAL GEAR SOLID2.exe"
GCX_DIR = os.path.join("assets", "gcx", "eu", "_bp")
# Where --plugin writes the patched scripts for the ASI plugin, which swaps them in as the
# game loads each stage (the game's own files stay untouched).
PLUGIN_GCX_DIR = os.path.join("plugins", "MGS2Archipelago", "gcx")
ROOT = os.path.dirname(os.path.abspath(__file__))
FIELDS_JSON = os.path.join(ROOT, "spawn_fields.json")
MANIFEST = os.path.join(ROOT, "ap_manifest.json")


def read_resource(name: str) -> bytes:
    """A data file shipped next to this module: a plain file in a checkout, or read from
    inside the .apworld zip when installed."""
    try:
        with open(os.path.join(ROOT, name), "rb") as f:
            return f.read()
    except OSError:
        data = pkgutil.get_data(__package__, name) if __package__ else None
        if data is None:
            raise
        return data


# What the patched scripts are built from. index.txt records a hash of these, so the client
# can tell when the installed scripts came from another version of the apworld (2026-12-06:
# Phase 2 was tested with scripts from before it, and Olga's reward never came).
PATCH_INPUTS = ("ap_patch.py", "gcxpatch.py", "spawn_fields.json", "looks.py",
                *(f"{looks.ART_DIR}/{name}.ctxr" for name in sorted(looks.PLATES)))
STAMP_PREFIX = "# built from "


def patch_stamp() -> str:
    """Hash of PATCH_INPUTS (line endings normalised, so a checkout and an .apworld agree)."""
    digest = hashlib.sha256()
    for name in PATCH_INPUTS:
        digest.update(read_resource(name).replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def installed_stamp(install: str) -> str | None:
    """The stamp in the installed index.txt; None if it has none (built before stamps)."""
    try:
        with open(os.path.join(install, PLUGIN_GCX_DIR, "index.txt"), encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith(STAMP_PREFIX):
                    return line[len(STAMP_PREFIX):].strip()
    except OSError:
        pass
    return None


def find_install() -> str | None:
    """The MGS2 (Master Collection) folder: the default Steam path, or any Steam library."""
    candidates = [DEFAULT_INSTALL]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = winreg.QueryValueEx(key, "SteamPath")[0]
        libraries = [steam]
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
            libraries += [m.group(1).replace("\\\\", "\\") for m in re.finditer(r'"path"\s+"([^"]+)"', f.read())]
        candidates += [os.path.join(lib, "steamapps", "common", "MGS2") for lib in libraries]
    except (OSError, ImportError):
        pass
    return next((c for c in candidates if os.path.isfile(os.path.join(c, GAME_EXE))), None)


PLUGIN_ASI = os.path.join("plugins", "MGS2Archipelago.asi")
MGSHDFIX_ASI = os.path.join("plugins", "MGSHDFix.asi")
ASI_LOADER = "winhttp.dll"          # Ultimate ASI Loader, as MGSHDFix installs it
# The plugin ships inside the .apworld (tools/build_apworld.py --asi) and /patch installs it,
# so it always matches the client. A checkout has no bundled copy: it uses the local build.
BUNDLED_ASI = "MGS2Archipelago.asi"
CHECKOUT_ASI = os.path.join(ROOT, "..", "..", "..", "asi", "build", "Release", BUNDLED_ASI)


@functools.lru_cache(maxsize=1)
def bundled_plugin() -> bytes | None:
    """The plugin this client came with (None: not bundled, e.g. a checkout with no build)."""
    try:
        return read_resource(BUNDLED_ASI)
    except (OSError, FileNotFoundError):
        pass
    try:
        with open(CHECKOUT_ASI, "rb") as f:
            return f.read()
    except OSError:
        return None


def plugin_outdated(install: str) -> bool:
    """The installed plugin isn't the one bundled with this client (False if none is bundled)."""
    bundled = bundled_plugin()
    if bundled is None:
        return False
    try:
        with open(os.path.join(install, PLUGIN_ASI), "rb") as f:
            return f.read() != bundled
    except OSError:
        return True


def install_plugin(install: str) -> str:
    """Copy the bundled plugin into the plugins folder if it's missing or different. Returns a note
    for the player. Raises SystemExit if it can't be written (game running, permissions)."""
    bundled = bundled_plugin()
    if bundled is None:
        return "No plugin bundled with this client (a development checkout without a build): install it yourself."
    if not plugin_outdated(install):
        return "The Archipelago plugin is up to date."
    path = os.path.join(install, PLUGIN_ASI)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(bundled)
    except OSError as e:
        raise SystemExit(f"Couldn't install the Archipelago plugin into {path} ({e}). Close MGS2 and try again, "
                         "or type /extract_asi and copy the file there yourself.")
    return f"Installed the Archipelago plugin ({PLUGIN_ASI})."
MGSHDFIX_SETTINGS = os.path.join("plugins", "MGSHDFix.settings")


def enable_ending_skip(install: str) -> str:
    """Turn on MGSHDFix's [Skips] Ending, so Start / Circle can skip the Plant's staff roll
    (the proposal scene and the credits movie, which take no skip button in vanilla; both
    chapters are required, so players sit through it). Only makes it skippable: it still
    plays in full unless skipped (owner's decision, 2026-12-06). MGSHDFix does it with code
    hooks (src/features/mgs2_ng_cutscene_skips.cpp), so we set its option rather than
    patch a script. Everything else in the file is kept as it is. Returns a note for the
    player."""
    path = os.path.join(install, MGSHDFIX_SETTINGS)
    if not os.path.isfile(path):
        return ("MGSHDFix's settings file isn't there yet (start the game once with MGSHDFix, "
                "then /patch again) - the Plant credits can't be skipped until then.")
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    section = next((i for i, line in enumerate(lines) if line.strip().lower() == "[skips]"), None)
    if section is None:
        if lines and lines[-1] == "":
            lines.pop()
        lines += ["", "[Skips]", "Ending=1", ""]
    else:
        end = next((i for i in range(section + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        key = next((i for i in range(section + 1, end)
                    if lines[i].split("=", 1)[0].strip().lower() == "ending"), None)
        if key is not None and lines[key].split("=", 1)[1].strip() == "1":
            return "MGSHDFix's ending skip is on: press Start to skip the Plant credits."
        if key is None:
            lines.insert(section + 1, "Ending=1")
        else:
            lines[key] = lines[key].split("=", 1)[0] + "=1"
    data = newline.join(lines).encode("utf-8")
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + data)
    return ("Turned on MGSHDFix's ending skip: press Start to skip the Plant credits (turn it off "
            "in the MGSHDFix Config Tool, Skips).")


def mgshdfix_installed(install: str) -> bool:
    """MGSHDFix and the ASI loader it installs (which loads our plugin) are in place."""
    return (os.path.isfile(os.path.join(install, ASI_LOADER))
            and os.path.isfile(os.path.join(install, MGSHDFIX_ASI)))


def setup_problems(install: str) -> list[str]:
    """What's missing for playing with the ASI plugin, as messages for the player (empty
    when everything is in place). The plugin patches the stage scripts in memory, so it
    and MGSHDFix (which installs the loader) are required."""
    problems = []
    if not mgshdfix_installed(install):
        problems.append("MGSHDFix isn't installed in the MGS2 folder; Archipelago needs it "
                        "(it loads the Archipelago plugin).")
    if not os.path.isfile(os.path.join(install, PLUGIN_ASI)):
        problems.append(f"The Archipelago plugin isn't installed ({PLUGIN_ASI} is missing): close the game "
                        "and type /patch.")
    elif plugin_outdated(install):
        problems.append("The Archipelago plugin is from a different version of the MGS2 apworld: close the "
                        "game and type /patch.")
    if is_patched(install):
        problems.append("MGS2's game files are still patched the old way: close the game and type /patch "
                        "to switch to the plugin.")
    elif not os.path.isfile(os.path.join(install, PLUGIN_GCX_DIR, "index.txt")):
        problems.append("The plugin has no patched scripts yet: close the game and type /patch.")
    elif installed_stamp(install) != patch_stamp():
        problems.append("The plugin's patched scripts are from a different version of the MGS2 apworld, "
                        "so checks and items may be wrong: close the game and type /patch.")
    return problems


def restore_disk(install: str, stages, out=print) -> int:
    """Put back any stage files the old on-disk /patch rewrote (from their .orig backups)
    and drop the backups: the plugin patches in memory now, from the original files."""
    restored = 0
    for stage in sorted(stages):
        path = stage_path(install, stage)
        if os.path.exists(path + ".orig"):
            shutil.copyfile(path + ".orig", path)
            os.remove(path + ".orig")
            out(f"restored {stage}")
            restored += 1
    return restored


def is_patched(install: str) -> bool:
    """True if the Tanker's first stage differs from its vanilla backup (w00a is always
    patched): the game files were patched on disk by the old /patch."""
    path = stage_path(install, "w00a")
    try:
        with open(path, "rb") as a, open(path + ".orig", "rb") as b:
            return a.read() != b.read()
    except OSError:
        return False

RAZOR = 28
MARKER_BASE = 0xA90000          # marker proc id = MARKER_BASE | flag
EMPTY_PROC = 0xA9FFFF           # suppressed spawns call this

SUPPRESS = {("w04a", "LeftLadder2")}   # backup Thermal Goggles; not an AP location

# Uncatalogued spawn calls that must give nothing (redirected to EMPTY_PROC).
SUPPRESS_CALLS = {
    "w32a": [0x33C73D],   # Strut L sniping: backup Thermal Goggles (only without Thermals); AP gives them
}

# A spot whose spawn id is shared with another location: these calls go to `to`'s marker.
REASSIGN_CALLS = {
    # Shell 1-2 bridge, 2nd Front fire spot: PSG1-T Ammo if the PSG1-T is held, else PSG1
    # Ammo with the 1st spot's spawn id. Call 1 of FrontFire is that else-branch.
    ("w25b", "FrontFire"): {1: "FrontFire#2"},
}

# Inline item actors (.chara(ITEM_ACTOR, id) written in the script, not an award-proc call):
# item -> Razor, and the pickup callback's `varbuf[flag] = 1` -> a call to a proc setting the
# flag to the area-load counter (>= 0x80, like every flag) and resetting the Razor.
INLINE_SPAWNS = {
    # positions: the actor's own 'p' param (x, height, y), as there's no spawn call to read.
    "w41a": [{"spawn": "ColdMedicine", "spawn_id": 0x1D18015, "flag": 0x988, "vanilla_item": "ColdMeds",
              "ap_name": "Arsenal Stomach - Torture room 2", "positions": [[2500, 200, -7200]]}],
}

# Spots that never appear on a Normal new game (TASKS.md §1.16; Plant from NORMAL_LOCATIONS.md).
NOT_ON_NORMAL = {
    ("w00a", "NearSnakeSpawn"): "Very Easy only",
    ("w00a", "Overlook"): "Hard and up",
    ("w01e", "NearLeftDoor"): "Easy and below",
    ("w00c", "CrowsNest2"): "NG+ only",
    ("w11a", "WhiteCrates1"): "Easy and below",
    ("w11a", "WhiteCrates2"): "Easy and below",
    ("w11a", "UnderWireRack"): "Very Easy only",
    ("w11a", "DivingCage"): "Hard and up",
    ("w12a", "LeftCage"): "Easy and below",
    ("w12b", "UnderPipes"): "Easy and below",
    ("w14a", "BottomSideElectrical"): "Very Easy only",
    ("w22a", "AKRoom1"): "Very Easy only",
    ("w24a", "LockerRoom1"): "Very Easy only",
}

# Alternatives at one spot share one location: the ammo spawns only once the
# suppressor is held, the suppressor otherwise.
ALIAS = {
    ("w25b", "BehindFireHaveAkSupp"): ("w25b", "BehindFireOtherwise"),   # AK Suppressor / AKS-74u Ammo
    ("w22a", "RoomAcrossNode3.2"): ("w22a", "RoomAcrossNode2"),          # SOCOM Suppressor / SOCOM Ammo (story >= 0x74)
}


def assign(array: int, size: int, slot: int, value: int) -> bytes:
    """The statement `linkvarbuf_<array>[slot,size] = value` as script bytes."""
    return g.expr(b"\x21\x80" + array.to_bytes(2, "big") + g.value(size) + g.value(slot), g.value(value), g.ASSIGN)


SNAKE_WEAPONS, SNAKE_ITEMS, RAIDEN_WEAPONS, RAIDEN_ITEMS = 0x15C, 0x1EC, 0x2AC, 0x33C
# Slots are offsets.WEAPONS / offsets.ITEMS position + 1.
SOCOM, COOLANT = 3, 14
CIGARETTES, SENSOR_A, BDU, PHONE, MO_DISC, CARD = 17, 10, 6, 20, 34, 18

# Scripted rewards: AP location -> (stages and the vanilla writes there, give the item anyway).
# Each write becomes a call to a proc that sets the location's flag (from spawn_fields.json).
REWARDS: dict[str, tuple[dict[str, list[tuple[bytes, int]]], bool]] = {
    # Olga leaves you the USP: that's the "Olga (USP)" location. The boss reward,
    # "Olga (Reward)", is set where she's beaten (EVENT_FLAGS).
    "Navigational Deck - Olga Reward": ({
        "w00c": [(assign(SNAKE_WEAPONS, 36, 2, 0), 1)],                # USP = 0 (owned, empty)
    }, False),
    "Strut B Transformer Room - Pliskin Item Grant": ({
        "d010p01": [(assign(RAIDEN_WEAPONS, 36, SOCOM, 13), 1)],
        "w14a": [(assign(RAIDEN_WEAPONS, 36, SOCOM, 13), 2),
                 (assign(RAIDEN_ITEMS, 48, CIGARETTES, 1), 2)],       # Cigarettes come from AP too
    }, False),
    "Strut C Dining Hall - Stillman Item Grant 1": ({
        "w16a": [(assign(RAIDEN_WEAPONS, 36, COOLANT, 1), 1)],
        "w16b": [(assign(RAIDEN_WEAPONS, 36, COOLANT, 1), 1)],
    }, False),
    "Strut C Dining Hall - Stillman Item Grant 2": ({
        "w16a": [(assign(RAIDEN_ITEMS, 48, SENSOR_A, 1), 1)],
        "w16b": [(assign(RAIDEN_ITEMS, 48, SENSOR_A, 1), 1)],
    }, False),
    "Strut E Heliport - Fatman Defeated Item Grant 1": ({
        stage: [(assign(RAIDEN_ITEMS, 48, BDU, 1), 1)] for stage in ("w20b", "w20c", "w20d")
    }, False),
    "Strut E Heliport - Fatman Defeated Item Grant 2": ({
        **{stage: [(assign(RAIDEN_ITEMS, 48, PHONE, 1), 1)] for stage in ("w20b", "w20c", "w20d")},
        "d021p01": [(assign(RAIDEN_ITEMS, 48, PHONE, 1), 1)],
    }, False),
    "Shell 2 Core - President Item Grant 1": ({
        "w31a": [(assign(RAIDEN_ITEMS, 48, MO_DISC, 1), 1)],
    }, False),
    # Card level = count of item slot 18; each card reward sets the level outright.
    "Strut C Dining Hall - Stillman Item Grant 3": ({
        "w16a": [(assign(RAIDEN_ITEMS, 48, CARD, 1), 1)],
        "w16b": [(assign(RAIDEN_ITEMS, 48, CARD, 1), 1)],
    }, False),
    "Strut E Heliport - Fatman Defeated Item Grant 3": ({
        stage: [(assign(RAIDEN_ITEMS, 48, CARD, 2), 1)] for stage in ("w20b", "w20c", "w20d")
    }, False),
    "Shell 1 Core Hostage Room - Ames Item Grant": ({
        "w24b": [(assign(RAIDEN_ITEMS, 48, CARD, 3), 1)],             # Ames, story 0xB0-0xB2
    }, False),
    "Shell 2 Core - President Item Grant 2": ({
        "w31a": [(assign(RAIDEN_ITEMS, 48, CARD, 4), 1)],
    }, False),
    # The scene ends behind a Level 5 door, so it now waits until you hold Card 5
    # (gate_kl_scene below) and gives nothing itself (2026-12-03).
    "KL Connecting Bridge with Emma - KL Card Scene": ({
        "w25d": [(assign(RAIDEN_ITEMS, 48, CARD, 5), 1)],
    }, False),
}
# The stage a reward's check belongs to (the client reads it only in a save of that chapter).
REWARD_STAGE = {
    "Navigational Deck - Olga Reward": "w00c",
    "Strut B Transformer Room - Pliskin Item Grant": "w14a",
    "Strut C Dining Hall - Stillman Item Grant 1": "w16a",
    "Strut C Dining Hall - Stillman Item Grant 2": "w16a",
    "Strut E Heliport - Fatman Defeated Item Grant 1": "w20b",
    "Strut E Heliport - Fatman Defeated Item Grant 2": "w20b",
    "Shell 2 Core - President Item Grant 1": "w31a",
    "Strut C Dining Hall - Stillman Item Grant 3": "w16a",
    "Strut E Heliport - Fatman Defeated Item Grant 3": "w20b",
    "Shell 1 Core Hostage Room - Ames Item Grant": "w24b",
    "Shell 2 Core - President Item Grant 2": "w31a",
    "KL Connecting Bridge with Emma - KL Card Scene": "w25d",
}

# Boss and story events (2026-12-05): location -> (stage, proc). The location's flag is set
# at the start of that proc, which runs only when the event really happens (a boss's defeat
# callback, or the scene it plays), so a sequence break that skips a boss sends nothing and
# a defeat with the client closed still counts. Found in the decompiled scripts; details in
# APWORLD_PENDING.md "Phase 2 research". w32b runs w32a's script.
EVENT_FLAGS: dict[str, tuple[str, int]] = {
    "Strut A SeaDock (Bomb Defusal) - Fortune Defeated (Reward)": ("w11c", 0xAD2C8B),         # fight over (story 0x71/0x73)
    "Strut E Heliport - Fatman Defeated (Reward)": ("w20c", 0xE8F394),         # Fatman's end: d021p01, story 0x77
    "Shell 1-2 Connecting Bridge - Harrier Defeated (Reward)": ("w25a", 0xD58C32),   # Harrier's death: d046p01
    "Shell 2 Filtration Chamber 2 - Vamp Defeated (Reward)": ("w31c", 0x7C5809),     # Vamp's defeat callback
    "Strut L Sniping - Vamp Defeated (Reward)": ("w32a", 0x17D1B6),            # sniping Vamp down (story 0x13E)
    "Arsenal Gear - RAY Fight Defeated (Reward)": ("w46a", 0xB5FCE3),          # all RAYs down: d080p01
}
# Flags set together with another reward's, so an event's checks arrive at once instead of
# the reward first and its gift scenes later (user's request, 2026-12-06). Each gift only
# happens after its event: Olga leaves the USP after her post-fight scene (d05t, w00c), Ames
# gives his Card after his scenes (w24b, story 0xB0), the President ends with the M.O. Disc.
# Their own event points (w00b proc 0xE5EE1F, w24c proc 0x9CC592) are in the Phase 2 notes.
ALSO_FLAGS: dict[str, list[str]] = {
    "Navigational Deck - Olga Reward": ["Navigational Deck - Olga Defeated (Reward)"],
    "Shell 1 Core Hostage Room - Ames Item Grant": ["Shell 1 Core Hostage Room - Ames Found (Reward)"],
    "Shell 2 Core - President Item Grant 1": ["Shell 2 Core - President Found (Reward)"],
}
REWARD_STAGE.update({name: stage for name, (stage, _) in EVENT_FLAGS.items()})
REWARD_STAGE.update({also: REWARD_STAGE[gift] for gift, names in ALSO_FLAGS.items() for also in names})


def flag_statement(flag: int) -> bytes:
    """varbuf[flag] = <area-load counter> (>= 0x80), as a pickup writes it."""
    return g.expr(g.varbuf_byte(flag), g.linkvar_scalar(g.LINK_LOAD_COUNTER), g.ASSIGN)


def set_flag_in_proc(script: "g.Gcx", proc_id: int, flag: int) -> int:
    """Rebuild `proc_id` with a flag write as its first statement, appended to the procs and
    the table repointed (like gate_kl_scene). Returns the new proc's length."""
    proc = script.proc_bytes(proc_id)
    if proc[0] >> 4 != 8 or proc[-1] != 0:
        raise SystemExit(f"proc {proc_id:#x} is not a block")
    head = {0x0D: 2, 0x0E: 3}.get(proc[0] & 0x0F, 1)
    rebuilt = g.block(flag_statement(flag) + proc[head:-1])
    if g.element_length(rebuilt, 0) != len(rebuilt) or not rebuilt.endswith(proc[head:]):
        raise SystemExit(f"proc {proc_id:#x}: rebuild doesn't round-trip")
    script.table = [(pid, len(script.procs) if pid == proc_id else off) for pid, off in script.table]
    script.procs += rebuilt
    return len(rebuilt)


# The Razor works with no client running: every marker pickup sets both characters'
# Razor count back to 0, and n_title raises its max from 1 to RAZOR_MAX in every
# inventory-max init table. The max covers a callback that runs before the item is
# added (the count then sits at 1); with a max of 1 the next marker would be refused.
RAZOR_RESET = (assign(SNAKE_ITEMS, 48, RAZOR, 0), assign(RAIDEN_ITEMS, 48, RAZOR, 0))
RAZOR_MAX = 50
SNAKE_ITEM_MAX, RAIDEN_ITEM_MAX = 0x24C, 0x39C
MAX_INIT = bytes.fromhex("083506974fc7")       # .command(0xC74F97, <array>[0,48], max per slot...)


def apply_razor_max(raw: bytes) -> tuple[bytes, list[str]]:
    raw = bytearray(raw)
    patched = 0
    for array in (SNAKE_ITEM_MAX, RAIDEN_ITEM_MAX):
        head = MAX_INIT + b"\x21\x80" + array.to_bytes(2, "big") + g.value(48) + g.value(0)
        for at in _find_all(bytes(raw), head):
            slot = at + len(head) + RAZOR                   # every value before it is one byte
            if any(b < 0xC1 for b in raw[at + len(head):slot + 1]) or raw[slot] != g.value(1)[0]:
                raise SystemExit(f"n_title: unexpected max table at {at:#x}")
            raw[slot] = g.value(RAZOR_MAX)[0]
            patched += 1
    if patched != 11:
        raise SystemExit(f"n_title: expected 11 inventory-max tables, found {patched}")
    return bytes(raw), [f"  Razor max 1 -> {RAZOR_MAX} ({patched} tables)"]


KIT_ITEMS = bytes.fromhex("218001ecf1c1c2" + "c1" * 16 + "c2" + "c1" * 3 + "c2" + "c1" * 3 + "1406027d")
# Raiden: Binoculars (slot 14) = 1, A.P. Sensor (slot 25) = varbuf_0x27D, like Snake's.
RAIDEN_KIT_ITEMS = bytes.fromhex("2180033cf1c1c2" + "c1" * 13 + "c2" + "c1" * 10 + "1406027d")
# "Archipelago save" mark: a new game started on the patched game sets varbuf byte AP_SAVE_MARK
# to 1, so the client (and the plugin) can tell it from a normal MGS2 save, which never has
# it. Both have no seed fingerprint until the client stamps one, and only the first may be
# taken over (2026-12-06: a vanilla save loaded while connected was given every item).
# n_title's new-game setup (proc 0x565ACB, from 0x7CF0E5's proc 0xB22659) zeroes our bytes
# one value per byte; .command(0xC74F97, varbuf_0x2E4[0,25], 0 x 25) covers 0x2E4-0x2FC, so
# the value for AP_SAVE_MARK becomes 1, after the reset. A Load replaces the varbuf with the
# save's, so the title screen running the same setup (proc 0xBBE96D) marks nothing.
AP_SAVE_MARK = 0x2F6
AP_SAVE_CLEAR_BASE = 0x2E4
AP_SAVE_CLEAR = bytes.fromhex("06974fc7" "220002e4" "dac1") + b"\xc1" * 25 + b"\x00"
AP_SAVE_SET = bytearray(AP_SAVE_CLEAR)
AP_SAVE_SET[10 + AP_SAVE_MARK - AP_SAVE_CLEAR_BASE] = g.value(1)[0]
AP_SAVE_SET = bytes(AP_SAVE_SET)
# Boss-fight supplies (the drops when a fight starts, and the trap that re-spawns them
# while you're low) stay vanilla and are not locations; gen_fields.FIGHT_SUPPLIES keeps
# them out. The exception is the Fortune fight, which reuses two Sea Dock spots that are
# locations (also on the floor before the fight, in w11b):
#   - The first call is the location (marker). Later calls are the resupply: vanilla.
#   - The spot sets a "resupply item out" flag (varbuf_0x33B kinds) that only its vanilla
#     pickup clears. A marker pickup doesn't, which would end the resupply for the rest
#     of the fight, so that write becomes 0.
FIGHT_DROPS = {
    "w11c": {"LateRation", "LateSocomAmmo2"},                        # Fortune
    # Shell 2 Core: two one-time Nikita Ammo spots; a trap re-drops Nikita Ammo there while the
    # Nikita has <= 0 rounds (so you can always reach the President). Same layout as Fortune.
    "w31a": {"CameraRoomConditional", "RightsideStairsConditional"},
}

def is_flag_set(stmt: bytes) -> bool:
    """`$var:varbuf_<n> = 1` as stage bytes: 37 14 <kind> <offset:2> c2 b6 a0."""
    return len(stmt) == 8 and stmt[:2] == b"\x37\x14" and stmt[5:] == b"\xc2\xb6\xa0"

# linkvarbuf_0x106 is the equipped item (an item slot). Stillman's scene (story 0x4F)
# equips Sensor A right after giving it; the gift is patched out, so it would equip an
# item held 0 times. Suspected in a crash there (2026-10-17); it now unequips instead.
EQUIPPED = 0x106
EQUIP_SENSOR_A = g.expr(g.linkvar_scalar(EQUIPPED), g.value(SENSOR_A), g.ASSIGN)
UNEQUIP = g.expr(g.linkvar_scalar(EQUIPPED), g.value(0), g.ASSIGN)

# HF Blade: AP-only (2026-12-03). It's weapon slot 13. The story writes it in two ways:
#   - gives: 1 into the held array 0x2AC and its backups 0x2F4 / 0x1A4 / 0x15C (w43a x3,
#     w44a, w45a, w46a, w61a at the Solidus fight), each with forced equips in w43a / w61a
#     (equipped weapon 0x104 = 13, plus bit 2 of 0x114, which goes with the blade out);
#   - hides: 0x2AC[13] = 0 before cutscenes (w43a story 0x182 / 0x186, w51a, d080p08); the
#     next give put it back.
# Every one of them becomes a no-op, so the blade is exactly what Archipelago gave you:
# with it you keep it all the way to Solidus, without it you never get it. The no-op is the
# same statement with its assignment operator turned into a comparison (`x = v` ->
# `x == v`): the same bytes and length, evaluated and discarded, nothing written.
HF_BLADE = 13
EQUIP_HF_BLADE = g.expr(g.linkvar_scalar(0x104), g.value(HF_BLADE), g.ASSIGN)
BLADE_OUT_BIT = bytes.fromhex("3c1180011411800114" "c3" "b1b6a0")    # 0x114 = 0x114 | 2


def no_op(statement: bytes) -> bytes:
    """`x = v` -> `x == v`: same length, writes nothing."""
    if not statement.endswith(g.ASSIGN + g.END):
        raise ValueError("not an assignment")
    return statement[:-2] + g.EQ + g.END


def hf_blade_removal(gives: dict[int, int], hides: int = 0, equips: int = 0) -> list[tuple[str, bytes, bytes, int]]:
    """EXTRA entries for one stage. gives: array -> expected `= 1` writes; hides: expected
    `0x2AC[13] = 0` writes; equips: forced equips (each with its 0x114 bit)."""
    out = [(f"HF Blade give -> no-op (array {array:#x})", assign(array, 36, HF_BLADE, 1),
            no_op(assign(array, 36, HF_BLADE, 1)), count) for array, count in gives.items()]
    if hides:
        out.append(("HF Blade hide -> no-op", assign(RAIDEN_WEAPONS, 36, HF_BLADE, 0),
                    no_op(assign(RAIDEN_WEAPONS, 36, HF_BLADE, 0)), hides))
    if equips:
        out += [("HF Blade forced equip -> no-op", EQUIP_HF_BLADE, no_op(EQUIP_HF_BLADE), equips),
                ("HF Blade drawn bit -> no-op", BLADE_OUT_BIT, no_op(BLADE_OUT_BIT), equips)]
    return out


EXTRA: dict[str, list[tuple[str, bytes, bytes, int]]] = {
    "w43a": hf_blade_removal({0x2F4: 1, RAIDEN_WEAPONS: 3, 0x1A4: 1, SNAKE_WEAPONS: 1}, hides=2, equips=3) + [
        # Sword training (story 0x185, proc 0xAE296D): a watcher waits for the first swing
        # (`.command(0x797EDF) == 1`), then a 2700-frame (45 s) timer, then the trap in proc
        # 0x5ADEEE moves the story to 0x186. With no blade there is no swing, so the player
        # was stuck (10+ minute test, 2026-12-03). The swing check becomes `>= 0` (always
        # true) and the timer 1 frame, so the training ends as it starts, blade or not.
        # MGSHDFix's [Skips] Sword Training only shortens the timer (same 2700 frames).
        ("sword training: don't wait for the first swing (== 1 -> >= 0)",
         bytes.fromhex("06df7e790000" "c2ab" "a0"), bytes.fromhex("06df7e790000" "c1b0" "a0"), 1),
        ("sword training: 45 s wait -> 1 frame",
         bytes.fromhex("069849c0" "5474" "018c0a"), bytes.fromhex("069849c0" "5474" "010100"), 1),
    ],
    "w44a": hf_blade_removal({0x2F4: 1, RAIDEN_WEAPONS: 1, 0x1A4: 1, SNAKE_WEAPONS: 1}),
    "w45a": hf_blade_removal({0x2F4: 1, RAIDEN_WEAPONS: 1, 0x1A4: 1, SNAKE_WEAPONS: 1}),
    "w46a": hf_blade_removal({0x2F4: 1, RAIDEN_WEAPONS: 1}),
    "w51a": hf_blade_removal({}, hides=1),
    "d080p08": hf_blade_removal({}, hides=1),
    "w61a": hf_blade_removal({0x2F4: 1, RAIDEN_WEAPONS: 1, 0x1A4: 1, SNAKE_WEAPONS: 1}, equips=1),
    # (what, vanilla bytes, patched bytes, expected matches)
    # Stillman's coolant tutorial (story 0x49) is skippable only on New Game+: it spawns the
    # cutscene-skip actor (.chara(0x8E298D, ...), at the top of nearly every cutscene) only
    # `if (linkvarbuf_0x4 != 0)`, which reads as a "game cleared" flag. `!= 0` -> `>= 0`
    # makes it skippable on a new game too, for players restarting to collect missed checks
    # (MGSHDFix's [Skips] Stillman does the same, w16a only; the two agree if both apply).
    **{stage: [("Stillman: don't equip Sensor A (not given any more)", EQUIP_SENSOR_A, UNEQUIP, 1),
               ("Stillman: coolant tutorial skippable on a new game (!= 0 -> >= 0)",
                bytes.fromhex("37" "11800004" "c1" "ac" "a0"), bytes.fromhex("37" "11800004" "c1" "b0" "a0"), 2)]
       for stage in ("w16a", "w16b")},
    # Warehouse SOCOM Suppressor / SOCOM Ammo (one location, ALIAS): the ammo branch runs
    # when the suppressor branch doesn't (engine bit linkvarbuf_0x114 & 16, probably
    # "suppressor attached") and waited for story 0x74. Gate -> story >= 0, so the spot's
    # one check is there from the start either way. Bytes: the gate, then its guard call.
    "w22a": [("SOCOM Suppressor / Ammo spot: ammo branch story >= 0x74 -> >= 0",
              bytes.fromhex("3811000068" "0274" "b0a0" "8d337a235b08" "22000761fdca"),
              bytes.fromhex("3811000068" "0200" "b0a0" "8d337a235b08" "22000761fdca"), 1)],
    "n_title": [
        ("start kit weapons: M9 -> not held",
         bytes.fromhex("2180015ce5c1c2" "11000a5c"), bytes.fromhex("2180015ce5c1c2" "06ffff00"), 5),
        ("start kit items: Cigarettes, Camera, A.P. Sensor -> 0",
         KIT_ITEMS, bytes.fromhex("218001ecf1c1c2" + "c1" * 24 + "06000000"), 5),
        ("Raiden start kit items: Binoculars, A.P. Sensor -> 0",
         RAIDEN_KIT_ITEMS, bytes.fromhex("2180033cf1c1c2" + "c1" * 24 + "06000000"), 5),
        (f"new game: Archipelago save mark (varbuf {AP_SAVE_MARK:#x} = 1)", AP_SAVE_CLEAR, AP_SAVE_SET, 1),
    ],
    "w00a": [
        ("Camera = 0 on arrival -> Razor = 0",
         bytes.fromhex("39218001ecf1d6c1b6a0"), bytes.fromhex("39218001ecf1ddc1b6a0"), 1),
        ("Camera = 1 at story 14 -> Razor = 0",
         bytes.fromhex("39218001ecf1d6c2b6a0"), bytes.fromhex("39218001ecf1ddc1b6a0"), 1),
        ("pad demo: don't equip M9",
         bytes.fromhex("4706863aa2526ec25363c2c200"), bytes.fromhex("4706863aa2526ec25363c1c100"), 1),
        ("pad demo: don't equip Cigarettes / Cutscene Camera",
         bytes.fromhex("4706863aa2526ec4547001000257" "63c1d2c1c1c1e000"),
         bytes.fromhex("4706863aa2526ec4547001000257" "63c1c1c1c1c1c100"), 1),
    ],
}


def apply_extra(raw: bytes, stage: str) -> tuple[bytes, list[str]]:
    notes = []
    for what, old, new, expected in EXTRA.get(stage, []):
        if len(old) != len(new):
            raise SystemExit(f"{stage} {what}: patch is not the same length")
        found = raw.count(old)
        if found != expected:
            raise SystemExit(f"{stage} {what}: expected {expected} match(es), found {found}")
        raw = raw.replace(old, new)
        notes.append(f"  {what} ({found}x)")
    return raw, notes


def stage_path(install: str, stage: str) -> str:
    return os.path.join(install, GCX_DIR, f"scenerio_stage_{stage}.gcx")


# ---------------------------------------------------------------- bytecode reading


def read_value(data: bytes, at: int) -> tuple[int, int]:
    """Decode one value element; returns (value, length)."""
    tag = data[at]
    if tag >= 0xC1:
        return tag - 0xC1, 1
    if tag == 0x01:
        return struct.unpack_from("<H", data, at + 1)[0], 3
    if tag == 0x06:
        return int.from_bytes(data[at + 1:at + 4], "little"), 4
    if tag in (0x09, 0x0D):
        return struct.unpack_from("<I", data, at + 1)[0], 5
    raise ValueError(f"unknown value tag {tag:#04x} at {at:#x}")


def look_of(proc: bytes) -> tuple[int, int, int]:
    """The k/s/l (model, shadow, label) params of the award proc's item actor."""
    found = dict.fromkeys("ksl")
    for at in range(len(proc) - 2):
        if proc[at] & 0xF0 == 0x50 and chr(proc[at + 1]) in "ksl" and found[chr(proc[at + 1])] is None:
            try:
                found[chr(proc[at + 1])], _ = read_value(proc, at + 2)
            except ValueError:
                pass
    if None in found.values():
        raise ValueError(f"award proc has no complete k/s/l look: {found}")
    return found["k"], found["s"], found["l"]


HOLDS = re.compile(r"(Snake|Raiden) holds no item (\d+)")
HOLDS_NO_WEAPON = re.compile(r"linkvarbuf_0x(15C|2AC)\[(\d+),36\] == -1")
NOT_HELD = 0xC0                    # the value element for -1


def holds_no_item(who: str, slot: int) -> bytes:
    """The operand sequence `linkvarbuf_<items>[slot,48] == 0` (inside any condition)."""
    array = SNAKE_ITEMS if who == "Snake" else RAIDEN_ITEMS
    return b"\x21\x80" + array.to_bytes(2, "big") + g.value(48) + g.value(slot) + g.value(0) + g.EQ


def holds_no_weapon(array: int, slot: int) -> bytes:
    """The operand sequence `linkvarbuf_<weapons>[slot,36] == -1`."""
    return b"\x21\x80" + array.to_bytes(2, "big") + g.value(36) + g.value(slot) + bytes([NOT_HELD]) + g.EQ


def ownership_checks(condition: str) -> list[tuple[str, bytes]]:
    """(label, operand bytes) for every "doesn't hold X" test in a spawn condition."""
    found = [(f"{who} holds no item {slot}", holds_no_item(who, int(slot)))
             for who, slot in HOLDS.findall(condition)]
    found += [(f"{'Raiden' if array == '2AC' else 'Snake'} holds no weapon {slot}",
               holds_no_weapon(int(array, 16), int(slot)))
              for array, slot in HOLDS_NO_WEAPON.findall(condition)]
    return found


def reward_proc(flag: int, keep: bytes | None, also: tuple[int, ...] = ()) -> bytes:
    """Sets the reward's flag like a pickup does (and any ALSO_FLAGS); `keep` re-does the
    vanilla write."""
    body = [flag_statement(f) for f in (flag, *also)]
    if keep is not None:
        body.append(keep)
    return g.block(*body)


def apply_rewards(raw: bytes, stage: str, flags: dict[str, int]) -> tuple[bytes, list[tuple[int, bytes]], list[str]]:
    """Replace each reward write with a call to its flag proc; returns the procs to add."""
    procs, notes = [], []
    for name, (sites, keep) in REWARDS.items():
        if stage not in sites:
            continue
        flag = flags[name]
        proc_id = MARKER_BASE | flag
        for old, expected in sites[stage]:
            new = g.call(proc_id, g.value(0x80), g.value(0), g.value(0))   # args are padding
            if len(new) != len(old):
                raise SystemExit(f"{stage} {name}: call is {len(new)} bytes, write is {len(old)}")
            found = raw.count(old)
            if found != expected:
                raise SystemExit(f"{stage} {name}: expected {expected} match(es), found {found}")
            raw = raw.replace(old, new)
            notes.append(f"  {name} -> flag {flag:#05x} ({found}x{', item kept' if keep else ''})")
        also = tuple(flags[other] for other in ALSO_FLAGS.get(name, []))
        procs.append((proc_id, reward_proc(flag, sites[stage][0][0] if keep else None, also)))
    return raw, procs, notes


def apply_inline(raw: bytes, stage: str) -> tuple[bytes, list[tuple[int, bytes]], list[str]]:
    """Turn each INLINE_SPAWNS actor into a marker; returns the flag procs to add."""
    procs, notes = [], []
    raw = bytearray(raw)
    for spot in INLINE_SPAWNS.get(stage, []):
        head = g.ITEM_ACTOR.to_bytes(3, "little") + b"\x0d" + spot["spawn_id"].to_bytes(4, "little")
        at = _find_all(bytes(raw), head)
        if len(at) != 1:
            raise SystemExit(f"{stage} {spot['spawn']}: expected one inline actor, found {len(at)}")
        body = at[0] + len(head)
        window = bytes(raw[body:body + 0x60])
        item = window.find(b"\x52\x69")                                   # .param('i') { <value> }
        flag_set = b"\x37\x12\x00" + spot["flag"].to_bytes(2, "big") + b"\xc2\xb6\xa0"   # varbuf[flag] = 1
        callback = window.find(flag_set)
        if item < 0 or callback < 0 or window[item + 2] < 0xC1:
            raise SystemExit(f"{stage} {spot['spawn']}: inline actor layout not as expected")
        raw[body + item + 2] = g.value(RAZOR)[0]
        proc_id = MARKER_BASE | spot["flag"]
        call = g.call(proc_id, g.value(0x80))                             # arg is padding
        if len(call) != len(flag_set):
            raise SystemExit(f"{stage} {spot['spawn']}: call is {len(call)} bytes, write is {len(flag_set)}")
        raw[body + callback:body + callback + len(call)] = call
        procs.append((proc_id, g.block(g.expr(g.varbuf_byte(spot["flag"]),
                                              g.linkvar_scalar(g.LINK_LOAD_COUNTER), g.ASSIGN), *RAZOR_RESET)))
        notes.append(f"  {spot['spawn']:<28} flag {spot['flag']:#05x}  inline actor -> Razor")
    return bytes(raw), procs, notes


# ---------------------------------------------------------------- KL bridge scene gate

# w25d: the KL bridge scene (story 0x12A, d063p01) ends with you behind a Level 5 door and
# used to give Card 5. It now gives nothing, so it must not start until you hold Card 5.
# It's started by a trap in proc 0x5F5A5A:
#     .trap(0x8BC639, 0x9B1527) 'e' { .if((varbuf_0x140F && (linkvarbuf_0x11A != 1)), {
#         .if((varbuf_0x8C1 == 0), { freeze, start the scene, ... }) }) }
# 0x140F: you came in through the first trap; 0x11A: alert state (1 = alert). The condition
# gets `&& (Card level >= 5)` (linkvarbuf_0x33C[18,48], the count Card 5 was written to).
# Without the card nothing happens: no freeze, 0x8C1 stays 0, and the trap fires again the
# next time you walk in. That makes the condition 10 bytes longer, so the proc is rebuilt
# with every enclosing length updated, appended, and its table entry repointed (the old
# copy stays as dead bytes). Each level is checked against the vanilla bytes first.
KL_TRAP_PROC = 0x5F5A5A
KL_TRAP_CONDITION = bytes.fromhex("1400140f" "1180011a" "c2" "ac" "b5")   # 140F && (11A != 1)
CARD_LEVEL = b"\x21\x80" + RAIDEN_ITEMS.to_bytes(2, "big") + g.value(48) + g.value(CARD)
GE, NE = b"\xb0", b"\xac"


def arg_length(n: int) -> bytes:
    """A command's argument length: 1 byte below 0x80, else 2 bytes big-endian | 0x8000."""
    return bytes([n]) if n < 0x80 else (0x8000 | n).to_bytes(2, "big")


def _split(data: bytes, at: int) -> tuple[int, int]:
    """(payload start, end) of the element at `at`."""
    nibble = data[at] & 0x0F
    start = at + (2 if nibble == 0x0D else 3 if nibble == 0x0E else 1)
    return start, at + g.element_length(data, at)


def kl_trap_proc(proc: bytes, condition: bytes) -> bytes:
    """Proc 0x5F5A5A rebuilt with `condition` (operands and operators, no END) in the
    scene trap's .if. With the vanilla condition it returns the vanilla bytes exactly."""
    def fail(what):
        raise SystemExit(f"w25d KL bridge scene gate: {what} not as expected")
    b0, b1 = _split(proc, 0)                                   # proc body block
    if proc[0] >> 4 != 8 or proc[b1 - 1] != 0:
        fail("proc block")
    t1 = b0 + g.element_length(proc, b0)                       # second statement: the scene trap
    t0, t_end = _split(proc, t1)
    if proc[t1] >> 4 != 6 or proc[t0:t0 + 3] != bytes.fromhex("90d43b") or t_end != b1 - 1:
        fail("trap command")
    e = t0 + 4 + proc[t0 + 3]                                  # id, arg length, args: first param
    e += g.element_length(proc, e)                             # skip 'm', then 'e'
    e0, e_end = _split(proc, e)
    if proc[e] >> 4 != 5 or proc[e0:e0 + 1] != b"e" or e_end != t_end - 1:
        fail("trap 'e' param")
    k0, k_end = _split(proc, e0 + 1)                           # its block
    if proc[e0 + 1] >> 4 != 8 or k_end != e_end:
        fail("trap block")
    i0, i_end = _split(proc, k0)                               # the .if
    if proc[k0] >> 4 != 6 or proc[i0:i0 + 3] != g.CMD_IF.to_bytes(3, "little") or i_end != k_end - 1:
        fail(".if command")
    if proc[i0 + 3] & 0x80:
        args_at, args_len = i0 + 5, int.from_bytes(proc[i0 + 3:i0 + 5], "big") & 0x7FFF
    else:
        args_at, args_len = i0 + 4, proc[i0 + 3]
    c0, c_end = _split(proc, args_at)
    if proc[c0:c_end] != KL_TRAP_CONDITION + g.END:
        fail("trap condition")
    body = proc[c_end:args_at + args_len]
    if_rest = proc[args_at + args_len:i_end]                  # any params, then the end byte
    args = g.expr(condition) + body
    new_if = g.element(6, proc[i0:i0 + 3] + arg_length(len(args)) + args + if_rest)
    block = g.element(8, new_if + b"\x00")
    param_e = g.element(5, b"e" + block)
    trap = g.element(6, proc[t0:e] + param_e + b"\x00")
    return g.element(8, proc[b0:t1] + trap + b"\x00")


def gate_kl_scene(script: g.Gcx) -> list[str]:
    proc = script.proc_bytes(KL_TRAP_PROC)
    if kl_trap_proc(proc, KL_TRAP_CONDITION) != proc:
        raise SystemExit("w25d KL bridge scene gate: rebuilding the vanilla proc doesn't round-trip")
    gated = kl_trap_proc(proc, KL_TRAP_CONDITION + CARD_LEVEL + g.value(5) + GE + g.AND)
    script.table = [(pid, len(script.procs) if pid == KL_TRAP_PROC else off) for pid, off in script.table]
    script.procs += gated
    return [f"  KL bridge scene waits for Card 5 (trap proc {KL_TRAP_PROC:#x} rebuilt, {len(proc)} -> {len(gated)} bytes)"]


# ---------------------------------------------------------------- exploring early (0.6.0)

# With early cards a player can walk into areas long before their story point. The story counter
# (varbuf_0x68) is written with absolute values, so a scene there jumped it forward past
# everything in between. Now exploring leaves the story alone; it moves on when the player finds
# Ames, walks into the Harrier fight or reaches Stillman. At the normal story points
# the areas play as vanilla (except the Shell 1 Core 1F codec call). All tested in game by the
# owner, 2026-12-24 / 25.
STORY = b"\x11\x00\x00\x68"          # varbuf_0x68 as the scripts read it (u16 scalar)
SHELL1_CORE_STORY = 0x94              # arriving at Shell 1 Core the normal way (after the Ninja, d021p01)
# Save bytes for our own marks: unused by location flags, and zeroed by n_title's new-game
# reset (AP_SAVE_CLEAR covers 0x2E4-0x2FC).
SCRIPT_BYTES = range(0x2E8, 0x2F6)


def small_value(v: int) -> bytes:
    """An 8-bit immediate the way the game's own story checks write it (02 xx)."""
    return bytes([0x02, v]) if 0x3F <= v <= 0xFF else g.value(v)


def replace_proc(script: g.Gcx, proc_id: int, new: bytes) -> None:
    script.table = [(pid, len(script.procs) if pid == proc_id else off) for pid, off in script.table]
    script.procs += new


def only_if(script: g.Gcx, proc_id: int, condition: bytes, what: str) -> list[str]:
    """Wrap a whole proc in `.if(condition)`."""
    proc = script.proc_bytes(proc_id)
    if proc[0] >> 4 != 8:
        raise SystemExit(f"{what}: proc {proc_id:#x} is not a block")
    new = g.block(g.if_(g.expr(condition), proc))
    replace_proc(script, proc_id, new)
    return [f"  {what} (proc {proc_id:#x}, {len(proc)} -> {len(new)} bytes)"]


# Shell 1 Core 1F (w24a): a trap near the entrance (main, while story < 0x95) calls proc 0x7CF6F8,
# which starts a codec call; its end (proc 0xE911EA) sets story 0x96. Skipped for good (owner,
# 2026-12-24): the call needs a byte that nothing sets. The only other thing it set,
# varbuf_0x1A5, is only read by w24a while story < 0x95.
CORE_1F_CALL_PROC = 0x7CF6F8
NEVER_SET = 0x2F5


def skip_core_1f_call(script: g.Gcx) -> list[str]:
    return only_if(script, CORE_1F_CALL_PROC, g.varbuf_byte(NEVER_SET) + g.value(0) + NE,
                   "Shell 1 Core 1F: no codec call")


def rebuild_proc(data: bytes, at: int, edit) -> bytes:
    """Re-encode the element at `at` with every length recomputed, so an edit deep inside a
    proc can change size. `edit(kind, payload)` sees each element on the way down and may
    return replacement element bytes (None: keep going). Descends into blocks, an `.if`'s
    arguments (condition, body), and command params that hold one block (trap 'e' procs,
    elif/else); everything else is copied as it is. Unedited, it gives back the same bytes
    (checked on all 250 procs of w24b)."""
    kind = data[at] >> 4
    start, end = _split(data, at)
    payload = data[start:end]
    replaced = edit(kind, payload)
    if replaced is not None:
        return replaced
    if kind == 8 and payload and payload[-1] == 0:
        out, i = b"", start
        while i < end - 1:
            nxt = i + g.element_length(data, i)
            if nxt > end - 1:
                return g.element(kind, payload)
            out += rebuild_proc(data, i, edit)
            i = nxt
        return g.element(8, out + b"\x00")
    if kind == 6:
        i = start + 3
        if data[i] & 0x80:
            args_len, args_at = int.from_bytes(data[i:i + 2], "big") & 0x7FFF, i + 2
        else:
            args_len, args_at = data[i], i + 1
        args_end = args_at + args_len
        args = data[args_at:args_end]
        if data[start:start + 3] == g.CMD_IF.to_bytes(3, "little"):
            out, k = b"", args_at
            while k < args_end:
                nxt = k + g.element_length(data, k)
                if nxt > args_end:
                    out = None
                    break
                out += rebuild_proc(data, k, edit)
                k = nxt
            if out is not None:
                args = out
        params, k, ok = b"", args_end, data[end - 1] == 0
        while ok and k < end - 1:
            nxt = k + g.element_length(data, k)
            if data[k] >> 4 != 5 or nxt > end - 1:
                ok = False
                break
            p0, p_end = _split(data, k)
            inner = p0 + 1
            if inner < p_end and data[inner] >> 4 == 8 and inner + g.element_length(data, inner) == p_end:
                params += g.element(5, data[p0:p0 + 1] + rebuild_proc(data, inner, edit))
            else:
                params += data[k:nxt]
            k = nxt
        if not ok:
            params = data[args_end:end - 1]
        return g.element(6, data[start:start + 3] + arg_length(len(args)) + args + params + b"\x00")
    return g.element(kind, payload)


# Shell 1 Core B1 (w24b) on an early visit (story below 0x94). Below 0x97, B1 is staged for the
# retina scanner scene: proc 0xF0C7AC spawns the guard who walks to the scanner, a fixed camera
# by the elevator and the scene's two traps, and several procs pick the "before the scene"
# setup. Vanilla only ever shows that for a moment (the scene fires on arrival and restarts the
# area at 0x98). Holding only the scene left the guard frozen, the camera stuck and the game
# crashing or softlocking (owner's tests, 2026-12-24). So below 0x94, B1 loads the way it is
# after the scene; from 0x94 on (the normal arrival) everything is vanilla.
#
# The hostage room door (proc 0x55D05A, run once a guard's eye is scanned): story < 0x99 sets
# 0x99 and plays the entrance scene (d036p03, then 0x9A), else it goes straight into w24c, as on
# any later visit. Below 0x94 it now takes that second path, so the room can be explored without
# the story moving. Finding Ames there (w24c proc 0xA02E1A -> 0x9CC592, 0x9B) is vanilla and is
# what moves the story on, from any point (owner, 2026-12-24).
B1_BEFORE_SCENE = STORY + bytes.fromhex("0297ad")                            # story < 0x97
B1_BEFORE_SCENE_AND = B1_BEFORE_SCENE + bytes.fromhex("160000980624f69fac" "b5")   # ... && varbuf_0x98 != 0x9FF624
B1_AFTER_SCENE = STORY + bytes.fromhex("0298b0")                             # story >= 0x98
B1_EARLY = STORY + small_value(SHELL1_CORE_STORY) + g.LT                     # story < 0x94
B1_ON_TIME = STORY + small_value(SHELL1_CORE_STORY) + GE                     # story >= 0x94
B1_BEFORE_ROOM = STORY + bytes.fromhex("0299ad")                             # story < 0x99
B1_EARLY_EDITS = {
    # proc: [(old condition, new condition, how many), ...]
    0x1174C7: [(B1_BEFORE_SCENE_AND, B1_BEFORE_SCENE + B1_ON_TIME + g.AND + B1_BEFORE_SCENE_AND[7:], 1),
               (B1_AFTER_SCENE, B1_AFTER_SCENE + B1_EARLY + g.OR, 1)],        # guard commander; alert/sneak modes
    0xE4AB2A: [(B1_BEFORE_SCENE_AND, B1_BEFORE_SCENE + B1_ON_TIME + g.AND + B1_BEFORE_SCENE_AND[7:], 1)],
    0xF0C7AC: [(B1_BEFORE_SCENE_AND, B1_BEFORE_SCENE + B1_ON_TIME + g.AND + B1_BEFORE_SCENE_AND[7:], 1)],  # scene staging
    0xC4BDFE: [(B1_BEFORE_SCENE, B1_BEFORE_SCENE + B1_ON_TIME + g.AND, 1)],
    0x5AE092: [(B1_BEFORE_SCENE, B1_BEFORE_SCENE + B1_ON_TIME + g.AND, 1)],   # music
    0x55D05A: [(B1_BEFORE_ROOM, B1_BEFORE_ROOM + B1_ON_TIME + g.AND, 1)],     # hostage room door
}


def change_conditions(script: g.Gcx, edits: dict[int, list[tuple[bytes, bytes, int]]], what: str) -> list[str]:
    """Replace whole conditions in procs: {proc: [(old, new, how many are expected), ...]}."""
    notes = []
    for proc_id, changes in edits.items():
        proc = script.proc_bytes(proc_id)
        if rebuild_proc(proc, 0, lambda kind, payload: None) != proc:
            raise SystemExit(f"{what}: proc {proc_id:#x} doesn't round-trip")
        hits = [0] * len(changes)

        def edit(kind, payload):
            for n, (old, new, _) in enumerate(changes):
                if kind == 3 and payload == old + g.END:
                    hits[n] += 1
                    return g.expr(new)
            return None

        rebuilt = rebuild_proc(proc, 0, edit)
        if hits != [count for _, _, count in changes]:
            raise SystemExit(f"{what}: proc {proc_id:#x}: conditions found {hits}, "
                             f"expected {[count for _, _, count in changes]}")
        replace_proc(script, proc_id, rebuilt)
        notes.append(f"  {what}: proc {proc_id:#x} rebuilt ({len(proc)} -> {len(rebuilt)} bytes)")
    return notes


# The scene itself: two traps by the hostage room door call proc 0xEA87B2 (story < 0x97 -> 0x97,
# plays it; its end, proc 0xEB8207, sets 0x98 and restarts the area).
B1_SCENE_PROC = 0xEA87B2


def b1_early_visit(script: g.Gcx) -> list[str]:
    return (only_if(script, B1_SCENE_PROC, B1_ON_TIME, "B1 early visit: scanner scene only at its story point")
            + change_conditions(script, B1_EARLY_EDITS, "B1 early visit"))


# Shell 1-2 Connecting Bridge (w25a), the Harrier's bridge, on an early visit. Arriving below
# story 0xB5 starts a codec call (proc 0x56FCE7, from the arrival proc 0xF5335C or two zones on
# the bridge); its end (proc 0xD6B249) sets 0xB6 and restarts the area, and 0xB6 is also how the
# script knows the call has played. So just walking in and out jumped the story past everything
# in Shell 1 (owner's test 2026-12-25: 0x5C -> 0xB6). Below 0xB4 (0xB4 = after Ames, the normal
# arrival) the end of the call now only sets the byte BRIDGE_CALL_PLAYED, and the "call not
# played yet" checks look at that byte too: the call still plays, once per save, and the area then
# loads as after it.
# Destroying the last control box (proc 0x37FCE6) set 0xB9 from any story value. Below 0xB4 it no
# longer does (owner's idea, 2026-12-25). Nothing later needs 0xB9: the destroyed boxes are kept
# in varbuf_0x1A8, so on a return visit the "all destroyed" callback runs again and arms the
# fight zone (varbuf_0x893). Walking into that zone (trap 0x8BC637, proc 0x46E296 -> 0xC5B0A4,
# vanilla) sets 0xBC and loads the fight: that is what moves the story on.
# The Colonel's "the control boxes aren't destroyed yet" call (a trap in main) went by story <
# 0xB9, so it played with every box gone (owner's test, 2026-12-25). The last box now also sets
# the byte BRIDGE_BOXES_DONE, and the call needs it to be 0.
BRIDGE_CALL_PLAYED = 0x2F4
BRIDGE_BOXES_DONE = 0x2F3
BRIDGE_ARRIVAL_STORY = 0xB4
BRIDGE_CALL_END_PROC = 0xD6B249
BRIDGE_BOXES_DONE_PROC = 0x37FCE6
BRIDGE_NO_CALL_YET = STORY + bytes.fromhex("02b5ad")                         # story < 0xB5
BRIDGE_SET_STORY = STORY + bytes.fromhex("02b6b6")                           # story = 0xB6
BRIDGE_SET_BOXES_DONE = STORY + bytes.fromhex("02b9b6")                      # story = 0xB9
BRIDGE_ON_TIME = STORY + small_value(BRIDGE_ARRIVAL_STORY) + GE              # story >= 0xB4
BRIDGE_NO_CALL_YET_NEW = (BRIDGE_NO_CALL_YET + BRIDGE_ON_TIME + g.varbuf_byte(BRIDGE_CALL_PLAYED)
                          + g.value(0) + g.EQ + g.OR + g.AND)
# main: story < 0xB9 && varbuf_0x1091 == 0 && proc 0xB35BC1()
BRIDGE_BOXES_CALL = STORY + bytes.fromhex("02b9ad" "c114041091a2b5" "8674c15bb30000" "b5")
BRIDGE_EARLY_EDITS = {
    0xD61F76: [(BRIDGE_NO_CALL_YET, BRIDGE_NO_CALL_YET_NEW, 1)],              # how the area starts
    0xF5335C: [(BRIDGE_NO_CALL_YET, BRIDGE_NO_CALL_YET_NEW, 1)],              # end of the arrival shot
    0x624537: [(BRIDGE_NO_CALL_YET, BRIDGE_NO_CALL_YET_NEW, 2)],              # the two zones
}


def bridge_early_visit(script: g.Gcx, used_flags: set[int]) -> list[str]:
    what = "Harrier bridge early visit"
    for byte in (BRIDGE_CALL_PLAYED, BRIDGE_BOXES_DONE):
        if byte not in SCRIPT_BYTES or byte in used_flags or byte == NEVER_SET:
            raise SystemExit(f"{what}: varbuf {byte:#x} is not free")
    notes = change_conditions(script, BRIDGE_EARLY_EDITS, what)
    proc = script.proc_bytes(BRIDGE_CALL_END_PROC)
    old = g.expr(BRIDGE_SET_STORY)
    if proc.count(old) != 1:
        raise SystemExit(f"{what}: proc {BRIDGE_CALL_END_PROC:#x}: story write not as expected")
    start, end = _split(proc, 0)
    at = proc.index(old)
    played = g.expr(g.varbuf_byte(BRIDGE_CALL_PLAYED), g.value(1), g.ASSIGN)
    new = g.element(8, proc[start:at] + played + g.if_(g.expr(BRIDGE_ON_TIME), g.block(old))
                    + proc[at + len(old):end])
    replace_proc(script, BRIDGE_CALL_END_PROC, new)
    notes.append(f"  {what}: the codec call sets story 0xB6 only from {BRIDGE_ARRIVAL_STORY:#x} "
                 f"(proc {BRIDGE_CALL_END_PROC:#x}, {len(proc)} -> {len(new)} bytes)")

    proc = script.proc_bytes(BRIDGE_BOXES_DONE_PROC)
    writes = 0

    def only_on_time(kind, payload):
        nonlocal writes
        if kind == 3 and payload == BRIDGE_SET_BOXES_DONE + g.END:
            writes += 1
            return g.if_(g.expr(BRIDGE_ON_TIME), g.block(g.element(3, payload)))
        return None

    if rebuild_proc(proc, 0, lambda kind, payload: None) != proc:
        raise SystemExit(f"{what}: proc {BRIDGE_BOXES_DONE_PROC:#x} doesn't round-trip")
    new = rebuild_proc(proc, 0, only_on_time)
    if writes != 1:
        raise SystemExit(f"{what}: proc {BRIDGE_BOXES_DONE_PROC:#x}: {writes} story writes, expected 1")
    start, end = _split(new, 0)
    new = g.element(8, g.expr(g.varbuf_byte(BRIDGE_BOXES_DONE), g.value(1), g.ASSIGN) + new[start:end])
    replace_proc(script, BRIDGE_BOXES_DONE_PROC, new)
    notes.append(f"  {what}: the last control box sets story 0xB9 only from {BRIDGE_ARRIVAL_STORY:#x} "
                 f"(proc {BRIDGE_BOXES_DONE_PROC:#x}, {len(proc)} -> {len(new)} bytes)")

    main = bytes(script.main)
    if main[0] >> 4 != 8 or rebuild_proc(main, 0, lambda kind, payload: None) != main:
        raise SystemExit(f"{what}: main doesn't round-trip")
    calls = 0

    def boxes_left(kind, payload):
        nonlocal calls
        if kind == 3 and payload == BRIDGE_BOXES_CALL + g.END:
            calls += 1
            return g.expr(BRIDGE_BOXES_CALL + g.varbuf_byte(BRIDGE_BOXES_DONE) + g.value(0) + g.EQ + g.AND)
        return None

    new = rebuild_proc(main, 0, boxes_left)
    if calls != 1:
        raise SystemExit(f"{what}: main: found the control box call {calls} times, expected 1")
    script.main = bytearray(new)
    notes.append(f"  {what}: no control box call once they're all destroyed (main, {len(main)} -> {len(new)} bytes)")
    return notes


# Strut C before Stillman (owner, 2026-12-25; early cards let you reach both).
#   - w16a is the version used before him (story < 0x5C). Its pantry isn't modelled, and the way
#     in is a Level 1 door (0x9FF4F5) vanilla never lets you open that early. It gets the card
#     level the game's own never-opening doors use. w16b, the version after him, is unchanged.
#   - From Strut D (entry 0x73E224) the game always loads w16b, and below story 0x48 both versions
#     have an invisible wall by the dining room, with the zone that starts his scene on the other
#     side. So when the walk in from Strut D ends (proc 0xEB6593) before he has been met (story <
#     0x3F), his scene starts instead of giving control back: proc 0x4FC970, the one the zone
#     ends in, which sets 0x3F and loads d014p01. The handgun rule is the zone's.
STRUT_C_PANTRY_DOOR = 0x9FF4F5
DOOR_ACTOR = 0x55B942
DOOR_LEVEL_1 = g.param("c", g.value(1))
DOOR_NEVER_OPENS = g.param("c", g.value(0x270F))
STRUT_C_DOORS_PROC = 0x88F0FE
STRUT_C_WALKED_IN_PROC = 0xEB6593
STILLMAN_SCENE_PROC = 0x4FC970
CLEAR_ALERT_PROC = 0x20644B
ENTRY = b"\x16\x00\x00\x98"          # varbuf_0x98: which way the area was entered
FROM_STRUT_D = g.value(0x73E224)
STILLMAN_STORY = small_value(0x3F)
RAIDEN_EQUIPPED = g.linkvar_scalar(0x104)


def lock_strut_c_pantry(script: g.Gcx) -> list[str]:
    what = "Strut C pantry door"
    proc = script.proc_bytes(STRUT_C_DOORS_PROC)
    if rebuild_proc(proc, 0, lambda kind, payload: None) != proc:
        raise SystemExit(f"{what}: proc {STRUT_C_DOORS_PROC:#x} doesn't round-trip")
    ids = g.value(DOOR_ACTOR) + g.value(STRUT_C_PANTRY_DOOR)
    doors = 0

    def lock(kind, payload):
        nonlocal doors
        if (kind != 6 or payload[:3] != g.CMD_CHARA.to_bytes(3, "little")
                or payload[4:4 + len(ids)] != ids):
            return None
        if payload.count(DOOR_LEVEL_1) != 1:
            raise SystemExit(f"{what}: card level not as expected")
        doors += 1
        return g.element(6, payload.replace(DOOR_LEVEL_1, DOOR_NEVER_OPENS))

    new = rebuild_proc(proc, 0, lock)
    if doors != 1:
        raise SystemExit(f"{what}: found {doors} doors, expected 1")
    replace_proc(script, STRUT_C_DOORS_PROC, new)
    return [f"  {what}: locked until after Stillman (proc {STRUT_C_DOORS_PROC:#x}, {len(proc)} -> {len(new)} bytes)"]


def stillman_from_strut_d(script: g.Gcx) -> list[str]:
    what = "Stillman from Strut D"
    proc = script.proc_bytes(STRUT_C_WALKED_IN_PROC)
    if rebuild_proc(proc, 0, lambda kind, payload: None) != proc:
        raise SystemExit(f"{what}: proc {STRUT_C_WALKED_IN_PROC:#x} doesn't round-trip")
    early = ENTRY + FROM_STRUT_D + g.EQ + STORY + STILLMAN_STORY + g.LT + g.AND
    normal = ENTRY + FROM_STRUT_D + NE + STORY + STILLMAN_STORY + GE + g.OR
    handgun = g.if_(g.expr(RAIDEN_EQUIPPED, g.value(1), NE, RAIDEN_EQUIPPED, g.value(3), NE, g.AND),
                    g.block(g.expr(RAIDEN_EQUIPPED, g.value(3), g.ASSIGN)))
    blocks = 0

    def branch(kind, payload):
        nonlocal blocks
        if kind != 8 or g.element(8, payload) == proc:      # the proc itself: keep going down
            return None
        blocks += 1
        if blocks > 1:
            return None
        # "normal" first: the scene changes the story, which the check reads.
        return g.block(g.if_(g.expr(normal), g.element(8, payload)),
                       g.if_(g.expr(early), g.block(g.call(CLEAR_ALERT_PROC), handgun,
                                                    g.call(STILLMAN_SCENE_PROC))))

    new = rebuild_proc(proc, 0, branch)
    if blocks != 1:
        raise SystemExit(f"{what}: proc {STRUT_C_WALKED_IN_PROC:#x} has {blocks} inner blocks, expected 1")
    replace_proc(script, STRUT_C_WALKED_IN_PROC, new)
    return [f"  {what}: his scene starts after the walk in, below story 0x3F "
            f"(proc {STRUT_C_WALKED_IN_PROC:#x}, {len(proc)} -> {len(new)} bytes)"]


# ---------------------------------------------------------------- Solidus: keep the HF Blade

# w61a proc 0x1D85B7 sets up the Solidus fight: it saves a few items, clears the whole
# inventory (.command(0x6FA5F5)), gives the HF Blade (now a no-op, see hf_blade_removal),
# draws it, then restores the saved items. So an AP blade was wiped there (test run,
# 2026-12-03). The clear becomes a call (same 10 bytes) to SOLIDUS_PROC, which notes
# whether you hold the blade in varbuf byte BLADE_NOTE, runs the same clear, and then, only
# if you had it, does what vanilla did: blade back in every array, equipped and drawn.
SOLIDUS_SETUP_PROC = 0x1D85B7
SOLIDUS_PROC = 0xA9FFFE
BLADE_NOTE = 0x2F7          # last byte of our flag range before the client's 0x2F8-0x2FF
CLEAR_INVENTORY = bytes.fromhex("69" "c92b08" "04" "06f5a56f" "00")    # .command(0x6FA5F5)


def keep_blade_at_solidus(script: g.Gcx, used_flags: set[int]) -> list[str]:
    if BLADE_NOTE in used_flags:
        raise SystemExit(f"varbuf {BLADE_NOTE:#x} is a location flag now; move BLADE_NOTE")
    if AP_SAVE_MARK in used_flags:
        raise SystemExit(f"varbuf {AP_SAVE_MARK:#x} is a location flag now; move AP_SAVE_MARK")
    offset = dict(script.table)[SOLIDUS_SETUP_PROC]
    proc = script.proc_bytes(SOLIDUS_SETUP_PROC)
    if proc.count(CLEAR_INVENTORY) != 1:
        raise SystemExit("w61a Solidus setup: expected one inventory clear")
    note = g.varbuf_byte(BLADE_NOTE)
    held = b"\x21\x80" + RAIDEN_WEAPONS.to_bytes(2, "big") + g.value(36) + g.value(HF_BLADE) + g.value(1) + g.EQ
    give_back = g.block(*[assign(array, 36, HF_BLADE, 1) for array in (0x2F4, RAIDEN_WEAPONS, 0x1A4, SNAKE_WEAPONS)],
                        BLADE_OUT_BIT, EQUIP_HF_BLADE)
    remember = g.block(g.expr(note, g.value(1), g.ASSIGN))
    for cond, body in ((held, remember), (note + g.value(1) + g.EQ, give_back)):
        if len(g.expr(cond)) + len(body) >= 0x80:
            raise SystemExit("w61a Solidus setup: .if too long for a 1-byte argument length")
    script.add_proc(SOLIDUS_PROC, g.block(
        g.expr(note, g.value(0), g.ASSIGN),
        g.if_(g.expr(held), remember),
        CLEAR_INVENTORY,
        g.if_(g.expr(note + g.value(1) + g.EQ), give_back),
        g.expr(note, g.value(0), g.ASSIGN),
    ))
    call = g.call(SOLIDUS_PROC, *[g.value(0)] * 5)                     # args are padding
    if len(call) != len(CLEAR_INVENTORY):
        raise SystemExit(f"w61a Solidus setup: call is {len(call)} bytes, clear is {len(CLEAR_INVENTORY)}")
    at = offset + proc.index(CLEAR_INVENTORY)
    script.procs[at:at + len(call)] = call
    return [f"  Solidus: inventory clear keeps an AP HF Blade (proc {SOLIDUS_PROC:#x}, note in varbuf {BLADE_NOTE:#x})"]


# ---------------------------------------------------------------- chapter shortcuts
#
# planning/FEATURE_IDEAS.md #7, "Start sequence". n_title's Plant start (proc 0xBDF1C:
# new-game setup, story = 0, .load("museum") 'r' r_plt1) reads the note byte
# SHORTCUT_NOTE *before* its setup, which clears it (T1, 2026-12-13): 0 -> the original
# proc; bit + 1 -> that shortcut's start (the same proc with the start story, the resume
# flag byte for Arsenal, and .load(<cutscene stage>) 'r' <area>); anything else -> the
# original (so an unknown note can't stall a new game). The plugin writes the note at the
# New Game start (menu.cpp) and copies the snapshot as the cutscene loads (shortcuts.cpp).
PLANT_START = 0xBDF1C
SHORTCUT_NOTE = 0x240
SHORTCUT_NORMAL_PROC = 0xA9FFF0            # + bit + 1 for each shortcut's start
SHORTCUT_RESUME = 0x7D                     # resume flag bits (d070p09 tests bit 3)
LOAD_COMMAND = 0x37C884                    # .load
STORY_VAR = bytes.fromhex("11000068")      # varbuf_0x68 (u16)


def load_command(stage: str, area: str) -> bytes:
    """.load("<stage>") .param('r') { "<area>" }, as n_title encodes it."""
    arg = b"\x07" + bytes([len(stage) + 1]) + stage.encode("ascii") + b"\0"
    r = g.element(5, b"r" + b"\x07" + bytes([len(area) + 1]) + area.encode("ascii") + b"\0")
    return g.element(6, LOAD_COMMAND.to_bytes(3, "little") + bytes([len(arg)]) + arg + r + b"\0")


def shortcut_start(proc: bytes, story: int, stage: str, area: str, resume: int | None) -> bytes:
    """The Plant start proc with a shortcut's start story (and resume flag) and its load."""
    story_zero = g.expr(STORY_VAR, g.value(0), g.ASSIGN)
    museum = load_command("museum", "r_plt1")
    if proc[0] != 0x8D or proc[-1] != 0 or proc.count(story_zero) != 1 or proc.count(museum) != 1:
        raise SystemExit("n_title Plant start (proc 0xBDF1C) isn't the expected shape")
    start = g.expr(STORY_VAR, g.value(story), g.ASSIGN)
    if resume is not None:
        start += g.expr(g.varbuf_byte(SHORTCUT_RESUME), g.value(resume), g.ASSIGN)
    body = proc[2:].replace(story_zero, start).replace(museum, load_command(stage, area))
    return g.element(8, body)


def add_shortcut_starts(script: g.Gcx) -> list[str]:
    table = json.loads(read_resource("shortcuts.json"))["shortcuts"]
    theater = script.proc_bytes(0x52DBC8)                 # Casting Theater: .load("d010p01") 'r' r_plt7
    if load_command("d010p01", "r_plt7") not in theater:
        raise SystemExit("n_title: .load encoding doesn't match the Casting Theater's")
    original = script.proc_bytes(PLANT_START)
    ids = {SHORTCUT_NORMAL_PROC + i for i in range(len(table) + 1)}
    if ids & script.ids():
        raise SystemExit("n_title: shortcut proc ids already in use")
    script.add_proc(SHORTCUT_NORMAL_PROC, original)
    note = g.varbuf_byte(SHORTCUT_NOTE)
    branches = [g.if_(g.expr(note, g.value(0), g.EQ), g.block(g.call(SHORTCUT_NORMAL_PROC)))]
    for s in sorted(table, key=lambda s: s["bit"]):
        proc_id = SHORTCUT_NORMAL_PROC + s["bit"] + 1
        script.add_proc(proc_id, shortcut_start(original, s["start_story"], s["stage"], s["area"], s["resume_flag"]))
        branches.append(g.if_(g.expr(note, g.value(s["bit"] + 1), g.EQ), g.block(g.call(proc_id))))
    branches.append(g.if_(g.expr(g.value(len(table)), note, g.LT), g.block(g.call(SHORTCUT_NORMAL_PROC))))
    branch = g.block(*branches)
    script.table = [(pid, len(script.procs) if pid == PLANT_START else off) for pid, off in script.table]
    script.procs += branch
    return [f"  Plant start reads the shortcut note (varbuf {SHORTCUT_NOTE:#x}) first: {len(table)} chapter "
            f"shortcut starts (procs {SHORTCUT_NORMAL_PROC + 1:#x}..), else the original (proc {SHORTCUT_NORMAL_PROC:#x})"]


# ---------------------------------------------------------------- patching


def patch_stage(raw: bytes, stage: str, rows: list[dict],
                reward_flags: dict[str, int] | None = None) -> tuple[bytes, list[str]]:
    raw, notes = apply_extra(raw, stage)
    if stage == "n_title":
        raw, max_notes = apply_razor_max(raw)
        notes += max_notes
    raw, procs, reward_notes = apply_rewards(raw, stage, reward_flags or load_reward_flags())
    notes += reward_notes
    raw, inline_procs, inline_notes = apply_inline(raw, stage)
    notes += inline_notes
    script = g.Gcx(raw)
    script.main = bytearray(script.main)
    for proc_id, body in procs + inline_procs:
        script.add_proc(proc_id, body)
    for name, (event_stage, proc_id) in EVENT_FLAGS.items():
        if event_stage == stage:
            flag = (reward_flags or load_reward_flags())[name]
            size = set_flag_in_proc(script, proc_id, flag)
            notes.append(f"  {name} -> flag {flag:#05x} at the start of proc {proc_id:#x} ({size} bytes)")
    if stage == "w25d":
        notes += gate_kl_scene(script)
    if stage == "w16a":
        notes += lock_strut_c_pantry(script)
    if stage == "w16b":
        notes += stillman_from_strut_d(script)
    if stage == "w24a":
        notes += skip_core_1f_call(script)
    if stage == "w24b":
        notes += b1_early_visit(script)
    if stage == "w25a":
        notes += bridge_early_visit(script, {r["flag"] for rows_ in load_rows().values() for r in rows_}
                                    | set((reward_flags or load_reward_flags()).values()))
    if stage == "n_title":
        notes += add_shortcut_starts(script)
    if stage == "w61a":
        notes += keep_blade_at_solidus(script, {r["flag"] for rows_ in load_rows().values() for r in rows_}
                                       | set((reward_flags or load_reward_flags()).values()))
    empty_needed = False
    moved: dict[str, list] = {}                 # REASSIGN_CALLS: spawn -> calls taken from another row

    for r in rows:
        key = (stage, r["spawn"])
        hits, ends = [], []
        for region in (script.procs, script.main):
            for at, _, end in call_sites(region, r["spawn_id"]):
                hits.append((region, at))
                ends.append(end)
        if not hits:
            raise SystemExit(f"{stage} {r['spawn']}: no spawn call for {r['spawn_id']:#x}")
        for n, to in REASSIGN_CALLS.get(key, {}).items():
            if n >= len(hits):
                raise SystemExit(f"{stage} {r['spawn']}: no call {n} to reassign to {to}")
            moved.setdefault(to, []).append(hits[n])
        if key in REASSIGN_CALLS:
            keep_calls = [n for n in range(len(hits)) if n not in REASSIGN_CALLS[key]]
            hits, ends = [hits[n] for n in keep_calls], [ends[n] for n in keep_calls]
        resupply = []
        if r["spawn"] in FIGHT_DROPS.get(stage, ()):
            # The drop is the first call; it must be followed by its "item out" flag write.
            (region, _), end = hits[0], ends[0]
            if not is_flag_set(bytes(region[end:end + 8])):
                raise SystemExit(f"{stage} {r['spawn']}: no resupply flag write after the drop")
            region[end + 5] = 0xC1                                    # `= 1` -> `= 0`
            resupply, hits = hits[1:], hits[:1]
        awards = {int.from_bytes(region[at:at + 3], "little") for region, at in hits}
        if len(awards) != 1:
            raise SystemExit(f"{stage} {r['spawn']}: calls go to several procs {sorted(map(hex, awards))}")
        award = awards.pop()
        if g.ITEM_ACTOR.to_bytes(3, "little") not in script.proc_bytes(award):
            raise SystemExit(f"{stage} {r['spawn']}: proc {award:#x} is not an item award proc")
        taken = moved.pop(r["spawn"], [])        # REASSIGN_CALLS: another row's calls for this spot
        hits += taken

        if key in SUPPRESS:
            target = EMPTY_PROC
            empty_needed = True
            notes.append(f"  {r['spawn']:<28} suppressed ({r['vanilla_item']})")
        else:
            target = MARKER_BASE | r["flag"]
            if target not in script.ids():                    # an ALIAS reuses its partner's marker
                look = look_of(script.proc_bytes(award))
                script.add_proc(target, g.marker_proc(r["flag"], *look, item=RAZOR, on_pickup=RAZOR_RESET))
            extra = f", same location as {r['alias'][1]}" if r.get("alias") else ""
            if r.get("variant_of"):
                extra += f", variant of {r['variant_of']}"
            # A grant must not hide the marker: "holds no item N" -> "flag not collected".
            # Skipped for spots that aren't on Normal (they never spawn there anyway).
            for condition in r["conditions"] if key not in NOT_ON_NORMAL else []:
                for label, old in ownership_checks(condition):
                    new = g.varbuf_byte(r["flag"]) + g.value(0) + g.EQ
                    if len(old) != len(new):
                        raise SystemExit(f"{stage} {r['spawn']}: condition lengths differ")
                    # Prefer the condition standing alone (`.if(holds no item)`); else the one
                    # compound condition that contains it.
                    for needle in (g.element(3, old + g.END), old):
                        found = [(region, at) for region in (script.procs, script.main)
                                 for at in _find_all(region, needle)]
                        if found:
                            break
                    if needle != old:
                        found = [(region, at + 1) for region, at in found]   # skip the element header
                    if len(found) > 1:
                        # Several: the one guarding this spawn is the nearest one before its call.
                        before = [(hit_at - at, region, at) for region, at in found
                                  for hit_region, hit_at in hits if hit_region is region and at < hit_at]
                        found = [min(before, key=lambda b: b[0])[1:]] if before else found
                    if len(found) != 1:
                        raise SystemExit(f"{stage} {r['spawn']}: expected one '{label}', found {len(found)}")
                    region, at = found[0]
                    region[at:at + len(old)] = new
                    extra += f", dropped '{label}'"
            if r["spawn"] in FIGHT_DROPS.get(stage, ()):
                extra += f", fight drop ({len(resupply)} resupply call(s) left vanilla)"
            if taken:
                extra += f", {len(taken)} call(s) reassigned from another spot's spawn id"
            notes.append(f"  {r['spawn']:<28} flag {r['flag']:#05x}  {len(hits)} call(s){extra}")

        for region, at in hits:
            region[at:at + 3] = target.to_bytes(3, "little")

    if moved:
        raise SystemExit(f"{stage}: reassigned calls with no target row: {sorted(moved)}")
    for spawn_id in SUPPRESS_CALLS.get(stage, []):
        calls = [(region, at) for region in (script.procs, script.main)
                 for at, _, _ in call_sites(region, spawn_id)]
        if not calls:
            raise SystemExit(f"{stage}: no call to suppress for {spawn_id:#x}")
        for region, at in calls:
            region[at:at + 3] = EMPTY_PROC.to_bytes(3, "little")
        empty_needed = True
        notes.append(f"  suppressed {spawn_id:#x}: {len(calls)} call(s)")

    if empty_needed:
        script.add_proc(EMPTY_PROC, g.block())
    script.main = bytes(script.main)
    return script.build(), notes


def _find_all(data: bytes, needle: bytes) -> list[int]:
    found, at = [], data.find(needle)
    while at >= 0:
        found.append(at)
        at = data.find(needle, at + 1)
    return found


def call_sites(data: bytes, spawn_id: int) -> list[tuple[int, int, int]]:
    """Calls whose first argument is spawn_id: (offset of the proc id, proc id, end of the call)."""
    sites = []
    for at in range(len(data) - 4):
        head = data[at]
        if head == 0x7D:
            body, size = at + 2, data[at + 1]
        elif 0x71 <= head <= 0x7C:
            body, size = at + 1, head & 0x0F
        else:
            continue
        if body + 4 > len(data):
            continue
        try:
            first, _ = read_value(data, body + 3)
        except (ValueError, struct.error, IndexError):
            continue
        if first == spawn_id:
            sites.append((body, int.from_bytes(data[body:body + 3], "little"), body + size))
    return sites


def load_rows() -> dict[str, list[dict]]:
    """World spawns by stage, both chapters. A spawn id catalogued twice in a stage is
    one pickup: the first row is kept. An ALIAS row takes its partner's flag."""
    rows = json.loads(read_resource("spawn_fields.json"))
    flags = {(r["stage"], r["spawn"]): r["flag"] for r in rows if r["stage"]}
    by_stage: dict[str, list[dict]] = {}
    seen = set()
    for r in rows:
        if not r["stage"] or (r["stage"], r["spawn_id"]) in seen:
            continue
        seen.add((r["stage"], r["spawn_id"]))
        alias = ALIAS.get((r["stage"], r["spawn"]))
        if alias:
            r = {**r, "flag": flags[alias], "alias": alias}
        by_stage.setdefault(r["stage"], []).append(r)
    return by_stage


def load_reward_flags() -> dict[str, int]:
    """Flag byte of every scripted reward (non-spawn rows of spawn_fields.json)."""
    rows = json.loads(read_resource("spawn_fields.json"))
    flags = {r["ap_name"]: r["flag"] for r in rows if r["stage"] is None}
    missing = [name for name in [*REWARDS, *EVENT_FLAGS, *(n for v in ALSO_FLAGS.values() for n in v)]
               if name not in flags]
    if missing:
        raise SystemExit(f"rewards with no row in {FIELDS_JSON}: {missing}")
    return flags


def write_plugin_scripts(install: str, built: dict[str, bytes], originals: dict[str, bytes]) -> str:
    """Patched scripts for the ASI plugin, plus index.txt: each original script's CRC (how
    the plugin recognises it as it loads), the patched copy's CRC (so the plugin can tell
    the game files are still patched on disk) and the stage."""
    folder = os.path.join(install, PLUGIN_GCX_DIR)
    os.makedirs(folder, exist_ok=True)
    for name in os.listdir(folder):              # drop stages that are no longer patched
        if name.endswith(".gcx"):
            os.remove(os.path.join(folder, name))
    lines = ["# MGS2 Archipelago: stage scripts the ASI plugin swaps in (written by ap_patch.py --plugin).",
             STAMP_PREFIX + patch_stamp(),
             "# original-crc32 patched-crc32 stage"]
    for stage, data in sorted(built.items()):
        with open(os.path.join(folder, f"{stage}.gcx"), "wb") as f:
            f.write(data)
        lines.append(f"{g.script_crc(originals[stage]):08x} {g.script_crc(data):08x} {stage}")
    with open(os.path.join(folder, "index.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return f"Wrote {len(built)} patched stage scripts for the plugin to {folder} (game files untouched)."


def install_looks(install: str, stages) -> str:
    """Add the pickup looks (looks.py) to every area with pickups. Returns a note for the
    player. Never stops the patch: without them the pickups keep their vanilla looks."""
    if not looks.loader_present(os.path.join(install, MGSHDFIX_ASI)):
        looks.remove(install)
        return ("This MGSHDFix is too old to show what each pickup holds, so pickups keep their normal looks: "
                "update MGSHDFix and type /patch again to get them.")
    try:
        count = looks.install(install, stages, lambda name: read_resource(f"{looks.ART_DIR}/{name}"))
    except (looks.LooksError, OSError, ValueError, KeyError, IndexError, struct.error) as e:
        try:
            looks.remove(install)
        except OSError:
            pass
        return f"Couldn't add the pickup looks ({e}); pickups keep their normal looks."
    return f"Added the pickup looks to {count} areas."


def run(mode: str, install: str, write_manifest: bool = True, out=print) -> str:
    """mode: "apply" (patched scripts for the ASI plugin, which swaps them in as each stage
    loads; game files are left original, and any the old on-disk /patch rewrote are put
    back), "restore" (remove them and put back any old on-disk patch) or "dry-run".
    "plugin" is the same as "apply". Returns a one-line summary; `out` gets the
    per-stage notes. write_manifest: regenerate ap_manifest.json (checkouts only; an
    installed .apworld ships it). Raises SystemExit/OSError on a problem."""
    if not os.path.isfile(os.path.join(install, GAME_EXE)):
        raise SystemExit(f"{install} doesn't contain {GAME_EXE}")
    # MGSHDFix is a hard requirement: its ASI loader is what loads our plugin, so patched
    # scripts without it would do nothing (owner, 2026-12-06). /unpatch and dry runs still work.
    if mode in ("apply", "plugin") and not mgshdfix_installed(install):
        raise SystemExit("MGSHDFix isn't installed in the MGS2 folder. Archipelago needs it (it loads the "
                         "Archipelago plugin): install MGSHDFix first (see the setup guide), start the game "
                         "once, then type /patch again.")
    by_stage = load_rows()
    reward_flags = load_reward_flags()
    for stage in (list(EXTRA) + [s for sites, _ in REWARDS.values() for s in sites]
                  + [s for s, _ in EVENT_FLAGS.values()]
                  + list(SUPPRESS_CALLS) + list(INLINE_SPAWNS)):
        by_stage.setdefault(stage, [])

    if mode == "restore":
        restored = restore_disk(install, by_stage, out)
        folder = os.path.join(install, PLUGIN_GCX_DIR)
        removed = os.path.isdir(folder)
        if removed:
            shutil.rmtree(folder)
        looks.remove(install)
        return ("Removed the plugin's patched scripts" if removed else "No plugin scripts to remove") + \
            (f"; restored {restored} stage files patched the old way." if restored else ".") + \
            " MGS2 now plays unpatched."
    if mode != "dry-run":
        restore_disk(install, by_stage, out)     # leftovers from the old on-disk /patch

    manifest = []
    built = {}
    originals = {}
    for stage in sorted(by_stage):
        path = stage_path(install, stage)
        source = path + ".orig" if os.path.exists(path + ".orig") else path
        with open(source, "rb") as f:
            originals[stage] = f.read()
        patched, notes = patch_stage(originals[stage], stage, by_stage[stage], reward_flags)
        built[stage] = patched
        out(f"{stage}:\n" + "\n".join(notes))
        for r in by_stage[stage]:
            if (stage, r["spawn"]) in SUPPRESS or r.get("alias") or r.get("variant_of"):
                continue                     # no location of its own
            manifest.append({
                "location": r["ap_name"] or f"{stage} {r['spawn']}",
                "stage": stage,
                "spawn": r["spawn"],
                "vanilla_item": r["vanilla_item"],
                "flag": r["flag"],
                "normal": (stage, r["spawn"]) not in NOT_ON_NORMAL,
                "note": NOT_ON_NORMAL.get((stage, r["spawn"]), ""),
                "razor": True,
                # Where the pickup can appear ([x, height, y] per spawn call); the client
                # names the Razor after the nearest uncollected spot. Variant and alias
                # stages calling the same pickup are added below.
                "positions": {stage: r.get("positions", [])},
            })
        for spot in INLINE_SPAWNS.get(stage, []):
            manifest.append({"location": spot.get("ap_name") or f"{stage} {spot['spawn']}",
                             "stage": stage, "spawn": spot["spawn"],
                             "vanilla_item": spot["vanilla_item"], "flag": spot["flag"], "normal": True,
                             "note": "", "razor": True, "inline": True,
                             "positions": {stage: spot["positions"]}})
    # The same pickup called from a sibling stage file (variant) or an ALIAS stage shares
    # the location's flag; record its positions there too, keyed by that stage.
    by_flag = {m["flag"]: m for m in manifest if m.get("razor")}
    for stage, rows in by_stage.items():
        for r in rows:
            if (r.get("alias") or r.get("variant_of")) and r["flag"] in by_flag:
                by_flag[r["flag"]]["positions"].setdefault(stage, []).extend(
                    p for p in r.get("positions", []) if p not in by_flag[r["flag"]]["positions"].get(stage, []))
    for name in [*REWARDS, *EVENT_FLAGS, *(n for v in ALSO_FLAGS.values() for n in v)]:
        manifest.append({"location": name, "stage": REWARD_STAGE[name], "spawn": None,
                         "vanilla_item": None, "flag": reward_flags[name], "normal": True, "note": "",
                         "razor": False, "positions": {}})

    flags = [m["flag"] for m in manifest]
    if len(flags) != len(set(flags)):
        raise SystemExit("two locations share a flag")
    normal = sum(m["normal"] for m in manifest)
    if write_manifest:
        with open(MANIFEST, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1)
        out(f"\n{len(manifest)} markers ({normal} appear on Normal); manifest -> {MANIFEST}")

    for stage, data in built.items():
        g.Gcx(data)          # re-parse as a sanity check before anything is written
    if mode == "dry-run":
        return f"Dry run: {len(built)} stage files built, nothing written to the game."
    summary = write_plugin_scripts(install, built, originals)
    summary += " " + install_plugin(install)
    summary += " " + install_looks(install, {s for s, rows in load_rows().items() if rows} | set(INLINE_SPAWNS))
    try:
        note = enable_ending_skip(install)
    except (OSError, UnicodeDecodeError) as e:      # not worth failing the patch over
        note = f"Couldn't turn on MGSHDFix's ending skip ({e}); the Plant credits can't be skipped."
    return f"{summary} {note}"     # the client shows only the summary to the player


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--restore", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--plugin", action="store_true",
                      help="write patched scripts for the ASI plugin instead of patching the game files")
    parser.add_argument("--install", default=None, help="MGS2 folder (default: found through Steam)")
    args = parser.parse_args()
    install = args.install or find_install() or DEFAULT_INSTALL
    mode_name = ("apply" if args.apply else "restore" if args.restore
                 else "plugin" if args.plugin else "dry-run")
    print(run(mode_name, install))


if __name__ == "__main__":
    main()
