/** @kornte-module **/

import { registry } from "@web/core/registry";
import { browser } from "@web/core/browser/browser";
import { cookie } from "@web/core/browser/cookie";
import { user } from "@web/core/user";

const serviceRegistry = registry.category("services");
const RELOAD_GUARD_KEY = "kornte_color_scheme_reload_target";

export function systemColorScheme() {
    try {
        return browser.matchMedia("(prefers-color-scheme:dark)").matches ? "dark" : "light";
    } catch {
        return "light";
    }
}

export function currentColorScheme() {
    return cookie.get("color_scheme");
}

export const blockingWebClient = Promise.withResolvers();

export const colorSchemeService = {
    async start() {
        let newColorScheme = systemColorScheme();
        if (["light", "dark"].includes(user.settings?.color_scheme)) {
            newColorScheme = user.settings.color_scheme;
        }
        const current = currentColorScheme();
        if (newColorScheme !== current) {
            cookie.set("color_scheme", newColorScheme);
            // Prevent an infinite reload loop when cookies are restricted by
            // browser policy, proxy rules, or embedded iframes.
            const cookiePersisted = currentColorScheme() === newColorScheme;
            let alreadyAttempted = false;
            try {
                alreadyAttempted = browser.sessionStorage.getItem(RELOAD_GUARD_KEY) === newColorScheme;
                browser.sessionStorage.setItem(RELOAD_GUARD_KEY, newColorScheme);
            } catch {
                alreadyAttempted = false;
            }
            if (cookiePersisted && !alreadyAttempted && (current || (!current && newColorScheme === "dark"))) {
                this.reload();
                await blockingWebClient.promise;
            }
        } else {
            try {
                browser.sessionStorage.removeItem(RELOAD_GUARD_KEY);
            } catch {}
        }
        try {
            browser.matchMedia("(prefers-color-scheme:dark)").addEventListener("change", (e) => {
                if (!["light", "dark"].includes(user.settings?.color_scheme)) {
                    const scheme = e.matches ? "dark" : "light";
                    if (currentColorScheme() !== scheme) {
                        cookie.set("color_scheme", scheme);
                        if (currentColorScheme() === scheme) {
                            this.reload();
                        }
                    }
                }
            });
        } catch (_) {}
        return {
            get systemColorScheme() {
                return systemColorScheme();
            },
            get currentColorScheme() {
                return currentColorScheme();
            },
            get userColorScheme() {
                return user.settings?.color_scheme;
            },
        };
    },
    reload() {
        browser.location.reload();
    },
};
serviceRegistry.add("color_scheme", colorSchemeService);
