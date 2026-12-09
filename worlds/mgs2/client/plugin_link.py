"""Client -> ASI plugin link: named shared memory "Local\\MGS2Archipelago", 65536 bytes.

The plugin (asi/src/link.cpp in the dev repo) shows the client's version and connection
on screen, and item messages in the top-left. Whichever side starts first creates the
block; the other opens it. Layout (little-endian; keep in sync with link.cpp):

    0   char[8]  magic "MGS2APL\\0"
    8   u32      layout version (4)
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

Windows only; without the plugin the block just sits unread. Never raises.
"""
import mmap
import struct

NAME = "Local\\MGS2Archipelago"
SIZE = 65536
MAGIC = b"MGS2APL\0"
LAYOUT = 4

NOT_CONNECTED, CONNECTED, SEED_MISMATCH, OTHER_SEED_SAVE, VANILLA_SAVE = 0, 1, 2, 3, 4

_HEARTBEAT, _CONNECTED, _SEQUENCE = 12, 16, 20
_CLIENT_VERSION, _SLOT, _PLUGIN_VERSION, _SEED_VERSION = 24, 56, 120, 152
_MESSAGE_COUNT, _MESSAGES, MESSAGE_SLOTS, MESSAGE_SIZE = 256, 512, 16, 256
_NAMES_GENERATION, _NAMES_COUNT, _NAMES, NAME_ENTRY, MAX_NAMES = 8192, 8196, 8200, 48, 500
_CAPABILITIES, CAP_GRANTS, CAP_SOUND = 184, 1, 2
_MODE, MODE_VANILLA, MODE_ARCHIPELAGO = 212, 1, 2
_SEED_FINGERPRINT = 216
_CHECKED, MAX_CHECKED = 40960, 1024
_SOUND_REQUEST, _SOUND_ID, _SOUND_CLASSES = 192, 196, 208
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
               fingerprint: int = 0) -> None:
        """Called on every client poll. The heartbeat tells the plugin the client is running."""
        def fill(mm):
            self.heartbeat = (self.heartbeat + 1) & 0xFFFFFFFF
            struct.pack_into("<II", mm, _HEARTBEAT, self.heartbeat, state)
            struct.pack_into("<I", mm, _SEED_FINGERPRINT, fingerprint & 0xFFFFFFFF if state != NOT_CONNECTED else 0)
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

    def play_sound(self, sound_id: int = 0) -> None:
        """Ask the plugin to play a game sound effect: sound_id, or 0 for its item sound."""
        def fill(mm):
            struct.pack_into("<I", mm, _SOUND_ID, sound_id & 0x7FF)
            request = struct.unpack_from("<I", mm, _SOUND_REQUEST)[0]
            struct.pack_into("<I", mm, _SOUND_REQUEST, (request + 1) & 0xFFFFFFFF)   # last
        self._write(fill)

    def plugin_version(self) -> str | None:
        """The plugin's version, if it has opened the block (None otherwise)."""
        if not self._open():
            return None
        raw = bytes(self.mm[_PLUGIN_VERSION:_PLUGIN_VERSION + 32]).split(b"\0", 1)[0]
        return raw.decode("utf-8", "replace") or None
