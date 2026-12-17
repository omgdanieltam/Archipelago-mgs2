#pragma once

// New Game menu (kano\titlescr\newgame.c): story and difficulty screens. See menu.cpp.
namespace menu {

// Finds and hooks the New Game screens. Call once the game's code is decrypted.
//   force_normal:  selectable difficulty pinned to Normal.
//   hide_others:   every other difficulty row hidden.
//   chapters_only: story screen offers Tanker and Plant only ("1st Time" and Tanker-Plant hidden).
//   move_rows:     the kept rows move up into the first slots (else they stay put, with gaps).
//   skip_dogtags:  never show the "2001 / 2002 DOG TAGS" screen; always 2001.
//   shortcuts:     the Plant shortcut row (needs chapters_only), see menu.cpp.
void install(bool force_normal, bool hide_others, bool chapters_only, bool move_rows, bool skip_dogtags,
             bool shortcuts);

}  // namespace menu
