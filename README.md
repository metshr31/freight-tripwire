# NoRecommendedSection theme for Windows 11 Start Menu Styler

A simple theme which just removes the "Recommended" section from the Start menu.

**Author**: [m417z](https://github.com/m417z)

![Screenshot](screenshot.png)

## Theme selection

The theme is integrated into the mod and can be selected directly from the mod's
settings:

* Open the Windows 11 Start Menu Styler mod in Windhawk.
* Go to the "Settings" tab.
* Select the theme and save the settings.

## Manual installation

The theme styles can also be imported manually. To do that, follow these steps:

* Open the Windows 11 Start Menu Styler mod in Windhawk.
* Go to the "Settings" tab and select "Textual mode".
* Copy the content below to the text box and click "Save settings".

### Redesigned Start menu

A variant for the [redesigned Windows 11 Start
menu](https://microsoft.design/articles/start-fresh-redesigning-windows-start-menu/)
that is available on version 24H2 and later.

*This variant is missing for the redesigned Start menu, but you can find a
variant that keeps the Recommended button below.*

> [!NOTE]
> The redesigned Start menu [provides an
> option](https://www.windowslatest.com/2025/06/15/remove-turn-off-windows-11-start-menu-recommended-section-version-24h2/)
> to disable the Recommended section natively.

### Classic Start menu

<details>
<summary>Content to import (click to expand)</summary>

```yaml
controlStyles:
  - target: Windows.UI.Xaml.Controls.Grid#TopLevelSuggestionsListHeader
    styles:
      - Visibility=Collapsed
  - target: Windows.UI.Xaml.Controls.Grid#NoTopLevelSuggestionsText
    styles:
      - Visibility=Collapsed
  - target: Windows.UI.Xaml.Controls.Grid#TopLevelSuggestionsContainer
    styles:
      - Height=0
  - target: Windows.UI.Xaml.Controls.GridView#RecommendedList
    styles:
      - Visibility=Collapsed
  - target: Windows.UI.Xaml.Controls.Grid#ShowMoreSuggestions
    styles:
      - Visibility=Collapsed
  - target: StartMenu.PinnedList
    styles:
      - Height=504
```
</details>

## Keep Recommended button

A modification of NoRecommendedSection that moves the "Recommended" button next
to the "All" button. This way the "Recommended" list is still accessible without
taking up space.

**Note**: The button will only appear after a few entries are added to the
Recommended list, so you may need to open a few files and restart explorer to
see any difference.

![Screenshot](screenshot-with-button.png)

### Redesigned Start menu

A variant for the [redesigned Windows 11 Start
menu](https://microsoft.design/articles/start-fresh-redesigning-windows-start-menu/)
that is available on version 24H2 and later.

<details>
<summary>Content to import (click to expand)</summary>

```yaml
controlStyles:
  - target: Grid#TopLevelSuggestionsListHeader
    styles:
      - Height=0
      - Visibility=>showMoreSuggestionsVisible
  - target: Grid#TopLevelSuggestionsRoot
    styles:
      - Grid.Row=0
      - MaxHeight=54
      - RenderTransform:=<TranslateTransform Y="22"/>
  - target: Grid#ShowMoreSuggestions
    styles:
      - Visibility={{showMoreSuggestionsVisible}}
      - Margin=0
  - target: Button#ShowMoreSuggestionsButton > Grid > ContentPresenter > StackPanel > TextBlock
    styles:
      - Text=Recommended
  - target: Grid#TopLevelHeader > Grid[2] > Button
    styles:
      - RenderTransform:=<TranslateTransform X="{{(1-showMoreSuggestionsVisible)*-135}}"/>
```
</details>

### Classic Start menu

<details>
<summary>Content to import (click to expand)</summary>

```yaml
controlStyles:
  - target: Windows.UI.Xaml.Controls.Grid#TopLevelSuggestionsListHeader
    styles:
      - Visibility=Collapsed
  - target: Windows.UI.Xaml.Controls.Grid#NoTopLevelSuggestionsText
    styles:
      - Height=0
  - target: Windows.UI.Xaml.Controls.Grid#TopLevelSuggestionsContainer
    styles:
      - Height=0
  - target: Windows.UI.Xaml.Controls.Grid#ShowMoreSuggestions
    styles:
      - RenderTransform:=<TranslateTransform Y="-572" X="-55" />
  - target: StartMenu.PinnedList
    styles:
      - Height=504
  - target: Windows.UI.Xaml.Controls.Grid#ShowMoreSuggestions > Windows.UI.Xaml.Controls.Button > Windows.UI.Xaml.Controls.ContentPresenter > Windows.UI.Xaml.Controls.StackPanel > Windows.UI.Xaml.Controls.TextBlock
    styles:
      - Text=Recommended
```
</details>

### Restore EDGAR filing checks

Set the repository's **Actions secret** `SEC_USER_AGENT` under **Settings → Secrets and variables → Actions**. The value should identify the application and a real monitored contact email, as described by the [SEC fair-access guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data). Use a contact authorized for this purpose; do not commit it to the repo. No SEC API key is required.

Tripwire checks the existing market-wide 8-K feed and, independently, Hub Group's official SEC submissions feed for 8-K, 10-K, 10-Q and late-filing notices. Both routes use the same filing index link to avoid duplicate alerts. A new source starts with a quiet baseline. After setup, confirm the next routine run's `daily_operations.json` shows EDGAR sources checked successfully, not just a green workflow. A missing contact is explicitly counted as skipped coverage, not a successful scan.

### Federal new-complaint discovery pilot (2026-12-31)

Separate from appellate decisions. Three public CM/ECF event feeds (Eastern
Tennessee, Northern Texas, Northern Ohio) are screened against the whole
existing company roster using conservative legal-party matching. Four bounded
CourtListener RECAP custom Atom queries cover 16 selected freight-company
search names nationwide (brokers, truckload, LTL, rail). The 20-result limit
and late or missing RECAP data mean this is **not comprehensive docket
coverage**. Additional districts and company queries require testing before
activation; ILND/NJD returned intermittent HTTP 503 in the pilot and were
not enabled.

A new initial civil complaint involving the watched corporate plaintiff, or a
commercially relevant watched defendant, is a TIP for editorial review, not
a liability finding or verified dollar amount. Ordinary injury claims and
ambiguous names are filtered where identifiable. Official feed timestamps
describe docket entries, while RECAP midnight values are document dates only;
date-only releases must satisfy the bounded first-observation freshness gate.
Case numbers or RECAP IDs deduplicate within each feed; same normalized
headline/court/date provides best-effort cross-feed deduplication. Existing
feeds seed quietly; no historic notifications. Official RSS links may lead
to login/fee-bearing docket reports; the application does not open or buy
those documents. RECAP documents may be unavailable. The pilot replayed the
actual free RECAP result for Steam Logistics v Twin-Star (Dec 28, 2026, first
document) and a clearly synthetic native-feed fixture for that case. No paid
PACER access or automated filing.

