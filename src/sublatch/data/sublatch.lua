local mp = require("mp")
local options = require("mp.options")
local utils = require("mp.utils")

local opts = {
    binary = "sublatch",
    languages = "en",
    keybind = "Alt+s",
    resync_keybind = "Alt+r",
}
options.read_options(opts, "sublatch")

local running = false
local overlay = mp.create_osd_overlay("ass-events")
local status_timer = nil
local ticks = 0
local spinner = { "|", "/", "-", "\\" }

local function render_status(base_msg)
    local frame = spinner[(ticks % #spinner) + 1]
    local seconds = math.floor(ticks / 2)
    overlay.data = string.format(
        "{\\an7\\fs22\\bord1.5\\shad0\\1c&HFFFFFF&\\3c&H000000&}%s [%s %ds]",
        base_msg,
        frame,
        seconds
    )
    overlay:update()
end

local function clear_status()
    if status_timer then
        status_timer:kill()
        status_timer = nil
    end
    overlay:remove()
end

local function start_status(base_msg)
    clear_status()
    ticks = 0
    render_status(base_msg)
    status_timer = mp.add_periodic_timer(0.5, function()
        ticks = ticks + 1
        render_status(base_msg)
    end)
end

mp.register_event("shutdown", clear_status)

local function resolve_local_path(p)
    if not p or p == "" or p:match("^https?://") then
        return nil
    end
    if p:match("^/") or p:match("^[A-Za-z]:[/\\]") or p:match("^\\\\") then
        return p
    end
    local cwd = mp.get_property("working-directory") or ""
    if cwd ~= "" then
        return utils.join_path(cwd, p)
    end
    return p
end

local function active_external_sub()
    local tracks = mp.get_property_native("track-list") or {}
    for _, t in ipairs(tracks) do
        if t.type == "sub" and t.selected and t.external and t["external-filename"] then
            return resolve_local_path(t["external-filename"])
        end
    end
    return nil
end

local function invoke_sublatch(args, start_msg, reload_active)
    if running then
        mp.osd_message("sublatch: already running...", 2)
        return
    end

    running = true
    start_status(start_msg)

    mp.command_native_async({
        name = "subprocess",
        playback_only = false,
        capture_stdout = true,
        capture_stderr = true,
        args = args,
    }, function(success, result, err)
        running = false
        clear_status()

        if not success or result.status ~= 0 then
            local msg = (result and result.stderr and result.stderr ~= "") and result.stderr or (err or "failed")
            mp.msg.error("sublatch error: " .. msg)
            mp.osd_message("sublatch: failed (check console)", 4)
            return
        end

        local loaded = 0
        local info_msg = nil
        for line in (result.stdout or ""):gmatch("[^\r\n]+") do
            local srt = line:match("^SUBLATCH_SRT:(.+)$")
            local note = line:match("^SUBLATCH_MSG:(.+)$")
            if srt then
                if reload_active then
                    mp.commandv("sub-reload")
                else
                    mp.commandv("sub-add", srt, "select")
                end
                loaded = loaded + 1
            elseif note then
                info_msg = note
            end
        end

        if loaded > 0 then
            mp.osd_message(
                reload_active and "sublatch: re-synced & reloaded!" or "sublatch: synced & loaded!",
                3
            )
        elseif info_msg then
            mp.osd_message("sublatch: " .. info_msg, 4)
        else
            mp.osd_message("sublatch: no subtitles downloaded", 3)
        end
    end)
end

local function fetch_and_sync()
    local path = resolve_local_path(mp.get_property("path"))
    if not path then
        mp.osd_message("sublatch: only local files are supported", 3)
        return
    end
    local args = { opts.binary, "sync", path, "-l", opts.languages, "--mpv-output" }
    invoke_sublatch(args, "sublatch: fetching & syncing (" .. opts.languages .. ")", false)
end

local function resync_current()
    local path = resolve_local_path(mp.get_property("path"))
    if not path then
        mp.osd_message("sublatch: only local files are supported", 3)
        return
    end
    local ext_sub = active_external_sub()
    if ext_sub then
        local args = { opts.binary, "sync", path, "--sync-only", ext_sub, "--mpv-output" }
        invoke_sublatch(args, "sublatch: re-syncing active subtitle", true)
    else
        local args = { opts.binary, "sync", path, "-l", opts.languages, "--resync", "--mpv-output" }
        invoke_sublatch(args, "sublatch: re-syncing sidecar subtitle", false)
    end
end

mp.add_key_binding(opts.keybind, "sublatch-sync", fetch_and_sync)
mp.add_key_binding(opts.resync_keybind, "sublatch-resync", resync_current)
