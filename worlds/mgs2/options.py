from dataclasses import dataclass

from Options import Choice, DeathLink, DefaultOnToggle, PerGameCommonOptions


class Chapters(Choice):
    """Which chapters are in the seed. To win, finish every chapter in it.
    Tanker: only the Tanker (short, 51 locations). Plant: only the Plant. Both: the Tanker
    and the Plant, in any order. A chapter that isn't in the seed has no locations or items."""
    display_name = "Chapters"
    option_tanker = 0
    option_plant = 1
    option_both = 2
    default = 2


class ChapterShortcuts(DefaultOnToggle):
    """(Experimental) Unlockable Plant shortcuts on the New Game story screen. Once you've
    played a major story event in this seed (Stillman's bomb briefing, Fatman, the Harrier,
    Vamp) or reached Arsenal Gear, a new Plant game can start there instead of at the
    beginning: handy for going back to spots you missed. A sequence break past an event
    doesn't unlock it. It doesn't change logic or the item pool, and your items are given
    back as usual. Needs the client connected."""
    display_name = "Chapter Shortcuts"


@dataclass
class MGS2Options(PerGameCommonOptions):
    chapters: Chapters
    death_link: DeathLink
    chapter_shortcuts: ChapterShortcuts
