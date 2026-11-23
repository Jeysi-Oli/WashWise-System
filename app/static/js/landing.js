/* ==========================================================================
   MODULE: app/static/js/landing.js
   DESCRIPTION: Behavior for the public WashWise landing page.
                Handles the mobile menu, navbar scroll state, active
                section highlighting, reveal-on-scroll animations,
                the interactive "How It Works" steps, and copy buttons.
                The page stays fully usable if this script does not run.
   ========================================================================== */

(function () {
    "use strict";

    // Menu links switch to the dropdown layout at this width (matches landing.css)
    const MOBILE_MENU_QUERY = "(max-width: 980px)";
    const SCROLLED_OFFSET = 12;
    const COPIED_RESET_MS = 1600;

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
        // Items are visible by default. Only items that start below the screen get
        // .is-pending (hidden), then are revealed when scrolled into view.
        // If anything fails, content simply stays visible.
        const revealItems = Array.from(document.querySelectorAll("[data-reveal]"));

        if (revealItems.length && !prefersReducedMotion && "IntersectionObserver" in window) {
            const revealObserver = new IntersectionObserver(
                (entries, observer) => {
                    entries.forEach((entry) => {
                        if (!entry.isIntersecting) return;
                        entry.target.classList.remove("is-pending");
                        observer.unobserve(entry.target); // Animate only once
                    });
                },
                { threshold: 0.08, rootMargin: "0px 0px -6% 0px" }
            );

            revealItems.forEach((item) => {
                const rect = item.getBoundingClientRect();
                // Already on screen (or above it): leave visible
                if (rect.top < window.innerHeight) return;
                item.classList.add("is-pending");
                revealObserver.observe(item);
            });
        }

        // =====================================================================
        // 5. HOW IT WORKS (INTERACTIVE STEPS)
        // =====================================================================
        const board = document.getElementById("workflowBoard");

        if (board) {
            const cards = Array.from(board.querySelectorAll(".workflow-step-card"));
            const nodes = Array.from(board.querySelectorAll(".workflow-node"));
            const track = board.querySelector(".workflow-track");
            const detail = board.querySelector(".workflow-detail");
            const labelEl = document.getElementById("workflowLabel");
            const tipEl = document.getElementById("workflowTip");
            let swapTimer = null;

            const selectStep = (index, { focus = false } = {}) => {
                const card = cards[index];
                if (!card) return;

                cards.forEach((item, i) => {
                    const isActive = i === index;
                    item.classList.toggle("is-active", isActive);
                    if (isActive) {
                        item.setAttribute("aria-current", "step");
                    } else {
                        item.removeAttribute("aria-current");
                    }
                });

                // Progress line and dots follow the selected step
                nodes.forEach((node, i) => {
                    node.classList.toggle("is-reached", i <= index);
                    node.classList.toggle("is-current", i === index);
                });
                if (track) track.style.setProperty("--p", String(index));

                // Fade the tip text out, swap it, then fade it back in
                const applyText = () => {
                    if (labelEl) labelEl.textContent = "Step " + (index + 1) + " of " + cards.length;
                    if (tipEl) tipEl.textContent = card.dataset.tip || "";
                    if (detail) detail.classList.remove("is-changing");
                };

                clearTimeout(swapTimer);
                if (detail && !prefersReducedMotion) {
                    detail.classList.add("is-changing");
                    swapTimer = setTimeout(applyText, 180);
                } else {
                    applyText();
                }

                if (focus) card.focus();
            };

            cards.forEach((card, index) => {
                card.addEventListener("click", () => selectStep(index));

                card.addEventListener("keydown", (e) => {
                    const last = cards.length - 1;
                    let next = null;

                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        selectStep(index);
                        return;
                    }
                    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = index === last ? 0 : index + 1;
                    if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = index === 0 ? last : index - 1;
                    if (e.key === "Home") next = 0;
                    if (e.key === "End") next = last;

                    if (next !== null) {
                        e.preventDefault();
                        selectStep(next, { focus: true });
                    }
                });
            });

            // Start on the step marked active in the HTML (defaults to the first)
            const initial = cards.findIndex((card) => card.classList.contains("is-active"));
            selectStep(initial >= 0 ? initial : 0);
        }

        // =====================================================================
        // 6. COPY BUTTONS (EMAIL / PHONE)
        // =====================================================================
        const copyButtons = document.querySelectorAll(".copy-btn[data-copy]");
        const copyStatus = document.getElementById("copyStatus");

        // Fallback for browsers or contexts without the async clipboard API
        const legacyCopy = (text) => {
            const field = document.createElement("textarea");
            field.value = text;
            field.setAttribute("readonly", "");
            field.style.position = "fixed";
            field.style.opacity = "0";
            document.body.appendChild(field);
            field.select();
            let ok = false;
            try {
                ok = document.execCommand("copy");
            } catch (err) {
                ok = false;
            }
            field.remove();
            return ok;
        };

        const copyText = (text) => {
            if (navigator.clipboard && window.isSecureContext) {
                return navigator.clipboard.writeText(text).then(() => true, () => legacyCopy(text));
            }
            return Promise.resolve(legacyCopy(text));
        };

        copyButtons.forEach((button) => {
            const textEl = button.querySelector(".copy-btn-text");
            const idleText = textEl ? textEl.textContent : "Copy";
            let resetTimer = null;

            button.addEventListener("click", () => {
                copyText(button.dataset.copy || "").then((ok) => {
                    const what = button.dataset.copyLabel || "text";
                    if (copyStatus) {
                        copyStatus.textContent = ok ? "Copied " + what + "." : "Could not copy the " + what + ".";
                    }
                    if (!ok) return;

                    button.classList.add("is-copied");
                    if (textEl) textEl.textContent = "Copied";
                    clearTimeout(resetTimer);
                    resetTimer = setTimeout(() => {
                        button.classList.remove("is-copied");
                        if (textEl) textEl.textContent = idleText;
                    }, COPIED_RESET_MS);
                });
            });
        });
    });
})();