import pyblish.api

from ayon_core.pipeline import PublishError

from ayon_premiere.api import get_stub
from ayon_premiere.otio import premiere_export


class CollectSequence(pyblish.api.ContextPlugin):
    """OTIO timeline of the sequence being published.

    The sequence of the editorial instances, else the active sequence. The
    OTIO plugins of ayon-core read `otioTimeline` of the context.
    """

    label = "Collect Sequence"
    order = pyblish.api.CollectorOrder - 0.495
    hosts = ["premiere"]

    def process(self, context):
        sequence_ids = {
            instance.data["sequenceID"]
            for instance in context
            if instance.data.get("sequenceID")
        }
        if len(sequence_ids) > 1:
            raise PublishError(
                "The enabled shots are of more than one sequence.",
                description=(
                    "Publish the shots of one sequence at a time: disable "
                    "the instances of the other sequences."
                ),
            )
        sequence_id = next(iter(sequence_ids), None)
        try:
            sequence = get_stub().get_sequence_data(sequence_id)
        except ValueError as exc:
            if sequence_id:
                raise PublishError(
                    f"Can't read the sequence of the shots: {exc}"
                )
            self.log.info(f"No OTIO of the active sequence: {exc}")
            return

        context.data["otioTimeline"] = premiere_export.build_timeline(sequence)
        self.log.debug(
            f"Collected sequence '{sequence['name']}' "
            f"({sequence['sequenceID']})"
        )
