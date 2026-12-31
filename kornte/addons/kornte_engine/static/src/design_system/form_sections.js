/** @kornte-module **/

/**
 * Kornte Pro's form-section adapter for Kornte's native FormCompiler.
 *
 * Titled <group string="..."> nodes become semantic sections. The native
 * group component remains responsible for rendering all
 * fields, modifiers, labels, widgets, and inline views inside the section.
 * No business view or model is rewritten at install time.
 */
import { Component, useState } from "@kornte/owl";
import { registry } from "@web/core/registry";
import { append, createElement } from "@web/core/utils/xml";
import { FormRenderer } from "@web/views/form/form_renderer";
import { copyAttributes } from "@web/views/view_compiler";
import { toStringExpression } from "@web/views/utils";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { InnerGroup, OuterGroup } from "@web/views/form/form_group/form_group";

const sectionExtensions = registry.category("kornte_engine.form_sections");
let nextSectionId = 0;

function parseBoolean(value, fallback = false) {
    if (value === null || value === undefined || value === "") {
        return fallback;
    }
    return ["1", "true", "yes", "on"].includes(String(value).trim().toLowerCase());
}

function isExplicitlyFalse(value) {
    return value !== null && ["0", "false", "no", "off"].includes(String(value).trim().toLowerCase());
}

function hasGroupAncestor(node) {
    // A relational field can contain its own embedded form. Treat a group at
    // that form's root as top-level even when its XML sits inside an outer
    // form group in the source document.
    const currentForm = node.closest("form");
    for (let parent = node.parentElement; parent && parent !== currentForm; parent = parent.parentElement) {
        if (parent.tagName?.toLowerCase() === "group") {
            return true;
        }
        if (parent.tagName?.toLowerCase() === "form") {
            break;
        }
    }
    return false;
}

function findExtension(node) {
    const keys = [node.getAttribute("name"), node.getAttribute("id"), node.getAttribute("string")]
        .map((value) => (value || "").trim())
        .filter(Boolean);
    for (const key of keys) {
        if (sectionExtensions.contains(key)) {
            return sectionExtensions.get(key);
        }
    }
    return {};
}

function sectionConfig(node) {
    const explicitSection = node.getAttribute("kornte_section");
    if (isExplicitlyFalse(explicitSection)) {
        return null;
    }

    const extension = findExtension(node) || {};
    const title = (node.getAttribute("kornte_title") || extension.title || node.getAttribute("string") || "").trim();
    const explicitlyRequested = parseBoolean(explicitSection);
    const registered = Object.keys(extension).length > 0;
    const isTopLevel = !hasGroupAncestor(node);
    const hasDeclaredTitle = Boolean(node.getAttribute("string") || node.getAttribute("kornte_title"));

    // An explicit title is an intentional section even inside Kornte's two-column
    // group layout. Untitled nested layout groups stay native unless a view or
    // Kornte Pro registry entry opts them in.
    if (!title || (!isTopLevel && !hasDeclaredTitle && !explicitlyRequested && !registered)) {
        return null;
    }

    const rawIcon = (node.getAttribute("kornte_icon") || extension.icon || "").trim().toLowerCase();
    const iconName = rawIcon.replace(/^fa-/, "");
    const icon = /^[a-z0-9][a-z0-9-]{0,39}$/.test(iconName) ? `fa-${iconName}` : "";
    const description = (node.getAttribute("kornte_description") || extension.description || "").trim();
    const collapsible = parseBoolean(
        node.getAttribute("kornte_collapsible"),
        Boolean(extension.collapsible)
    );
    const collapsed = collapsible && parseBoolean(
        node.getAttribute("kornte_collapsed"),
        Boolean(extension.collapsed)
    );

    return { title, icon, description, collapsible, collapsed };
}

export class KornteFormSection extends Component {
    static template = "kornte_engine.FormSection";
    static props = {
        "class": { type: String, optional: true },
        title: String,
        icon: { type: String, optional: true },
        description: { type: String, optional: true },
        collapsible: { type: Boolean, optional: true },
        collapsed: { type: Boolean, optional: true },
        slots: { type: Object, optional: true },
    };

    setup() {
        this.state = useState({ collapsed: Boolean(this.props.collapsible && this.props.collapsed) });
        const id = ++nextSectionId;
        this.titleId = `kornte-form-section-title-${id}`;
        this.descriptionId = `kornte-form-section-description-${id}`;
        this.bodyId = `kornte-form-section-body-${id}`;
    }

    toggle() {
        if (this.props.collapsible) {
            this.state.collapsed = !this.state.collapsed;
        }
    }

    get toggleLabel() {
        return this.state.collapsed ? _t("Expand section") : _t("Collapse section");
    }
}

// FormCompiler resolves component names through FormRenderer.components.
Object.assign(FormRenderer.components, { KornteFormSection });
if (OuterGroup) {
    OuterGroup.components = Object.assign(OuterGroup.components || {}, { KornteFormSection });
}
if (InnerGroup) {
    InnerGroup.components = Object.assign(InnerGroup.components || {}, { KornteFormSection });
}

function ensureKornteFormSection(rendererClass) {
    if (rendererClass) {
        if (!rendererClass.components) {
            rendererClass.components = {};
        }
        if (!rendererClass.components.KornteFormSection) {
            rendererClass.components.KornteFormSection = KornteFormSection;
        }
    }
}

// Ensure any FormRenderer subclasses already registered in views registry (like AccountMoveFormRenderer) get KornteFormSection
const viewsRegistry = registry.category("views");
for (const view of viewsRegistry.getAll()) {
    ensureKornteFormSection(view.Renderer);
}

viewsRegistry.addEventListener("UPDATE", ({ detail }) => {
    if (detail?.value?.Renderer) {
        ensureKornteFormSection(detail.value.Renderer);
    }
});

// Patch FormRenderer setup so ANY instance of FormRenderer or custom subclass (e.g. AccountMoveFormRenderer)
// guarantees its constructor.components has KornteFormSection before render
patch(FormRenderer.prototype, {
    setup() {
        super.setup(...arguments);
        ensureKornteFormSection(this.constructor);
    },
});

/**
 * The form_compilers registry is the supported extension point used by Kornte's
 * FormCompiler. Running before the built-in group compiler lets Kornte wrap the
 * native result without replacing its field/group rendering implementation.
 */
registry.category("form_compilers").add("kornte_engine_form_sections", {
    selector: "group",
    doNotCopyAttributes: true,
    fn(node, params) {
        const compiledGroup = this.compileGroup(node, params);
        if (!compiledGroup) {
            return compiledGroup;
        }

        // The custom registry entry owns attribute copying because it may return
        // a wrapper rather than the native group component.
        copyAttributes(node, compiledGroup);
        const config = sectionConfig(node);
        if (!config) {
            return compiledGroup;
        }

        // The title is rendered by Kornte's shared section header instead of
        // the native horizontal separator. Only remove this group's own title;
        // nested groups keep their own native subheadings.
        for (const child of Array.from(compiledGroup.children || [])) {
            if (child.getAttribute?.("t-set-slot") === "title") {
                child.remove();
            }
        }

        const hasEmbeddedTable = Boolean(
            node.querySelector("field > list, field > tree, field > kanban, table")
        );
        const sectionAttrs = {
            title: toStringExpression(config.title),
            icon: toStringExpression(config.icon),
            description: toStringExpression(config.description),
            collapsible: config.collapsible ? "true" : "false",
            collapsed: config.collapsed ? "true" : "false",
        };
        if (hasEmbeddedTable && !node.classList.contains("o_keep_compact_col")) {
            sectionAttrs.class = toStringExpression("kornte_form_section--fullwidth");
        }
        const section = createElement("KornteFormSection", sectionAttrs);
        append(section, compiledGroup);
        return section;
    },
});
