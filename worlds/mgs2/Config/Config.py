GAME = "Metal Gear Solid 2: Sons of Liberty"
GAME_NAME = "Metal Gear Solid 2: Sons of Liberty"
BASE_ID = 0x4D475332 # MGS2 in ASCII

# Keep equal to world_version in archipelago.json. The client accepts seeds from the same minor
# version (a 0.2.3 client plays 0.2.0 seeds), so: bump the minor (0.x.0) whenever locations,
# items, IDs, logic, options, the flag table or slot_data change; bump only the patch (0.x.y)
# for client/plugin-only changes.
APWORLD_VERSION = "0.2.0"
