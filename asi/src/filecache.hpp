#pragma once

namespace filecache {

// Gives the game more room in its table of loaded files (512 slots), which the pickup models
// /patch adds would overfill in the larger areas. See filecache.cpp.
void install();

}  // namespace filecache
