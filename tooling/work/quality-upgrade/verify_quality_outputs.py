"""Decode only files returned by this upgrade's own generation histories."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import json
import av
import numpy as np
from PIL import Image, ImageOps, ImageStat, ImageDraw

HERE = Path(__file__).resolve().parent
OUTPUT = Path(str(_spark_root / 'ComfyUI/output'))
CHECKS = HERE / "verification"
CHECKS.mkdir(exist_ok=True)

def returned_files(value):
    if isinstance(value, dict):
        if "filename" in value and value.get("type") == "output":
            yield value
        for child in value.values():
            yield from returned_files(child)
    elif isinstance(value, list):
        for child in value:
            yield from returned_files(child)

report = []
seen = set()
for history in sorted(HERE.rglob("*.result.json")):
    result = json.loads(history.read_text(encoding="utf-8-sig"))
    if result.get("status", {}).get("status_str") != "success":
        continue
    for output in returned_files(result.get("outputs", {})):
        path = (OUTPUT / output.get("subfolder", "") / output["filename"]).resolve()
        if not path.is_relative_to(OUTPUT.resolve()):
            raise RuntimeError("Output path is outside the expected output directory")
        if path in seen:
            continue
        seen.add(path)
        item = {"path": str(path), "bytes": path.stat().st_size,
                "history": str(history), "prompt_id": result["prompt"][1]}
        if path.suffix.lower() in {".png", ".jpg", ".webp"}:
            with Image.open(path) as img:
                img.load()
                item.update(width=img.width, height=img.height, mode=img.mode,
                            channel_stddev=ImageStat.Stat(img.convert("RGB")).stddev)
                assert max(item["channel_stddev"]) > 0, f"Constant image: {path}"
                thumb = img.convert("RGB")
                thumb.thumbnail((1200, 1200))
                preview = CHECKS / (path.stem + "-preview.jpg")
                thumb.save(preview, quality=92)
                item["preview"] = str(preview)
        else:
            with av.open(str(path)) as media:
                item["duration_seconds"] = media.duration / av.time_base if media.duration else None
                item["streams"] = [{"type": s.type, "codec": s.codec_context.name} for s in media.streams]
                has_audio, has_video = bool(media.streams.audio), bool(media.streams.video)
            if has_audio:
                samples, peak, square_sum, value_count, clipped = 0, 0.0, 0.0, 0, 0
                with av.open(str(path)) as media:
                    item["sample_rate"] = media.streams.audio[0].codec_context.sample_rate
                    for frame in media.decode(audio=0):
                        original = frame.to_ndarray()
                        audio = original.astype(np.float64)
                        if np.issubdtype(original.dtype, np.integer):
                            info = np.iinfo(original.dtype)
                            audio /= max(abs(info.min), info.max)
                        assert np.isfinite(audio).all(), f"Nonfinite audio: {path}"
                        samples += frame.samples
                        peak = max(peak, float(np.max(np.abs(audio))))
                        square_sum += float(np.sum(audio * audio))
                        value_count += audio.size
                        clipped += int(np.count_nonzero(np.abs(audio) >= .9999))
                item.update(audio_samples=samples, normalized_audio_peak=peak,
                            audio_rms=float(np.sqrt(square_sum / max(value_count, 1))),
                            near_full_scale_fraction=clipped / max(value_count, 1))
                assert samples > 0 and peak > 0, f"Empty or silent audio: {path}"
            if has_video:
                with av.open(str(path)) as media:
                    frames = [frame.to_image() for frame in media.decode(video=0)]
                assert frames, f"Empty video: {path}"
                item.update(width=frames[0].width, height=frames[0].height, video_frames=len(frames))
                indices = sorted(set([0, len(frames)//4, len(frames)//2, len(frames)*3//4, len(frames)-1]))
                small_frames = [np.asarray(frames[index].convert("RGB").resize((160, 90)), dtype=np.float32)/255 for index in indices]
                item["selected_frame_stddev"] = [float(frame.std()) for frame in small_frames]
                item["mean_difference_from_first_frame"] = [float(np.abs(frame-small_frames[0]).mean()) for frame in small_frames]
                assert max(item["selected_frame_stddev"]) > 0, f"All selected video frames are blank: {path}"
                sheet = Image.new("RGB", (400 * len(indices), 260), "#202020")
                draw = ImageDraw.Draw(sheet)
                for column, index in enumerate(indices):
                    frame = ImageOps.contain(frames[index].convert("RGB"), (400, 230))
                    sheet.paste(frame, (400*column + (400-frame.width)//2, 0))
                    draw.text((400*column+12, 238), f"Frame {index+1}/{len(frames)}", fill="white")
                preview = CHECKS / (path.stem + "-frames.jpg")
                sheet.save(preview, quality=92)
                item["preview"] = str(preview)
        item["decode_verified"] = True
        report.append(item)
(HERE / "Quality-output-verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
