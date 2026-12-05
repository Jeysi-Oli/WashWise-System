/*
SCRIPT: app/static/js/sidebar_init.js
DESCRIPTION: Initialize persistent sidebar and dashboard navigation state.
*/

(() => {
    try {
        if (window.localStorage.getItem("sidebarCollapsed") === "true") {
            document.documentElement.classList.add("sidebar-is-collapsed");
        }
    } catch (err) {
        // Ignore storage errors in restricted browser privacy modes
    }
})();