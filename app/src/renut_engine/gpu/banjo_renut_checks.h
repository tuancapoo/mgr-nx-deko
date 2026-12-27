// banjo-nx (package 27c): the fills read before each completion point, the fix of the one-frame flashes.
//
// Package 28b removed banjo_renut_check_worker (the stream checks hashed by a worker thread at each kick): on the
// console it answered none of the render thread's checks (0 of about 300,000 every 10 s) while hashing 3.4 GB on core
// 0. The render thread hashes its checks itself, as before package 27c.
#pragma once

namespace banjo::renut_gpu::checks {

// Game threads: a kick (KickDevice, the Swap's, a callback) for the render thread: the interval's vertex and texture
// fills are read there, before the fence or callback that lets the game rewrite them completes.
void QueueKickFlush();

// Render thread, state locked, after a draw: banjo_deko3d_auto_kick_draws. When the open list has held that many
// draws and no vertex or texture read is pending (those are read only at the guest's kick, when the game is known to
// have finished writing them), the list ends and goes to the GPU now, without waiting for a game kick. The
// stream-check interval stays the guest kick's. Nothing happens while the option is off.
void AutoKickFlush();

}  // namespace banjo::renut_gpu::checks
