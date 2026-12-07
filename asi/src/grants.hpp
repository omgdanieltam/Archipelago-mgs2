#pragma once

// Safe item grants: the client queues its game writes as batches in the shared memory
// link, and the plugin applies each batch at one point in the game's own frame. See
// grants.cpp.
namespace grants {

// Tells the client (through the link) that this plugin applies grant batches.
void enable();

// Every frame, from the game's present function (game thread, between frames).
void on_frame();

// A stage script just loaded (an area transition): batches wait a moment after one.
void note_script_load();

}  // namespace grants
