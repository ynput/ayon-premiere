import pyblish.api

from ayon_premiere import editorial


class CollectAudio(pyblish.api.InstancePlugin):
    """Audio of a shot: the mix of all audio tracks over its clip.

    'Extract OTIO Audio Tracks' of ayon-core extracts it.
    """

    order = pyblish.api.CollectorOrder - 0.48
    label = "Collect Shot Audio"
    hosts = ["premiere"]
    families = ["audio"]

    def process(self, instance):
        instance.data["otioClip"] = editorial.get_instance_clip(instance)
        instance.data.update(editorial.get_shot_data(instance))
