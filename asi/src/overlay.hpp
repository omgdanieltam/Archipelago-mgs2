#pragma once

// Text drawn over the game's frame, just before it's presented (D3D11). See overlay.cpp.
namespace overlay {

// Hooks the game's present function to learn its swap chain. Call once, from the worker
// thread, after the game's code is decrypted.
void install(const char* plugin_version);

// Call regularly from the worker thread: once the swap chain is known, hooks
// IDXGISwapChain::Present (where the text is drawn).
void tick();

// What shows: the status label (bottom-left: versions, and whether the client is
// connected and as whom) and the item feed (top-left: items found and received, fading
// after 5 s, at most 10 lines). Both are fed by the client through link.hpp.
void set_enabled(bool status_label, bool item_feed);

// Vanilla mode (the game isn't patched for Archipelago): instead of the label and feed,
// a notice that fades after a few seconds, and a warning line while the client runs.
void set_vanilla(bool vanilla);

// A text label on a New Game menu row (menu.cpp: the Plant shortcut row), at the row's
// position in the menu's own 2D coordinates. Shown only while it keeps being set (the
// story screen sets it every frame); highlighted = the cursor is on the row.
void set_menu_label(const char* text, float menu_x, float menu_y, bool highlighted);

}  // namespace overlay
