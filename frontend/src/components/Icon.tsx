const PATHS = {
  search: "M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14M20 20l-4-4",
  right: "M9 5l7 7-7 7",
  back: "M15 5l-7 7 7 7",
  plus: "M12 5v14M5 12h14",
  up: "M12 16V4M7 9l5-5 5 5M4 16v4h16v-4",
  check: "M5 13l4 4L19 7",
  down: "M5 9l7 7 7-7",
  minus: "M6 12h12",
  warn: "M12 6v8M12 18v.01",
  info: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18M12 11v5M12 7.5v.01",
  alert: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18M12 7.5v5M12 16v.01",
  tag: "M4 4h8l8.5 8.5-8 8L4 12zM8.2 8.2v.01",
  x: "M6 6l12 12M18 6L6 18",
  file: "M6 3h8l4 4v14H6zM14 3v5h4M9 13h6M9 17h6",
  clock: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18M12 7v5l3 2",
  chat: "M4 5h16v11H9l-5 4z",
  send: "M5 12h14M13 6l6 6-6 6",
  dots: "M5 12h.01M12 12h.01M19 12h.01",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
};

/** A small line drawing in the colour of the text around it. It says nothing by itself. */
export function Icon({ name, size = 18 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ flex: "0 0 auto" }}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
