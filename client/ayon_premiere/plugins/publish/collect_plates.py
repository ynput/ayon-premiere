import opentimelineio as otio
import pyblish.api

from ayon_core.pipeline import PublishError

from ayon_premiere import editorial


class CollectPlates(pyblish.api.InstancePlugin):
    """Plate of a clip: the clip's media with handles, and its review."""

    order = pyblish.api.CollectorOrder - 0.48
    label = "Collect Plates"
    hosts = ["premiere"]
    families = ["plate"]

    def process(self, instance):
        instance.data["families"].extend([
            "clip",
            # Mark instance for 'CollectOTIOReviewTrack' in core
            "otio.review.track",
            # Mark instance for 'CollectOTIORanges' in core
            "otio.clip.ranges",
            # Mark instance for 'CollectOTIOProductResources' in core
            "otio.clip.resources",
        ])
        otio_clip = editorial.get_instance_clip(instance)
        if isinstance(otio_clip.media_reference, otio.schema.MissingReference):
            raise PublishError(
                f"Clip '{otio_clip.name}' has no media file.",
                description=(
                    "Plates are published from the clip's media file. "
                    "Nested sequences and graphics have none."
                ),
            )
        instance.data["otioClip"] = otio_clip
        instance.data.update(editorial.get_shot_data(instance))

        attributes = instance.data["creator_attributes"]
        if attributes.get("review"):
            source = attributes.get("reviewableSource")
            if source == "clip_media":
                instance.data["otioReviewClips"] = [otio_clip]
            else:
                instance.data["reviewTrack"] = source
