from collections.abc import Mapping
from typing import Any

# Imports of base Archipelago modules must be absolute.
from worlds.AutoWorld import World

from .Config import Config, Items

# Imports of your world's files must be relative.
from . import items, locations, regions, rules, web_world
from . import options as mgs2_options  # rename due to a name conflict with World.options

class MGS2World(World):
    """
    Metal Gear Solid 2: Sons of Liberty is a 2001 action-adventure stealth game developed and published 
    by Konami for the PlayStation 2. Directed, produced, designed, and written by Hideo Kojima, it is the 
    fourth mainline game in the Metal Gear series and the sequel to Metal Gear Solid (1998).
    """

    game = Config.GAME

    web = web_world.MGS2WebWorld()

    options_dataclass = mgs2_options.MGS2Options
    options: mgs2_options.MGS2Options

    location_name_to_id = locations.LOCATION_NAME_TO_ID
    item_name_to_id = items.ITEM_NAME_TO_ID

    origin_region_name = "Menu"

    @property
    def has_tanker(self) -> bool:
        return self.options.chapters.value != mgs2_options.Chapters.option_plant

    @property
    def has_plant(self) -> bool:
        return self.options.chapters.value != mgs2_options.Chapters.option_tanker

    def generate_early(self) -> None:
        # One Progressive Card is always placed among the locations reachable before
        # collecting anything (the 33 Tanker start checks and 37 Plant opening checks),
        # so the game opens with a real choice instead of one long walk to a card door.
        # Fill locks it there (Fill.distribute_early_items); the other 4 stay random.
        # Tanker-only seeds have no cards in the pool, so they're skipped.
        if self.has_plant:
            self.multiworld.local_early_items[self.player][Items.CARD] = 1

    def create_regions(self) -> None:
        regions.create_and_connect_regions(self)
        locations.create_all_locations(self)

    def set_rules(self) -> None:
        rules.set_all_rules(self)

    def create_items(self) -> None:
        items.create_all_items(self)

    def create_item(self, name: str) -> items.MGS2Item:
        return items.create_item_with_correct_classification(self, name)

    def get_filler_item_name(self) -> str:
        return items.get_random_filler_item_name(self)

    def fill_slot_data(self) -> Mapping[str, Any]:
        local_items = {
            str(location.address): location.item.code
            for location in self.multiworld.get_locations(self.player)
            if location.address is not None and location.item and location.item.player == self.player
        }
        # Spots holding another player's item -> that player's slot, so the client can name
        # the pickup after them (AP ITEM: <PLAYER>).
        remote_items = {
            str(location.address): location.item.player
            for location in self.multiworld.get_locations(self.player)
            if location.address is not None and location.item and location.item.player != self.player
        }
        return {
            "apworld_version": Config.APWORLD_VERSION,
            "chapters": self.options.chapters.current_key,
            "local_items": local_items,
            "remote_items": remote_items,
            "death_link": bool(self.options.death_link.value),
            "chapter_shortcuts": bool(self.options.chapter_shortcuts.value),
        }
