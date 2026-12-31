-- p_gallery_hook.lua
-- 扩展 CROSS†CHANNEL CG 画廊至 10 页（新增 Page 10 整页 16 组 H-CG，并保留原版 Page 1..9 不变）。
-- 仅 Hook 原版 GalleryCgMenu，不修改 menu_gallery.lua 字节码本体。
--
-- 新增图素全部封装在独立外部 PNA（SYS_GalleryCgH.pna，置于 PChip.arc）：
--   L0 / L1 / L2  = PAGE 10 按钮三态（def/hit=0, on=1, act=2，坐标 (196, 558)）
--   L3 .. L18     = Page 10 的 16 组 H-CG on 缩略图（179x108）
--   L19 .. L34    = Page 10 的 16 组 H-CG off 缩略图（177x106）
--
-- 左侧白框纯白内区实测为 y = 127..612（高 486 px），原版 PAGE 01..09（EVENT_TYPE=1）
-- 在 InitCgMenu 初始化后通过 ui_button 的 bt_SetPos 统一收紧至 y = 153..558（等步长 45 px，
-- 按钮高 28 px，底边 585 px 与右侧 4×4 缩略图 154..585 齐平，上下白框留白 26/27 px），
-- 零修改原版 8.7 MB SYS_GalleryCg.pna 且同步更新渲染位置与鼠标点击热区。
--
-- 隔离旗标域：A' = 1600..1615（16 组），与 Steam 原版 1120..1248 / CG_ACHIEVEMENT.WS2 完全隔离。

local H_CG_FLAGS_16 = {
    1600, 1601, 1602, 1603,
    1604, 1605, 1606, 1607,
    1608, 1609, 1610, 1611,
    1612, 1613, 1614, 1615,
}

local PAGE_BTN_X = 196
local PAGE_BTN_Y = {
    153, 198, 243, 288, 333,
    378, 423, 468, 513, 558,
}

local _orig_GalleryCgMenu = GalleryCgMenu

function GalleryCgMenu(ptr)
    _orig_GalleryCgMenu(ptr)

    ptr.CgMenu.PageMax = 10
    ptr.CgMenu.ThFileName = "SYS_GalleryCgH.pna"
    ptr.CgMenu.ThFileNameOff = nil

    local _orig_InitCgButton = ptr.InitCgButton
    ptr.InitCgButton = function(self, keyname)
        -- 原版 InitCgButton 按 PageMax 循环注册到 GalleryCg；
        -- 先按 9 页注册原生 Page1..9，再将 Page10 单独绑定到 SYS_CgThumbnail (SYS_GalleryCgH.pna)。
        self.CgMenu.PageMax = 9
        _orig_InitCgButton(self, keyname)
        self.CgMenu.PageMax = 10
        self:MenuButtonSet(
            self.CgMenu.DataPage, "Page10", 1, self.CgMenu.LayerName,
            0, 0, 1, 2, -1, 110, 0, 0
        )
    end

    local _orig_InitCgMenu = ptr.InitCgMenu
    ptr.InitCgMenu = function(self)
        local ret = _orig_InitCgMenu(self)
        -- 零修改原版 SYS_GalleryCg.pna：在 MenuButtonInit() 完成 bt_init() 后，
        -- 通过 ui_button.lua 原生 bt_SetPos 统一收紧 PAGE 01..10 坐标至左侧白框内（y=153..558，等步长 45 px）。
        -- Page1..10 均为 EVENT_TYPE=1，bt_SetPos 会同步更新 DRAW_POS（点击/悬停热区）与各状态子层 LUA_PARAM_POS。
        for p = 1, 10 do
            local btn = self.CgMenu.DataPage[string.format("Page%d", p)]
            local ty = PAGE_BTN_Y[p]
            if btn and ty then
                if btn.bt_SetPos then
                    btn:bt_SetPos(PAGE_BTN_X, ty)
                end
                if btn.initpos then
                    btn.initpos.x = PAGE_BTN_X
                    btn.initpos.y = ty
                end
                if btn.initrect then
                    local h = (btn.EVENT_RECT and btn.EVENT_RECT.h) or 28
                    btn.initrect.x = PAGE_BTN_X
                    btn.initrect.y = ty
                    btn.initrect.h = ty + h
                end
            end
        end
        -- 载入 SYS_GalleryCgH.pna 后默认先隐藏全部 32 张 Page 10 缩略图子层，
        -- 再刷新当前页，避免停留在 Page 1..9 时 Page 10 缩略图透出。
        local lay = cclass.lua_Layers:create()
        for idx = 3, 34 do
            lay:setSubLayerVisible(self.MenuInf.SetName, self.CgMenu.LayerName, idx, 0)
        end
        self:CGPageInit(g_GalleryInfo.CgPage, true)
        return ret
    end

    local _orig_GetCgRetNo = ptr.GetCgRetNo
    ptr.GetCgRetNo = function(self, page, slot)
        if page == 10 then
            return 129 + slot
        end
        return _orig_GetCgRetNo(self, page, slot)
    end

    local _orig_GetCgFlag = ptr.GetCgFlag
    ptr.GetCgFlag = function(self, page, slot)
        if page == 10 then
            local fid = H_CG_FLAGS_16[slot]
            if fid == nil then
                return -1
            end
            if cfunc.LegacyGame__lua_GetFlag(fid) then
                return 1
            else
                return 0
            end
        end
        return _orig_GetCgFlag(self, page, slot)
    end

    ptr.GetCgThumbnailOnOff = function(self, page, slot)
        if page == 10 then
            local onIdx = 2 + slot
            local offIdx = 18 + slot
            return onIdx, offIdx, self.CgMenu.LayerName, self.CgMenu.LayerName
        end
        local onIdx = (page - 1) * 18 + (slot - 1) + 53
        local offIdx = (page - 1) * 18 + (slot - 1) + 202
        return onIdx, offIdx, self.CgMenu.keyname, self.CgMenu.keyname
    end
end
