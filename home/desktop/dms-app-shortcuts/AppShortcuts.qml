import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland
import QtQml
import QtQml.Models
import qs.Modules.Plugins
import qs.Services
import "AppIndex.js" as AppIndex
import "AppCommands.js" as AppCommands

// An in-process IPC extension; no extra bar widget or polling daemon.
PluginComponent {
    id: root
    property var launching: ({})
    property var allWindows: ToplevelManager.toplevels.values
    onAllWindowsChanged: {
        for (const app of AppIndex.fixedApps) {
            if (Array.from(allWindows).some(window => AppIndex.matches(app, window.appId)))
                launching[app.appId] = 0;
        }
    }

    Instantiator {
        model: AppIndex.runningWidgets(BarWidgetService.widgetRegistry)
        delegate: AppOrder {
            required property var modelData
            widget: modelData
            allWindows: root.allWindows
            activateSlot: index => root.activate(index)
            handleWindows: CompositorService.isHyprland
            activateWindow: window => root.activateWindow(window)
        }
    }

    function activate(index) {
        const widget = BarWidgetService.getWidgetOnFocusedScreen("runningApps");
        const window = AppIndex.windowAt(widget, index, root.allWindows);
        if (!window) {
            const app = AppIndex.fixedApp(index);
            if (!app)
                return "APP_INDEX_UNAVAILABLE";
            // Ignore repeats while a cold start is still creating its window.
            if (Date.now() - (root.launching[app.appId] || 0) < 15000) {
                // This press is the newest selection even if the process is
                // already starting. Resume its focus wait without launching twice.
                if (CompositorService.isHyprland)
                    Quickshell.execDetached([AppCommands.focus, "--app", app.aliases.join(",")]);
                return "APP_LAUNCH_PENDING";
            }
            root.launching[app.appId] = Date.now();
            Quickshell.execDetached(AppCommands.launch[app.appId]);
            if (CompositorService.isHyprland)
                Quickshell.execDetached([AppCommands.focus, "--app", app.aliases.join(",")]);
            return "APP_LAUNCHED";
        }
        return root.activateWindow(window);
    }

    function activateWindow(window) {
        // Repeated shortcuts cycle windows within the same app. A single
        // window stays visible rather than toggling its minimized state.
        if (CompositorService.isHyprland) {
            const native = Array.from(Hyprland.toplevels.values).find(t => t.wayland === window);
            const address = AppIndex.hyprlandAddress(native?.address);
            if (!address)
                return "APP_WINDOW_UNAVAILABLE";
            Quickshell.execDetached([AppCommands.focus, "--address", address]);
        } else {
            if (window.minimized)
                window.minimized = false;
            window.activate();
        }
        return "APP_ACTIVATION_REQUESTED";
    }

    // Rofi activates an existing toplevel. Wait for Wayland focus delivery
    // before asking labwc to snap the other half. Never send text or titles.
    Process {
        id: picker
        command: [AppCommands.picker]
        property var original
        property string edgeKey
        onExited: (code, status) => {
            if (code === 0 && status === 0 && original) {
                settle.attempts = 0;
                settle.start();
            }
        }
    }
    Timer {
        id: settle
        interval: 30
        repeat: true
        property int attempts: 0
        onTriggered: {
            const selected = ToplevelManager.activeToplevel;
            if (!picker.original || ++attempts > 15) {
                stop();
            } else if (selected && selected !== picker.original && selected.activated) {
                stop();
                Quickshell.execDetached([AppCommands.wtype, "-k", picker.edgeKey]);
            }
        }
    }

    // Remember only the windows exposed by this toggle. Ignore closed windows.
    property var previewWindows: []
    IpcHandler {
        target: "dotfiles-apps"

        function activate(index: int): string {
            return root.activate(index);
        }

        function pair(key: string): string {
            if (Quickshell.env("XDG_CURRENT_DESKTOP") !== "labwc" ||
                    !["F31", "F32", "F33", "F34"].includes(key) || picker.running)
                return "SKIPPED";
            settle.stop();
            picker.original = ToplevelManager.activeToplevel;
            picker.edgeKey = key;
            picker.running = true;
            return "PICKING";
        }

        function toggleMinimized(): string {
            const windows = Array.from(root.allWindows);
            const previous = root.previewWindows.filter(w => w && windows.includes(w) && !w.minimized);
            if (previous.length) {
                root.previewWindows = [];
                for (const w of previous)
                    w.minimized = true;
                return "HIDDEN";
            }
            root.previewWindows = windows.filter(w => w.minimized);
            for (const w of root.previewWindows)
                w.minimized = false;
            return "SHOWN";
        }

        function list(): string {
            const widget = BarWidgetService.getWidgetOnFocusedScreen("runningApps");
            return JSON.stringify(AppIndex.entries(widget).map((entry, i) => ({
                number: i + 1, appId: entry.appId || "unknown", fixed: i < AppIndex.fixedApps.length
            })));
        }
    }
}
