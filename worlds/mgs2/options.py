from dataclasses import dataclass

from Options import DeathLink, PerGameCommonOptions

@dataclass
class MGS2Options(PerGameCommonOptions):
    death_link: DeathLink
