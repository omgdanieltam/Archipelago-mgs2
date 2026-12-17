#pragma once

#include <cstdint>
#include <string>

// Chapter shortcuts (planning/FEATURE_IDEAS.md #7, "Start sequence"): when the cutscene
// stage of an armed shortcut is about to run, copy that shortcut's snapshot (prepared by the
// client in the link, see link.hpp) into varbuf.
namespace shortcuts {

// A stage script is about to load (game thread, before any of it runs). `crc` is the
// script's original CRC; `stage` its name when it is a patched stage ("" otherwise).
// The title script loading disarms any shortcut.
void before_script(std::uint32_t crc, const std::string& stage);

}  // namespace shortcuts
