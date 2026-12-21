// New Game menu: story and difficulty screens (kano\titlescr\newgame.c).
//
// Mapped from a decrypted .text dump of game version 2.1.0 (addresses are RVAs on that
// build; the code finds them by pattern, so it doesn't depend on them). The New Game menu
// is one "work" struct shared by its screens (MGSHDFix's mgs2_restore_action_level_selection
// uses the same one):
//
//   +0x78  u32   sub-step of the current screen (1 slide-in, 2 input, 0x0E/0x10 exit)
//   +0x90  i16   story cursor
//   +0x92  i16   difficulty cursor: 0 Very Easy, 1 Easy, 2 Normal, 3 Hard, 4 Extreme,
//                5 European Extreme (the script turns it into (row + 1) * 10)
//   +0x96  i16   questionnaire cursor
//   +0x9C  u8    story-row visibility mask (cursor skips rows whose bit is clear)
//   +0x9D  u8    highest selectable difficulty row (3 = Hard, or 5 once unlocked)
//   +0x9E  u8    lowest selectable difficulty row (0, or 2 on one route)
//   +0x9F  u8    which difficulty layout/caption set is in use (0, 1 or 2)
//   +0xB8  ptr[4] story row sprites
//   +0xD8  ptr[6] difficulty row sprites
//   sprite +0x30 u32 flags (0x8000 = hidden), +0x9C float y
//
//   +0x78  u32   sub-step (story screen 0xDF060: 0 init, 1 slide-in, 2 input, 0x10 confirmed,
//                0x20 backed out)
//   +0x80  u32   pad buttons for the menu (PS2 layout: 0x1000 up, 0x2000 right, 0x4000 down,
//                0x8000 left; confirm / back bits come from 0xCCB0 / 0xCC90)
//   sprite +0x98 float x (assumed, next to y)
//
// Chapter shortcuts (planning/FEATURE_IDEAS.md #7): the hidden Tanker-Plant row (3) becomes
// a "Plant shortcut" row while the connected seed has shortcuts unlocked: its picture stays
// hidden, the overlay draws the label, left / right cycles the unlocked ones. The story
// screen hands back to the step function (0xE1069: call 0xDF060, then cmp eax,-1); there,
// before the difficulty screen reads the chapter from the cursor, row 3 becomes Plant (2)
// and the shortcut is kept pending. At the game start (the dog tag decision) the note byte
// varbuf 0x240 = bit + 1 (n_title's Plant start reads it before the new-game setup) and
// the link's "armed" are set; shortcuts.cpp copies the snapshot as the cutscene loads.
//
// One-chapter seeds (YAML `chapters`): only the seed's chapters are offered. The client gives
// them over the link; until it has connected once this session, both are. The choice is taken
// as the screen opens and kept until it's opened again (see update_chapters).
//
// Rule (0.4.x tests): never un-hide a row. The slide-in is an L2D motion that keeps the
// rows hidden and reveals them at its end, and the reveal starts each row's text
// animation; un-hiding a row early made its text play partway, vanish and replay. We only
// hide rows and move rows; the game shows them.

#include "menu.hpp"

#include <windows.h>

#include <array>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <vector>

#include <safetyhook.hpp>

#include "game.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"
#include "overlay.hpp"

namespace {

constexpr std::ptrdiff_t kStoryCursor = 0x90;
constexpr std::ptrdiff_t kLevelCursor = 0x92;
constexpr std::ptrdiff_t kStoryMask = 0x9C;
constexpr std::ptrdiff_t kLevelMax = 0x9D;
constexpr std::ptrdiff_t kLevelMin = 0x9E;
constexpr std::ptrdiff_t kStoryRows = 0xB8;
constexpr std::ptrdiff_t kLevelRows = 0xD8;
constexpr int kStoryRowCount = 4;
constexpr int kLevelRowCount = 6;
constexpr std::ptrdiff_t kSpriteFlags = 0x30;
constexpr std::ptrdiff_t kSpriteY = 0x9C;
constexpr std::uint32_t kSpriteHidden = 0x8000;

constexpr std::uint8_t kNormalRow = 2;
constexpr std::uint8_t kStoryMaskChaptersOnly = 0x06;  // rows 1 (Tanker) and 2 (Plant)
constexpr std::uint8_t kStoryMaskTanker = 0x02, kStoryMaskPlant = 0x04;
constexpr std::uint8_t kStoryMaskShortcut = 0x08;      // row 3, the Plant shortcut row
constexpr std::ptrdiff_t kScreen = 0x74;   // 0 = story screen (step function's jump table)
constexpr std::ptrdiff_t kSubStep = 0x78;
constexpr std::ptrdiff_t kPad = 0x80;
constexpr std::uint32_t kPadRight = 0x2000, kPadLeft = 0x8000;
constexpr std::ptrdiff_t kSpriteX = 0x98;
constexpr std::int16_t kTankerRow = 1, kPlantRow = 2, kShortcutRow = 3;
constexpr std::ptrdiff_t kShortcutNote = 0x240;        // varbuf byte n_title's Plant start reads
constexpr int kShortcutCount = 5;
// shortcuts.json order (bit n); the client fills the snapshots, the names are only shown here.
constexpr const char* kShortcutNames[kShortcutCount] = {
    "SHELL 1: BOMB DEFUSAL", "SHELL 1: CORE", "SHELL 2: START", "SHELL 2: EMMA ESCORT", "ARSENAL GEAR"};

bool g_force_normal = false;
bool g_hide_others = false;
bool g_chapters_only = false;
bool g_move_rows = true;
bool g_skip_dogtags = false;
bool g_shortcuts = false;
std::uint8_t g_chapters = kStoryMaskChaptersOnly;  // chapter rows offered (game thread)
int g_choice = -1;           // shortcut bit the row shows (game thread)
int g_pending = -1;          // confirmed on the story screen, armed at the game start
std::uint32_t g_prev_pad = 0;
std::vector<SafetyHookMid> g_hooks;
SafetyHookInline g_visibility_hook;

template <typename T>
T field(std::uintptr_t base, std::ptrdiff_t offset, T fallback = T{}) {
    if (!mem::readable(base + offset, sizeof(T))) return fallback;
    T value;
    std::memcpy(&value, reinterpret_cast<const void*>(base + offset), sizeof(T));
    return value;
}

template <typename T>
void set_field(std::uintptr_t base, std::ptrdiff_t offset, T value) {
    if (mem::readable(base + offset, sizeof(T)))
        std::memcpy(reinterpret_cast<void*>(base + offset), &value, sizeof(T));
}

std::uintptr_t sprite_at(std::uintptr_t work, std::ptrdiff_t rows, int row) {
    return field<std::uintptr_t>(work, rows + row * 8);
}

void hide(std::uintptr_t sprite) {
    if (!sprite) return;
    const auto flags = field<std::uint32_t>(sprite, kSpriteFlags);
    if (!(flags & kSpriteHidden)) set_field<std::uint32_t>(sprite, kSpriteFlags, flags | kSpriteHidden);
}

void move_to(std::uintptr_t sprite, float y) {
    if (g_move_rows && sprite && y > 0.0f) set_field<float>(sprite, kSpriteY, y);
}

// Each screen's rows' authored y, captured the first time we see a work struct (the game
// resets the story rows on each visit but not the difficulty rows, so never re-capture).
template <int N>
struct Layout {
    std::mutex mutex;
    std::uintptr_t work = 0;
    std::array<float, N> y{};

    std::array<float, N> get(std::uintptr_t w, std::ptrdiff_t rows, const char* name) {
        std::lock_guard lock(mutex);
        if (w != work) {
            work = w;
            for (int row = 0; row < N; ++row) y[row] = field<float>(sprite_at(w, rows, row), kSpriteY);
            if constexpr (N == 4)
                LOG("%s layout: work 0x%llX rows y %.1f %.1f %.1f %.1f", name, static_cast<unsigned long long>(w),
                    y[0], y[1], y[2], y[3]);
            else
                LOG("%s layout: work 0x%llX rows y %.1f %.1f %.1f %.1f %.1f %.1f", name,
                    static_cast<unsigned long long>(w), y[0], y[1], y[2], y[3], y[4], y[5]);
        }
        return y;
    }
};
Layout<kStoryRowCount> g_story_layout;
Layout<kLevelRowCount> g_level_layout;

// Difficulty: hide every row but Normal and put Normal where the first row was. The game
// places the cursor from the selected row's y in the slide-in, so the cursor follows.
void apply_normal_only(std::uintptr_t work) {
    const auto layout = g_level_layout.get(work, kLevelRows, "difficulty");
    for (int row = 0; row < kLevelRowCount; ++row)
        if (row != kNormalRow) hide(sprite_at(work, kLevelRows, row));
    move_to(sprite_at(work, kLevelRows, kNormalRow), layout[0]);
}

// The chapters to offer: the connected seed's. Kept when the connection drops, both until the
// first one. Only changes as the screen opens (slide-in, or the first frame seen in a while):
// while its rows are up, one we've hidden can't be shown again (the rule above), and the
// cursor mustn't leave the row the player is on.
void update_chapters(std::uintptr_t work) {
    static ULONGLONG last_frame = 0;
    const auto now = GetTickCount64();
    const bool opening = field<std::uint32_t>(work, kSubStep) < 2 || now - last_frame > 1000;
    last_frame = now;
    const auto seed = static_cast<std::uint8_t>(link::seed_chapters() & kStoryMaskChaptersOnly);
    if (!opening || !seed || seed == g_chapters) return;
    g_chapters = seed;
    LOG("story screen: offering %s", seed == kStoryMaskTanker  ? "the Tanker only"
                                     : seed == kStoryMaskPlant ? "the Plant only"
                                                               : "both chapters");
}

// Story: the seed's chapters only. The mask is 0x02, 0x04 or 0x06, plus 0x08 for the shortcut
// row (MGSHDFix's first-time code only acts on 0x01/0x03/0x05/0x0F, so it stands down), the
// cursor stays on an offered row, every other row is hidden, and the chapters move up into
// the first rows.

void apply_chapters_only(std::uintptr_t work, bool shortcut_row) {
    const auto layout = g_story_layout.get(work, kStoryRows, "story");
    const bool tanker = g_chapters & kStoryMaskTanker, plant = g_chapters & kStoryMaskPlant;
    const auto mask = static_cast<std::uint8_t>(g_chapters | (shortcut_row ? kStoryMaskShortcut : 0));
    set_field<std::uint8_t>(work, kStoryMask, mask);
    const auto cursor = field<std::int16_t>(work, kStoryCursor, -1);
    if (cursor < 0 || cursor >= kStoryRowCount || !(mask >> cursor & 1))
        set_field<std::int16_t>(work, kStoryCursor, tanker ? kTankerRow : kPlantRow);
    hide(sprite_at(work, kStoryRows, 0));
    hide(sprite_at(work, kStoryRows, kShortcutRow));  // Tanker-Plant's picture; the shortcut label is ours
    if (!tanker) hide(sprite_at(work, kStoryRows, kTankerRow));
    if (!plant) hide(sprite_at(work, kStoryRows, kPlantRow));
    const float plant_y = tanker ? layout[1] : layout[0];
    if (tanker) move_to(sprite_at(work, kStoryRows, kTankerRow), layout[0]);
    if (plant) move_to(sprite_at(work, kStoryRows, kPlantRow), plant_y);
    // One row step below Plant (the game's own third slot is closer: its rows aren't evenly
    // spaced, and the label overlapped Plant, 2026-12-14 test). The hidden picture goes
    // there too, so the game's cursor square lines up with our label.
    if (shortcut_row) move_to(sprite_at(work, kStoryRows, kShortcutRow), plant_y + (layout[1] - layout[0]));
}

// Shortcuts the story screen may offer: unlocked for the seed the live client is connected
// to (both fingerprints agree), none otherwise, or when the Plant isn't offered.
std::uint32_t shortcut_mask() {
    if (!g_shortcuts || !(g_chapters & kStoryMaskPlant) || !link::client_live()) return 0;
    std::uint32_t seed_of_mask = 0;
    const auto mask = link::shortcuts_unlocked(seed_of_mask);
    const auto seed = link::seed_fingerprint();
    return seed && seed_of_mask == seed ? mask & ((1u << kShortcutCount) - 1) : 0;
}

// Next unlocked bit from `bit` in direction `step` (+1 / -1), wrapping.
int cycle(std::uint32_t mask, int bit, int step) {
    for (int i = 1; i <= kShortcutCount; ++i) {
        const int b = ((bit + step * i) % kShortcutCount + kShortcutCount) % kShortcutCount;
        if (mask >> b & 1) return b;
    }
    return bit;
}

int highest(std::uint32_t mask) {
    for (int b = kShortcutCount - 1; b >= 0; --b)
        if (mask >> b & 1) return b;
    return -1;
}

// Story screen, every frame: the shortcut row's choice, left / right, the label, and the
// link's "selected" (the client keeps that shortcut's snapshot ready).
void update_shortcut_row(std::uintptr_t work, std::uint32_t mask) {
    const auto screen = field<std::uint32_t>(work, kScreen, 0xFFFFFFFF);
    const auto step = field<std::uint32_t>(work, kSubStep);
    // (Back) on the story screen: nothing confirmed yet. The sub-step field is shared by
    // the screens, so only while the story screen is the one running.
    if (screen == 0 && (step == 1 || step == 2)) g_pending = -1;
    if (!mask) {
        g_choice = -1;
        link::set_shortcut_selected(-1);
        return;
    }
    if (g_choice < 0 || !(mask >> g_choice & 1)) g_choice = highest(mask);  // furthest point by default
    const auto cursor = field<std::int16_t>(work, kStoryCursor, -1);
    const auto pad = field<std::uint32_t>(work, kPad);
    const auto pressed = pad & ~g_prev_pad;
    g_prev_pad = pad;
    if (cursor == kShortcutRow && screen == 0 && step == 2) {
        if (pressed & kPadRight) g_choice = cycle(mask, g_choice, +1);
        if (pressed & kPadLeft) g_choice = cycle(mask, g_choice, -1);
    }
    link::set_shortcut_selected(g_choice);

    // The label goes where row 3's picture would be, while the rows are shown (the Plant
    // row's picture is the cue: hidden during the slide-in).
    const auto plant = sprite_at(work, kStoryRows, kPlantRow);
    const auto row = sprite_at(work, kStoryRows, kShortcutRow);
    if (!plant || !row || (field<std::uint32_t>(plant, kSpriteFlags) & kSpriteHidden)) return;
    const bool several = (mask & (mask - 1)) != 0;
    const bool on_row = cursor == kShortcutRow;
    char text[64];
    std::snprintf(text, sizeof(text), several && on_row ? "SHORTCUT  < %s >" : "SHORTCUT  %s", kShortcutNames[g_choice]);
    // The rows' text starts kRowTextX menu units right of their anchor (the cursor square).
    constexpr float kRowTextX = 26.6f;
    overlay::set_menu_label(text, field<float>(row, kSpriteX) + kRowTextX, field<float>(row, kSpriteY), on_row);
    static bool logged = false;
    if (!logged) {
        logged = true;
        LOG("shortcut row: mask 0x%X, row 3 sprite x %.1f y %.1f (Plant x %.1f y %.1f)", mask, field<float>(row, kSpriteX),
            field<float>(row, kSpriteY), field<float>(plant, kSpriteX), field<float>(plant, kSpriteY));
    }
}

// Hook: LevelInit (0xE0EF0), after the bounds are chosen and before the cursor is clamped.
// rcx = work, al = lowest row (the clamp's lower bound). Bounds of 2..2 pin the cursor on
// Normal through the game's own wrap logic (LevelSubStep 0xDFA20 / 0xDFDE0).
void on_level_init(SafetyHookContext& ctx) {
    const auto work = ctx.rcx;
    if (g_force_normal && mem::readable(work + kLevelMax, 2)) {
        set_field<std::uint8_t>(work, kLevelMax, kNormalRow);
        set_field<std::uint8_t>(work, kLevelMin, kNormalRow);
        ctx.rax = (ctx.rax & ~std::uintptr_t{0xFF}) | kNormalRow;
    }
    if (g_hide_others) apply_normal_only(work);
    LOG("difficulty screen opened (cursor %d)", field<std::int16_t>(work, kLevelCursor, -1));
}

// Hook: LevelRowVisibility (0xDE4C0, rcx = work), the game's per-frame hide of the locked
// Extreme rows. It runs every frame of every difficulty sub-step, and the slide-in resets
// the rows after LevelInit, so Normal-only is re-applied right after it.
void on_row_visibility(std::uintptr_t work) {
    g_visibility_hook.call<void>(work);
    if (g_hide_others) apply_normal_only(work);
}

// Hook: after every call to ShowGameMenu (0xE0D70, hooked by MGSHDFix) and its twin
// (0xE0E00), which pick the story rows from the mask each frame (rbx = work). Also
// prepares the difficulty rows (same work struct) before that screen opens, so its
// first visit doesn't show all six.
void on_story_shown(SafetyHookContext& ctx) {
    if (g_chapters_only) {
        update_chapters(ctx.rbx);
        const auto mask = shortcut_mask();
        apply_chapters_only(ctx.rbx, mask != 0);
        update_shortcut_row(ctx.rbx, mask);
    }
    if (g_hide_others) apply_normal_only(ctx.rbx);
}

// Hook: the step function right after the story screen returns (0xE1069 + 8: cmp eax,-1;
// rbx = work, eax = 1 confirmed / -1 back / 0 still running). The difficulty screen and
// the game start read the chapter from the cursor, so a confirmed shortcut row becomes the
// Plant row here, after the story screen has slid away (no visible jump).
void on_story_done(SafetyHookContext& ctx) {
    if (static_cast<std::uint32_t>(ctx.rax) != 1) return;
    const auto work = ctx.rbx;
    g_pending = -1;
    if (field<std::int16_t>(work, kStoryCursor, -1) != kShortcutRow) return;
    set_field<std::int16_t>(work, kStoryCursor, kPlantRow);
    const auto mask = shortcut_mask();
    if (g_choice >= 0 && mask >> g_choice & 1) {
        g_pending = g_choice;
        LOG("shortcut row confirmed: %s (bit %d); starts as a Plant game", kShortcutNames[g_choice], g_choice);
    } else {
        LOG("shortcut row confirmed, but no shortcut is available now: a normal Plant game");
    }
}

// At the game start (the dog tag decision): a pending shortcut, still available, gets the
// note byte n_title reads and the link's "armed".
void start_shortcut() {
    if (g_pending < 0) return;
    const int bit = g_pending;
    g_pending = -1;
    if (!(shortcut_mask() >> bit & 1)) {
        LOG("shortcut %d no longer available at the game start (client or seed changed): a normal Plant game", bit);
        return;
    }
    const auto varbuf = field<std::uintptr_t>(game::module_base() + game::VARBUF_POINTER_RVA, 0);
    if (!varbuf || !mem::readable(varbuf + kShortcutNote, 1)) {
        LOG("shortcut %d: varbuf not readable at the game start: a normal Plant game", bit);
        return;
    }
    link::set_shortcut_armed(bit);
    *reinterpret_cast<std::uint8_t*>(varbuf + kShortcutNote) = static_cast<std::uint8_t>(bit + 1);
    LOG("shortcut %d (%s) armed: note %d written for n_title", bit, kShortcutNames[bit], bit + 1);
}

// ---------------------------------------------------------------- dog tag screen
//
// New Game screen 4 (0xDE530): "2001 DOG TAGS" / "2002 DOG TAGS" (rows +0x140/+0x148,
// cursor +0x150). Confirming row 1 sets [player+8] bit 0x8000 (2002), row 0 clears it.
// The step function only opens it when both chapters are cleared on this install
// ([player+0x158A] & 0x0C == 0x0C, checked at 0xE1209 as cmp cx,0Ch / jne); otherwise it
// goes straight to starting the game. Mapped with a temporary screen trace (0.8.7).
//
// Skip: force cx to 0 there, so the game takes its own "not cleared" path, and clear the
// 2002 bit so every Archipelago game uses the 2001 dog tags (user's choice, 2026-12-02).

void on_dogtag_decision(SafetyHookContext& ctx) {
    start_shortcut();
    if (!g_skip_dogtags) return;
    ctx.rcx &= ~std::uintptr_t{0xFFFF};  // cx: the both-cleared bits
    const auto player = field<std::uintptr_t>(game::module_base() + game::PLAYER_POINTER_RVA, 0);
    if (player) set_field<std::uint32_t>(player, 8, field<std::uint32_t>(player, 8) & ~0x8000u);
    LOG("dog tag screen skipped (2001 dog tags)");
}

void hook(std::uintptr_t address, safetyhook::MidHookFn fn, const char* name) {
    if (!address) return;
    auto result = safetyhook::MidHook::create(reinterpret_cast<void*>(address), fn);
    if (!result) {
        LOG("hook FAILED: %s at exe+0x%llX (safetyhook error %d)", name,
            static_cast<unsigned long long>(address - game::module_base()), static_cast<int>(result.error().type));
        return;
    }
    g_hooks.push_back(std::move(*result));
    LOG("hooked: %s at exe+0x%llX", name, static_cast<unsigned long long>(address - game::module_base()));
}

// Hooks the instruction after every call to `function` (the call's return address).
void hook_after_calls(std::uintptr_t function, const char* name) {
    if (!function) return;
    for (const auto call : mem::find_calls(function)) hook(call + 5, on_story_shown, name);
}

}  // namespace

namespace menu {

void install(bool force_normal, bool hide_others, bool chapters_only, bool move_rows, bool skip_dogtags,
             bool shortcuts) {
    g_skip_dogtags = skip_dogtags;
    g_shortcuts = shortcuts && chapters_only;  // the row reuses the chapters-only layout
    g_force_normal = force_normal;
    g_hide_others = hide_others;
    g_chapters_only = chapters_only;
    g_move_rows = move_rows;
    LOG("menu: force Normal %s, hide other difficulties %s, chapters only %s, move rows %s, shortcuts %s",
        force_normal ? "ON" : "off", hide_others ? "ON" : "off", chapters_only ? "ON" : "off",
        move_rows ? "ON" : "off", g_shortcuts ? "ON" : "off");

    // Story screen. ShowGameMenu's first 7 bytes (movzx edx,byte [rcx+9Ch]) are MGSHDFix's
    // hook jump, so match from the 8th byte and step back.
    if (chapters_only || hide_others) {
        if (const auto after_entry = mem::scan("83 EA 01 74 ?? 83 EA 02 74 ?? 83 FA 02 74 ?? 48 8B 81 B8 00 00 00",
                                               "ShowGameMenu (+7)"))
            hook_after_calls(after_entry - 7, "after ShowGameMenu");
        hook_after_calls(mem::scan("4C 8B 81 B8 00 00 00 48 8B D1 0F B6 89 9C 00 00 00 83 E9 01 74",
                                   "ShowGameMenu twin"),
                         "after ShowGameMenu twin");
    }

    // LevelInit: movzx edx,al / movzx eax,word [rcx+92h] / cmp ax,dx / jge
    if (force_normal || hide_others)
        hook(mem::scan("0F B6 D0 0F B7 81 92 00 00 00 66 3B C2 7D 0A", "LevelInit bounds set"), on_level_init,
             "LevelInit");

    // LevelRowVisibility: sub rsp,28h / mov rax,[player] / movsx edx,word [rax+158Ah] /
    // and edx,0Ch / ... / cmp word [rcx+90h],2 / ... / mov rax,[rcx+0F8h]
    if (hide_others) {
        if (const auto address = mem::scan(
                "48 83 EC 28 48 8B 05 ?? ?? ?? ?? 0F BF 90 8A 15 00 00 83 E2 0C 74 ?? 83 FA 04 74 ?? "
                "83 FA 08 75 ?? 66 83 B9 90 00 00 00 02 74 ?? 48 8B 81 F8 00 00 00",
                "LevelRowVisibility")) {
            auto result = safetyhook::InlineHook::create(reinterpret_cast<void*>(address),
                                                         reinterpret_cast<void*>(&on_row_visibility));
            if (result) {
                g_visibility_hook = std::move(*result);
                LOG("hooked: LevelRowVisibility");
            } else {
                LOG("hook FAILED: LevelRowVisibility (safetyhook error %d)", static_cast<int>(result.error().type));
            }
        }
    }

    // Story screen done: mov rcx,rbx / call <story> / cmp eax,-1 / je / cmp eax,1 / jne /
    // mov eax,2 -- hooked at the cmp (+8).
    if (g_shortcuts)
        if (const auto at = mem::scan("48 8B CB E8 ?? ?? ?? ?? 83 F8 FF 74 ?? 83 F8 01 0F 85 ?? ?? ?? ?? B8 02 00 00 00",
                                      "story screen done"))
            hook(at + 8, on_story_done, "story screen done");

    // Dog tag screen skip and the shortcut start: movzx ecx,word [rax+158Ah] / and cx,0Ch /
    // mov [rbx+78h],edx / cmp cx,0Ch / jne -- hooked at the cmp (+0x0E).
    if (skip_dogtags || g_shortcuts)
        if (const auto at = mem::scan("0F B7 88 8A 15 00 00 66 83 E1 0C 89 53 78 66 83 F9 0C 75",
                                      "NewGame both-cleared check"))
            hook(at + 0x0E, on_dogtag_decision, "dog tag screen skip");
}

}  // namespace menu
