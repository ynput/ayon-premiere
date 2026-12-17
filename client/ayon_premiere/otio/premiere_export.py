"""OTIO timeline of a Premiere sequence.

`build_timeline` converts the output of `getSequenceData` (hostscript.jsx)
to OpenTimelineIO the way ayon-core's editorial plugins expect it: source
ranges at the media's timecode (in the sequence rate, as the record
frames), image sequences as `ImageSequenceReference` numbered from their
first file.
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

import clique
import opentimelineio as otio

# Premiere's time unit
TICKS_PER_SECOND = 254016000000

# Frame number right before the extension: `name.1001.exr`, `name1001.png`
_FRAME_NUMBER = r"(?P<index>(?P<padding>0*)\d+)\.\D+\d?$"
_VIDEO_SIZE = re.compile(r"(\d+)\s*x\s*(\d+)")


def get_rate(ticks_per_frame: int | str) -> float:
    """Frame rate of a Premiere timebase (ticks per frame)."""
    return TICKS_PER_SECOND / int(ticks_per_frame)


def build_timeline(sequence: dict[str, Any]) -> otio.schema.Timeline:
    """OTIO timeline of a sequence from `getSequenceData`."""
    ticks_per_frame = int(sequence["ticksPerFrame"])
    rate = get_rate(sequence["ticksPerFrame"])
    timeline = otio.schema.Timeline(name=sequence["name"])
    timeline.global_start_time = otio.opentime.RationalTime(
        int(sequence["zeroPoint"]) / ticks_per_frame, rate
    )
    timeline.metadata["premiere"] = {
        "sequenceID": sequence["sequenceID"],
        "width": sequence["width"],
        "height": sequence["height"],
        "pixelAspect": get_pixel_aspect(sequence["pixelAspectRatio"]),
    }

    sequences_cache = {}
    for kind, tracks in (
        (otio.schema.TrackKind.Video, sequence["videoTracks"]),
        (otio.schema.TrackKind.Audio, sequence["audioTracks"]),
    ):
        for track_data in tracks:
            track = otio.schema.Track(name=track_data["name"], kind=kind)
            playhead = 0.0
            for clip_data in track_data["clips"]:
                start = int(clip_data["start"]) / ticks_per_frame
                if start > playhead:
                    track.append(otio.schema.Gap(
                        source_range=otio.opentime.TimeRange(
                            otio.opentime.RationalTime(0, rate),
                            otio.opentime.RationalTime(
                                start - playhead, rate),
                        )
                    ))
                track.append(_make_clip(
                    clip_data, ticks_per_frame, kind, sequences_cache
                ))
                playhead = int(clip_data["end"]) / ticks_per_frame
            timeline.tracks.append(track)
    return timeline


def get_media_resolution(media: dict[str, Any]) -> dict[str, Any]:
    """Width, height and pixel aspect of a clip's media, empty if unknown.

    Width and height are read from the 'Video Info' column, e.g.
    '1920 x 1080 (1,0)'.
    """
    match = _VIDEO_SIZE.search(media.get("videoInfo", ""))
    if not match:
        return {}
    return {
        "width": int(match.group(1)),
        "height": int(match.group(2)),
        "pixelAspect": float(media.get("pixelAspect") or 1.0),
    }


def get_pixel_aspect(value: str) -> float:
    """Pixel aspect of Premiere's 'width:height' notation."""
    width, _, height = str(value).partition(":")
    try:
        return float(width) / float(height or 1)
    except (ValueError, ZeroDivisionError):
        return 1.0


def _make_clip(
    clip_data: dict[str, Any],
    sequence_ticks_per_frame: int,
    kind: str,
    sequences_cache: dict,
) -> otio.schema.Clip:
    sequence_rate = get_rate(sequence_ticks_per_frame)
    record_frames = (
        int(clip_data["end"]) - int(clip_data["start"])
    ) / sequence_ticks_per_frame
    media = clip_data["media"]

    # Audio stays in the sequence rate, ayon-core mixes the audio tracks
    # in timeline frames.
    media_ticks_per_frame = sequence_ticks_per_frame
    if media and kind == otio.schema.TrackKind.Video:
        media_ticks_per_frame = (
            int(media["ticksPerFrame"]) or sequence_ticks_per_frame
        )
    media_rate = get_rate(media_ticks_per_frame)
    media_start = 0.0
    media_reference = otio.schema.MissingReference()
    if media and media["path"] and not media["isSequence"]:
        media_start = int(media["mediaStart"]) / media_ticks_per_frame
        duration = otio.opentime.RationalTime(
            int(media["mediaDuration"]) / media_ticks_per_frame, media_rate
        )
        file_sequence = None
        if kind == otio.schema.TrackKind.Video:
            file_sequence = _get_file_sequence(
                media["path"], round(duration.value), sequences_cache)
        if file_sequence is None:
            media_reference = otio.schema.ExternalReference(
                target_url=media["path"],
                available_range=otio.opentime.TimeRange(
                    otio.opentime.RationalTime(media_start, media_rate),
                    duration,
                ),
            )
        else:
            # Premiere starts image sequences at 0, the files at their
            # first frame number.
            collection, digits = file_sequence
            media_start = float(int(digits))
            media_reference = _make_sequence_reference(
                media["path"], collection, digits, duration, media_rate
            )

    # In and out points of a retimed clip are in retimed media frames
    source_start = media_start + round(
        int(clip_data["inPoint"]) / media_ticks_per_frame
        * abs(clip_data["speed"]),
        4,
    )
    # The source range is in the sequence rate, as the record frames of
    # the clip; ayon-core conforms it to the media rate.
    source_range = otio.opentime.TimeRange(
        otio.opentime.RationalTime(
            source_start, media_rate).rescaled_to(sequence_rate),
        otio.opentime.RationalTime(record_frames, sequence_rate),
    )
    otio_clip = otio.schema.Clip(
        name=clip_data["name"],
        media_reference=media_reference,
        source_range=source_range,
    )
    if media:
        otio_clip.metadata["premiere"] = {
            "mediaPath": media["path"],
            "colorSpace": media.get("colorSpace", ""),
            **get_media_resolution(media),
        }
    speed = clip_data["speed"] * (-1 if clip_data["reversed"] else 1)
    if speed != 1:
        otio_clip.effects.append(
            otio.schema.LinearTimeWarp(time_scalar=speed))
    if clip_data["disabled"]:
        otio_clip.enabled = False
    return otio_clip


def _get_file_sequence(
    path: str, frames: int, cache: dict
) -> Optional[tuple[clique.Collection, str]]:
    """File sequence of `path` and the frame digits of `path` in it.

    Only when the files cover the media's `frames` from `path` on: a
    numbered still from a render folder is not its sequence.
    """
    dirname, filename = os.path.split(path)
    if dirname not in cache:
        try:
            filenames = os.listdir(dirname)
        except OSError:
            filenames = []
        collections, _ = clique.assemble(
            filenames, patterns=[_FRAME_NUMBER], minimum_items=2
        )
        cache[dirname] = collections
    for collection in cache[dirname]:
        if filename not in collection:
            continue
        digits = collection.match(filename).group("index")
        first = int(digits)
        if set(range(first, first + frames)) <= collection.indexes:
            return collection, digits
    return None


def _make_sequence_reference(
    path: str,
    collection: clique.Collection,
    digits: str,
    duration: otio.opentime.RationalTime,
    rate: float,
) -> otio.schema.ImageSequenceReference:
    start_frame = int(digits)
    return otio.schema.ImageSequenceReference(
        target_url_base=os.path.dirname(path).replace("\\", "/") + "/",
        name_prefix=collection.head,
        name_suffix=collection.tail,
        start_frame=start_frame,
        frame_step=1,
        rate=rate,
        frame_zero_padding=len(digits),
        available_range=otio.opentime.TimeRange(
            otio.opentime.RationalTime(start_frame, rate), duration
        ),
    )
