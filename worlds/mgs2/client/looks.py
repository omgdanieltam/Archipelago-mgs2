"""What an Archipelago pickup looks like: the item it really holds (planning/FEATURE_IDEAS.md #4).

A pickup's look is three models: a box, its shadow and a label. An area only loads the
models its own lists name, so /patch adds a copy of every box, shadow and label we use to
every area with pickups. No game file is edited:

  - the copies are built from the player's own game files into plugins/MGS2Archipelago/assets
    (`build`); only our own artwork (look_art/, drawn by tools/build_look_art.py) is shipped;
  - each area's folder gets manifest_archipelago.txt and bp_assets_archipelago.txt, which
    MGSHDFix appends to the game's own lists (`install`, undone by `remove`).

Every copy is named AP_*, and all their textures are in one texture pack, so the same look
works the same way in every area whatever the area loads itself.

Game formats, as far as this module needs them (offsets in bytes):
  .kms   the engine's model. 0x10 texture pack key, 0x1C / 0x48 bounds (6 floats), 0x44
         number of meshes, 0x70 offset of the meshes; a mesh is 0x60 bytes: +4 vertex count,
         +8 texture hash (0 = none), +0x20 offset of its vertices (4 int16 each).
  .cmdl  the same model for the renderer. 0x20 size of the positions, which start at 0x9C
         (4 floats each); the bounds are 6 big-endian floats further on.
  .tri   a texture pack. 0x10 number of textures, 0x18 / 0x1C offsets of its two data blocks,
         0x20 the textures, 0xC0 bytes each: +0x10 texture hash.
  .ctxr  a texture. 8 width, 10 height (big-endian u16), 0x26 number of mip levels, 0x80 the
         levels: big-endian u32 size, BGRA pixels, padded to 32 bytes. Alpha 0x80 = opaque.
The engine looks a texture up by (pack key, texture hash): a model must name a pack the area
has loaded, or it's drawn plain white.
"""
from __future__ import annotations

import os
import re
import shutil
import struct
from collections.abc import Callable, Iterable

ASSET_DIR = os.path.join("plugins", "MGS2Archipelago", "assets")     # relative to the install
STAGE_DIR = os.path.join("eu", "stage")
LIST_NAME = "archipelago"                    # manifest_<>.txt / bp_assets_<>.txt
ART_DIR = "look_art"
PACK = "ap_tex"
PACK_TEMPLATE = "assets/tri/us/medicine_ibox.tri"
DONOR_STAGE = "w00a"                         # an area that loads every vanilla look
# In MGSHDFix.asi since it can append extra lists (its PR #251, June 2026).
MGSHDFIX_LOADER = b"bp_assets.txt Union"


def strcode(name: str) -> int:
    """The engine's 24-bit hash of a model, texture or pack name."""
    h = 0
    for ch in name.encode():
        h = ((((h << 5) | (h >> 19)) & 0xFFFFFF) + ch) & 0xFFFFFF
    return h


# ---------------------------------------------------------------- our own models

# Recoloured (and resized) copies of vanilla boxes: name -> (model, scale, RGB, brightness).
RECOLOURED = {
    "card_box": ("box_ibox", 1.0, (0.50, 0.70, 1.0), 1.25),
    "disc_box": ("a_p_sensor_ibox", 1.0, (1.0, 1.0, 1.0), 1.5),
    "phone_box": ("digital_camera_ibox", 1.25, (1.0, 1.0, 1.0), 1.9),
}
RESIZED = {
    "phone_box_sh": ("digital_camera_sh", 1.25),
    "small_box": ("box2_ibox", 0.6),
    "small_box_sh": ("box2_ibox_sh", 0.6),
}
# Flat plates showing our artwork: name -> (model copied, height, (x0, x1, z0, z1)).
# The text on the rifle case is where the vanilla weapon names are, at their size.
_SMALL_BOX = ("dogtag_label", 190.0, (-160.0, 160.0, -4.0, 76.0))
PLATES = {
    "logo": ("dogtag_label", 310.0, (-220.0, 220.0, -220.0, 220.0)),
    "logo_sh": ("dogtag_ibox_sh", 0.0, (-220.0, 220.0, -220.0, 220.0)),
    "hfblade_label": ("dogtag_label", 142.0, (-211.0, 325.0, -78.5, 55.5)),
    "bdu_label": _SMALL_BOX,
    "binoculars_label": _SMALL_BOX,
    "card_label": ("dogtag_label", 137.0, (-124.0, 96.0, -14.0, 96.0)),
    "disc_label": ("dogtag_label", 159.0, (-95.0, 155.0, 41.0, 103.5)),
    "phone_label": ("dogtag_label", 78.0, (-94.0, 194.0, -18.0, 54.0)),
}

# ---------------------------------------------------------------- which item looks like what

# Vanilla boxes and the shadow that goes with each.
SHADOWS = {
    "ration_ibox": "ration_ibox_sh",
    "medicine_ibox": "medicine_ibox_sh",
    "handgun_ibox": "handgun_ibox_sh",
    "handgun_amo_ibox": "handgun_amo_ibox_sh",
    "rifle_ibox": "rifle_ibox_sh",
    "rifle_amo_ibox": "rifle_amo_ibox_sh",
    "launcher_ibox": "launcher_ibox_sh",
    "launcher_amo_ibox": "launcher_amo_ibox_sh",
    "grenade_ibox": "grenade_ibox_sh",
    "goggle_ibox": "goggle_ibox_sh",
    "detector_ibox": "detector_ibox_sh",
    "box_ibox": "box_ibox_sh",
    "box2_ibox": "box2_ibox_sh",
    "spray_ibox": "spray_ibox_sh",
    "magazine_ibox": "magazine_sh",
    "cigarette_ibox": "cigarette_sh",
    "digital_camera_ibox": "digital_camera_sh",
    "a_p_sensor_ibox": "medicine_ibox_sh",
    "card_box": "box_ibox_sh",
    "disc_box": "medicine_ibox_sh",
    "phone_box": "phone_box_sh",
    "small_box": "small_box_sh",
    "logo": "logo_sh",
}
# Item (its name without the chapter) -> (box, label). The vanilla pickups' own looks, plus
# labelled boxes of ours for the six items the game has no pickup for.
ITEM_LOOKS = {
    "M9": ("handgun_ibox", "m92_label"),
    "USP": ("handgun_ibox", "usp_label"),
    "SOCOM": ("handgun_ibox", "scm_label"),
    "PSG1": ("rifle_ibox", "psg_label"),
    "PSG1-T": ("rifle_ibox", "psg_t_label"),
    "M4": ("rifle_ibox", "m4_label"),
    "AKS-74u": ("rifle_ibox", "ak_label"),
    "Stinger": ("launcher_ibox", "stg_label"),
    "RGB6": ("launcher_ibox", "rgb_label"),
    "Nikita": ("launcher_ibox", "nkt_label"),
    "Claymore": ("grenade_ibox", "clm_label"),
    "C4": ("grenade_ibox", "cfr_label"),
    "Grenade": ("grenade_ibox", "gre_label"),
    "Stun Grenade": ("grenade_ibox", "sgr_label"),
    "Chaff Grenade": ("grenade_ibox", "cgr_label"),
    "HF Blade": ("rifle_ibox", "hfblade_label"),
    "M9 Ammo": ("handgun_amo_ibox", "m92_amo_label"),
    "USP Ammo": ("handgun_amo_ibox", "usp_amo_label"),
    "SOCOM Ammo": ("handgun_amo_ibox", "scm_amo_label"),
    "PSG1 Ammo": ("rifle_amo_ibox", "psg_amo_label"),
    "PSG1-T Ammo": ("rifle_amo_ibox", "psg_t_amo_label"),
    "M4 Ammo": ("rifle_amo_ibox", "m4_amo_label"),
    "AKS-74u Ammo": ("rifle_amo_ibox", "aks_amo_label"),
    "Stinger Ammo": ("launcher_amo_ibox", "stg_amo_label"),
    "RGB6 Ammo": ("launcher_amo_ibox", "rgb_amo_label"),
    "Nikita Ammo": ("launcher_amo_ibox", "nkt_amo_label"),
    "Camera": ("digital_camera_ibox", "digital_camera_label"),
    "Digital Camera": ("digital_camera_ibox", "digital_camera_label"),
    "Cigarettes": ("cigarette_ibox", "cigarette_label"),
    "A.P. Sensor": ("a_p_sensor_ibox", "a_p_sensor_ibox_label"),
    "Thermal Goggles": ("goggle_ibox", "tgl_label"),
    "NVG": ("goggle_ibox", "ngl_label"),
    "USP Suppressor": ("handgun_ibox", "usp_sp_label"),
    "SOCOM Suppressor": ("handgun_ibox", "scm_sp_label"),
    "AKS-74u Suppressor": ("rifle_ibox", "ak_sp_label"),
    **{box: ("box2_ibox", "cbx_label")
       for box in ("Box", "Wet Box", "Box 1", "Box 2", "Box 3", "Box 4", "Box 5")},
    "Coolant": ("spray_ibox", "cls_label"),
    "Sensor A": ("detector_ibox", "bsn_a_label"),
    "Sensor B": ("detector_ibox", "bsn_b_label"),
    "Mine Detector": ("detector_ibox", "mnd_label"),
    "Body Armor": ("box2_ibox", "bam_label"),
    "Book": ("magazine_ibox", "magazine_label"),
    "D. Mic": ("box_ibox", "dmp_label"),
    "BDU": ("small_box", "bdu_label"),
    "Binoculars": ("small_box", "binoculars_label"),
    "Progressive Card": ("card_box", "card_label"),
    "M.O. DISC": ("disc_box", "disc_label"),
    "Phone": ("phone_box", "phone_label"),
    "Ration": ("ration_ibox", "rtn_label"),
    "Bandage": ("medicine_ibox", "sbs_label"),
    "Cold Medicine": ("medicine_ibox", "cold_medicine_label"),
    "Pentazemin": ("medicine_ibox", "dzp2_label"),
}
REMOTE_LOOK = ("logo", "logo")               # another player's item: the logo, no box
# Labels whose hash the game's scripts use but whose file has another name.
LABEL_HASHES = {"psg_t_amo_label": 0x1DFE6E}


def look_of_item(item: str | None) -> tuple[str, str, str] | None:
    """(box, shadow, label) model names for one of our items ("M9 (Tanker)"), or for another
    player's (None). None if the item has no look: the pickup keeps its vanilla one."""
    look = REMOTE_LOOK if item is None else ITEM_LOOKS.get(re.sub(r" \((Tanker|Plant)\)$", "", item))
    return None if look is None else (look[0], SHADOWS[look[0]], look[1])


def copy_name(model: str) -> str:
    return f"AP_{model}"


def look_hashes(item: str | None) -> tuple[int, int, int] | None:
    """The same as the hashes of our copies, as the plugin and the scripts want them."""
    look = look_of_item(item)
    return None if look is None else tuple(strcode(copy_name(model)) for model in look)


# ---------------------------------------------------------------- building the copies


class LooksError(Exception):
    """The player's game files aren't as expected; the patch works without the looks."""


def _scaled(kms: bytes, cmdl: bytes, scale: float) -> tuple[bytes, bytes]:
    k, c = bytearray(kms), bytearray(cmdl)
    if struct.unpack_from("<I", k, 0x44)[0] != 1:
        raise LooksError("only one-mesh models can be resized")
    mesh, = struct.unpack_from("<I", k, 0x70)
    count, = struct.unpack_from("<I", k, mesh + 4)
    first, = struct.unpack_from("<I", k, mesh + 0x20)
    for at in range(first, first + 8 * count, 8):
        struct.pack_into("<3h", k, at, *(round(v * scale) for v in struct.unpack_from("<3h", k, at)))
    for at in (0x1C, 0x48):
        struct.pack_into("<6f", k, at, *(v * scale for v in struct.unpack_from("<6f", k, at)))
    spots = range(0x9C, 0x9C + struct.unpack_from("<I", c, 0x20)[0], 16)
    points = [struct.unpack_from("<3f", c, at) for at in spots]
    bounds = [pick(axis) for pick in (min, max) for axis in zip(*points)]
    at = c.find(struct.pack(">6f", *bounds))
    if at < 0:
        raise LooksError("a .cmdl's bounds aren't where expected")
    struct.pack_into(">6f", c, at, *(v * scale for v in bounds))
    for at, point in zip(spots, points):
        struct.pack_into("<3f", c, at, *(v * scale for v in point))
    return bytes(k), bytes(c)


def _plate(kms: bytes, cmdl: bytes, y: float, rect: tuple[float, float, float, float]) -> tuple[bytes, bytes]:
    """A four-cornered flat model moved to `rect` at height y; each corner keeps its side."""
    k, c = bytearray(kms), bytearray(cmdl)
    x0, x1, z0, z1 = rect
    mesh, = struct.unpack_from("<I", k, 0x70)
    if struct.unpack_from("<I", k, mesh + 4)[0] != 4 or struct.unpack_from("<I", c, 0x20)[0] != 64:
        raise LooksError("a plate template isn't a flat square")
    first, = struct.unpack_from("<I", k, mesh + 0x20)
    old = [struct.unpack_from("<3f", c, 0x9C + 16 * n) for n in range(4)]
    at_bounds = c.find(struct.pack(">6f", *(pick(axis) for pick in (min, max) for axis in zip(*old))))
    if at_bounds < 0:
        raise LooksError("a plate's bounds aren't where expected")
    for n in range(4):
        x, _, z = struct.unpack_from("<3h", k, first + 8 * n)
        struct.pack_into("<3h", k, first + 8 * n, int(x1 if x > 0 else x0), int(y), int(z1 if z > 0 else z0))
        x, _, z = old[n]
        struct.pack_into("<3f", c, 0x9C + 16 * n, x1 if x > 0 else x0, y, z1 if z > 0 else z0)
    for at in (0x1C, 0x48):
        struct.pack_into("<6f", k, at, x0, y, z0, x1, y, z1)
    struct.pack_into(">6f", c, at_bounds, x0, y, z0, x1, y, z1)
    return bytes(k), bytes(c)


def _mesh_textures(kms: bytes) -> list[tuple[int, int]]:
    """(offset of the texture hash, hash) of each mesh that has a texture."""
    count, = struct.unpack_from("<I", kms, 0x44)
    first, = struct.unpack_from("<I", kms, 0x70)
    found = [(first + 0x60 * n + 8, struct.unpack_from("<I", kms, first + 0x60 * n + 8)[0]) for n in range(count)]
    return [(at, texture) for at, texture in found if texture]


def recoloured(source: bytes, rgb: tuple[float, float, float], gain: float) -> bytes:
    """A .ctxr with every mip level turned into its brightness times one colour."""
    out = bytearray(source)
    red, green, blue = ([min(255, int(v * part * gain)) for v in range(256)] for part in rgb)
    at = 0x80
    for _ in range(source[0x26]):
        size, = struct.unpack_from(">I", source, at)
        pixels = source[at + 4:at + 4 + size]
        light = [(b * 29 + g * 150 + r * 77) >> 8 for b, g, r in zip(pixels[0::4], pixels[1::4], pixels[2::4])]
        for channel, table in enumerate((blue, green, red)):
            out[at + 4 + channel:at + 4 + size:4] = bytes(table[v] for v in light)
        at = (at + 4 + size + 31) // 32 * 32
    return bytes(out)


def make_pack(template: bytes, textures: Iterable[int]) -> bytes:
    """A .tri naming `textures`: copies of the template's first entry. The pixels in it are
    never shown, because the area's list gives every texture an HD file."""
    entries = b""
    for texture in textures:
        entry = bytearray(template[0x20:0x20 + 0xC0])
        struct.pack_into("<I", entry, 0x10, texture)
        entries += entry
    first, second = struct.unpack_from("<II", template, 0x18)
    head = bytearray(template[:0x20] + entries)
    head += bytes(-len(head) % 0x200)
    struct.pack_into("<I", head, 0x10, len(entries) // 0xC0)
    struct.pack_into("<II", head, 0x18, len(head), len(head) + second - first)
    return bytes(head) + template[first:]


class _Game:
    """The donor area's models and textures, found through its lists."""

    def __init__(self, install: str):
        self.install = install
        self.models = {"kms": {}, "cmdl": {}}                        # hash -> file, as listed
        self.textures: dict[tuple[int, int], str] = {}               # (pack, texture) -> HD file
        self.packs: list[tuple[int, bool, set[int]]] = []            # key, shared, its textures
        for line in self._list("manifest.txt"):
            file, _, cache = line.split(",")[:3]     # some have a 4th: 50HZ / 60HZ
            key = int(cache.rsplit("/", 1)[1].split(".")[0], 16)
            if cache.endswith(".kms"):
                self.models["kms"].setdefault(key, file)
            elif cache.endswith(".tri"):
                data = self.read(file)
                count, flags = struct.unpack_from("<II", data, 0x10)
                names = {struct.unpack_from("<I", data, 0x30 + 0xC0 * n)[0] for n in range(count)}
                self.packs.append((key, bool(flags & 2), names))
        for line in self._list("bp_assets.txt"):
            file, _, cache = line.split(",")[:3]     # some have a 4th: 50HZ / 60HZ
            parts = cache.split("/")
            if cache.endswith(".cmdl"):
                self.models["cmdl"].setdefault(int(parts[-1].split(".")[0], 16), file)
            elif cache.endswith(".ctxr"):
                self.textures.setdefault((int(parts[-2], 16), int(parts[-1].split(".")[0], 16)), file)

    def _list(self, name: str) -> list[str]:
        with open(os.path.join(self.install, STAGE_DIR, DONOR_STAGE, name), encoding="ascii") as f:
            return f.read().split()

    def read(self, listed: str) -> bytes:
        """A listed file. Renderer files are in a _win folder the lists leave out."""
        folder, name = listed.rsplit("/", 1)
        if name.endswith((".cmdl", ".ctxr")):
            folder += "/_win"
        with open(os.path.join(self.install, *folder.split("/"), name), "rb") as f:
            return f.read()

    def model(self, name: str) -> tuple[bytes, bytes]:
        key = LABEL_HASHES.get(name, strcode(name))
        try:
            return self.read(self.models["kms"][key]), self.read(self.models["cmdl"][key])
        except KeyError:
            raise LooksError(f"{DONOR_STAGE} doesn't list {name}") from None

    def texture(self, kms: bytes, texture: int) -> str:
        """The HD file the engine would use for a model's texture."""
        key, = struct.unpack_from("<I", kms, 0x10)
        for pack, shared, names in sorted(self.packs, key=lambda p: p[0] != key):
            if texture in names and (pack == key or shared):
                file = self.textures.get((pack, texture))
                if file:
                    return file
        raise LooksError(f"no HD file for texture {texture:06x}")


def build(install: str, read_art: Callable[[str], bytes]) -> tuple[dict[str, bytes], list[str], dict[int, str]]:
    """(our files by name, the models in them, HD file listed for each texture hash)."""
    game = _Game(install)
    files: dict[str, bytes] = {}
    textures: dict[int, str] = {}
    ours = ASSET_DIR.replace(os.sep, "/")
    looks = [look_of_item(item) for item in [None, *ITEM_LOOKS]]
    models = sorted({model for look in looks for model in look})
    for model in models:
        if model in PLATES:
            source, y, rect = PLATES[model]
            kms, cmdl = _plate(*game.model(source), y, rect)
            spots = _mesh_textures(kms)
            art = copy_name(model) + "_tx"
            files[f"{art}.bmp.ctxr"] = read_art(f"{model}.ctxr")
            new = {spots[0][1]: (strcode(art), f"{ours}/{art}.bmp.ctxr")}
        elif model in RECOLOURED:
            source, scale, rgb, gain = RECOLOURED[model]
            kms, cmdl = game.model(source)
            spots, new = _mesh_textures(kms), {}
            for _, texture in spots:
                art = f"{copy_name(model)}_{texture:06x}"
                files[f"{art}.bmp.ctxr"] = recoloured(game.read(game.texture(kms, texture)), rgb, gain)
                new[texture] = (strcode(art), f"{ours}/{art}.bmp.ctxr")
            if scale != 1.0:
                kms, cmdl = _scaled(kms, cmdl, scale)
        else:
            source, scale = RESIZED.get(model, (model, 1.0))
            kms, cmdl = game.model(source)
            spots = _mesh_textures(kms)
            new = {texture: (texture, game.texture(kms, texture)) for _, texture in spots}
            if scale != 1.0:
                kms, cmdl = _scaled(kms, cmdl, scale)
        data = bytearray(kms)
        struct.pack_into("<I", data, 0x10, strcode(PACK))
        for at, texture in spots:
            struct.pack_into("<I", data, at, new[texture][0])
        for texture, file in new.values():
            if textures.setdefault(texture, file) != file:
                raise LooksError(f"two HD files for texture {texture:06x}")
        files[f"{copy_name(model)}.kms"] = bytes(data)
        files[f"{copy_name(model)}.cmdl"] = cmdl
    files[f"{PACK}.tri"] = make_pack(game.read(PACK_TEMPLATE), textures)
    return files, [copy_name(model) for model in models], textures


def stage_lines(stage: str, models: Iterable[str], textures: dict[int, str]) -> tuple[list[str], list[str]]:
    """The lines we add to an area's manifest.txt and bp_assets.txt."""
    ours = ASSET_DIR.replace(os.sep, "/")
    us, eu = f"us/stage/{stage}/cache", f"eu/stage/{stage}/cache"
    pack = f"{strcode(PACK):08x}"
    manifest, bp_assets = [f"{ours}/{PACK}.tri,{us}/{pack}.tri,cache/{pack}.tri"], []
    for model in models:
        key = f"{strcode(model):08x}"
        manifest.append(f"{ours}/{model}.kms,{us}/{key}.kms,cache/{key}.kms")
        bp_assets.append(f"{ours}/{model}.cmdl,{us}/{key}.cmdl,{eu}/{key}.cmdl")
    for texture, file in textures.items():
        bp_assets.append(f"{file},stage/{stage}/cache/{file.rsplit('/', 1)[1]},{eu}/{pack}/{texture:08x}.ctxr")
    return manifest, bp_assets


# ---------------------------------------------------------------- installing


def loader_present(mgshdfix: str) -> bool:
    """Whether this MGSHDFix.asi can append our lists (older versions can't)."""
    try:
        with open(mgshdfix, "rb") as f:
            return MGSHDFIX_LOADER in f.read()
    except OSError:
        return False


def remove(install: str) -> bool:
    """Take out everything `install` adds. True if there was anything."""
    found = False
    stages = os.path.join(install, STAGE_DIR)
    for stage in os.listdir(stages) if os.path.isdir(stages) else []:
        for kind in ("manifest", "bp_assets"):
            path = os.path.join(stages, stage, f"{kind}_{LIST_NAME}.txt")
            if os.path.isfile(path):
                os.remove(path)
                found = True
    folder = os.path.join(install, ASSET_DIR)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
        found = True
    return found


def areas(install: str, stages: Iterable[str]) -> list[str]:
    """Every area folder that runs the script of one of `stages`: its own, and any copy of
    the area that borrows the script but loads its models from its own lists (w31f, Shell 2
    Filtration Chamber 2 after Vamp, runs w31c's; w24e runs w24c's)."""
    scripts = {f"scenerio_stage_{stage}.gcx" for stage in stages}
    found = []
    folder = os.path.join(install, STAGE_DIR)
    for area in sorted(os.listdir(folder)):
        try:
            with open(os.path.join(folder, area, "manifest.txt"), encoding="ascii", errors="replace") as f:
                listed = f.read().split()
        except OSError:
            continue
        if any(line.split(",")[0].rsplit("/", 1)[-1] in scripts for line in listed):
            found.append(area)
    return found


def install(install: str, stages: Iterable[str], read_art: Callable[[str], bytes]) -> int:
    """Build the copies and list them in every area running the script of one of `stages`;
    returns how many areas got them.
    Everything is built before anything is written, and the lists go last, so a problem
    never leaves an area naming files that aren't there."""
    files, models, textures = build(install, read_art)
    stages = areas(install, stages)
    remove(install)
    folder = os.path.join(install, ASSET_DIR)
    os.makedirs(os.path.join(folder, "_win"))
    for name, data in files.items():
        sub = "_win" if name.endswith((".cmdl", ".ctxr")) else ""
        with open(os.path.join(folder, sub, name), "wb") as f:
            f.write(data)
    for stage in stages:
        for kind, lines in zip(("manifest", "bp_assets"), stage_lines(stage, models, textures)):
            with open(os.path.join(install, STAGE_DIR, stage, f"{kind}_{LIST_NAME}.txt"), "wb") as f:
                f.write(b"".join(line.encode("ascii") + b"\r\r\n" for line in lines))    # as the game's lists
    return len(stages)
