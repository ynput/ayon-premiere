"""Publish timeline clips as shots with their plates, as Hiero and Resolve.

'Create Publishable Clip' makes a shot, a plate and optionally an audio
instance per clip selected in the active sequence, through hidden
creators that own them. Clips can't hold data, the instances are stored
with the other AYON metadata and find their clip by sequence, track and
name (see `editorial.find_clip`).

The settings, attributes, shot names and instance data are ayon-editorial's
clip creator, Premiere reads the clips and renames them.
"""
from __future__ import annotations

from ayon_api import slugify_string
from ayon_editorial.create.mixins import (
    ClipCreatorMixin,
    ClipInstanceCreatorMixin,
    ShotInstanceCreatorMixin,
)
from ayon_editorial.shots.hierarchy import ShotHierarchySolver
from ayon_editorial.shots.instances import link_parent_instance
from ayon_editorial.shots.options import supported_attribute_keys

from ayon_core.pipeline.create import (
    CreatedInstance,
    Creator,
    CreatorError,
    HiddenCreator,
    ParentFlags,
)

from ayon_premiere import editorial
from ayon_premiere.api import get_stub
from ayon_premiere.api.pipeline import cache_and_get_instances

HOST_NAME = "premiere"
SHOT_CREATOR = "io.ayon.creators.premiere.shot"
PLATE_CREATOR = "io.ayon.creators.premiere.plate"
AUDIO_CREATOR = "io.ayon.creators.premiere.audio"
CLIP_CREATORS = {SHOT_CREATOR, PLATE_CREATOR, AUDIO_CREATOR}

# Shared creator and shot attributes that Premiere does not implement
UNSUPPORTED_ATTRIBUTES = {
    "use_selection",
    "plate_product_type",
    "sourceResolution",
    "useSourceResolution",
    "fps",
    "includeHandles",
    "retimedHandles",
    "retimedFramerange",
}


class _ClipInstanceCreator(HiddenCreator):
    """Instances of one clip, made by 'Create Publishable Clip'."""

    skip_discovery = True
    settings_category = "premiere"

    def create(self, instance_data, source_data=None):
        instance = CreatedInstance(
            product_base_type=self.product_base_type,
            product_type=self.product_base_type,
            product_name=instance_data["productName"],
            data=instance_data,
            creator=self,
        )
        self._add_instance(instance)
        return instance

    def collect_instances(self):
        for instance_data in cache_and_get_instances(self):
            if instance_data.get("creator_identifier") == self.identifier:
                self._add_instance(
                    CreatedInstance.from_existing(instance_data, self)
                )

    def update_instances(self, update_list):
        self.host.write_instances(
            [instance.data_to_store() for instance, _ in update_list]
        )

    def remove_instances(self, instances):
        self.host.remove_instances(
            [instance.data["instance_id"] for instance in instances]
        )
        for instance in instances:
            self._remove_instance_from_context(instance)

    def _add_instance(self, instance):
        # The shot folder is created when publishing.
        instance.transient_data["has_promised_context"] = True
        parent_id = instance.get("parent_instance_id")
        if parent_id:
            instance.set_parent(
                parent_id,
                ParentFlags.share_active | ParentFlags.parent_lifetime,
            )
        self._add_instance_to_context(instance)


class ShotInstanceCreator(ShotInstanceCreatorMixin, _ClipInstanceCreator):
    host_name = HOST_NAME
    identifier = SHOT_CREATOR
    label = "Editorial Shot"
    product_base_type = "shot"
    product_type = product_base_type

    def get_instance_attr_defs(self):
        attr_defs = super().get_instance_attr_defs()
        for attr_def in attr_defs:
            if attr_def.key in UNSUPPORTED_ATTRIBUTES:
                attr_def.visible = False
        return attr_defs


class _PlateAudioInstanceCreator(
    ClipInstanceCreatorMixin, _ClipInstanceCreator
):
    skip_discovery = True
    host_name = HOST_NAME

    _track_names = None

    def get_video_track_names(self):
        if self._track_names is None:
            self._track_names = get_stub().get_video_track_names()
        return self._track_names


class PlateInstanceCreator(_PlateAudioInstanceCreator):
    identifier = PLATE_CREATOR
    label = "Editorial Plate"
    product_base_type = "plate"
    product_type = product_base_type


class AudioInstanceCreator(_PlateAudioInstanceCreator):
    identifier = AUDIO_CREATOR
    label = "Editorial Audio"
    product_base_type = "audio"
    product_type = product_base_type


class CreateShotClip(ClipCreatorMixin, Creator):
    """Publish the clips selected in the timeline as shots."""

    host_name = HOST_NAME
    supported_attributes = (
        supported_attribute_keys(HOST_NAME) - UNSUPPORTED_ATTRIBUTES
    )
    creator_ids = {
        "shot": SHOT_CREATOR,
        "plate": PLATE_CREATOR,
        "audio": AUDIO_CREATOR,
    }
    identifier = "io.ayon.creators.premiere.clip"
    label = "Create Publishable Clip"
    product_base_type = "editorial"
    product_type = product_base_type
    icon = "film"
    default_variants = ["Main"]
    detailed_description = """
Publishing clips as plates and audio of new shots to the project, or
updating already created ones, from the clips selected in the active
sequence. Publishing also stores an OTIO file of the sequence with the
workfile.
"""
    create_allow_thumbnail = False

    def get_video_track_names(self):
        return get_stub().get_video_track_names()

    def create(self, product_name, instance_data, pre_create_data):
        stub = get_stub()
        try:
            sequence = stub.get_sequence_data()
        except ValueError as exc:
            raise CreatorError(
                f"Can't read the active sequence: {exc}"
            ) from exc

        pre_create_data = self.prepare_pre_create_data(pre_create_data)
        # The track names of the clips are slugified
        hero_track = slugify_string(pre_create_data.get("vSyncTrack") or "")
        selected = editorial.get_selected_clips(
            sequence, hero_track if pre_create_data["vSyncOn"] else None)
        if not selected:
            raise CreatorError("Select the clips to publish in the Timeline.")

        solver = ShotHierarchySolver(
            dict(pre_create_data, vSyncTrack=hero_track),
            slugify_string(sequence["name"]),
            [track["name"] for track in sequence["videoTracks"]],
        )
        solved = []
        for clip, clip_info in selected:
            try:
                solution = solver.solve(clip_info, len(solved))
            except ValueError as exc:
                raise CreatorError(str(exc)) from exc
            # None for a clip of the reviewable source track
            if solution is not None:
                solved.append((clip, clip_info, solution))

        previous = self._get_previous_instances(
            sequence, [clip for clip, _, _ in solved])
        names_by_node_id = {
            clip["nodeId"]: solution.new_clip_name
            for clip, _, solution in solved
            if solution.new_clip_name
        }
        if names_by_node_id:
            stub.rename_track_items(sequence["sequenceID"], names_by_node_id)
        # The write below removes them from the workfile
        for instance in previous:
            self._remove_instance_from_context(instance)

        instances = []
        shots = {}
        for clip, clip_info, solution in solved:
            clip_key = editorial.get_clip_key(
                sequence,
                clip["trackIndex"],
                dict(clip, name=names_by_node_id.get(
                    clip["nodeId"], clip["name"])),
            )
            sub_instances = self.make_clip_instances(
                clip_info,
                {**solution.data, **clip_key, "newHierarchyIntegration": True},
                pre_create_data,
            )
            for creator_id, data in sub_instances.items():
                if creator_id != SHOT_CREATOR:
                    link_parent_instance(data, shots[data["folderPath"]])
                instance = self.create_context.creators[creator_id].create(
                    data)
                if creator_id == SHOT_CREATOR:
                    shots[data["folderPath"]] = instance
                instances.append(instance)

        # One write, replacing the previous instances of the clips
        self.host.write_instances(
            [instance.data_to_store() for instance in instances],
            remove_ids=[instance.id for instance in previous],
        )

    def _get_previous_instances(self, sequence, clips):
        """Existing instances of the clips; they are made again."""
        keys = {
            (clip["trackIndex"], clip["name"],
             clip["start"] // int(sequence["ticksPerFrame"]))
            for clip in clips
        }
        return [
            instance for instance in self.create_context.instances
            if instance.creator_identifier in CLIP_CREATORS
            and instance.get("sequenceID") == sequence["sequenceID"]
            and (
                instance.get("trackIndex"),
                instance.get("clipName"),
                instance.get("clipStart"),
            ) in keys
        ]

    def collect_instances(self):
        """The hidden shot, plate and audio creators collect instances."""

    def update_instances(self, update_list):
        """The hidden shot, plate and audio creators store instances."""

    def remove_instances(self, instances):
        """The hidden shot, plate and audio creators remove instances."""
