/** @kornte-module **/

import { registry } from "@web/core/registry";

/** Waits until the workspace data (favourites, shortcuts, profiles) has loaded. */
function workspaceReady() {
    return { trigger: "body[data-kornte-workspace='ready']" };
}

/** Opens the core Ctrl+K palette the same way the keyboard does. */
function openPalette() {
    return {
        trigger: "body",
        run: () => {
            document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true }));
        },
    };
}

registry.category("web_tour.tours").add("orb_palette_commands_tour", {
    steps: () => [
        workspaceReady(),
        openPalette(),
        { trigger: ".o_command_palette_search input", run: "edit Toggle the apps sidebar" },
        // The saved shortcut is shown next to the command in the core palette.
        { trigger: ".o_command_name:contains('Toggle the apps sidebar (Ctrl+Alt+B)')" },
        { trigger: ".o_command_palette_search input", run: "press escape" },
        openPalette(),
        { trigger: ".o_command_palette_search input", run: "edit Open favourite: Contacts" },
        { trigger: ".o_command_name:contains('Open favourite: Contacts')", run: "click" },
        { trigger: ".o_list_view, .o_kanban_view" },
        openPalette(),
        { trigger: ".o_command_palette_search input", run: "edit Open settings" },
        { trigger: ".o_command_name:contains('Open settings')", run: "click" },
        { trigger: ".kornte_appearance" },
    ],
});

registry.category("web_tour.tours").add("orb_shortcut_tour", {
    steps: () => [
        // Shortcuts are registered when the workspace data loads. Wait for it before pressing the key.
        workspaceReady(),
        {
            trigger: "body",
            run: () => {
                // A saved shortcut opens the settings dialog without the palette.
                document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "o", ctrlKey: true, altKey: true, bubbles: true }));
            },
        },
        { trigger: ".kornte_appearance" },
    ],
});

registry.category("web_tour.tours").add("orb_palette_look_tour", {
    steps: () => [
        workspaceReady(),
        openPalette(),
        { trigger: ".o_command_palette_search input", run: "edit Switch look: Wide look" },
        // The highlighted item is selected by the click and run through the palette's own path.
        // Pressing Enter after the search sometimes did nothing, so the tour does not rely on it here.
        { trigger: ".o_command_palette .focused:contains('Switch look: Wide look')", run: "click", expectUnloadPage: true },
        { trigger: "html[data-obs-layout='wide']" },
        // The layout attribute can appear before the webclient and palette commands are ready again.
        workspaceReady(),
        openPalette(),
        { trigger: ".o_command_palette_search input", run: "edit Layout: Classic Enterprise" },
        { trigger: ".o_command_palette .focused:contains('Layout: Classic Enterprise')", run: "click", expectUnloadPage: true },
        { trigger: "html[data-obs-layout='classic']" },
    ],
});

registry.category("web_tour.tours").add("orb_palette_recent_tour", {
    steps: () => [
        workspaceReady(),
        openPalette(),
        { trigger: ".o_command_palette_search input", run: "edit Open recent: Palette Recent Partner" },
        // The palette debounces its search, so the match is run with Enter once it is the selected item.
        { trigger: ".o_command_palette .focused:contains('Open recent: Palette Recent Partner')" },
        { trigger: ".o_command_palette_search input", run: "press Enter" },
        { trigger: ".o_form_view" },
    ],
});
