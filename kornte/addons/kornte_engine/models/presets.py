# -*- coding: utf-8 -*-
"""Preset keys shared by the user settings and the company defaults.

The same keys are defined in static/src/webclient/tokens/tokens.js. The test
tests/test_presets.py checks that both lists match.
"""

COMPANY_DEFAULT = "company"

COLOUR_PRESET_CHOICES = [
    ("deep_navy", "Deep Navy"),
    ("royal_purple", "Royal Purple"),
    ("emerald", "Emerald"),
    ("ocean", "Ocean"),
    ("sunset", "Sunset"),
    ("slate", "Slate"),
]
DEFAULT_COLOUR_PRESET = "deep_navy"

TYPOGRAPHY_PRESET_CHOICES = [
    ("standard", "Standard"),
    ("dense", "Dense data"),
    ("comfortable", "Comfortable"),
    ("large", "Large and clear"),
    ("classic", "Classic sans"),
    ("formal", "Formal serif"),
]
DEFAULT_TYPOGRAPHY_PRESET = "standard"

# Fine-tuning on top of the preset. "preset" keeps the preset's value. Keys match tokens.js.
FONT_FAMILY_CHOICES = [
    ("preset", "Follow the preset"),
    ("system", "System font"),
    ("open_sans", "Open Sans"),
    ("inter", "Inter"),
    ("roboto", "Roboto"),
    ("source_sans", "Source Sans 3"),
    ("merriweather", "Merriweather (serif)"),
]
TEXT_SIZE_CHOICES = [
    ("preset", "Follow the preset"),
    ("small", "Small"),
    ("medium", "Medium"),
    ("large", "Large"),
    ("x_large", "Extra large"),
]
LINE_HEIGHT_CHOICES = [
    ("preset", "Follow the preset"),
    ("tight", "Tight"),
    ("normal", "Normal"),
    ("relaxed", "Relaxed"),
]
LETTER_SPACING_CHOICES = [
    ("preset", "Follow the preset"),
    ("tight", "Tight"),
    ("normal", "Normal"),
    ("wide", "Wide"),
]
FIGURE_CHOICES = [
    ("preset", "Follow the preset"),
    ("tabular", "Tabular (figures line up in columns)"),
    ("lining", "Lining"),
    ("proportional", "Proportional"),
]
