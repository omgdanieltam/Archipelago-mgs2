
import re


CONFIG = {
  "GAME": "Metal Gear Solid 2: Sons of Liberty",
  "APWORLD_VERSION": "0.0.1",
  "MANIFEST_FILE": "manifest.json",
  "POLL_SECONDS": 0.25, # Time to wait between polling the game for updates
  "STABLE_SECONDS": 2.0, # Time to wait for the game to stabilize after an action
}


GAME = {
  "AP_ITEM": "Unknown Item", # In game as Razor, use this as a placeholder for Archipelago items
  "AP_ITEM_MAX": 999, # Maximum amount for Unknown Item
  "NOT_HELD": 0xFFFF, # Value representing an item that is not held
  "GRANTS": { # Items granted by the game, mapping item names to their type, in-game name, and quantity
    "M9": ("weapon", "M9", 16),
    "USP": ("weapon", "USP", 16),
    "Grenade": ("weapon", "Grenade", 3),
    "Stun Grenade": ("weapon", "Stun Grenade", 3),
    "M9 Ammo": ("ammo", "M9", 16),
    "USP Ammo": ("ammo", "USP", 16),
    "Camera": ("unique", "Camera", 1),
    "Cigarettes": ("unique", "Cigarettes", 1),
    "A.P. Sensor": ("unique", "A.P. Sensor", 1),
    "Thermal Goggles": ("unique", "Thermal Goggles", 1),
    "USP Suppressor": ("unique", "U.S.P. Suppressor", 1),
    "Box": ("unique", "Box 1", 1),
    "Wet Box": ("unique", "Wet Box", 1),
    "Ration": ("stack", "Ration", 2),
    "Bandage": ("stack", "Bandage", 5),
    "Cold Medicine": ("stack", "Cold Medicine", 1),
    "Pentazemin": ("stack", "Pentazemin", 5),
  },
  "START_ITEMS": ["Tanker Start - M9", "Tanker Start - Camera", "Tanker Start - Cigs", "Tanker Start - AP Sensor"]
}

STAGE = {
  "TANKER": re.compile(r"^w0\d[a-z]$"),
  "TANKER_VICTORY": 46, # Cutscene ID for tanker victory
}