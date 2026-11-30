import pyblish.api

from ayon_premiere import editorial
from ayon_premiere.api import get_stub


class CollectSequence(pyblish.api.ContextPlugin):
    """OTIO timeline of the active sequence.

    'Extract OTIO workfile' of ayon-core publishes it with the workfile.
    """

    label = "Collect Sequence"
    order = pyblish.api.CollectorOrder - 0.495
    hosts = ["premiere"]

    def process(self, context):
        try:
            sequence = get_stub().get_sequence_data()
        except ValueError as exc:
            self.log.info(f"No OTIO of the active sequence: {exc}")
            return

        context.data["otioTimeline"] = editorial.build_timeline(sequence)
        self.log.debug(
            f"Collected sequence '{sequence['name']}' "
            f"({sequence['sequenceID']})"
        )
