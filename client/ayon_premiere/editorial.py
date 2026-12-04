"""Editorial: OTIO timeline of a sequence, selected clips and clip lookup.

`build_timeline` converts the output of `getSequenceData` (hostscript.jsx)
to OpenTimelineIO the way ayon-core's editorial plugins expect it: source
ranges at the media's timecode (in the sequence rate, as the record
frames), image sequences as `ImageSequenceReference` numbered from their
first file.
"""
from __future__ import annotations

import os
from typing import Any, Optional

import clique
import opentimelineio as otio
from ayon_api import slugify_string
from ayon_editorial.otio.builder import (
    GAP_NONE,
    ClipSpec,
    MediaSpec,
    SequenceSpec,
    SpeedEffectSpec,
    TimelineBuilder,
)
from ayon_editorial.shots.clip import ClipInfo

from ayon_core.pipeline import PublishError

# Premiere's time unit
TICKS_PER_SECOND = 254016000000

# Frame number right before the extension: `name.1001.exr`, `name1001.png`
_FRAME_NUMBER = r"(?P<index>(?P<padding>0*)\d+)\.\D+\d?$"


def get_rate(ticks_per_frame: int | str) -> float:
    """Frame rate of a Premiere timebase (ticks per frame)."""
    return TICKS_PER_SECOND / int(ticks_per_frame)


def build_timeline(sequence: dict[str, Any]) -> otio.schema.Timeline:
    """OTIO timeline of a sequence from `getSequenceData`."""
    ticks_per_frame = int(sequence["ticksPerFrame"])
    builder = TimelineBuilder(
        sequence["name"],
        get_rate(ticks_per_frame),
        int(sequence["zeroPoint"]) / ticks_per_frame,
        metadata={"premiere": {
            "sequenceID": sequence["sequenceID"],
            "width": sequence["width"],
            "height": sequence["height"],
            "pixelAspect": get_pixel_aspect(sequence["pixelAspectRatio"]),
        }},
        gap_mode=GAP_NONE,
    )
    sequences_cache = {}
    for kind, tracks in (
        (otio.schema.TrackKind.Video, sequence["videoTracks"]),
        (otio.schema.TrackKind.Audio, sequence["audioTracks"]),
    ):
        for track_data in tracks:
            track = builder.add_track(track_data["name"], kind)
            # In ticks: audio clips can start between frames
            playhead = 0
            for clip_data in track_data["clips"]:
                start = int(clip_data["start"])
                if start > playhead:
                    track.append_gap((start - playhead) / ticks_per_frame)
                otio_clip = track.append_clip(_get_clip_spec(
                    clip_data, ticks_per_frame, kind, sequences_cache
                ))
                if clip_data["disabled"]:
                    otio_clip.enabled = False
                playhead = int(clip_data["end"])
    return builder.build()


def get_pixel_aspect(value: str) -> float:
    """Pixel aspect of Premiere's 'width:height' notation."""
    width, _, height = str(value).partition(":")
    try:
        return float(width) / float(height or 1)
    except (ValueError, ZeroDivisionError):
        return 1.0


def _get_clip_spec(
    clip_data: dict[str, Any],
    sequence_ticks_per_frame: int,
    kind: str,
    sequences_cache: dict,
) -> ClipSpec:
    media = clip_data["media"]
    media_spec = None
    # Without a media file the source range is in the sequence rate. Audio
    # stays in it too, ayon-core mixes the audio tracks in timeline frames.
    ticks_per_frame = sequence_ticks_per_frame
    if media and media["path"] and not media["isSequence"]:
        if kind == otio.schema.TrackKind.Video:
            ticks_per_frame = (
                int(media["ticksPerFrame"]) or sequence_ticks_per_frame
            )
        media_spec = _get_media_spec(
            media, ticks_per_frame, kind, sequences_cache)

    speed = clip_data["speed"] * (-1 if clip_data["reversed"] else 1)
    return ClipSpec(
        name=clip_data["name"],
        # In and out points of a retimed clip are in retimed media frames
        source_offset=(
            int(clip_data["inPoint"]) / ticks_per_frame
            * abs(clip_data["speed"])
        ),
        duration=(
            int(clip_data["end"]) - int(clip_data["start"])
        ) / sequence_ticks_per_frame,
        media=media_spec,
        effects=[SpeedEffectSpec(speed)],
        metadata={"premiere": {"mediaPath": media["path"]}} if media else {},
    )


def _get_media_spec(
    media: dict[str, Any],
    ticks_per_frame: int,
    kind: str,
    sequences_cache: dict,
) -> MediaSpec:
    duration = int(media["mediaDuration"]) / ticks_per_frame
    file_sequence = None
    if kind == otio.schema.TrackKind.Video:
        file_sequence = _get_file_sequence(
            media["path"], round(duration), sequences_cache)
    if file_sequence is None:
        start = int(media["mediaStart"]) / ticks_per_frame
    else:
        # Premiere starts image sequences at 0, the files at their first
        # frame number.
        start = file_sequence.start_frame
    return MediaSpec(
        target_url=media["path"],
        available_start=start,
        available_duration=duration,
        rate=get_rate(ticks_per_frame),
        sequence=file_sequence,
    )


def _get_file_sequence(
    path: str, frames: int, cache: dict
) -> Optional[SequenceSpec]:
    """Image sequence that `path` is the first file of.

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
            return SequenceSpec(
                target_url_base=dirname.replace("\\", "/") + "/",
                name_prefix=collection.head,
                name_suffix=collection.tail,
                start_frame=first,
                padding=len(digits),
            )
    return None


def get_available_handles(otio_clip: otio.schema.Clip) -> tuple[int, int]:
    """Media frames around a clip, in sequence frames: head and tail.

    A retimed clip uses its media faster or slower than the sequence, the
    handles scale with its speed.
    """
    available = otio_clip.available_range()
    media_rate = available.start_time.rate
    source = otio_clip.source_range
    time_scalar = 1.0
    for effect in otio_clip.effects:
        if isinstance(effect, otio.schema.LinearTimeWarp):
            time_scalar = effect.time_scalar
    speed = abs(time_scalar) or 1.0
    start = source.start_time.rescaled_to(media_rate).value
    end = start + source.duration.rescaled_to(media_rate).value * speed
    head = start - available.start_time.value
    tail = available.end_time_exclusive().value - end
    if time_scalar < 0:
        head, tail = tail, head
    # Media frames to sequence frames at the clip's speed
    to_sequence = source.duration.rate / media_rate / speed
    return (
        max(int(head * to_sequence + 1e-6), 0),
        max(int(tail * to_sequence + 1e-6), 0),
    )


def get_clip_key(
    sequence: dict[str, Any], track_index: int, clip: dict[str, Any]
) -> dict[str, Any]:
    """Data stored on an instance to find its video clip again.

    Clips have no id that is kept in the project file, so a clip is found
    by its name and media, on its track or else on another one, the
    nearest to where it was (`find_clip`).
    """
    return {
        "sequenceID": sequence["sequenceID"],
        "trackIndex": track_index,
        "clipName": clip["name"],
        "clipMedia": clip["media"]["path"],
        "clipStart": int(clip["start"]) // int(sequence["ticksPerFrame"]),
    }


def find_clip(
    timeline: otio.schema.Timeline, clip_key: dict[str, Any]
) -> Optional[otio.schema.Clip]:
    """Video clip of `get_clip_key`: same name and media, nearest start.

    Looks on the clip's track first, then on the other video tracks: the
    clip may have been moved or tracks added. The media tells apart the
    clips of a shot, they have the same name.
    """
    tracks = timeline.video_tracks()
    track_index = clip_key["trackIndex"]
    ordered = tracks[track_index:track_index + 1] + [
        track for index, track in enumerate(tracks) if index != track_index
    ]
    for track in ordered:
        candidates = [
            clip for clip in track.find_clips()
            if clip.name == clip_key["clipName"]
            and clip.metadata.get("premiere", {}).get("mediaPath")
            == clip_key["clipMedia"]
        ]
        if candidates:
            return min(
                candidates,
                key=lambda clip: abs(
                    clip.range_in_parent().start_time.to_frames()
                    - clip_key["clipStart"]
                ),
            )
    return None


def get_selected_clips(
    sequence: dict[str, Any], hero_track: Optional[str] = None
) -> list[tuple[dict[str, Any], ClipInfo]]:
    """Selected video clips and their `ClipInfo`, in timeline order.

    With vertical sync the clips of the hero track come first, they
    make the shots of the clips of the other tracks inside their range.

    The names are slugified as 'Extract Hierarchy To AYON' names the
    folders it creates: a shot name that differs would not find its
    folder.
    """
    ticks_per_frame = int(sequence["ticksPerFrame"])
    selected = []
    for track in sequence["videoTracks"]:
        for clip_index, clip in enumerate(track["clips"], start=1):
            if not (clip["selected"] and clip["media"]):
                continue
            clip = dict(
                clip,
                start=int(clip["start"]),
                end=int(clip["end"]),
                trackIndex=track["index"],
            )
            media_ticks_per_frame = (
                int(clip["media"]["ticksPerFrame"]) or ticks_per_frame
            )
            selected.append((clip, ClipInfo(
                uid=clip["nodeId"],
                name=slugify_string(clip["name"]),
                index=clip_index,
                track_name=slugify_string(track["name"]),
                track_index=track["index"] + 1,
                sequence_name=slugify_string(sequence["name"]),
                timeline_in=clip["start"] // ticks_per_frame,
                timeline_out=clip["end"] // ticks_per_frame - 1,
                source_in=int(clip["inPoint"]) // media_ticks_per_frame,
                source_out=(
                    int(clip["outPoint"]) // media_ticks_per_frame - 1
                ),
            )))
    selected.sort(key=lambda item: (
        hero_track is not None and item[1].track_name != hero_track,
        item[1].timeline_in,
        item[1].track_index,
    ))
    return selected


def get_instance_clip(instance) -> otio.schema.Clip:
    """OTIO clip of an editorial publish instance."""
    otio_clip = find_clip(instance.context.data["otioTimeline"], instance.data)
    if otio_clip is None:
        raise PublishError(
            f"Clip '{instance.data['clipName']}' of "
            f"{instance.data['label']} is not in the sequence.",
            description=(
                "The clip was renamed or removed. Create the shot again "
                "with 'Create Publishable Clip', or remove the instance."
            ),
        )
    return otio_clip


def get_shot_data(instance) -> dict[str, Any]:
    """Data of the shot of a plate or audio publish instance."""
    shared = instance.context.data.get("editorialSharedData", {})
    shot_data = shared.get(instance.data["parent_instance_id"])
    if shot_data is None:
        raise PublishError(
            f"There is no enabled shot for {instance.data['label']}.",
            description="Enable the shot instance of the plate or audio.",
        )
    return shot_data
