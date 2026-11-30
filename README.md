Premiere Addon
===============

Integration with Adobe Premiere.

Supports workfile management, eg. opening existing, publishing new ones.

Supports usage of file Loader, which allows loading AYON controlled assets like movies, image sequences, audio files, etc.
Supports management of loaded items, eg. updates.

Supports editorial publishing, as in Hiero and Resolve: clips of a sequence become shots with plates, reviews and audio.

## Editorial

1. Open the sequence and select its clips in the Timeline.
2. In the Publisher, create **Create Publishable Clip**. Each selected clip gets a shot, a plate and, with *Include audio*, an audio instance. With *Rename Shots/Clips* the clips are renamed to their shot.
3. Publish. Shot folders are created with their frame range, handles, `clipIn`/`clipOut`, fps and resolution. Plates are the clip's media with handles: image sequences as their frames, movies trimmed. Audio is the mix of all audio tracks over the clip.

Defaults are in the `premiere/create/CreateShotClip` settings.

- *Vertical sync*: clips of the hero track are the shots; selected clips of other tracks inside a hero clip become extra plates of that shot.
- *Reviewable Source*: the clip's own media, or a track whose clips over the shot range are the review.
- The workfile is published with an `.otio` file of the active sequence.

Premiere clips can't store data, so the instances are stored in the project and find their clip by sequence, track and clip name. Rename or remove a clip and its instances can't find it anymore: create them again.

Known limitations: transitions are not exported, plates need a media file (nested sequences and graphics have none), reversed clips are untested.

Installation
============

Manually install `ayon-premiere/client/ayon_premiere/api/extension.zxp` via Anastasiy (https://install.anastasiy.com/index.html) or ExmanCmd
(installs into `Program Files` - requires admin permissions) OR
enable `client/ayon_premiere/hooks/pre_launch_install_ayon_extension.py` hook (installs into `AppData`)


## Developing

### Extension
When developing the extension you can load it [unsigned](https://github.com/Adobe-CEP/CEP-Resources/blob/master/CEP_9.x/Documentation/CEP%209.0%20HTML%20Extension%20Cookbook.md#debugging-unsigned-extensions).

When signing the extension you can use this [guide](https://github.com/Adobe-CEP/Getting-Started-guides/tree/master/Package%20Distribute%20Install#package-distribute-install-guide).

```
ZXPSignCmd -selfSignedCert NA NA Ayon ayon-premiere Ayon extension.p12
ZXPSignCmd -sign {path to ayon-premiere}\client\ayon-premiere\api\extension {path to ayon-premiere}\client\ayon-premiere\api\extension.zxp extension.p12 ayon
```

Any change to extension should also contain bump of `ExtensionBundleVersion` in `ayon_premiere/api/extension/CSXS/manifest.xml`.

For easier debugging of Javascript:
https://community.adobe.com/t5/download-install/adobe-extension-debuger-problem/td-p/10911704?page=1
Add --enable-blink-features=ShadowDOMV0,CustomElementsV0 when starting Chrome
then localhost:8078 (port set in `ayon-premiere}\client\ayon-premiere\api\.debug`)

Or use Visual Studio Code https://medium.com/adobetech/extendscript-debugger-for-visual-studio-code-public-release-a2ff6161fa01

Or install CEF client from https://github.com/Adobe-CEP/CEP-Resources/tree/master/CEP_9.x

## Resources
  - https://ppro-scripting.docsforadobe.dev/
  - https://github.com/Adobe-CEP/Getting-Started-guides
  - https://github.com/Adobe-CEP/CEP-Resources
