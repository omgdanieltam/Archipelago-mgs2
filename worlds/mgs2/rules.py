from __future__ import annotations

from typing import TYPE_CHECKING

from rule_builder.rules import Has, HasAll, HasAny

from .Config import Events, Items, Locations

if TYPE_CHECKING:
    from .world import MGS2World


def set_all_rules(world: MGS2World) -> None:
    set_all_entrance_rules(world)
    set_all_location_rules(world)
    set_completion_condition(world)


def set_all_entrance_rules(world: MGS2World) -> None:
    return



def set_all_location_rules(world: MGS2World) -> None:
    if world.has_tanker:
        set_tanker_location_rules(world)

    if world.has_plant:
        set_plant_location_rules(world)


def set_tanker_location_rules(world: MGS2World) -> None:
    after_olga = Has(Events.OLGA_DEFEATED)
    deck_2 = Has(Events.ACCESS_DECK_2)

    # Get locations
    post_olga_locations = [
        name for name, _ in Locations.tanker_post_olga.items()
    ]

    deck_2_locations = [
        name for name, _ in Locations.tanker_deck_2.items() 
    ]

    tanker_holds_locations = [
        name for name, _ in Locations.tanker_holds.items()
    ]

    # Set rules
    for name in post_olga_locations:
        world.set_rule(world.get_location(name), after_olga)

    for name in deck_2_locations:
        world.set_rule(world.get_location(name), deck_2)

    for name in tanker_holds_locations:
        world.set_rule(world.get_location(name), deck_2)


def set_plant_location_rules(world: MGS2World) -> None:
    card_1 = Has(Events.HAS_CARD_1)
    card_2 = Has(Events.HAS_CARD_2)
    card_3 = Has(Events.HAS_CARD_3)
    card_4 = Has(Events.HAS_CARD_4)

    dg_camera = Has(Events.HAS_CARD_1) & HasAny(Items.BOX5, Events.HAS_CARD_5)
    bomb_defusal = HasAll(Events.HAS_CARD_1, Events.BOMB_DEFUSAL)
    fortune = HasAll(Events.FIGHT_FORTUNE)
    fatman = HasAll(Events.FIGHT_FATMAN)
    ames = HasAll(Events.ACCESS_AMES)
    shell_1_core_lowers = HasAll(Events.HAS_CARD_2, Events.ACCESS_SHELL_1_LOWERS)
    shell_2 = HasAll(Events.ACCESS_SHELL_2)
    post_harrier_fire = HasAll(Events.ACCESS_SHELL_2, Items.COOLANT)
    president = HasAll(Events.ACCESS_PRESIDENT)
    vamp_and_emma = HasAll(Events.VAMP_AND_EMMA)
    emma_vents = HasAll(Events.VAMP_AND_EMMA, Items.NIKITA)
    after_kl_scene = HasAll(Events.VAMP_AND_EMMA, Items.COOLANT, Events.HAS_CARD_5)
    arsenal_gear = HasAll(Events.ACCESS_ARSENAL_GEAR)
    solidus = HasAll(Events.FIGHT_SOLIDUS)

    # One-off locations
    world.set_rule(world.get_location("Strut E Parcel Room - Level 5 door room"), dg_camera)
    world.set_rule(world.get_location("Strut C Dining Hall - Pantry room"), bomb_defusal)
    world.set_rule(world.get_location("Shell 1-2 Connecting Bridge - Start of fight drop"), Has(Events.ACCESS_HARRIER))
    world.set_rule(world.get_location("Shell 1-2 Connecting Bridge - Harrier Defeated (Reward)"), Has(Events.FIGHT_HARRIER))
    world.set_rule(world.get_location("Shell 1-2 Connecting Bridge - Behind fire"), post_harrier_fire)
    world.set_rule(world.get_location("Shell 1-2 Connecting Bridge - Broken stairs"), post_harrier_fire)
    world.set_rule(world.get_location("KL Connecting Bridge with Emma - KL Card Scene"), after_kl_scene)
    world.set_rule(world.get_location("Shell 2 Core with Emma - Vents 1"), emma_vents)
    world.set_rule(world.get_location("Shell 2 Core with Emma - Vents 2"), emma_vents)
    world.set_rule(world.get_location("Sewage Treatment - Right side"), after_kl_scene)
    world.set_rule(world.get_location("Strut L Sniping - Vamp Defeated (Reward)"), after_kl_scene)

    # Get locations
    shell_1_card_1_locations = [
        name for name, _ in Locations.plant_card_1.items()
    ]

    fortune_locations = [
        name for name, _ in Locations.plant_fortune.items()
    ]

    fatman_locations = [
        name for name, _ in Locations.plant_fatman.items()
    ]

    ames_locations = [
        name for name, _ in Locations.plant_ames.items()
    ]

    shell_1_card_2_locations = [
        name for name, _ in Locations.plant_card_2.items()
    ]

    shell_1_core_lowers_locations = [
        name for name, _ in Locations.plant_shell_1_core_lowers.items()
    ]

    shell_2_locations = [
        name for name, _ in Locations.plant_shell_2.items()
    ]

    shell_1_card_3_locations = [
        name for name, _ in Locations.plant_card_3.items()
    ]

    president_locations = [
        name for name, _ in Locations.plant_president.items()
    ]

    vamp_and_emma_locations = [
        name for name, _ in Locations.plant_vamp_and_emma.items()
    ]

    arsenal_gear_locations = [
        name for name, _ in Locations.plant_arsenal_gear.items()
    ]

    # Set rules
    for name in shell_1_core_lowers_locations:
        world.set_rule(world.get_location(name), shell_1_core_lowers)

    for name in fortune_locations:
        world.set_rule(world.get_location(name), fortune)

    for name in fatman_locations:
        world.set_rule(world.get_location(name), fatman)
    
    for name in ames_locations:
        world.set_rule(world.get_location(name), ames)

    for name in shell_1_card_1_locations:
        world.set_rule(world.get_location(name), card_1)

    for name in shell_1_card_2_locations:
        world.set_rule(world.get_location(name), card_2)

    for name in shell_1_card_3_locations:
        world.set_rule(world.get_location(name), card_3)

    for name in shell_2_locations:
        world.set_rule(world.get_location(name), shell_2)

    for name in president_locations:
        world.set_rule(world.get_location(name), president)

    for name in vamp_and_emma_locations:
        world.set_rule(world.get_location(name), vamp_and_emma)

    for name in arsenal_gear_locations:
        world.set_rule(world.get_location(name), arsenal_gear)


def set_completion_condition(world: MGS2World) -> None:
    # Win by finishing every chapter in the seed
    goals: list[str] = []

    if world.has_tanker:
        world.set_rule(world.get_location("Tanker Complete"), Has(Events.TANKER_COMPLETE))
        goals.append(Events.TANKER_COMPLETE)

    if world.has_plant:
        world.set_rule(world.get_location("Plant Complete"), Has(Events.PLANT_COMPLETE))
        goals.append(Events.PLANT_COMPLETE)

    world.set_completion_rule(HasAll(*goals))
