"""OTIO export of `ayon_premiere.editorial`.

The sequence data is `getSequenceData` output of a Premiere 2025 test edit
at 25 fps: movies with embedded timecode and a PNG sequence 1001-1100.
"""
import opentimelineio as otio
import pytest

from ayon_premiere import editorial

TPF = 10160640000  # ticks per frame at 25 fps


def ticks(frames):
    return str(round(frames * TPF))


def make_clip(name, start, end, in_point, media, speed=1, selected=False):
    return {
        "name": name,
        "nodeId": "000f4245",
        "start": ticks(start),
        "end": ticks(end),
        "inPoint": ticks(in_point),
        "outPoint": ticks(in_point + (end - start) * speed),
        "speed": speed,
        "reversed": False,
        "disabled": False,
        "selected": selected,
        "media": media,
    }


def make_media(path, media_start, duration):
    return {
        "name": path.rsplit("/", 1)[-1],
        "path": path,
        "isSequence": False,
        "isOffline": False,
        "ticksPerFrame": str(TPF),
        "mediaStart": ticks(media_start),
        "mediaDuration": ticks(duration),
    }


@pytest.fixture
def sequence(tmp_path):
    plate_dir = tmp_path / "plateD"
    plate_dir.mkdir(exist_ok=True)
    for frame in range(1001, 1101):
        (plate_dir / f"plateD.{frame}.png").touch()
    movie = make_media("C:/media/clipA.mov", 90000, 150)
    plate = make_media(f"{plate_dir.as_posix()}/plateD.1001.png", 0, 100)
    return {
        "name": "edit v1",
        "sequenceID": "7b001faf-870c-411c-a9bd-d8e826f64a0e",
        "ticksPerFrame": str(TPF),
        "zeroPoint": "0",
        "width": 1920,
        "height": 1080,
        "pixelAspectRatio": "1:1",
        "videoTracks": [
            {"name": "Video 1", "index": 0, "clips": [
                make_clip("clipA.mov", 0, 50, 10, movie),
                make_clip("clipA.mov", 60, 80, 100, movie),
            ]},
            {"name": "Video 2", "index": 1, "clips": [
                make_clip("plateD.1001.png", 60, 100, 5, plate),
            ]},
        ],
        "audioTracks": [
            {"name": "Audio 1", "index": 0, "clips": [
                make_clip("clipA.mov", 0, 50, 10, movie),
            ]},
        ],
    }


def test_movie_ranges_in_media_timecode(sequence):
    timeline = editorial.build_timeline(sequence)
    clip = timeline.video_tracks()[0].find_clips()[0]

    assert clip.source_range == otio.opentime.TimeRange(
        otio.opentime.RationalTime(90010, 25),
        otio.opentime.RationalTime(50, 25),
    )
    assert clip.available_range() == otio.opentime.TimeRange(
        otio.opentime.RationalTime(90000, 25),
        otio.opentime.RationalTime(150, 25),
    )
    assert clip.media_reference.target_url == "C:/media/clipA.mov"


def test_gaps_keep_record_positions(sequence):
    timeline = editorial.build_timeline(sequence)
    first, second = timeline.video_tracks()[0].find_clips()

    assert second.range_in_parent().start_time.to_frames() == 60
    assert timeline.video_tracks()[1].find_clips()[0].range_in_parent() \
        .start_time.to_frames() == 60


def test_image_sequence_numbered_from_first_file(sequence):
    timeline = editorial.build_timeline(sequence)
    clip = timeline.video_tracks()[1].find_clips()[0]
    reference = clip.media_reference

    assert isinstance(reference, otio.schema.ImageSequenceReference)
    assert (reference.name_prefix, reference.name_suffix) == (
        "plateD.", ".png")
    assert reference.start_frame == 1001
    assert reference.frame_zero_padding == 4
    assert clip.source_range.start_time.to_frames() == 1006
    assert clip.available_range().start_time.to_frames() == 1001


def test_retimed_clip_source_in_is_scaled(sequence):
    # Premiere reports the in point of a retimed clip in retimed frames
    clip_data = sequence["videoTracks"][0]["clips"][0]
    clip_data["speed"] = 2
    timeline = editorial.build_timeline(sequence)
    clip = timeline.video_tracks()[0].find_clips()[0]

    assert clip.source_range.start_time.to_frames() == 90020
    assert clip.source_range.duration.to_frames() == 50
    assert clip.effects[0].time_scalar == 2


def test_audio_in_sequence_rate(sequence):
    timeline = editorial.build_timeline(sequence)
    clip = timeline.audio_tracks()[0].find_clips()[0]

    assert isinstance(clip.media_reference, otio.schema.ExternalReference)
    assert clip.source_range.start_time.rate == 25


def test_timeline_metadata(sequence):
    sequence["zeroPoint"] = ticks(90000)
    timeline = editorial.build_timeline(sequence)

    assert timeline.global_start_time.to_frames() == 90000
    assert timeline.metadata["premiere"]["sequenceID"] == (
        sequence["sequenceID"])


def test_mixed_rate_media_keeps_record_frames(sequence):
    # 24 fps movie in the 25 fps sequence
    clip = sequence["videoTracks"][0]["clips"][0]
    clip["inPoint"] = str(10 * 254016000000 // 24)
    clip["media"]["ticksPerFrame"] = str(254016000000 // 24)
    clip["media"]["mediaStart"] = str(86400 * 254016000000 // 24)
    timeline = editorial.build_timeline(sequence)
    first, second = timeline.video_tracks()[0].find_clips()

    assert first.range_in_parent().duration.to_frames() == 50
    assert second.range_in_parent().start_time.to_frames() == 60
    assert first.available_range().start_time.rate == 24
    # 10 frames in at 24 fps, in the sequence rate
    assert first.source_range.start_time.rescaled_to(24).value == 86410


def test_frame_number_without_dot(tmp_path):
    for frame in range(1001, 1011):
        (tmp_path / f"plate_{frame}.exr").touch()
    collection, digits = editorial._get_file_sequence(
        f"{tmp_path}/plate_1001.exr", 10, {})

    assert digits == "1001"
    assert collection.head == "plate_"


def test_numbered_still_is_not_a_sequence(tmp_path):
    # Premiere's 125 frames still duration, 10 frames on disk
    for frame in range(1, 11):
        (tmp_path / f"render.{frame:04d}.png").touch()

    assert editorial._get_file_sequence(
        f"{tmp_path}/render.0005.png", 125, {}) is None
