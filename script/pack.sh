#!/bin/bash
# 从项目根目录执行：
#   bash script/pack.sh            # 校验并打包纯解压发布 zip
#   bash script/pack.sh --no-zip   # 仅组装未压缩的纯解压发布目录
#
# 交付形态：独立外挂归档纯解压覆盖包（无需安装器，0 触碰 Steam 原版大包）。
# 产物目录：releases/CROSS_CHANNEL_Content_Restoration_Patch_${VERSION}/
# 发布压缩包：releases/CROSS_CHANNEL_Content_Restoration_Patch_${VERSION}.zip

set -e
cd "$(dirname "$0")/.."

NO_ZIP=0
for arg in "$@"; do
    case "$arg" in
        --no-zip) NO_ZIP=1 ;;
        *) echo "未知参数: $arg" >&2; exit 2 ;;
    esac
done

VERSION=$(tr -d "\r\n" < VERSION)
RELEASE_DIR=releases
NAME="CROSS_CHANNEL_Content_Restoration_Patch_${VERSION}"
BUNDLE="${RELEASE_DIR}/${NAME}"
ZIP="${RELEASE_DIR}/${NAME}.zip"

mkdir -p "$RELEASE_DIR"

# 1) 重建根层 Script.arc 路由并跑全量验收（含 Lua 5.3 回归与画廊/成就守恒）
mamba run -n EDA python script/build_root_script_arc.py --write
mamba run -n EDA python script/final_verification.py

# 2) 组装纯解压发布目录
rm -rf "${BUNDLE}"
mkdir -p "${BUNDLE}/zh-CN"

for f in PChip.arc PGraphic.arc PVoice.arc Rio.arc Script.arc; do
    test -f "asset/${f}" || { echo "缺失根层交付文件: asset/${f}" >&2; exit 1; }
    cp "asset/${f}" "${BUNDLE}/${f}"
done

for f in AdvHDLang.dll Fonts.arc Graphic.arc Rio.arc Script.arc SysGraphic.arc; do
    test -f "asset/zh-CN/${f}" || { echo "缺失语言包交付文件: asset/zh-CN/${f}" >&2; exit 1; }
    cp "asset/zh-CN/${f}" "${BUNDLE}/zh-CN/${f}"
done

# 授权与署名文件（GPL-2.0 / SIL OFL 1.1 随分发物提供）
cp LICENSE CREDITS.md DISCLAIMER.md resource/fonts/sourcehan_subset/OFL.txt "${BUNDLE}/zh-CN/"

cat > "${BUNDLE}/安装说明.txt" <<EOF
========================================================================
《CROSS†CHANNEL: Steam Edition》内容还原与汉化补丁 ${VERSION}
（独立外挂归档 · 纯解压覆盖版）
========================================================================

【安装方法】
1. 完全关闭正在运行的游戏（AdvHD.exe）。
   * 若之前安装过旧版安装器补丁，请先在 Steam 客户端「验证游戏文件完整性」
     恢复纯净游戏目录，再进行下方步骤。
2. 将本目录内除本说明外的全部文件及 zh-CN 文件夹，直接复制到 Steam 游戏
   根目录并覆盖同名文件：
   ...\\steamapps\\common\\CROSS†CHANNEL Steam Edition\\
3. 直接从 Steam 启动游戏即可。
   * 首次启动默认选中简体中文；如需切换英文，在启动设置窗口的
     Language Pack 中选择 English 并确认重启即可。
   * 本补丁不修改 Steam 原版大资源包（Chip*.arc / Graphic.arc / Voice.arc）。
   * 叠加第三方/步兵补丁（patch.arc）时，只需将 patch.arc 放入游戏根目录，
     切勿使用旧版步兵补丁的 Script.arc 覆盖本补丁的 Script.arc。

【卸载还原】
1. 删除游戏根目录下的 PChip.arc、PGraphic.arc、PVoice.arc 及 zh-CN 文件夹；
2. 在 Steam 库右键游戏 -> 属性 -> 已安装文件 -> 验证游戏文件完整性
   （仅需恢复约 6.6 MB 的 Rio.arc 与 Script.arc）。
========================================================================
EOF

echo
echo "发布目录: ${BUNDLE}"
ls -lh "${BUNDLE}" "${BUNDLE}/zh-CN"

if [ "$NO_ZIP" -eq 0 ]; then
    rm -f "${ZIP}"
    python -m zipfile -c "${ZIP}" "${BUNDLE}"
    echo
    echo "发布压缩包: ${ZIP}"
    ls -lh "${ZIP}"
else
    echo
    echo "已跳过 zip 压缩（--no-zip）。如需压缩请运行: bash script/pack.sh"
fi
