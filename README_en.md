[简体中文](README.md) | English

# CROSS†CHANNEL Content Restoration & Localization Patch

For the Steam version of [*CROSS†CHANNEL: Steam Edition*](https://store.steampowered.com/app/812560/), restores the removed original story, CGs, voices, and the complete 10-page H-CG gallery, and provides an optional Simplified Chinese language pack — all while keeping the Steam achievement system fully intact.

> This patch is for users who have purchased a legitimate copy of the game and contains no game files. The patch itself is released under [GPL-2.0](LICENSE), **completely free, commercial use strictly prohibited** — see [DISCLAIMER.md](DISCLAIMER.md); translation sources and original localization group credits are in [CREDITS.md](CREDITS.md).

![Banner](https://shared.steamstatic.com/store_item_assets/steam/apps/812560/library_hero.jpg?t=1573643366)

---

## Installation

This patch is a **plain extract-and-overwrite** package — no installer required, and it does not overwrite Steam's large vanilla archives.

1. Download the latest archive from [Releases](../../releases) and extract it.
2. Close the running game (`AdvHD.exe`) completely.
   - If an earlier patch build was previously installed in the game directory, right-click the game in the Steam client → Properties → Installed Files → **Verify integrity of game files** to restore a clean directory before continuing.
3. Copy all extracted files and the `zh-CN` folder into the Steam game root directory, overwriting when prompted:

```
<Game Root>/
├── PChip.arc            (new: restored event CGs and gallery extension assets)
├── PGraphic.arc         (new: missing transition masks)
├── PVoice.arc           (new: restored original voices)
├── Rio.arc              (overwrite: complete story scripts and 10-page gallery data)
├── Script.arc           (overwrite: external archive loading, uncensored-patch slot support and gallery extension)
└── zh-CN/               (new: Simplified Chinese language pack with text, fonts, UI localization and license files)
```

The game root is usually `<Steam library>\steamapps\common\CROSS†CHANNEL Steam Edition` (you can quickly open it via right-click game in the Steam library → Manage → Browse local files). Launch the game from Steam once copied.

## Language selection

On start-up, the game opens a settings window where you can freely switch between the two languages in the "Language Pack" dropdown:

- **中文(简体，中国)** — the Simplified Chinese language pack bundled with this patch (selected automatically on first launch)
- **English** — Steam's official English text (restored inserted lines appear in the original Japanese)

After switching, confirm the prompt; the game restarts automatically and applies the selected language. If you only want an English restoration environment, you can also delete the `zh-CN` folder directly.

## Uninstall and restore

1. Delete `PChip.arc`, `PGraphic.arc`, `PVoice.arc` and the `zh-CN` folder from the game root directory.
2. In the Steam library, right-click the game → Properties → Installed Files → **Verify integrity of game files** (only ~6.6 MB of `Rio.arc` and `Script.arc` need to be restored to return to a clean vanilla installation).

## Compatibility with optional overlay patches

The root `Script.arc` natively supports three overlay slots — `patch.arc` / `patch2.arc` / `patch3.arc` (higher-numbered slots win, and all take precedence over this patch's external archives). When stacking the [uncensored CG replacement patch](https://github.com/Madao-1639/Cross_Channel_Uncensored_Patch), just copy its `patch.arc` into the game root directory.

---

## For non-Windows players (Wine / Proton)

When playing this game on Steam Deck or in another Proton / Wine environment, cutscene movies may stall on the black/white backdrop before the movie due to Wine's audio decoding compatibility issue. **This is a base-game problem** and unrelated to whether the patch is installed.

The workaround is to open a terminal in the game directory and convert the audio tracks of the three movies (`CCOP.dat`, `CCOP_B.dat`, `ED.dat`) to PCM 16-bit:

```bash
ffmpeg -i CCOP.dat   -map 0:v:0 -map 0:a:0 -c:v copy -c:a pcm_s16le -f asf CCOP_fixed.dat
ffmpeg -i CCOP_B.dat -map 0:v:0 -map 0:a:0 -c:v copy -c:a pcm_s16le -f asf CCOP_B_fixed.dat
ffmpeg -i ED.dat     -map 0:v:0 -map 0:a:0 -c:v copy -c:a pcm_s16le -f asf ED_fixed.dat

cp CCOP.dat CCOP.dat.orig && mv CCOP_fixed.dat CCOP.dat
cp CCOP_B.dat CCOP_B.dat.orig && mv CCOP_B_fixed.dat CCOP_B.dat
cp ED.dat ED.dat.orig && mv ED_fixed.dat ED.dat
```

This patch does not modify these three movie files; if you verify game files through Steam, you will need to convert them once again.

---

## Patch contents overview

- **Lossless external archives**: restored CGs, masks and original voices are packaged in standalone external archives (`PChip.arc` / `PGraphic.arc` / `PVoice.arc`), leaving Steam's large vanilla archives untouched.
- **Complete story and presentation restoration**: while preserving Steam's existing branches and achievement calls, cut scenes are restored inline, and all original openings and missing transition masks are repaired; the scene Steam rewrote entirely into Twister is offered as a choice branch so both routes remain fully playable.
- **Complete 10-page H-CG gallery**: all original H-CGs are added on gallery page 10, and missing variants in Steam's existing groups are restored in place; new gallery flags are completely isolated from the Steam achievement domain, so all Steam achievements and the all-CG achievement counter trigger normally.
- **Standalone Simplified Chinese language pack**: the main story reuses the fan localization group's official translation; the Steam-added epilogue and additional scripts have undergone a full semantic review and proofread. Includes a Source Han Sans SC subset, speaker name table, localized system UI layers, and localized startup settings dialog — all contained under `zh-CN/`.

## Project structure

```
├── asset/              Standalone deliverables ready for packaging (local, untracked)
├── backup/             Read-only Steam vanilla baseline (local, untracked)
├── doc/                Technical architecture, format specifications, acceptance criteria and dev records
├── resource/           Mapping tables, Lua hook sources, localization assets and font subsets
├── tool/               Shared Arc / WS2 / WSC / PNA / LNG / Lua bytecode libraries
├── script/             Build, gallery extension, full verification and plain-unpack packaging scripts
├── releases/           Packaging output directory (generated after build)
└── VERSION             Single source of truth for the version number
```

## Build and verification

```bash
mamba run -n EDA python script/build_patch.py          # full build and verification
mamba run -n EDA python script/build_patch.py --check  # verification only (incl. Lua 5.3 regression and gallery/achievement checks)
bash script/pack.sh --no-zip                           # assemble an uncompressed plain-unpack release dir into releases/
bash script/pack.sh                                    # assemble and package a release zip into releases/
```

## Feedback

Please open an [Issue](../../issues) with:

- The patch version and the scene to reproduce (character route and approximate progress; attaching a save is recommended — located at `C:\Users\<username>\Saved Games\MoeNovel\CROSS†CHANNEL Steam Edition`)
- Any error log shown by the game and the specific symptoms

## Credits

- **Main story Chinese translation** from the [CROSS†CHANNEL Chinese Localization Project](https://github.com/MewX/cross-channel_chinese-localization_project) (群青学院·群Ｘ会 / 群青学院放送部) — full attribution, modification statement and license basis in [CREDITS.md](CREDITS.md)
- **Toolchain and architecture experience** referenced from [A Sky Full of Stars Content Restoration Patch](https://github.com/Madao-1639/A_Sky_Full_of_Stars_Content_Restoration_Patch)
- **Font** uses a subset of Source Han Sans SC (Adobe Source Han Sans SC); license in [OFL.txt](resource/fonts/sourcehan_subset/OFL.txt)
