"""OTIO export (`ayon_premiere.otio`), clip lookup and shot names
(`ayon_premiere.editorial`).

The sequence data is `getSequenceData` output of a Premiere 2025 test edit
at 25 fps: movies with embedded timecode and a PNG sequence 1001-1100.
"""
import opentimelineio as otio
import pytest

from ayon_premiere import editorial
from ayon_premiere.otio import premiere_export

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
    timeline = premiere_export.build_timeline(sequence)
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
    timeline = premiere_export.build_timeline(sequence)
    first, second = timeline.video_tracks()[0].find_clips()

    assert second.range_in_parent().start_time.to_frames() == 60
    assert timeline.video_tracks()[1].find_clips()[0].range_in_parent() \
        .start_time.to_frames() == 60


def test_image_sequence_numbered_from_first_file(sequence):
    timeline = premiere_export.build_timeline(sequence)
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
    timeline = premiere_export.build_timeline(sequence)
    clip = timeline.video_tracks()[0].find_clips()[0]

    assert clip.source_range.start_time.to_frames() == 90020
    assert clip.source_range.duration.to_frames() == 50
    assert clip.effects[0].time_scalar == 2


def test_retimed_clip_source_in_on_whole_frame(sequence):
    # Premiere 2026 at 166.667%: the in point is 41 media frames, reported
    # in retimed ticks. ayon-core floors the source start.
    clip_data = sequence["videoTracks"][0]["clips"][0]
    clip_data["speed"] = 1.66667
    clip_data["inPoint"] = "249951244097"
    timeline = premiere_export.build_timeline(sequence)
    clip = timeline.video_tracks()[0].find_clips()[0]

    assert clip.source_range.start_time.to_frames() == 90041


def test_audio_in_sequence_rate(sequence):
    timeline = premiere_export.build_timeline(sequence)
    clip = timeline.audio_tracks()[0].find_clips()[0]

    assert isinstance(clip.media_reference, otio.schema.ExternalReference)
    assert clip.source_range.start_time.rate == 25


def test_timeline_metadata(sequence):
    sequence["zeroPoint"] = ticks(90000)
    timeline = premiere_export.build_timeline(sequence)

    assert timeline.global_start_time.to_frames() == 90000
    assert timeline.metadata["premiere"]["sequenceID"] == (
        sequence["sequenceID"])


def test_media_resolution(sequence):
    media = sequence["videoTracks"][0]["clips"][0]["media"]
    media.update({"videoInfo": "3840 x 2160 (1,0)", "pixelAspect": 2})
    timeline = premiere_export.build_timeline(sequence)
    video_1, video_2 = timeline.video_tracks()

    assert video_1[0].metadata["premiere"]["width"] == 3840
    assert video_1[0].metadata["premiere"]["height"] == 2160
    assert video_1[0].metadata["premiere"]["pixelAspect"] == 2.0
    # No 'Video Info': unknown, the sequence resolution is used
    assert "width" not in video_2[1].metadata["premiere"]


def test_find_clip_nearest_start(sequence):
    timeline = premiere_export.build_timeline(sequence)
    key = editorial.get_clip_key(
        sequence, 0, sequence["videoTracks"][0]["clips"][1])

    clip = editorial.find_clip(timeline, dict(key, clipStart=55))

    assert clip.range_in_parent().start_time.to_frames() == 60


def test_find_clip_moved_to_other_track(sequence):
    timeline = premiere_export.build_timeline(sequence)
    key = editorial.get_clip_key(
        sequence, 0, sequence["videoTracks"][1]["clips"][0])

    clip = editorial.find_clip(timeline, key)

    assert clip.name == "plateD.1001.png"
    assert editorial.find_clip(timeline, dict(key, clipName="gone")) is None


OPTIONS = {
    "hierarchy": "{folder}/{sequence}",
    "clipRename": True,
    "clipName": "{track}{sequence}{shot}",
    "countFrom": 10,
    "countSteps": 10,
    "folder": "shots",
    "episode": "ep01",
    "sequence": "sq01",
    "track": "{_track_}",
    "shot": "sh###",
}


def test_solve_shot_counter_and_rename():
    shot = editorial.solve_shot(
        OPTIONS, "edit v1", "clipA.mov", 1, "Video 1", 1, rename_index=2)

    assert shot["folderPath"] == "/shots/sq01/Video_1sq01sh030"
    assert shot["newClipName"] == "Video_1sq01sh030"
    assert shot["parents"] == [
        {"entity_type": "folder", "folder_type": "folder",
         "entity_name": "shots"},
        {"entity_type": "folder", "folder_type": "sequence",
         "entity_name": "sq01"},
    ]


def test_solve_shot_keeps_clip_name():
    shot = editorial.solve_shot(
        dict(OPTIONS, clipRename=False), "edit", "my clip.mov", 1,
        "Video 1", 1, rename_index=0)

    assert shot["folderPath"] == "/shots/sq01/my_clip_mov"
    assert shot["newClipName"] is None


def test_solve_shot_unknown_token():
    with pytest.raises(ValueError, match="Unknown token"):
        editorial.solve_shot(
            dict(OPTIONS, clipName="{nope}"), "edit", "clip", 1,
            "Video 1", 1, rename_index=0)


def test_solve_shot_sanitizes_clip_name():
    shot = editorial.solve_shot(
        dict(OPTIONS, clipRename=False), "edit", "Director's cut \\ v2",
        1, "Video 1", 1, rename_index=0)

    assert shot["folderPath"] == "/shots/sq01/Directors_cut_v2"


def test_mixed_rate_media_keeps_record_frames(sequence):
    # 24 fps movie in the 25 fps sequence
    clip = sequence["videoTracks"][0]["clips"][0]
    clip["inPoint"] = str(10 * 254016000000 // 24)
    clip["media"]["ticksPerFrame"] = str(254016000000 // 24)
    clip["media"]["mediaStart"] = str(86400 * 254016000000 // 24)
    timeline = premiere_export.build_timeline(sequence)
    first, second = timeline.video_tracks()[0].find_clips()

    assert first.range_in_parent().duration.to_frames() == 50
    assert second.range_in_parent().start_time.to_frames() == 60
    assert first.available_range().start_time.rate == 24
    # 10 frames in at 24 fps, in the sequence rate
    assert first.source_range.start_time.rescaled_to(24).value == 86410


def test_frame_number_without_dot(tmp_path):
    for frame in range(1001, 1011):
        (tmp_path / f"plate_{frame}.exr").touch()
    collection, digits = premiere_export._get_file_sequence(
        f"{tmp_path}/plate_1001.exr", 10, {})

    assert digits == "1001"
    assert collection.head == "plate_"


def test_numbered_still_is_not_a_sequence(tmp_path):
    # Premiere's 125 frames still duration, 10 frames on disk
    for frame in range(1, 11):
        (tmp_path / f"render.{frame:04d}.png").touch()

    assert premiere_export._get_file_sequence(
        f"{tmp_path}/render.0005.png", 125, {}) is None


def test_find_clip_tells_shot_clips_apart(sequence):
    # A follower plate renamed to its hero's shot name
    hero = sequence["videoTracks"][0]["clips"][0]
    follower = sequence["videoTracks"][1]["clips"][0]
    follower["name"] = hero["name"]
    hero_key = editorial.get_clip_key(sequence, 0, hero)
    follower_key = editorial.get_clip_key(sequence, 1, follower)
    # A video track added below both
    sequence["videoTracks"].insert(
        0, {"name": "Video 0", "index": 0, "clips": []})
    timeline = premiere_export.build_timeline(sequence)

    assert editorial.find_clip(timeline, hero_key).range_in_parent() \
        .start_time.to_frames() == 0
    assert editorial.find_clip(timeline, follower_key).range_in_parent() \
        .start_time.to_frames() == 60


def test_solve_shot_sanitizes_templates():
    shot = editorial.solve_shot(
        dict(OPTIONS, sequence="sq 01", clipName="{sequence}-{shot}"),
        "edit", "clip", 1, "Video 1", 1, rename_index=0)

    assert shot["folderPath"] == "/shots/sq_01/sq_01_sh010"
    assert shot["newClipName"] == "sq_01_sh010"
    assert shot["parents"][1]["entity_name"] == "sq_01"


def test_available_handles_scale_with_speed(sequence):
    # Media 90000-90149; 50 record frames from source frame 90070
    clip = sequence["videoTracks"][0]["clips"][0]
    clip["inPoint"] = ticks(140)  # retimed frames: 70 media frames at 0.5
    clip["speed"] = 0.5
    otio_clip = premiere_export.build_timeline(sequence) \
        .video_tracks()[0].find_clips()[0]

    # 70 media frames before, 150 - 70 - 25 = 55 after, at half speed
    assert editorial.get_available_handles(otio_clip) == (140, 110)


def test_available_handles(sequence):
    otio_clip = premiere_export.build_timeline(sequence) \
        .video_tracks()[0].find_clips()[0]

    assert editorial.get_available_handles(otio_clip) == (10, 90)
