# 19 – Your own report template

**As built, release 0.12.1.** Reports can look like your team's own RCA or FTA report. The LUMINA Admin uploads one
HTML file in *Report template*; new reports then use it. Siddhu asked for this on 18 Dec 2026 (AT-6) and said on
22 Dec what matters most: *Open report* shows a page that looks like the team's report. It opens in a new browser tab
(23 Dec; before 0.12.1 it was a window of its own).

- **What a report says** is the same with every template: the checked sections of [10](10-reports-and-sharing.md).
- **How it looks** is the template. Without one, reports have LUMINA's own layout.
- A report is drawn once, when its version is made. Changing the template never changes a report that exists.

## Use one

1. Put LUMINA's fields into your HTML file ([below](#write-one)).
2. LUMINA Admin, *Report template*, *Upload a template*. LUMINA tries it on six made-up reports (with logs,
   without logs, and of the older agent RCA, each with everything and with only what every report has). It says what is wrong, with the line. A file with
   errors isn't saved. If only the reports without logs fail, it is saved for the others ([below](#reports-without-logs)).
3. Look at the preview. It shows the made-up reports as readers would see them.
4. *Make live*, for *Reports with logs*, *Reports without logs* or *Older RCA reports*, or for several. The first two are the reports of the
   one flow; the older RCA + FTA and FTA reports use the same ones, so what was live before 0.37 stays live. The next report version of any investigation uses it.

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
| `report` | `id` (ticket key), `title`, `ticket_url`, `version`, `project`, `project_key`, `date`, `time`, `started_by`, `requested_by`, `turn`, `agent`, `model`, `platform` (with a fault tree), `primary_log`, `graph`, `source_code` (since 0.38.0: which source code the agent had, for example *commit 4f1c2ab, software 24.50.1*, or empty), `setup`, `lumina`, `cost`, `tokens_in`, `tokens_out`, `cause_title` (*Root cause*, or *Leading cause* in a report without logs), `inputs[]` (`path`, `size`, `from`, `sha256`) |
| `fta` | True for a report with a fault tree: all but those of the older agent RCA |
| `stages[]` | Since 0.37.0: the stages of the one flow, `number`, `title`, `runs`, `note` (why it was left out). Empty for the older agents |
| `summary` | Text |
| `use_case` | `problem`, `result`, `scope`, `missing`, `steps[]` |
| `expected_actual` | `expected`, `actual`, `refs` |
| `failure_point` | Not in reports without logs. `component`, `time`, `description`, `refs`, `failure_class` |
| `root_cause` | `statement`, `label`, `evidence_for[]` and `evidence_against[]` (`text`, `refs`), `how_to_confirm`, `event` (with a fault tree). Its heading is `report.cause_title` |
| `good_run` | Since 0.29.0, and only when a log was compared with a good run ([10](10-reports-and-sharing.md#compared-with-the-good-run)). `comparisons[]`: `good`, `good_line`, `problem`, `problem_line` (both files, and the line where they are lined up), `lined_up_at`, `summary`, `timed` (whether there are times), `steps[]` (`step`, `first`, and `good` and `problem`, each with `line`, `time`, `note`, `refs`), `first`, `follows[]` and `set_aside[]` (`title`, `why`, `kind`, `refs`), `not_looked` (a number) |
| `implementation_gap[]` | Since 0.38.0, and only when the agent had the [source code](21-source-code.md). `id`, `statement`, `label`, `why` (what the label comes from), `should` and `does` (each `text`, `refs`), `code[]` (the cited lines: `path`, `function`, `lines[]` with `no`, `text`, `cited`), `happened` (`yes`, `answer_text`, `text`, `refs`) |
| `findings[]` | `id`, `title`, `detail`, `label`, `refs` |
| `timeline[]` | `time`, `component`, `event`, `refs`, `kind` (`expected`, `deviation`, `failure`, or none) |
| `sequences[]` | `title`, `svg` (the drawing), and what it was drawn from: `participants`, `steps`, `expected`, `observed` |
| `expected_path` | `stages[]` (`id`, `component`, `function`, `ipc`, `status`, `refs`, `note`, and since 0.37.0 `good_refs` and `lines[]`: `text`, `level`, `found` and `good`, the lines in the logs and in the good run, or none when not counted, `when`), `fence` (`last_healthy`, `first_divergent`, `window_start`, `window_end`, `summary`), `svg` |
| `component_map[]` | `name`, `role`, `methods[]`, `source`, `refs` |
| `log_evidence[]` | `ref`, `why` |
| `code_involved` | `items[]` (`ref`, `role`, `why`), `path`, `path_note`, `steps[]` |
| `alternatives[]` | `id`, `hypothesis`, `label`, `evidence_for[]`, `evidence_against[]`, `would_decide` |
| `next_steps[]` | `action`, `owner`, `priority` (`P1` to `P3`, or none), `validation` |
| `verification` | `steps[]` (`step`, `expected`), `notes` |
| `gaps[]`, `assumptions[]` | `missing`, `would_decide`, `stopped_by` (since 0.25.0: who stopped the search before this was checked, or empty; `missing` says it too, so an older template shows it as well), `good_run` (since 0.29.0: a good run would decide it), `left_out` (since 0.39.0: not checked because a person asked to leave it out; `missing` says it too); text |
| `evidence[]` | Everything the report cites, copied: `n`, `id`, `ref`, `name`, `kind` (`lines`, `source`, `tool`, `code`, `engineer`), `lines[]` (`no`, `text`, and since 0.38.0 `cited`: lines of source code come with a few around them), `cut`, `tool`, `text`, `code` |
| `fault_tree` | Not for the older agent RCA: `top`, `events[]` (`id`, `title`, `label`, `label_text`, `gate_text`, `refs`, `reasoning`, `suspect`, `root_cause`, …), `cut_sets[]` (`id`, `order`, `status_text`, `events[]`), `undecided[]`, `review`, `conflicts[]`, `svg`, `data` (the tree in the team's fault-tree format, for your own viewer) |

The code that makes them is `view()` in `backend/lumina/reports/layout.py`.

### Reports without logs

An investigation can run without a log of the failure. Its report has no `failure_point`, `findings`, `alternatives` or `expected_path.fence`, and often no
`log_evidence`, `report.primary_log` or `report.inputs`. Two changes make a template from before 0.12.0 ready for it:

- put everything that uses `failure_point` between `{% if failure_point %}` and `{% endif %}`;
- print `{{ report.cause_title }}` where the template says "Root cause".

A template that fails only on these is still saved, and works for the others. LUMINA shows what stops it, and doesn't let you make it live
for *Reports without logs*. Until it is ready, they have LUMINA's own layout.

### The stages and the lines of a step

A template from before 0.37 works without a change, and says in LUMINA Admin that it doesn't show *Stages of the flow*. To show them, add for example:

```html
{% for s in stages %}
  <p>{{ s.number }}. {{ s.title }}{% if not s.runs %} (left out){% endif %} {{ s.note }}</p>
{% endfor %}
{% if expected_path %}{% for s in expected_path.stages %}{% for l in s.lines %}
  <p>{{ s.id }} {{ l.text }}: {{ l.found }} in the logs, {{ l.good }} in the good run</p>
{% endfor %}{% endfor %}{% endif %}
```

### Implementation gaps

A template from before 0.38 works without a change, but shows no implementation gaps. To show them, add for example:

```html
{% if implementation_gap %}<section id="s-implementation_gap"><h2>Implementation gap</h2>
{% for g in implementation_gap %}
  <h3>{{ g.label | label }} {{ g.statement | inline }}</h3>
  <p>Should: {{ g.should.text | inline }}</p>
  <p>Does: {{ g.does.text | inline }}</p>
  {% for c in g.code %}<p>{{ c.function }} {{ c.path }}</p>
  <pre>{% for l in c.lines %}{% if l.cited %}<b>{{ l.no }} {{ l.text }}</b>{% else %}{{ l.no }} {{ l.text }}{% endif %}
{% endfor %}</pre>{% endfor %}
  <p>Did it happen here? {{ g.happened.answer_text }}. {{ g.happened.text | inline }} {{ g.happened.refs | links }}</p>
{% endfor %}</section>{% endif %}
```

The `id` is where the link *See it in the report* of an investigation goes.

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

### The good run

Without a change, a template works as before, and the lines of the comparison are in the list of evidence. To show the section, add for example:

```html
{% if good_run %}{% for c in good_run.comparisons %}
  <h2>Compared with the good run</h2>
  {{ c.summary | rich }} <p data-good="{{ c.good }}:{{ c.good_line }}" data-problem="{{ c.problem }}:{{ c.problem_line }}"></p>
  <table>{% for s in c.steps %}
    <tr{% if s.first %} class="first"{% endif %}><td>{{ s.step | inline }}</td>
      <td>{{ s.good.time }} {{ s.good.note | inline }} {{ s.good.refs | links }}</td>
      <td>{{ s.problem.time }} {{ s.problem.note | inline }} {{ s.problem.refs | links }}</td></tr>{% endfor %}
  </table>
  {% for i in c.set_aside %}<p>Set aside: {{ i.title | inline }}. {{ i.why | inline }}</p>{% endfor %}
{% endfor %}{% endif %}
```

### Drawings

LUMINA draws the sequence diagrams, the call chain with the failure fence and the fault tree as SVG, so no diagram library
is needed. The first two take their colours from CSS variables that you can set: `--dg-ink`, `--dg-muted`, `--dg-line`,
`--dg-box`, `--dg-note`, `--dg-ok`, `--dg-fail`, `--dg-fail-bg`, `--dg-font`. The events in `fault_tree.svg` link to
`#ft-E1`, `#ft-E2`, …: use these ids in your list of events.

### Links to the log

A click on a cited line opens the log at that line, below the report ([10](10-reports-and-sharing.md#from-a-cited-line-to-the-log)).
LUMINA adds what is needed when it shows the report, so a template needs no code for it, and the stored and downloaded file
stays as your template made it. LUMINA finds the lines by these marks:

| In the page | What a click does |
|-------------|-------------------|
| What the filter `links` prints, and the events of LUMINA's drawings | Opens that line. Nothing to do |
| `data-ref="{{ e.ref }}"` on the block of an item of `evidence` or `log_evidence` | Every line in it can be clicked. A block with an id from `evidence` also gets a link *Open in the log* |
| `class="ln"` on the element with a line's number, with the text right after it | Says which line was clicked. Where a page shows a line of `evidence` again, for example in a timeline, it can be clicked there too, without `data-ref`. Each line needs an element of its own there |
| `/inputs/…:303` in a sentence | Opens that line. Nothing to do |
| `data-good="{{ c.good }}:{{ c.good_line }}" data-problem="{{ c.problem }}:{{ c.problem_line }}"` on an empty element | LUMINA puts the link *Open both logs side by side* into it. In a downloaded report it stays empty |

For example:

```html
{% for e in evidence %}
  <div id="{{ e.id }}" data-ref="{{ e.ref }}">
    <h4>{{ e.ref }}</h4>
    {% for l in e.lines %}<p><span class="ln">{{ l.no }}</span> {{ l.text }}</p>{% endfor %}
  </div>
{% endfor %}
```

### Boxes in the user guide

The user guide shows an example report in the template that is live for *Reports with logs*. Its content is made up. The template can say what the parts of the page are:

```html
<div class="tabs" data-guide="Changes between the report and the fault tree.">…</div>
```

Each element with `data-guide` gets a box with a number, from the top of the file to its end, and its text stands under the report beside that number. A few on the first screen are enough. The boxes are only in the guide: a real report
looks the same with and without `data-guide`. Write formally there, as in the rest of the guide ([22](22-guides.md#how-a-text-is-written)). A template without `data-guide` is shown without boxes.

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
scripts are allowed in a template.
