"""Client -> ASI plugin link: named shared memory "Local\\MGS2Archipelago", 65536 bytes.

The plugin (asi/src/link.cpp in the dev repo) shows the client's version and connection
on screen, and item messages in the top-left. Whichever side starts first creates the
block; the other opens it. Layout (little-endian; keep in sync with link.cpp):

    0   char[8]  magic "MGS2APL\\0"
    8   u32      layout version (6)
    12  u32      client heartbeat, bumped on every update
    16  u32      connection state: 0 not connected, 1 connected, 2 connected but the
                 seed's apworld version doesn't match (the client won't touch the game),
                 3 connected but the loaded save is from another seed, 4 connected but the
                 loaded save is a normal MGS2 one (no Archipelago save mark); the client
                 leaves those saves alone
    20  u32      sequence: odd while the client is writing, even when done
    24  char[32] client (apworld) version, NUL-terminated UTF-8
    56  char[64] slot name, NUL-terminated UTF-8 (empty when not connected)
    120 char[32] plugin version (written by the plugin)
    152 char[32] the seed's apworld version, when state is 2
    184 u32      plugin capabilities (written by the plugin): bit 0 = applies grant batches
    188 u32      plugin frame heartbeat (written by the plugin every game frame)
    192 u32      sound request counter: bumped once per sound to play (plugin: sound.cpp)
    196 u32      sound id for that request (0 = the plugin's item sound, from its INI)
    216 u32      the connected seed's fingerprint (0 when not connected), so the plugin
                 can tell another seed's save from this one's
    212 u32      plugin mode (written by the plugin): 0 starting up / no plugin, 1 normal MGS2
                 (not patched), 2 Archipelago. The client only changes the game in mode 2.
    208 u32      item classes that play the item sound (plugin's [sound] classes), as an
                 item-flag mask: 1 progression, 3 progression + useful, 0 = every item
    220 u32      chapter shortcuts unlocked for the connected seed: bit n = shortcut n
                 (shortcuts.json); 0 when not connected or the seed has them off
    224 u32      the seed fingerprint that mask belongs to (0 with it)
    228 u32      shortcut armed (written by the plugin at the New Game confirm): bit + 1,
                 0 none. The plugin clears it once applied, and when the title loads
    232 u32      shortcut selected (written by the plugin while its menu row shows one):
                 bit + 1, 0 none. The client keeps the snapshot block on that shortcut
    236 u32      feed message groups (written by the plugin from its [feed] INI section,
                 with capability bit 2 = CAP_FEED): FEED_* bits. Without CAP_FEED the client
                 uses FEED_DEFAULT
    240 u32      chapters in the connected seed: CHAPTER_BITS (the New Game story mask's bits),
                 0 when not connected. The plugin's New Game offers only these
    256 u32      messages written so far (message n is in slot n % 16)
    512 16 x char[256]  message slots: NUL-terminated UTF-8 with colour markers, a
                 \\x01 byte followed by one of COLOURS' codes, switching colour for the
                 text after it
    8192 u32     pickup names: generation, bumped on every change
    8196 u32     pickup names: count (up to MAX_NAMES)
    8200 entries of NAME_ENTRY bytes: u16 location flag (the marker's varbuf byte), then
                 the name the pickup shows, NUL-terminated ASCII. Empty while not linked
                 (the plugin then leaves pickups on the game's own Razor name).
    32768 grant batch: u32 id, u32 status (0 none, 1 submitted, 2 applied, 3 rejected),
                 u32 op count, u32 reject info, char[8] stage, then at +32 up to MAX_OPS
                 ops of 16 bytes: u8 base (BASE_*), u8 size (1/2/4), u8 check, u8 pad,
                 u32 offset, u32 value, u32 expected. The plugin applies the whole batch
                 at one point in the game's frame, or none of it if a checked value
                 changed or the area isn't `stage` (asi/src/grants.cpp).
    40960 checked spots: u32 generation, u32 seed fingerprint, u32 count, then entries of
                 4 bytes (u16 location flag, u8 chapter, u8 pad). The plugin marks them
                 collected as each area's script loads, so their markers don't spawn.
    49152 shortcut snapshot (client): u32 generation, u32 seed fingerprint, u32 shortcut
                 bit + 1 (0 empty), u32 original script CRC of its cutscene stage, then the
                 varbuf image (0x1C00 bytes) and its mask (0x380 bytes: bit i of byte i // 8
                 = copy varbuf byte i). The plugin copies it into varbuf as that script
                 loads, before any of it runs (asi/src/shortcuts.cpp).
    57344 pickup looks: u32 generation, u32 count (up to MAX_LOOKS), then entries of 16
                 bytes: u32 location flag, then the u32 hashes of the box, shadow and label
                 models of the item it holds (looks.py). Empty while not linked; a pickup
                 with no entry keeps its vanilla look (asi/src/pickups.cpp).

Windows only; without the plugin the block just sits unread. Never raises.
"""
import mmap
import struct

NAME = "Local\\MGS2Archipelago"
SIZE = 65536
MAGIC = b"MGS2APL\0"
LAYOUT = 6

NOT_CONNECTED, CONNECTED, SEED_MISMATCH, OTHER_SEED_SAVE, VANILLA_SAVE = 0, 1, 2, 3, 4

_HEARTBEAT, _CONNECTED, _SEQUENCE = 12, 16, 20
_CLIENT_VERSION, _SLOT, _PLUGIN_VERSION, _SEED_VERSION = 24, 56, 120, 152
_MESSAGE_COUNT, _MESSAGES, MESSAGE_SLOTS, MESSAGE_SIZE = 256, 512, 16, 256
_NAMES_GENERATION, _NAMES_COUNT, _NAMES, NAME_ENTRY, MAX_NAMES = 8192, 8196, 8200, 48, 500
_LOOKS, LOOK_ENTRY, MAX_LOOKS = 57344, 16, 500
_CAPABILITIES, CAP_GRANTS, CAP_SOUND, CAP_FEED = 184, 1, 2, 4
# Feed message groups (the plugin's [feed] INI section, at _FEED_GROUPS with CAP_FEED set).
_FEED_GROUPS = 236
(FEED_HINTS_FOR_YOU, FEED_HINTS_IN_YOUR_WORLD, FEED_GOALS, FEED_RELEASE_COLLECT, FEED_COUNTDOWN, FEED_SERVER,
 FEED_JOINS, FEED_CHAT) = (1 << i for i in range(8))
FEED_DEFAULT = 0x3F     # all but joins and chat (an older plugin has no [feed])
_MODE, MODE_VANILLA, MODE_ARCHIPELAGO = 212, 1, 2
_SEED_FINGERPRINT = 216
_SEED_CHAPTERS = 240
CHAPTER_BITS = {"tanker": 0x02, "plant": 0x04, "both": 0x06}     # by slot_data "chapters"
_CHECKED, MAX_CHECKED = 40960, 1024
_SOUND_REQUEST, _SOUND_ID, _SOUND_CLASSES = 192, 196, 208
_SHORTCUTS, _SHORTCUTS_SEED, _SHORTCUT_ARMED, _SHORTCUT_SELECTED = 220, 224, 228, 232
_SNAPSHOT, SNAPSHOT_IMAGE, SNAPSHOT_MASK = 49152, 0x1C00, 0x380
_BATCH, _BATCH_OPS, OP_SIZE, MAX_OPS = 32768, 32768 + 32, 16, 64
BASE_VARBUF, BASE_PLAYER, BASE_INVENTORY = 0, 1, 2
SUBMITTED, APPLIED, REJECTED = 1, 2, 3

# Colour codes for message markup (the plugin has the matching RGB, in Archipelago's
# usual colours).
COLOURS = {
    "text": "0",         # white
    "me": "1",           # this player: magenta
    "player": "2",       # another player: gold
    "progression": "3",  # plum
    "useful": "4",       # slate blue
    "filler": "5",       # cyan
    "trap": "6",         # salmon
    "location": "7",     # spring green
}


def colour(name: str) -> str:
    """Marker that switches the following text to COLOURS[name]."""
    return "\x01" + COLOURS[name]


def item_colour(flags: int) -> str:
    """Colour name for a NetworkItem's flags (progression 0b001, useful 0b010, trap 0b100)."""
    if flags & 0b001:
        return "progression"
    if flags & 0b100:
        return "trap"
    if flags & 0b010:
        return "useful"
    return "filler"


def _fixed(text: str, size: int) -> bytes:
    """UTF-8, cut to fit with a NUL at the end (never mid-character)."""
    data = text.encode("utf-8")[:size - 1]
    data = data.decode("utf-8", "ignore").encode("utf-8")
    return data.ljust(size, b"\0")


class PluginLink:
    def __init__(self):
        self.mm: mmap.mmap | None = None
        self.heartbeat = 0
        self.failed = False

    def _open(self) -> bool:
        if self.mm is None and not self.failed:
            try:
                self.mm = mmap.mmap(-1, SIZE, tagname=NAME)
                self.mm[0:8] = MAGIC
                struct.pack_into("<I", self.mm, 8, LAYOUT)
            except (OSError, ValueError, TypeError):   # TypeError: tagname is Windows-only
                # OSError also when an older plugin or client made a smaller block.
                self.mm, self.failed = None, True
        return self.mm is not None

    def _write(self, fill) -> None:
        """Runs fill(mm) inside the sequence guard, so the plugin never reads half of it."""
        if not self._open():
            return
        try:
            mm = self.mm
            seq = struct.unpack_from("<I", mm, _SEQUENCE)[0] | 1
            struct.pack_into("<I", mm, _SEQUENCE, seq & 0xFFFFFFFF)            # writing (odd)
            fill(mm)
            struct.pack_into("<I", mm, _SEQUENCE, (seq + 1) & 0xFFFFFFFF)      # done (even)
        except (OSError, ValueError, struct.error):
            pass

    def update(self, client_version: str, state: int, slot: str, seed_version: str = "",
               fingerprint: int = 0, chapters: int = 0) -> None:
        """Called on every client poll. The heartbeat tells the plugin the client is running."""
        def fill(mm):
            self.heartbeat = (self.heartbeat + 1) & 0xFFFFFFFF
            struct.pack_into("<II", mm, _HEARTBEAT, self.heartbeat, state)
            struct.pack_into("<I", mm, _SEED_FINGERPRINT, fingerprint & 0xFFFFFFFF if state != NOT_CONNECTED else 0)
            struct.pack_into("<I", mm, _SEED_CHAPTERS, chapters if state != NOT_CONNECTED else 0)
            mm[_CLIENT_VERSION:_CLIENT_VERSION + 32] = _fixed(client_version, 32)
            mm[_SLOT:_SLOT + 64] = _fixed(slot if state != NOT_CONNECTED else "", 64)
            mm[_SEED_VERSION:_SEED_VERSION + 32] = _fixed(seed_version if state == SEED_MISMATCH else "", 32)
        self._write(fill)

    def push_message(self, text: str) -> None:
        """Queue one on-screen message (with colour() markers)."""
        def fill(mm):
            count = struct.unpack_from("<I", mm, _MESSAGE_COUNT)[0]
            at = _MESSAGES + (count % MESSAGE_SLOTS) * MESSAGE_SIZE
            mm[at:at + MESSAGE_SIZE] = _fixed(text, MESSAGE_SIZE)
            struct.pack_into("<I", mm, _MESSAGE_COUNT, (count + 1) & 0xFFFFFFFF)
        self._write(fill)

    def write_names(self, names: dict[int, str]) -> None:
        """Pickup names by location flag, for the plugin to give each marker its own name as
        it spawns. An empty dict clears them."""
        entries = sorted(names.items())[:MAX_NAMES]

        def fill(mm):
            for i, (flag, name) in enumerate(entries):
                at = _NAMES + i * NAME_ENTRY
                struct.pack_into("<H", mm, at, flag & 0xFFFF)
                mm[at + 2:at + NAME_ENTRY] = name.encode("ascii", "replace")[:NAME_ENTRY - 3].ljust(NAME_ENTRY - 2, b"\0")
            generation = struct.unpack_from("<I", mm, _NAMES_GENERATION)[0]
            struct.pack_into("<II", mm, _NAMES_GENERATION, (generation + 1) & 0xFFFFFFFF, len(entries))
        self._write(fill)

    def write_looks(self, looks: dict[int, tuple[int, int, int]]) -> None:
        """Model hashes (box, shadow, label) by location flag, for the plugin to give each
        marker the look of its item as it spawns. An empty dict clears them."""
        entries = sorted(looks.items())[:MAX_LOOKS]

        def fill(mm):
            for i, (flag, hashes) in enumerate(entries):
                struct.pack_into("<4I", mm, _LOOKS + 8 + i * LOOK_ENTRY, flag & 0xFFFF, *hashes)
            generation = struct.unpack_from("<I", mm, _LOOKS)[0]
            struct.pack_into("<II", mm, _LOOKS, (generation + 1) & 0xFFFFFFFF, len(entries))
        self._write(fill)

    def plugin_mode(self) -> int:
        """0 (no plugin, or still starting), MODE_VANILLA or MODE_ARCHIPELAGO."""
        if not self._open():
            return 0
        try:
            return struct.unpack_from("<I", self.mm, _MODE)[0]
        except (ValueError, struct.error):
            return 0

    def write_checked(self, fingerprint: int, spots: list[tuple[int, int]]) -> None:
        """Spots this seed has already checked, as (location flag, chapter); empty clears."""
        entries = sorted(spots)[:MAX_CHECKED]

        def fill(mm):
            for i, (flag, chapter) in enumerate(entries):
                struct.pack_into("<HBx", mm, _CHECKED + 12 + i * 4, flag & 0xFFFF, chapter & 0xFF)
            generation = struct.unpack_from("<I", mm, _CHECKED)[0]
            struct.pack_into("<III", mm, _CHECKED, (generation + 1) & 0xFFFFFFFF, fingerprint & 0xFFFFFFFF,
                             len(entries))
        self._write(fill)

    def grants_capable(self) -> bool:
        """The running plugin applies grant batches (it sets this at startup)."""
        if not self._open():
            return False
        try:
            return bool(struct.unpack_from("<I", self.mm, _CAPABILITIES)[0] & CAP_GRANTS)
        except (ValueError, struct.error):
            return False

    def submit(self, ops: list[tuple[int, int, int, int, int | None]], stage: str) -> int | None:
        """Queue one batch: ops are (base, offset, size, value, expected or None). Returns its
        id, or None if a batch is still pending (never two at once) or it doesn't fit."""
        if not self._open() or len(ops) > MAX_OPS:
            return None
        mm = self.mm
        if struct.unpack_from("<I", mm, _BATCH + 4)[0] == SUBMITTED:
            return None
        batch_id = (struct.unpack_from("<I", mm, _BATCH)[0] + 1) & 0xFFFFFFFF or 1
        for i, (base, offset, size, value, expected) in enumerate(ops):
            struct.pack_into("<BBBxIII", mm, _BATCH_OPS + i * OP_SIZE, base, size,
                             0 if expected is None else 1, offset, value & 0xFFFFFFFF,
                             0 if expected is None else expected & 0xFFFFFFFF)
        struct.pack_into("<III", mm, _BATCH + 8, len(ops), 0, 0)
        mm[_BATCH + 12:_BATCH + 16] = bytes(4)
        mm[_BATCH + 16:_BATCH + 24] = stage.encode("ascii", "replace")[:8].ljust(8, b"\0")
        struct.pack_into("<I", mm, _BATCH, batch_id)
        struct.pack_into("<I", mm, _BATCH + 4, SUBMITTED)          # last: the plugin may take it now
        return batch_id

    def batch_status(self, batch_id: int) -> str:
        """"pending", "applied" or "rejected" (also when the batch is gone: a new game
        session drops a stale one, so it was never applied)."""
        if not self._open():
            return "rejected"
        current, status = struct.unpack_from("<II", self.mm, _BATCH)
        if current != batch_id:
            return "rejected"
        return {SUBMITTED: "pending", APPLIED: "applied"}.get(status, "rejected")

    def item_sound_classes(self) -> int | None:
        """The item-flag mask of received items that play the item sound (0 = every item),
        or None when the running plugin doesn't play sounds."""
        if not self._open():
            return None
        try:
            if not struct.unpack_from("<I", self.mm, _CAPABILITIES)[0] & CAP_SOUND:
                return None
            return struct.unpack_from("<I", self.mm, _SOUND_CLASSES)[0]
        except (ValueError, struct.error):
            return None

    def feed_groups(self) -> int:
        """Which server-message groups go to the feed (FEED_* bits): the plugin's [feed]
        settings, or FEED_DEFAULT when the running plugin doesn't publish them."""
        if not self._open():
            return FEED_DEFAULT
        try:
            if not struct.unpack_from("<I", self.mm, _CAPABILITIES)[0] & CAP_FEED:
                return FEED_DEFAULT
            return struct.unpack_from("<I", self.mm, _FEED_GROUPS)[0]
        except (ValueError, struct.error):
            return FEED_DEFAULT

    def play_sound(self, sound_id: int = 0) -> None:
        """Ask the plugin to play a game sound effect: sound_id, or 0 for its item sound."""
        def fill(mm):
            struct.pack_into("<I", mm, _SOUND_ID, sound_id & 0x7FF)
            request = struct.unpack_from("<I", mm, _SOUND_REQUEST)[0]
            struct.pack_into("<I", mm, _SOUND_REQUEST, (request + 1) & 0xFFFFFFFF)   # last
        self._write(fill)

    def write_shortcuts(self, mask: int, fingerprint: int) -> None:
        """The unlocked chapter shortcuts for the connected seed (0, 0 clears them)."""
        def fill(mm):
            struct.pack_into("<II", mm, _SHORTCUTS, mask & 0xFFFFFFFF, fingerprint & 0xFFFFFFFF if mask else 0)
        self._write(fill)

    def shortcut_selected(self) -> int | None:
        """The shortcut bit the plugin's menu row shows, or None."""
        if not self._open():
            return None
        try:
            value = struct.unpack_from("<I", self.mm, _SHORTCUT_SELECTED)[0]
        except (ValueError, struct.error):
            return None
        return value - 1 if value else None

    def write_snapshot(self, fingerprint: int, bit: int, script_crc: int, image: bytes, mask: bytes) -> None:
        """Put one shortcut's snapshot where the plugin copies it from (see the layout)."""
        if len(image) != SNAPSHOT_IMAGE or len(mask) != SNAPSHOT_MASK:
            raise ValueError("snapshot image/mask size")

        def fill(mm):
            at = _SNAPSHOT + 16
            mm[at:at + SNAPSHOT_IMAGE] = image
            mm[at + SNAPSHOT_IMAGE:at + SNAPSHOT_IMAGE + SNAPSHOT_MASK] = mask
            generation = struct.unpack_from("<I", mm, _SNAPSHOT)[0]
            struct.pack_into("<IIII", mm, _SNAPSHOT, (generation + 1) & 0xFFFFFFFF, fingerprint & 0xFFFFFFFF,
                             bit + 1, script_crc & 0xFFFFFFFF)
        self._write(fill)

    def plugin_version(self) -> str | None:
        """The plugin's version, if it has opened the block (None otherwise)."""
        if not self._open():
            return None
        raw = bytes(self.mm[_PLUGIN_VERSION:_PLUGIN_VERSION + 32]).split(b"\0", 1)[0]
        return raw.decode("utf-8", "replace") or None
