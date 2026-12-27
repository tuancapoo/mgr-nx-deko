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
  // Same stream-check interval as the guest's kick: the guest has not handed off anything new; only the GPU
  // submission boundary is new.
  ::renut::gpu::FlushVertexFillsLocked(false);
  ::renut::gpu::FlushTextureFillsLocked();
  ::renut::gpu::Video::KickLocked(true);
}

}  // namespace banjo::renut_gpu::checks
