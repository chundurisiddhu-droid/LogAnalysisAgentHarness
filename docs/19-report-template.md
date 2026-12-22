# 19 – Your own report template

**As built, release 0.11.0.** Reports can look like your team's own RCA or FTA report. The LUMINA Admin uploads one
HTML file in *Report template*; new reports then use it. Siddhu asked for this on 18 Dec 2026 (AT-6) and said on
22 Dec what matters most: *Open report* opens a new window, and it looks like the team's report.

- **What a report says** is the same with every template: the checked sections of [10](10-reports-and-sharing.md).
- **How it looks** is the template. Without one, reports have LUMINA's own layout.
- A report is drawn once, when its version is made. Changing the template never changes a report that exists.

## Use one

1. Put LUMINA's fields into your HTML file ([below](#write-one)).
2. LUMINA Admin, *Report template*, *Upload a template*. LUMINA tries it on four made-up reports (RCA and RCA + FTA,
   each with everything and with only what every report has). It says what is wrong, with the line. A file with errors
   isn't saved.
3. Look at the preview. It shows the made-up reports as readers would see them.
4. *Make live*, for RCA, for RCA + FTA, or for both. The next report version of any investigation uses it.

To go back, choose an older template or *LUMINA's own layout* there. An old template can be deleted once it isn't live;
the reports made with it stay.

**A template is company material.** Keep it on the server and in your own storage, never in this repository.

## Write one

A template is one HTML page with [Jinja](https://jinja.palletsprojects.com/en/stable/templates/) fields in it:

```html
<h1>{{ report.id }}: {{ root_cause.label | label }}</h1>
{{ summary | rich }}
{% for t in timeline %}
  <p class="{{ t.kind }}">{{ t.time }} {{ t.component }}: {{ t.event | inline }} {{ t.refs | links }}</p>
{% endfor %}
{% if fault_tree %} … {% endif %}
```

`backend/tests/data/report-template.html` is a small, made-up one that uses every field.

### Fields

Optional sections are empty when the agent had nothing to say: test them with `{% if %}`. `refs` is a list of citations;
print it with the filter `links` or `evidence`.

| Name | What is in it |
|------|---------------|
| `report` | `id` (ticket key), `title`, `ticket_url`, `version`, `project`, `project_key`, `date`, `time`, `started_by`, `requested_by`, `turn`, `agent`, `model`, `platform` (RCA + FTA), `primary_log`, `graph`, `setup`, `lumina`, `cost`, `tokens_in`, `tokens_out`, `inputs[]` (`path`, `size`, `from`, `sha256`) |
| `fta` | True for an RCA + FTA report |
| `summary` | Text |
| `use_case` | `problem`, `result`, `scope`, `missing`, `steps[]` |
| `expected_actual` | `expected`, `actual`, `refs` |
| `failure_point` | `component`, `time`, `description`, `refs`, `failure_class` |
| `root_cause` | `statement`, `label`, `evidence_for[]` and `evidence_against[]` (`text`, `refs`), `how_to_confirm`, `event` (RCA + FTA) |
| `findings[]` | `id`, `title`, `detail`, `label`, `refs` |
| `timeline[]` | `time`, `component`, `event`, `refs`, `kind` (`expected`, `deviation`, `failure`, or none) |
| `sequences[]` | `title`, `svg` (the drawing), and what it was drawn from: `participants`, `steps`, `expected`, `observed` |
| `expected_path` | `stages[]` (`id`, `component`, `function`, `ipc`, `status`, `refs`, `note`), `fence` (`last_healthy`, `first_divergent`, `window_start`, `window_end`, `summary`), `svg` |
| `component_map[]` | `name`, `role`, `methods[]`, `source`, `refs` |
| `log_evidence[]` | `ref`, `why` |
| `code_involved` | `items[]` (`ref`, `role`, `why`), `path`, `path_note`, `steps[]` |
| `alternatives[]` | `id`, `hypothesis`, `label`, `evidence_for[]`, `evidence_against[]`, `would_decide` |
| `next_steps[]` | `action`, `owner`, `priority` (`P1` to `P3`, or none), `validation` |
| `verification` | `steps[]` (`step`, `expected`), `notes` |
| `gaps[]`, `assumptions[]` | `missing`, `would_decide`; text |
| `evidence[]` | Everything the report cites, copied: `n`, `id`, `ref`, `name`, `kind` (`lines`, `tool`, `code`, `engineer`), `lines[]` (`no`, `text`), `cut`, `tool`, `text`, `code` |
| `fault_tree` | Only in RCA + FTA: `top`, `events[]` (`id`, `title`, `label`, `label_text`, `gate_text`, `refs`, `reasoning`, `suspect`, `root_cause`, …), `cut_sets[]` (`id`, `order`, `status_text`, `events[]`), `undecided[]`, `review`, `conflicts[]`, `svg`, `data` (the tree in the team's fault-tree format, for your own viewer) |

The code that makes them is `view()` in `backend/lumina/reports/layout.py`.

### Filters

| Filter | Gives |
|--------|-------|
| `rich` | Paragraphs, with **bold** and `code` |
| `inline` | The same on one line, without paragraphs |
| `label` | *Confirmed*, *Hypothesis*, *Ruled out*, *No data*, *Not checked* |
| `failure_class` | The failure class in words |
| `links` | Links to the cited evidence: `#ev-1`, `#ev-2`, … Give each item of `evidence` its `id` so that they lead somewhere |
| `evidence` | The cited items themselves, to show their log lines in place |
| `tojson` | A value inside a script: `const tree = {{ fault_tree.data \| tojson }};` without quotes around it |

All other Jinja filters work too, except `safe`.

### Drawings

LUMINA draws the sequence diagrams, the call chain with the failure fence and the fault tree as SVG, so no diagram library
is needed. The first two take their colours from CSS variables that you can set: `--dg-ink`, `--dg-muted`, `--dg-line`,
`--dg-box`, `--dg-note`, `--dg-ok`, `--dg-fail`, `--dg-fail-bg`, `--dg-font`. The events in `fault_tree.svg` link to
`#ft-E1`, `#ft-E2`, …: use these ids in your list of events.

### Rules

- **Nothing from the internet.** Reports open offline: scripts, styles, fonts and pictures go into the file (`data:`
  addresses work). LUMINA refuses a template that loads something, and the report's own page forbids it as well.
- **Text is always escaped**, so a log line can't become HTML. A template can't switch that off, and a value inside a
  script needs `tojson`.
- **Scripts are allowed**, for tabs or an interactive viewer. They run in a closed-off frame: no cookies, no
  `localStorage`, no access to LUMINA or to the reader's name. Downloads and pop-ups work.
- **No confidence ratings.** LUMINA has none to give: show `root_cause.label` instead.
- UTF-8, one file, at most 5 MB.

## When something goes wrong

- **A live template fails on a report:** the report is made in LUMINA's own layout, the investigation says so, and
  `lumina.log` has the details. No report is lost.
- **After an upgrade:** if a release changes a field that the template uses, the same happens. *Make live* tries the
  template again and says what to change.

## Not built

A template per project (there is one per agent, for all projects), making old reports again in a new template, and editing
a template in the browser.

Proposed here, not confirmed by Siddhu yet: plain RCA reports can use the same template, without its fault-tree parts;
scripts are allowed in a template; a report opens in a window of its own and not in a tab.
