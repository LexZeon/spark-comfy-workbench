"""Decode generated installation samples to check complete usable files."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import json
import math
import av
import numpy as np
from PIL import Image, ImageStat

root = Path(str(_spark_root / 'ComfyUI/output'))
report = []
for path in sorted(root.rglob("*")):
    if path.suffix.lower() not in {".png", ".flac", ".mp4", ".wav"}:
        continue
    item = {"path": str(path), "bytes": path.stat().st_size}
    if path.suffix.lower() == ".png":
        with Image.open(path) as img:
            img.load()
            item.update(width=img.width, height=img.height, mode=img.mode,
                        channel_stddev=ImageStat.Stat(img.convert("RGB")).stddev)
            assert max(item["channel_stddev"]) > 0, f"Constant generated image: {path}"
    else:
        with av.open(str(path)) as media:
            item["duration_seconds"] = media.duration / av.time_base if media.duration is not None else None
            item["streams"] = [{"type": s.type, "codec": s.codec_context.name} for s in media.streams]
        audio_samples = 0
        peak = 0.0
        with av.open(str(path)) as media:
            if media.streams.audio:
                item["sample_rate"] = media.streams.audio[0].codec_context.sample_rate
                for frame in media.decode(audio=0):
                    array = frame.to_ndarray()
                    assert np.isfinite(array).all(), f"Nonfinite audio: {path}"
                    audio_samples += frame.samples
                    peak = max(peak, float(np.max(np.abs(array.astype(np.float64)))))
                item.update(audio_samples=audio_samples, audio_peak=peak)
                assert audio_samples > 0 and peak > 0, f"Empty or silent generated audio: {path}"
        with av.open(str(path)) as media:
            if media.streams.video:
                frame_count = 0
                for frame in media.decode(video=0):
                    frame_count += 1
                    item.update(width=frame.width, height=frame.height)
                item["video_frames"] = frame_count
                assert frame_count > 0, f"Empty generated video: {path}"
    item["decode_verified"] = True
    report.append(item)
destination = Path(str(_spark_root / 'Creative-Workbench/Output-verification.json'))
destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
