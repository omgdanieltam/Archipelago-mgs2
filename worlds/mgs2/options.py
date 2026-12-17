from dataclasses import dataclass

from Options import DeathLink, DefaultOnToggle, PerGameCommonOptions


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
    death_link: DeathLink
    chapter_shortcuts: ChapterShortcuts
