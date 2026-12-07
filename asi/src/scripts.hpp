#pragma once

// In-memory stage script patching: swaps in our patched copy of each stage script as the
// game loads it, so the game's files on disk are never changed. See scripts.cpp.
namespace scripts {

// Reads plugins\MGS2Archipelago\gcx\index.txt (written by ap_patch.py --plugin) and hooks
// the game's script loads. Call once the game's code is decrypted, before the first stage
// script loads (the worker's first non-empty stage is "init", before n_title).
// Returns whether the game is patched for Archipelago: patched scripts found and the
// script loads hooked. False means vanilla mode: everything loads as is.
bool install(const wchar_t* plugin_folder);

}  // namespace scripts
