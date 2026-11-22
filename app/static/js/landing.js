/* ==========================================================================
   MODULE: app/static/js/landing.js
   DESCRIPTION: Behavior for the public WashWise landing page.
                Handles the mobile menu, navbar scroll state, active
                section highlighting, and reveal-on-scroll animations.
                The page stays fully usable if this script does not run.
   ========================================================================== */

(function () {
    "use strict";

    // Menu links switch to the dropdown layout at this width (matches landing.css)
    const MOBILE_MENU_QUERY = "(max-width: 980px)";
    const SCROLLED_OFFSET = 12;

    document.addEventListener("DOMContentLoaded", () => {
        const header = document.querySelector(".landing-header");
        const navToggle = document.getElementById("navToggle");
        const navMenu = document.getElementById("navMenu");
        const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

        // =====================================================================
        // 1. MOBILE MENU (HAMBURGER DROPDOWN)
        // =====================================================================
        if (navToggle && navMenu) {
            const setMenuOpen = (open) => {
                navMenu.classList.toggle("is-open", open);
                navToggle.setAttribute("aria-expanded", String(open));
                navToggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
            };

            navToggle.addEventListener("click", () => {
                setMenuOpen(!navMenu.classList.contains("is-open"));
            });

            // Close after choosing a section so the page is visible again
            navMenu.addEventListener("click", (e) => {
                if (e.target.closest("a")) setMenuOpen(false);
            });

            // Close when tapping anywhere outside the menu
            document.addEventListener("click", (e) => {
                if (!navMenu.classList.contains("is-open")) return;
                if (!navMenu.contains(e.target) && !navToggle.contains(e.target)) {
                    setMenuOpen(false);
                }
            });

            // Escape closes the menu and returns focus to the button
            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape" && navMenu.classList.contains("is-open")) {
                    setMenuOpen(false);
                    navToggle.focus();
                }
            });

            // Reset the menu if the window grows back to desktop size
            window.matchMedia(MOBILE_MENU_QUERY).addEventListener("change", (e) => {
                if (!e.matches) setMenuOpen(false);
            });
        }

        // =====================================================================
        // 2. NAVBAR STATE ON SCROLL
        // =====================================================================
        if (header) {
            let scrollTicking = false;

            const syncHeaderState = () => {
                header.classList.toggle("is-scrolled", window.scrollY > SCROLLED_OFFSET);
                scrollTicking = false;
            };

            window.addEventListener(
                "scroll",
                () => {
                    // Limit updates to one per animation frame
                    if (!scrollTicking) {
                        scrollTicking = true;
                        requestAnimationFrame(syncHeaderState);
                    }
                },
                { passive: true }
            );

            syncHeaderState();
        }

        // =====================================================================
        // 3. ACTIVE SECTION HIGHLIGHT (SCROLL-SPY)
        // =====================================================================
        const sectionLinks = Array.from(document.querySelectorAll('.nav-menu a[href^="#"]'))
            .map((link) => ({
                link,
                target: document.getElementById(link.getAttribute("href").slice(1)),
            }))
            .filter((item) => item.target);

        if (sectionLinks.length && "IntersectionObserver" in window) {
            const visibleTargets = new Set();

            const setActiveLink = (activeLink) => {
                sectionLinks.forEach(({ link }) => {
                    const isActive = link === activeLink;
                    link.classList.toggle("is-active", isActive);
                    if (isActive) {
                        link.setAttribute("aria-current", "true");
                    } else {
                        link.removeAttribute("aria-current");
                    }
                });
            };

            const spyObserver = new IntersectionObserver(
                (entries) => {
                    entries.forEach((entry) => {
                        if (entry.isIntersecting) {
                            visibleTargets.add(entry.target);
                        } else {
                            visibleTargets.delete(entry.target);
                        }
                    });

                    // Later links win, so #contact (inside #about) takes priority when in view
                    const current = sectionLinks.filter((item) => visibleTargets.has(item.target)).pop();
                    if (current) setActiveLink(current.link);
                },
                // Only the middle band of the screen counts as "in view"
                { rootMargin: "-40% 0px -55% 0px" }
            );

            sectionLinks.forEach(({ target }) => spyObserver.observe(target));
        }

        // =====================================================================
        // 4. REVEAL ON SCROLL
        // =====================================================================
        const revealItems = document.querySelectorAll("[data-reveal]");

        if (revealItems.length) {
            // Show everything right away when animation is unwanted or unsupported
            if (prefersReducedMotion || !("IntersectionObserver" in window)) {
                revealItems.forEach((item) => item.classList.add("is-visible"));
            } else {
                const revealObserver = new IntersectionObserver(
                    (entries, observer) => {
                        entries.forEach((entry) => {
                            if (!entry.isIntersecting) return;
                            entry.target.classList.add("is-visible");
                            observer.unobserve(entry.target); // Animate only once
                        });
                    },
                    { threshold: 0.12, rootMargin: "0px 0px -8% 0px" }
                );

                revealItems.forEach((item) => revealObserver.observe(item));
            }
        }
    });
})();