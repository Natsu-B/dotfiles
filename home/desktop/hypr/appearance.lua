hl.config({
    general = {
        gaps_in = 6,
        gaps_out = 12,
        border_size = 2,
        resize_on_border = true,
        layout = "dwindle",
        col = {
            active_border = { colors = { "rgba(cba6f7ff)", "rgba(89b4faff)" }, angle = 45 },
            inactive_border = "rgba(45475aaa)",
        },
    },
    decoration = {
        rounding = 14,
        blur = { enabled = true, size = 8, passes = 2 },
        shadow = { enabled = true, range = 12, render_power = 3, color = "rgba(00000055)" },
    },
    dwindle = { preserve_split = true },
    misc = {
        disable_hyprland_logo = true,
        disable_splash_rendering = true,
        -- Raise existing apps when a clicked URL or notification requests activation.
        focus_on_activate = true,
    },
})
hl.animation({ leaf = "windows", enabled = true, speed = 4, bezier = "default" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 4, bezier = "default", style = "slide" })
-- Full-screen click catchers and ordinary panels must never blur other DMS UI.
hl.layer_rule({ match = { namespace = "^dms:.*" }, no_anim = true, blur = false, blur_popups = false })
hl.layer_rule({ match = { namespace = "^dms:(keybinds|workspace-overview)$" }, blur = true, ignore_alpha = 0.1 })
hl.window_rule({ match = { class = "^com.danklinux.dms$" }, no_blur = true })
-- Apply initial geometry only to windows that would otherwise tile.
-- Popups and native floating dialogs keep their requested dimensions.
hl.window_rule({
    name = "desktop-floating",
    match = { float = false, fullscreen = false, class = ".+" },
    float = true, center = true, size = "monitor_w*0.80 monitor_h*0.80",
})
-- Keep the Zoom fallback for conference windows.
hl.window_rule({ match = { class = "^(zoom|Zoom)$" }, float = true })

-- Stagger identical default frames, without moving dialogs or existing apps.
hl.on("window.open", function(w)
    local m = w.monitor
    if not m or not w.workspace or w.workspace.special or not w.floating or w.fullscreen ~= 0 then return end
    local width, height = m.width / m.scale, m.height / m.scale
    if m.transform % 2 == 1 then width, height = height, width end
    local size, at = w.size, w.at
    if math.abs(size.x - width * 0.8) > 2 or math.abs(size.y - height * 0.8) > 2 then return end

    local windows = hl.get_windows()
    local function occupied(x, y)
        for _, other in ipairs(windows) do
            if other.address ~= w.address and other.mapped and not other.hidden and other.floating
                and other.workspace and other.workspace.id == w.workspace.id
                and math.abs(other.at.x - x) < 8 and math.abs(other.at.y - y) < 8 then return true end
        end
        return false
    end
    if not occupied(at.x, at.y) then return end
    for _, offset in ipairs({28, -28, 56, -56, 84, -84}) do
        local x, y = at.x + offset, at.y + offset
        if x >= m.x + 4 and y >= m.y + 48 and x + size.x <= m.x + width - 4
            and y + size.y <= m.y + height - 4 and not occupied(x, y) then
            hl.dispatch(hl.dsp.window.move({ window = "address:" .. w.address, x = x, y = y, relative = false }))
            return
        end
    end
end)
