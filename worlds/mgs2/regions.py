from __future__ import annotations

from typing import TYPE_CHECKING

from BaseClasses import Region

from .Config import Regions

if TYPE_CHECKING:
    from .world import MGS2World


def create_and_connect_regions(world: MGS2World) -> None:
    create_all_regions(world)
    connect_regions(world)


def create_all_regions(world: MGS2World) -> None:
    regions = [Region("Menu", world.player, world.multiworld)]

    # Only the chapters in this seed
    if world.has_tanker:
        regions.append(Region(Regions.TANKER, world.player, world.multiworld))

    if world.has_plant:
        regions.append(Region(Regions.PLANT, world.player, world.multiworld))

    # Add to multiworld.regions
    world.multiworld.regions += regions


def connect_regions(world: MGS2World) -> None:
    menu = world.get_region("Menu")

    if world.has_tanker:
        menu.connect(world.get_region(Regions.TANKER), "Menu to Tanker")

    if world.has_plant:
        menu.connect(world.get_region(Regions.PLANT), "Menu to Plant")
