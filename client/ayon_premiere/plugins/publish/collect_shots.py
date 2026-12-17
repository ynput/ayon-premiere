import pyblish.api

from ayon_premiere import editorial


class CollectShots(pyblish.api.InstancePlugin):
    """Shot data of a clip: frame ranges, handles and resolution."""

    order = pyblish.api.CollectorOrder - 0.49
    label = "Collect Shots"
    hosts = ["premiere"]
    families = ["shot"]
    settings_category = "premiere"

    add_tasks = []

    SHARED_KEYS = (
        "folderPath",
        "fps",
        "handleStart",
        "handleEnd",
        "workfileFrameStart",
        "resolutionWidth",
        "resolutionHeight",
        "pixelAspect",
    )

    def process(self, instance):
        # Mark instance for 'CollectOTIORanges' in core
        instance.data["families"].append("otio.clip.ranges")
        instance.data["integrate"] = False  # no representation for shot

        otio_clip = editorial.get_instance_clip(instance)
        instance.data["otioClip"] = otio_clip
        instance.data.update(instance.data["creator_attributes"])

        otio_timeline = instance.context.data["otioTimeline"]
        resolution = otio_timeline.metadata["premiere"]
        if instance.data.get("useSourceResolution"):
            media = otio_clip.metadata.get("premiere", {})
            if "width" in media:
                resolution = media
            else:
                self.log.warning(
                    f"No resolution of the media of '{otio_clip.name}', "
                    "the shot gets the sequence resolution."
                )
        instance.data.update({
            "fps": otio_timeline.global_start_time.rate,
            "resolutionWidth": resolution["width"],
            "resolutionHeight": resolution["height"],
            "pixelAspect": resolution["pixelAspect"],
            # Created by 'Extract Hierarchy To AYON' when missing
            "tasks": {
                task["name"]: {"type": task["type"]}
                for task in self.add_tasks
            },
        })
        self._limit_handles(instance, otio_clip)

        shared = instance.context.data.setdefault("editorialSharedData", {})
        shared[instance.data["instance_id"]] = {
            key: instance.data[key] for key in self.SHARED_KEYS
        }

    def _limit_handles(self, instance, otio_clip):
        """Use shorter handles when the media is too short for them."""
        available = editorial.get_available_handles(otio_clip)
        for key, available_frames in zip(
            ("handleStart", "handleEnd"), available
        ):
            requested = instance.data[key]
            if available_frames < requested:
                self.log.warning(
                    f"{key} of '{instance.data['label']}' reduced from "
                    f"{requested} to {available_frames} frames, "
                    "not enough media."
                )
                instance.data[key] = available_frames
