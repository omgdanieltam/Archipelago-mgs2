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
#include "log.hpp"
#include "memory.hpp"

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

bool g_force_normal = false;
bool g_hide_others = false;
bool g_chapters_only = false;
bool g_move_rows = true;
bool g_skip_dogtags = false;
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

// Story: Tanker and Plant only. Mask 0x06 (MGSHDFix's first-time code only acts on masks
// 0x01/0x03/0x05/0x0F, so it stands down), cursor on 1 or 2, "1st Time" (row 0) and
// Tanker-Plant (row 3) hidden, Tanker/Plant moved up into the first two rows.
void apply_chapters_only(std::uintptr_t work) {
    const auto layout = g_story_layout.get(work, kStoryRows, "story");
    set_field<std::uint8_t>(work, kStoryMask, kStoryMaskChaptersOnly);
    const auto cursor = field<std::int16_t>(work, kStoryCursor, -1);
    if (cursor != 1 && cursor != 2) set_field<std::int16_t>(work, kStoryCursor, 1);
    hide(sprite_at(work, kStoryRows, 0));
    hide(sprite_at(work, kStoryRows, 3));
    move_to(sprite_at(work, kStoryRows, 1), layout[0]);
    move_to(sprite_at(work, kStoryRows, 2), layout[1]);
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
    if (g_chapters_only) apply_chapters_only(ctx.rbx);
    if (g_hide_others) apply_normal_only(ctx.rbx);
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

void install(bool force_normal, bool hide_others, bool chapters_only, bool move_rows, bool skip_dogtags) {
    g_skip_dogtags = skip_dogtags;
    g_force_normal = force_normal;
    g_hide_others = hide_others;
    g_chapters_only = chapters_only;
    g_move_rows = move_rows;
    LOG("menu: force Normal %s, hide other difficulties %s, chapters only %s, move rows %s",
        force_normal ? "ON" : "off", hide_others ? "ON" : "off", chapters_only ? "ON" : "off",
        move_rows ? "ON" : "off");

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

    // Dog tag screen skip: movzx ecx,word [rax+158Ah] / and cx,0Ch / mov [rbx+78h],edx /
    // cmp cx,0Ch / jne -- hooked at the cmp (+0x0E).
    if (skip_dogtags)
        if (const auto at = mem::scan("0F B7 88 8A 15 00 00 66 83 E1 0C 89 53 78 66 83 F9 0C 75",
                                      "NewGame both-cleared check"))
            hook(at + 0x0E, on_dogtag_decision, "dog tag screen skip");
}

}  // namespace menu
