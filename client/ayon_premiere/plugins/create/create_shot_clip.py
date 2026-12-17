"""Publish timeline clips as shots with their plates, as Hiero and Resolve.

'Create Publishable Clip' makes a shot, a plate and optionally an audio
instance per clip selected in the active sequence, through hidden
creators that own them. Clips can't hold data, the instances are stored
with the other AYON metadata and find their clip by sequence, track and
name (see `editorial.find_clip`).
"""
from __future__ import annotations

import copy

from ayon_api import slugify_string

from ayon_core.lib import BoolDef, EnumDef, NumberDef, TextDef, UILabelDef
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

SHOT_CREATOR = "io.ayon.creators.premiere.shot"
PLATE_CREATOR = "io.ayon.creators.premiere.plate"
AUDIO_CREATOR = "io.ayon.creators.premiere.audio"
CLIP_CREATORS = {SHOT_CREATOR, PLATE_CREATOR, AUDIO_CREATOR}

TOKENS_HELP = """
Usable tokens:
    {_clip_}: name of used clip
    {_track_}: name of parent track layer
    {_sequence_}: name of parent sequence"""


class _ClipInstanceCreator(HiddenCreator):
    """Instances of one clip, made by 'Create Publishable Clip'."""

    skip_discovery = True
    settings_category = "premiere"

    def create(self, instance_data, source_data=None):
        instance = CreatedInstance(
            product_base_type=self.product_base_type,
            product_type=instance_data["productType"],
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


class ShotInstanceCreator(_ClipInstanceCreator):
    identifier = SHOT_CREATOR
    label = "Editorial Shot"
    product_base_type = "shot"
    product_type = product_base_type

    def get_instance_attr_defs(self):
        return [
            NumberDef(
                "workfileFrameStart",
                label="Workfiles Start Frame",
                default=1001,
            ),
            NumberDef("handleStart", label="Handle start (head)", default=0),
            NumberDef("handleEnd", label="Handle end (tail)", default=0),
            BoolDef(
                "useSourceResolution",
                label="Source resolution",
                tooltip="Resolution of the clip's media, else the sequence's",
                default=False,
            ),
        ]


class PlateInstanceCreator(_ClipInstanceCreator):
    identifier = PLATE_CREATOR
    label = "Editorial Plate"
    product_base_type = "plate"
    product_type = product_base_type

    _review_sources = None

    def register_callbacks(self):
        self.create_context.add_value_changed_callback(self._on_value_change)

    def _on_value_change(self, event):
        for item in event["changes"]:
            instance = item["instance"]
            if (
                instance is None
                or instance.creator_identifier != self.identifier
            ):
                continue
            changes = item["changes"].get("creator_attributes", {})
            if "review" in changes:
                instance.set_create_attr_defs(
                    self.get_attr_defs_for_instance(instance))

    def get_attr_defs_for_instance(self, instance):
        if self._review_sources is None:
            self._review_sources = [
                {"value": "clip_media", "label": "[ Clip's media ]"}
            ] + [
                {"value": name, "label": f"Track: {name}"}
                for name in get_stub().get_video_track_names()
            ]
        review = instance.creator_attributes.get("review", False)
        # Tracks are of the active sequence, keep the one of this plate
        items = list(self._review_sources)
        source = instance.creator_attributes.get("reviewableSource")
        if source and source not in {item["value"] for item in items}:
            items.append({"value": source, "label": f"Track: {source}"})
        return [
            TextDef("parentInstance", label="Linked to", disabled=True),
            BoolDef("review", label="Review", default=False),
            EnumDef(
                "reviewableSource",
                label="Reviewable Source",
                items=items,
                disabled=not review,
            ),
        ]


class AudioInstanceCreator(_ClipInstanceCreator):
    identifier = AUDIO_CREATOR
    label = "Editorial Audio"
    product_base_type = "audio"
    product_type = product_base_type

    def get_instance_attr_defs(self):
        return [
            TextDef("parentInstance", label="Linked to", disabled=True),
        ]


class CreateShotClip(Creator):
    """Publish the clips selected in the timeline as shots."""

    identifier = "io.ayon.creators.premiere.clip"
    label = "Create Publishable Clip"
    product_base_type = "editorial"
    product_type = product_base_type
    icon = "film"
    default_variants = ["Main"]
    settings_category = "premiere"
    detailed_description = """
Publishing clips as plates and audio of new shots to the project, or
updating already created ones, from the clips selected in the active
sequence. Publishing also stores an OTIO file of the sequence with the
workfile.
"""
    create_allow_thumbnail = False

    presets = {}

    def apply_settings(self, project_settings):
        self.presets = project_settings["premiere"]["create"][
            "CreateShotClip"]

    def create(self, product_name, instance_data, pre_create_data):
        stub = get_stub()
        try:
            sequence = stub.get_sequence_data()
        except ValueError as exc:
            raise CreatorError(
                f"Can't read the active sequence: {exc}"
            ) from exc

        heroes, followers = self._get_selected_clips(
            sequence, pre_create_data)
        if not heroes:
            raise CreatorError(
                "Select the clips to publish in the Timeline."
                + (
                    " With vertical sync, clips on the hero track."
                    if pre_create_data["vSyncOn"] else ""
                )
            )

        try:
            shots = [
                editorial.solve_shot(
                    pre_create_data,
                    sequence["name"],
                    clip["name"],
                    clip["clipIndex"],
                    clip["trackName"],
                    clip["trackIndex"] + 1,
                    rename_index,
                )
                for rename_index, clip in enumerate(heroes)
            ]
        except ValueError as exc:
            raise CreatorError(str(exc)) from exc

        clips = heroes + [clip for clip, _ in followers]
        previous = self._get_previous_instances(sequence, clips)

        # Followers take the name of their hero clip
        names_by_node_id = {}
        for clip, shot in zip(heroes, shots):
            new_name = shot.pop("newClipName")
            if new_name:
                names_by_node_id[clip["nodeId"]] = new_name
        for clip, hero_index in followers:
            hero_name = names_by_node_id.get(heroes[hero_index]["nodeId"])
            if hero_name:
                names_by_node_id[clip["nodeId"]] = hero_name
        if names_by_node_id:
            stub.rename_track_items(sequence["sequenceID"], names_by_node_id)
        # The write below removes them from the workfile
        for instance in previous:
            self._remove_instance_from_context(instance)

        instances = []
        shot_instances = []
        for clip, shot in zip(heroes, shots):
            data = self._create_clip_instances(
                sequence, clip,
                names_by_node_id.get(clip["nodeId"], clip["name"]),
                shot, pre_create_data, hero=True,
            )
            shot_instances.append(data[SHOT_CREATOR])
            instances.extend(data.values())

        for clip, hero_index in followers:
            shot = shots[hero_index]
            follower = self._create_clip_instances(
                sequence, clip,
                names_by_node_id.get(clip["nodeId"], clip["name"]),
                shot, pre_create_data, hero=False,
                parent=shot_instances[hero_index],
                taken={
                    instance["productName"] for instance in instances
                    if instance["folderPath"] == shot["folderPath"]
                },
            )
            instances.extend(follower.values())

        # One write, replacing the previous instances of the clips
        self.host.write_instances(
            [instance.data_to_store() for instance in instances],
            remove_ids=[instance.id for instance in previous],
        )

    def _create_clip_instances(
        self, sequence, clip, clip_name, shot, pre_create_data,
        hero, parent=None, taken=(),
    ):
        """Shot, plate and audio instance of a clip, by creator id.

        A clip of another track than the hero track (vertical sync) only
        gets a plate, in the shot of the hero clip above it.
        """
        folder_path = shot["folderPath"]
        clip_key = editorial.get_clip_key(
            sequence, clip["trackIndex"], dict(clip, name=clip_name)
        )
        base_data = {
            **clip_key,
            **copy.deepcopy(shot),
            "folderPath": folder_path,
            "task": None,
            "newHierarchyIntegration": True,
            "heroTrack": hero,
            "workfileFrameStart": pre_create_data["workfileFrameStart"],
            "handleStart": pre_create_data["handleStart"],
            "handleEnd": pre_create_data["handleEnd"],
        }
        created = {}
        if hero:
            parent = self.create_context.creators[SHOT_CREATOR].create({
                **base_data,
                "variant": "main",
                "productName": "shotMain",
                "productType": "shot",
                "label": f"{folder_path} shotMain",
                "creator_attributes": {
                    "workfileFrameStart": pre_create_data[
                        "workfileFrameStart"],
                    "handleStart": pre_create_data["handleStart"],
                    "handleEnd": pre_create_data["handleEnd"],
                    "useSourceResolution": pre_create_data["sourceResolution"],
                },
            })
            created[SHOT_CREATOR] = parent

        plate_type = pre_create_data["plate_product_type"]
        variant = pre_create_data["clip_variant"] or "main"
        if variant == "<track_name>":
            variant = slugify_string(clip["trackName"])
        product_name = f"{plate_type}{variant[:1].upper()}{variant[1:]}"
        # Plates of one shot get the track number, then a counter
        suffix = ""
        count = 1
        while f"{product_name}{suffix}" in taken:
            suffix = str(clip["trackIndex"] + 1)
            if count > 1:
                suffix = f"{suffix}_{count}"
            count += 1
        variant += suffix
        product_name += suffix
        review_source = pre_create_data["reviewableSource"] if hero else None
        created[PLATE_CREATOR] = self.create_context.creators[
            PLATE_CREATOR
        ].create({
            **base_data,
            "variant": variant,
            "productName": product_name,
            "productType": plate_type,
            "label": f"{folder_path} {product_name}",
            "parent_instance_id": parent["instance_id"],
            "creator_attributes": {
                "parentInstance": parent["label"],
                "review": bool(review_source),
                "reviewableSource": review_source or "clip_media",
            },
        })

        if hero and pre_create_data["export_audio"]:
            audio_type = pre_create_data["audio_product_type"]
            created[AUDIO_CREATOR] = self.create_context.creators[
                AUDIO_CREATOR
            ].create({
                **base_data,
                "variant": "main",
                "productName": f"{audio_type}Main",
                "productType": audio_type,
                "label": f"{folder_path} {audio_type}Main",
                "parent_instance_id": parent["instance_id"],
                "creator_attributes": {"parentInstance": parent["label"]},
            })
        return created

    @staticmethod
    def _get_selected_clips(sequence, pre_create_data):
        """Selected video clips: heroes in timeline order and followers.

        Without vertical sync every selected clip is a hero. With it, the
        clips of the hero track are; a clip of another track inside the
        range of a selected hero clip follows it (by hero index).
        """
        selected = []
        for track in sequence["videoTracks"]:
            for clip_index, clip in enumerate(track["clips"], start=1):
                if clip["selected"] and clip["media"]:
                    selected.append(dict(
                        clip,
                        start=int(clip["start"]),
                        end=int(clip["end"]),
                        clipIndex=clip_index,
                        trackName=track["name"],
                        trackIndex=track["index"],
                    ))
        selected.sort(key=lambda clip: (clip["start"], clip["trackIndex"]))
        if not pre_create_data["vSyncOn"]:
            return selected, []

        hero_track = pre_create_data["vSyncTrack"]
        heroes = [
            clip for clip in selected if clip["trackName"] == hero_track
        ]
        followers = []
        for clip in selected:
            if clip["trackName"] == hero_track:
                continue
            for hero_index, hero in enumerate(heroes):
                if hero["start"] <= clip["start"] and clip["end"] <= hero["end"]:
                    followers.append((clip, hero_index))
                    break
        return heroes, followers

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

    def _get_product_type_enum(self, product_base_type, label):
        """Product types of plates or audio from the settings."""
        product_types = (
            self.presets[f"{product_base_type}_product_types"]
            or [product_base_type]
        )
        return EnumDef(
            f"{product_base_type}_product_type",
            label=f"{label} Product Type",
            tooltip=f"Product type of the {product_base_type} products",
            items=product_types,
            default=product_types[0],
        )

    def get_pre_create_attr_defs(self):
        presets = self.presets
        track_names = get_stub().get_video_track_names()

        def header_label(text):
            return f"<br><b>{text}</b>"

        return [
            UILabelDef(label=header_label("Shot Template Keywords")),
            TextDef(
                "folder",
                label="{folder}",
                tooltip="Name of folder used for root of generated shots."
                        f"\n{TOKENS_HELP}",
                default=presets["folder"],
            ),
            TextDef(
                "episode",
                label="{episode}",
                tooltip=f"Name of episode.\n{TOKENS_HELP}",
                default=presets["episode"],
            ),
            TextDef(
                "sequence",
                label="{sequence}",
                tooltip=f"Name of sequence of shots.\n{TOKENS_HELP}",
                default=presets["sequence"],
            ),
            TextDef(
                "track",
                label="{track}",
                tooltip=f"Name of timeline track.\n{TOKENS_HELP}",
                default=presets["track"],
            ),
            TextDef(
                "shot",
                label="{shot}",
                tooltip="Name of shot. '#' is converted to padded number."
                        f"\n{TOKENS_HELP}",
                default=presets["shot"],
            ),

            UILabelDef(
                label=header_label("Shot Hierarchy and Rename Settings")),
            TextDef(
                "hierarchy",
                label="Shot Parent Hierarchy",
                tooltip="Parents folder for shot root folder, "
                        "Template filled with *Hierarchy Data* section",
                default=presets["hierarchy"],
            ),
            BoolDef(
                "clipRename",
                label="Rename Shots/Clips",
                tooltip="Renaming selected clips on fly",
                default=presets["clipRename"],
            ),
            TextDef(
                "clipName",
                label="Rename Template",
                tooltip="template for creating shot names, used for "
                        "renaming (use rename: on)",
                default=presets["clipName"],
            ),
            NumberDef(
                "countFrom",
                label="Count Sequence from",
                tooltip="Set where the sequence number starts from",
                default=presets["countFrom"],
            ),
            NumberDef(
                "countSteps",
                label="Stepping Number",
                tooltip="What number is adding every new step",
                default=presets["countSteps"],
            ),

            UILabelDef(
                label=header_label("Vertical Synchronization of Attributes")),
            BoolDef(
                "vSyncOn",
                label="Enable Vertical Sync",
                tooltip="Switch on if you want clips above "
                        "each other to share its attributes",
                default=presets["vSyncOn"],
            ),
            EnumDef(
                "vSyncTrack",
                label="Hero Track",
                tooltip="Select driving track name which should "
                        "be mastering all others",
                items=track_names or ["<nothing to select>"],
            ),

            UILabelDef(label=header_label("Clip Publish Settings")),
            self._get_product_type_enum("plate", "Plate"),
            TextDef(
                "clip_variant",
                label="Product Variant",
                tooltip="Variant of the plate products, "
                        "'<track_name>' takes the name of the track",
                default="main",
            ),
            EnumDef(
                "reviewableSource",
                label="Reviewable Source",
                tooltip="Selecting source for reviewable files.",
                items=[
                    {"value": None, "label": "< none >"},
                    {"value": "clip_media", "label": "[ Clip's media ]"},
                ] + [
                    {"value": name, "label": f"Track: {name}"}
                    for name in track_names
                ],
            ),
            BoolDef(
                "export_audio",
                label="Include audio",
                tooltip="Process products with corresponding audio",
                default=False,
            ),
            self._get_product_type_enum("audio", "Audio"),
            BoolDef(
                "sourceResolution",
                label="Source resolution",
                tooltip="Shot resolution from the clip's media instead of "
                        "the sequence",
                default=False,
            ),

            UILabelDef(label=header_label("Shot Attributes")),
            NumberDef(
                "workfileFrameStart",
                label="Workfiles Start Frame",
                tooltip="Set workfile starting frame number",
                default=presets["workfileFrameStart"],
            ),
            NumberDef(
                "handleStart",
                label="Handle Start (head)",
                tooltip="Handle at start of clip",
                default=presets["handleStart"],
            ),
            NumberDef(
                "handleEnd",
                label="Handle End (tail)",
                tooltip="Handle at end of clip",
                default=presets["handleEnd"],
            ),
        ]
