from ayon_server.settings import (
    BaseSettingsModel,
    SettingsField,
    task_types_enum,
)


class CreateShotClipModel(BaseSettingsModel):
    hierarchy: str = SettingsField(
        "{folder}/{sequence}",
        title="Shot parent hierarchy",
        section="Shot Hierarchy And Rename Settings"
    )
    clipRename: bool = SettingsField(
        True,
        title="Rename clips"
    )
    clipName: str = SettingsField(
        "{track}{sequence}{shot}",
        title="Clip name template"
    )
    countFrom: int = SettingsField(
        10,
        title="Count sequence from"
    )
    countSteps: int = SettingsField(
        10,
        title="Stepping number"
    )

    folder: str = SettingsField(
        "shots",
        title="{folder}",
        section="Shot Template Keywords"
    )
    episode: str = SettingsField(
        "ep01",
        title="{episode}"
    )
    sequence: str = SettingsField(
        "sq01",
        title="{sequence}"
    )
    track: str = SettingsField(
        "{_track_}",
        title="{track}"
    )
    shot: str = SettingsField(
        "sh###",
        title="{shot}"
    )

    vSyncOn: bool = SettingsField(
        False,
        title="Enable Vertical Sync",
        section="Vertical Synchronization Of Attributes"
    )

    plate_product_types: list[str] = SettingsField(
        default_factory=list,
        title="Plate product types",
        description=(
            "Product types the artist can pick for plates, the first is "
            "the default. Empty: plate."
        ),
        section="Clip Publish Settings"
    )
    audio_product_types: list[str] = SettingsField(
        default_factory=list,
        title="Audio product types",
        description=(
            "Product types the artist can pick for audio, the first is "
            "the default. Empty: audio."
        )
    )

    workfileFrameStart: int = SettingsField(
        1001,
        title="Workfiles Start Frame",
        section="Shot Attributes"
    )
    handleStart: int = SettingsField(
        10,
        title="Handle start (head)"
    )
    handleEnd: int = SettingsField(
        10,
        title="Handle end (tail)"
    )


class CreatePluginsModel(BaseSettingsModel):
    CreateShotClip: CreateShotClipModel = SettingsField(
        default_factory=CreateShotClipModel,
        title="Create Publishable Clip"
    )


class AddTaskModel(BaseSettingsModel):
    _layout = "expanded"
    name: str = SettingsField("", title="Task name")
    type: str = SettingsField(
        default_factory=str,
        title="Task type",
        enum_resolver=task_types_enum
    )


class CollectShotsModel(BaseSettingsModel):
    add_tasks: list[AddTaskModel] = SettingsField(
        default_factory=list,
        title="Add tasks",
        description="Tasks created in the published shots when missing."
    )


class PublishPluginsModel(BaseSettingsModel):
    CollectShots: CollectShotsModel = SettingsField(
        default_factory=CollectShotsModel,
        title="Collect Shots"
    )


class PremiereSettings(BaseSettingsModel):
    auto_install_extension: bool = SettingsField(
        True,
        title="Install AYON Extension",
        description="Triggers pre-launch hook which installs extension."
    )
    create: CreatePluginsModel = SettingsField(
        default_factory=CreatePluginsModel,
        title="Creator plugins"
    )
    publish: PublishPluginsModel = SettingsField(
        default_factory=PublishPluginsModel,
        title="Publish plugins"
    )


DEFAULT_VALUES = {
    "auto_install_extension": True
}
