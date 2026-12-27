// banjo-nx (package 27c): QueueKickFlush. See banjo_renut_checks.h.
#include "renut_engine/gpu/banjo_renut_checks.h"

#include "renut_engine/gpu/backend/render_thread.h"
#include "renut_engine/gpu/render/draw.h"
#include "renut_engine/gpu/render/textures.h"
#include "renut_engine/gpu/backend/video.h"

namespace banjo::renut_gpu::checks {

void QueueKickFlush() {
  ::renut::gpu::render_thread::Queue([] {
    ::renut::gpu::FlushVertexFillsLocked();
    ::renut::gpu::FlushTextureFillsLocked();
    ::renut::gpu::Video::KickLocked();  // banjo-nx (2026-10-19): the ring cleaner and the kick submits
  });
}

void AutoKickFlush() {
  if (!::renut::gpu::Video::AutoKickDueLocked())
    return;
  // An automatic split is not the guest's kick: until the guest kicks, vertex and texture reads queued by the
  // draws must stay deferred (FlushVertexFillsLocked / FlushTextureFillsLocked at QueueKickFlush), because the game
  // may still write those buffers. Submit only when there is nothing pending to read; otherwise the list stays
  // open for the guest kick. The stream-check interval is unchanged either way.
  if (::renut::gpu::HasPendingVertexFillsLocked() || ::renut::gpu::HasPendingTextureFillsLocked())
    return;
  ::renut::gpu::Video::KickLocked(true);
}

}  // namespace banjo::renut_gpu::checks
