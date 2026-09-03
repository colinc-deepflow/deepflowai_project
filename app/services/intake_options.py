"""
The sectors we ask about, and the software each one actually runs.

Why this file exists at all
---------------------------
The first version of the "what do you already use?" question was one fixed list
of twelve tick boxes, and every one of them was a trades tool - Tradify,
ServiceM8, Jobber, Simpro, Xero. That is fine if a plumber fills the form in.
A recruitment agency has literally nothing to tick, so the answer comes back
empty, and an empty answer is worse than no question: the intake agent is told
"they run nothing", loses its best opening line, and falls back to generic
patter about quoting. We watched that happen on a real submission.

So the list has to follow the sector. That means the sector has to be a chosen
value rather than free text, and the sector-to-tools map has to live in exactly
one place - here - because it is read by three things that must agree:

  * the contact form template, which renders the dropdown and every tool group
  * the browser, which shows the group matching the chosen sector
  * the server, which turns the chosen sector into the industry we store

If those three drift apart the form silently offers boxes the server throws
away, which is the sort of bug that only shows up in a customer's enquiry.

Editing this file
-----------------
Add a sector by adding an entry to SECTORS. Add a tool by adding a string to
that sector's "tools". Nothing else needs changing - the form and the server
both rebuild themselves from this. Keep each list to roughly ten; past that
people stop reading and start scrolling, and a scrolled-past box is an unticked
box.

The tick boxes are a shortcut, never a limit. Every sector keeps the free
"anything else?" field, because there will always be a tool we have not heard
of and that tool is usually the interesting one.
"""

from __future__ import annotations

from typing import Any


# Kept as tuples so a caller cannot accidentally mutate the shared definition
# for every other request in the process.
SECTORS: tuple[dict[str, Any], ...] = (
    {
        "value": "trades",
        "label": "Trades and construction",
        "tools": (
            "Tradify",
            "ServiceM8",
            "Jobber",
            "Simpro",
            "Fergus",
            "Xero",
            "QuickBooks",
            "Sage",
            "WhatsApp",
            "Spreadsheets",
            "Pen and paper",
        ),
    },
    {
        "value": "recruitment",
        "label": "Recruitment and staffing",
        "tools": (
            "Bullhorn",
            "Vincere",
            "JobAdder",
            "Recruit CRM",
            "LinkedIn Recruiter",
            "Indeed",
            "Microsoft 365 / Outlook",
            "Google Workspace",
            "WhatsApp",
            "Spreadsheets",
        ),
    },
    {
        "value": "professional",
        "label": "Professional services (accountancy, legal, consulting)",
        "tools": (
            "Xero",
            "QuickBooks",
            "Sage",
            "IRIS",
            "Ignition",
            "Clio",
            "HubSpot",
            "Microsoft 365 / Outlook",
            "Google Workspace",
            "Spreadsheets",
        ),
    },
    {
        "value": "retail",
        "label": "Retail and ecommerce",
        "tools": (
            "Shopify",
            "WooCommerce",
            "Squarespace",
            "Amazon Seller Central",
            "eBay",
            "Square",
            "Xero",
            "QuickBooks",
            "Mailchimp",
            "Spreadsheets",
        ),
    },
    {
        "value": "hospitality",
        "label": "Hospitality, food and events",
        "tools": (
            "ResDiary",
            "OpenTable",
            "SevenRooms",
            "Square",
            "Zettle",
            "Deliveroo / Just Eat / Uber Eats",
            "Xero",
            "WhatsApp",
            "Spreadsheets",
            "Pen and paper",
        ),
    },
    {
        "value": "care",
        "label": "Health, care and wellbeing",
        "tools": (
            "Cliniko",
            "Jane",
            "Pabau",
            "SystmOne / EMIS",
            "Calendly",
            "Microsoft 365 / Outlook",
            "WhatsApp",
            "Spreadsheets",
            "Pen and paper",
        ),
    },
    {
        "value": "property",
        "label": "Property, lettings and estate agency",
        "tools": (
            "Reapit",
            "Alto",
            "Jupix",
            "Rightmove / Zoopla portals",
            "Fixflo",
            "Xero",
            "Microsoft 365 / Outlook",
            "WhatsApp",
            "Spreadsheets",
        ),
    },
    {
        "value": "logistics",
        "label": "Transport, logistics and field service",
        "tools": (
            "Samsara",
            "Verizon Connect",
            "Webfleet",
            "BigChange",
            "Tradify",
            "Xero",
            "WhatsApp",
            "Spreadsheets",
            "Pen and paper",
        ),
    },
    {
        # The catch-all deliberately lists the tools almost every business has,
        # so that even a sector we never thought of has something honest to
        # tick. "Nothing to tick" is the failure we are designing away from.
        "value": "other",
        "label": "Something else",
        "tools": (
            "Microsoft 365 / Outlook",
            "Google Workspace",
            "A CRM (HubSpot, Salesforce, Pipedrive)",
            "Xero",
            "QuickBooks",
            "Sage",
            "Slack",
            "WhatsApp",
            "Mailchimp",
            "Spreadsheets",
            "Pen and paper",
        ),
    },
)


SECTOR_VALUES: frozenset[str] = frozenset(sector["value"] for sector in SECTORS)

# The value that opens the "tell us in your own words" box on the form.
OTHER_SECTOR = "other"

MAX_INDUSTRY_LENGTH = 255


def sector_by_value(value: Any) -> dict[str, Any] | None:
    text = str(value or "").strip().lower()

    for sector in SECTORS:
        if sector["value"] == text:
            return sector

    return None


def tools_for(value: Any) -> tuple[str, ...]:
    sector = sector_by_value(value)
    return tuple(sector["tools"]) if sector else ()


def resolve_industry(sector_value: Any, other_text: Any = "") -> str | None:
    """
    Turn the dropdown choice into the industry string we store and show the AI.

    We store the readable label ("Recruitment and staffing"), not the internal
    slug, because this string is handed straight to the intake and triage
    agents and to Colin's dashboard. A model reads a label; nobody reads
    "recruitment".

    Three cases, in order:

      * a known sector that is not "Something else" -> its label
      * anything at all typed in the free box       -> that text, trimmed
      * neither                                     -> None

    The free box wins over the "Something else" label because "Dog grooming"
    tells us far more than "Something else" does. It also means a form posted
    by an older cached page, which still sends free text in `industry`, keeps
    working instead of losing the answer - worth the four lines.
    """
    sector = sector_by_value(sector_value)

    if sector is not None and sector["value"] != OTHER_SECTOR:
        return sector["label"]

    typed = str(other_text or "").strip()

    if typed:
        return typed[:MAX_INDUSTRY_LENGTH]

    if sector is not None:
        return sector["label"]

    # No recognised sector and nothing typed: fall back to whatever was sent,
    # so a stray value is preserved rather than silently dropped.
    fallback = str(sector_value or "").strip()
    return fallback[:MAX_INDUSTRY_LENGTH] or None
