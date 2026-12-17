from pydantic import validator

from ayon_server.settings import (
    BaseSettingsModel,
    SettingsField,
    task_types_enum,
)
from ayon_server.settings.validators import ensure_unique_names


class ImageIOFileRuleModel(BaseSettingsModel):
    name: str = SettingsField("", title="Rule name")
    pattern: str = SettingsField("", title="Regex pattern")
    colorspace: str = SettingsField("", title="Colorspace name")
    ext: str = SettingsField("", title="File extension")


class ImageIOFileRulesModel(BaseSettingsModel):
    activate_host_rules: bool = SettingsField(False)
    rules: list[ImageIOFileRuleModel] = SettingsField(
        default_factory=list,
        title="Rules"
    )

    @validator("rules")
    def validate_unique_outputs(cls, value):
        ensure_unique_names(value)
        return value


class ImageIORemappingRulesModel(BaseSettingsModel):
    host_native_name: str = SettingsField(
        title="Application native colorspace name"
    )
    ocio_name: str = SettingsField(title="OCIO colorspace name")


class ImageIORemappingModel(BaseSettingsModel):
    rules: list[ImageIORemappingRulesModel] = SettingsField(
        default_factory=list)


class PremiereImageIOModel(BaseSettingsModel):
    activate_host_color_management: bool = SettingsField(
        True, title="Enable Color Management"
    )
    remapping: ImageIORemappingModel = SettingsField(
        title="Remapping colorspace names",
        default_factory=ImageIORemappingModel
    )
    file_rules: ImageIOFileRulesModel = SettingsField(
        default_factory=ImageIOFileRulesModel,
        title="File Rules"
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
    imageio: PremiereImageIOModel = SettingsField(
        default_factory=PremiereImageIOModel,
        title="Color Management (ImageIO)"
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
