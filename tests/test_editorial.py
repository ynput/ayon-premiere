"""OTIO export, clip lookup and shot names of `ayon_premiere.editorial`.

The sequence data is `getSequenceData` output of a Premiere 2025 test edit
at 25 fps: movies with embedded timecode and a PNG sequence 1001-1100.
"""
import opentimelineio as otio
import pytest
from ayon_api import slugify_string
from ayon_editorial.shots.hierarchy import ShotHierarchySolver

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


def test_find_clip_nearest_start(sequence):
    timeline = editorial.build_timeline(sequence)
    key = editorial.get_clip_key(
        sequence, 0, sequence["videoTracks"][0]["clips"][1])

    clip = editorial.find_clip(timeline, dict(key, clipStart=55))

    assert clip.range_in_parent().start_time.to_frames() == 60


def test_find_clip_moved_to_other_track(sequence):
    timeline = editorial.build_timeline(sequence)
    key = editorial.get_clip_key(
        sequence, 0, sequence["videoTracks"][1]["clips"][0])

    clip = editorial.find_clip(timeline, key)

    assert clip.name == "plateD.1001.png"
    assert editorial.find_clip(timeline, dict(key, clipName="gone")) is None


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
        (tmp_path / f"plate{frame}.exr").touch()
    file_sequence = editorial._get_file_sequence(
        f"{tmp_path}/plate1001.exr", 10, {})

    assert file_sequence.start_frame == 1001
    assert file_sequence.name_prefix == "plate"


def test_numbered_still_is_not_a_sequence(tmp_path):
    # Premiere's 125 frames still duration, 10 frames on disk
    for frame in range(1, 11):
        (tmp_path / f"render.{frame:04d}.png").touch()

    assert editorial._get_file_sequence(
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
    timeline = editorial.build_timeline(sequence)

    assert editorial.find_clip(timeline, hero_key).range_in_parent() \
        .start_time.to_frames() == 0
    assert editorial.find_clip(timeline, follower_key).range_in_parent() \
        .start_time.to_frames() == 60


def test_available_handles_scale_with_speed(sequence):
    # Media 90000-90149; 50 record frames from source frame 90070
    clip = sequence["videoTracks"][0]["clips"][0]
    clip["inPoint"] = ticks(140)  # retimed frames: 70 media frames at 0.5
    clip["speed"] = 0.5
    otio_clip = editorial.build_timeline(sequence) \
        .video_tracks()[0].find_clips()[0]

    # 70 media frames before, 150 - 70 - 25 = 55 after, at half speed
    assert editorial.get_available_handles(otio_clip) == (140, 110)


def test_available_handles(sequence):
    otio_clip = editorial.build_timeline(sequence) \
        .video_tracks()[0].find_clips()[0]

    assert editorial.get_available_handles(otio_clip) == (10, 90)


def test_adjacent_audio_between_frames_has_no_gap(sequence):
    media = sequence["audioTracks"][0]["clips"][0]["media"]
    clips = []
    end = 0
    for index in range(10):
        clip = make_clip(f"part{index}", 0, 1, 0, media)
        clip["start"] = str(end)
        end += round(7.3 * TPF)
        clip["end"] = str(end)
        clips.append(clip)
    sequence["audioTracks"][0]["clips"] = clips
    track = editorial.build_timeline(sequence).audio_tracks()[0]

    assert len(track) == 10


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
    "clipVariant": "main",
}


def solve(sequence, options, hero_track=None):
    """Shots of the selected clips, as `CreateShotClip.create` solves them."""
    solver = ShotHierarchySolver(
        dict(options, vSyncTrack=hero_track or ""),
        slugify_string(sequence["name"]),
        [track["name"] for track in sequence["videoTracks"]],
    )
    return [
        solver.solve(clip_info, index).data | {"clipName": clip["name"]}
        for index, (clip, clip_info) in enumerate(
            editorial.get_selected_clips(sequence, hero_track))
    ]


def select_all(sequence):
    for track in sequence["videoTracks"]:
        for clip in track["clips"]:
            clip["selected"] = True


def test_selected_clips(sequence):
    sequence["name"] = "edit v1"
    select_all(sequence)
    selected = editorial.get_selected_clips(sequence)

    assert [(clip["name"], info.track_index) for clip, info in selected] == [
        ("clipA.mov", 1), ("clipA.mov", 1), ("plateD.1001.png", 2)]
    clip, info = selected[1]
    assert (info.name, info.track_name, info.sequence_name) == (
        "clipA_mov", "Video_1", "edit_v1")
    assert (info.index, info.timeline_in, info.timeline_out) == (2, 60, 79)
    assert clip["trackIndex"] == 0


def test_shot_counter_and_rename(sequence):
    select_all(sequence)
    shots = solve(sequence, OPTIONS)

    assert [shot["folderPath"] for shot in shots] == [
        "/shots/sq01/Video_1sq01sh010",
        "/shots/sq01/Video_1sq01sh020",
        "/shots/sq01/Video_2sq01sh030",
    ]
    assert shots[0]["parents"] == [
        {"entity_type": "folder", "folder_type": "folder",
         "entity_name": "shots"},
        {"entity_type": "sequence", "folder_type": "sequence",
         "entity_name": "sq01"},
    ]
    assert shots[0]["productName"] == "plateMain"


def test_shot_keeps_slugified_clip_name(sequence):
    sequence["videoTracks"][0]["clips"][0]["name"] = "Director's cut \\ v2"
    sequence["videoTracks"][0]["clips"][0]["selected"] = True
    shot, = solve(sequence, dict(OPTIONS, clipRename=False))

    assert shot["folderPath"] == "/shots/sq01/Directors_cut_v2"


def test_shot_unknown_token(sequence):
    select_all(sequence)
    with pytest.raises(ValueError, match="Unknown token"):
        solve(sequence, dict(OPTIONS, clipName="{nope}"))


def test_vertical_sync_follower_takes_hero_shot(sequence):
    plate = sequence["videoTracks"][1]["clips"][0]
    plate["end"] = ticks(80)
    select_all(sequence)
    selected = editorial.get_selected_clips(sequence, "Video_1")
    shots = solve(sequence, dict(OPTIONS, vSyncOn=True), "Video_1")

    assert [info.track_index for _, info in selected] == [1, 1, 2]
    assert shots[2]["folderPath"] == shots[1]["folderPath"]
    assert shots[2]["heroTrack"] is False
    assert shots[2]["productName"] == "plateMain2"
