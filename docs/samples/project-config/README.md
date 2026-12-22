# Sample project config (fictional)

What a project admin would maintain in LUMINA Admin for one project.
All content is invented for illustration.

```
project-config/
├── AGENTS.md                         always loaded: project knowledge for the agent
└── skills/
    └── tcu-uplink-sessions/
        └── SKILL.md                  loaded only when the agent needs it
```

Upload both in LUMINA Admin, *Agent setup*, or on the project's own page `/manage/<KEY>`, then publish.
Tools are not chosen per project: the agent always has LUMINA's own (`log_*`, and `graph_*` when the project has
a code graph), and Python scripts that the LUMINA Admin approved.
