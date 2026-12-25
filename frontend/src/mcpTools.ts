// The tools of LUMINA's MCP server, in the words of the MCP guide. The server's own list is in
// backend/lumina/mcp/server.py: backend/tests/test_mcp.py fails when a tool is missing here.

export interface GuideTool {
  name: string;
  does: string;
}

export const TOOL_GROUPS: { title: string; note: string; tools: GuideTool[] }[] = [
  {
    title: "Look something up",
    note: "Starts no investigation.",
    tools: [
      { name: "list_projects", does: "Shows the projects, their agents and models, and whose key it is." },
      {
        name: "fetch_ticket",
        does: "Gets a ticket from Jira or RTC: description, comments, attachments, and earlier investigations of it.",
      },
      {
        name: "list_files",
        does: "Lists the files in the ticket's attachments and in your uploads, archives opened, and marks the ones LUMINA would use.",
      },
      {
        name: "search_investigations",
        does: "Finds investigations by words, project, status, root cause label, person or age.",
      },
      {
        name: "get_investigation",
        does: "Reads what an earlier investigation found: its report, the log lines it cites, the fault tree, the files, the conversation and the agent's steps.",
      },
    ],
  },
  {
    title: "Ask about the code",
    note: "Starts no investigation. The question and its answer show on the project's page, under your name.",
    tools: [
      {
        name: "ask_code",
        does: "Answers a question about a project's code from its code graph: the functions, their files, who calls whom, what they log. With an investigation it also brings the log lines this code can have printed.",
      },
      { name: "get_code_answer", does: "Reads the answer when it took longer, or an earlier one." },
    ],
  },
  {
    title: "Start an investigation and follow it",
    note: "Shows in LUMINA for everyone, under your name.",
    tools: [
      { name: "upload_text", does: "Uploads a small text file, up to 2 MB." },
      {
        name: "create_upload",
        does: "Uploads any other file from your computer. The assistant runs two curl commands for it, and may ask you first.",
      },
      {
        name: "start_investigation",
        does: "Starts RCA, RCA + FTA, or FTA. If the ticket was investigated before, it shows you those investigations first. With a log of a run that worked, the agent looks for the first place where the two differ.",
      },
      { name: "get_status", does: "Says how far it is: the plan, the agent's messages, reports and errors." },
      {
        name: "get_report",
        does: "Brings the result: the root cause with its label, the summary, the next steps, what is missing, and the link.",
      },
    ],
  },
  {
    title: "Continue an investigation",
    note: "The agent works again and updates the report, except after a cancel.",
    tools: [
      {
        name: "send_message",
        does: "Asks a follow-up question, tells the agent something it didn't know, or adds log files that were missing, also a log of a run that worked. While the agent works, it reads this after its turn, or, if you want to redirect it, after its current step.",
      },
      {
        name: "stop_and_report",
        does: "Tells the working agent to stop searching and to write the report with what it has. Only the person who started it can do this.",
      },
      { name: "review_report", does: "Corrects labels in the report, each with your reason. The agent checks them against the evidence." },
      { name: "add_fta", does: "Turns an RCA into RCA + FTA, with a fault tree. This can't be undone." },
      { name: "cancel_investigation", does: "Ends it without a report. Only the person who started it can do this." },
    ],
  },
];
