"""Editorial: OTIO timeline of a sequence, clip lookup and shot names.

`build_timeline` converts the output of `getSequenceData` (hostscript.jsx)
to OpenTimelineIO the way ayon-core's editorial plugins expect it: source
ranges at the media's timecode (in the sequence rate, as the record
frames), image sequences as `ImageSequenceReference` numbered from their
first file.

`solve_shot` is the shot naming of ayon-editorial's `ShotHierarchySolver`
(itself Hiero's `PublishClip`), trimmed to what Premiere uses. Replace it
by ayon-editorial once that is released.
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

import clique
import opentimelineio as otio
from ayon_api import slugify_string

from ayon_core.pipeline import PublishError

# Premiere's time unit
TICKS_PER_SECOND = 254016000000

# Folder type of each hierarchy token (`{track}` makes a sequence folder).
FOLDER_TYPES = {
    "shot": "shot",
    "folder": "folder",
    "episode": "episode",
    "sequence": "sequence",
    "track": "sequence",
}
HIERARCHY_KEYS = ("folder", "episode", "sequence", "track", "shot")

_PARENT_TOKEN = re.compile(r"\{([A-Za-z_]*?)\}")
_HASHES = re.compile(r"#+")
_VIDEO_SIZE = re.compile(r"(\d+)\s*x\s*(\d+)")
# Frame number right before the extension: `name.1001.exr`, `name1001.png`
_FRAME_NUMBER = r"(?P<index>(?P<padding>0*)\d+)\.\D+\d?$"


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
    source_start = media_start + (
        int(clip_data["inPoint"]) / media_ticks_per_frame
        * abs(clip_data["speed"])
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


def _format(template: str, data: dict[str, Any], what: str) -> str:
    try:
        return str(template).format(**data)
    except (KeyError, IndexError) as exc:
        raise ValueError(
            f"Unknown token {exc} in {what} '{template}'. "
            f"Known: {sorted(data)}"
        ) from exc


def solve_shot(
    options: dict[str, Any],
    sequence_name: str,
    clip_name: str,
    clip_index: int,
    track_name: str,
    track_index: int,
    rename_index: int,
) -> dict[str, Any]:
    """Solve the shot folder of one clip.

    Args:
        options: Creator options: `hierarchy`, `clipRename`, `clipName`,
            `countFrom`, `countSteps` and the hierarchy tokens `folder`,
            `episode`, `sequence`, `track` and `shot`.
        sequence_name: Name of the sequence, the `_sequence_` token.
        clip_name: Name of the clip, the `_clip_` token.
        clip_index: Index of the clip on its track, `_clipIndex_`.
        track_name: Name of the clip's track, `_track_`.
        track_index: Index of the clip's track, `_trackIndex_`.
        rename_index: Position of the clip in the creator run, the step of
            the shot counter.

    Folder names are slugified as 'Extract Hierarchy To AYON' names the
    folders it creates: a shot name that differs would not find its folder.

    Returns:
        `folderPath`, `folderName`, `hierarchy`, `hierarchyData` and
        `parents` (as `CollectHierarchy` of ayon-core reads them), and
        `newClipName`: the name to give the clip (its shot), or None.

    Raises:
        ValueError: A template has an unknown token.
    """
    clip_name = slugify_string(clip_name)
    default_data = {
        "_folder_": "shots",
        "_sequence_": slugify_string(sequence_name),
        "_track_": slugify_string(track_name),
        "_clip_": clip_name,
        "_trackIndex_": track_index,
        "_clipIndex_": clip_index,
    }
    hierarchy = options["hierarchy"]
    hierarchy_data = {key: options[key] for key in HIERARCHY_KEYS}

    # `#` runs are the shot counter, padded to the run length
    formatting = dict(default_data)
    formatting["shot"] = (
        options["countFrom"] + options["countSteps"] * rename_index
    )
    formatted = {}
    for key, value in hierarchy_data.items():
        value = _HASHES.sub(lambda m: "{shot:0>%d}" % len(m.group(0)), value)
        formatted[key] = _format(value, formatting, f"{key} option")

    fill_data = dict(default_data)
    fill_data.update(formatted)
    parents = _get_parents(hierarchy, fill_data)
    hierarchy_filled = "/".join(parent["entity_name"] for parent in parents)

    new_clip_name = None
    if options["clipRename"]:
        folder_name = slugify_string(
            _format(options["clipName"], fill_data, "clipName"))
        new_clip_name = folder_name
    else:
        folder_name = clip_name
    formatted["shot"] = folder_name

    return {
        "folderPath": f"/{hierarchy_filled}/{folder_name}",
        "folderName": folder_name,
        "hierarchy": hierarchy_filled,
        "hierarchyData": formatted,
        "parents": parents,
        "newClipName": new_clip_name,
    }


def _get_parents(
    hierarchy: str, fill_data: dict[str, Any]
) -> list[dict[str, str]]:
    """One parent folder per segment of the hierarchy template."""
    parents = []
    for template in hierarchy.split("/"):
        tokens = _PARENT_TOKEN.findall(template)
        token = tokens[-1].strip("_") if tokens else "folder"
        folder_type = FOLDER_TYPES.get(token)
        if not folder_type:
            raise ValueError(
                f"Missing folder type for `{token}`. "
                f"Valid types are: {list(FOLDER_TYPES)}"
            )
        parents.append({
            "entity_type": "folder",
            "folder_type": folder_type,
            "entity_name": slugify_string(
                _format(template, fill_data, "hierarchy")),
        })
    return parents
