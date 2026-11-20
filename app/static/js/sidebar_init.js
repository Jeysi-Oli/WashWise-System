/* ==========================================================================
   MODULE: app/static/js/sidebar_init.js
   DESCRIPTION: Pre-paint sidebar state initializer. Applies the saved
                collapsed class to <html> before first render to prevent
                sidebar layout flicker without using inline scripts.
   ========================================================================== */

(() => {
    try {
        if (window.localStorage.getItem("sidebarCollapsed") === "true") {
            document.documentElement.classList.add("sidebar-is-collapsed");
        }
    } catch (err) {
        // Ignore storage errors in restricted browser privacy modes
    }
})();