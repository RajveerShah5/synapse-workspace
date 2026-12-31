const shapes = {
  pulse: "M2 13h5l3-9 4 16 3-7h5",
  calendar: "M3 5h18v16H3zM7 3v4M17 3v4M3 10h18M8 15l3 3 5-5",
  network:
    "M12 2a3 3 0 1 0 0 6 3 3 0 1 0 0-6M5 15a3 3 0 1 0 0 6 3 3 0 1 0 0-6M19 15a3 3 0 1 0 0 6 3 3 0 1 0 0-6M6 15l5-7m2 0 5 7M8 18h8",
  workflows: "M3 3h7v7H3zM14 14h7v7h-7zM6.5 10v7.5H14M10 6.5h7.5V10",
  refresh: "M20 10a8 8 0 1 0-1 7M20 4v6h-6",
  library: "M3 4h5v16H3zM8 4h5v16H8zM14 5l4-1 4 15-4 1z",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0zm-2 5 6 6",
  folder: "M3 19V5q0-1 1-1h6l2 3h8q1 0 1 1v11q0 1-1 1H4q-1 0-1-1Z",
  link: "M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
  sort: "M4 6h11M4 12h7M4 18h4M18 10v11m-4-4 4 4 4-4",
  check: "m4 12 5 5L20 6",
  back: "m14 5-7 7 7 7",
  right: "m10 6 6 6-6 6",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3",
  building: "M4 21V4l10-2v19M2 21h20M14 9h6v12M8 8h2m-2 4h2m-2 4h2",
  menu: "M3 6h18M3 12h18M3 18h18",
};
export function Icon({
  name,
  size = 17,
}: {
  name: keyof typeof shapes;
  size?: number;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={shapes[name]} />
    </svg>
  );
}

export function Logo() {
  return (
    <svg
      width="31"
      height="31"
      viewBox="0 0 32 32"
      fill="#4c50df"
      aria-hidden="true"
    >
      {[0, 60, 120, 180, 240, 300].map((n) => (
        <g key={n} transform={"rotate(" + n + " 16 16)"}>
          <rect
            x="13.5"
            y="1"
            width="5"
            height="12"
            rx="2.5"
            transform="rotate(25 16 13)"
          />
        </g>
      ))}
    </svg>
  );
}

export function Source({ provider }: { provider: string }) {
  const badges: Record<string, [string, string]> = {
    gmail: ["M", "#bb382d"],
    calendar: ["31", "#1e69cd"],
    drive: ["D", "#16865f"],
    ledger: ["$", "#39746c"],
    notion: ["N", "#34373e"],
    jira: ["J", "#3255d9"],
  };
  const badge = badges[provider];
  if (badge)
    return (
      <svg
        width="18"
        height="18"
        role="img"
        aria-label={provider}
        viewBox="0 0 20 20"
      >
        <rect width="20" height="20" rx="5" fill={badge[1]} />
        <text
          textAnchor="middle"
          x="10"
          y="14"
          fill="#fff"
          fontSize="12"
          fontWeight="700"
        >
          {badge[0]}
        </text>
      </svg>
    );
  return provider === "slack" ? (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      role="img"
      aria-label="Slack"
    >
      {["#36c5f0", "#2eb67d", "#ecb22e", "#e01e5a"].map((c, i) => (
        <g key={c} fill={c} transform={"rotate(" + 90 * i + " 12 12)"}>
          <rect x="1" y="7" width="10" height="4.5" rx="2.25" />
          <path d="M11 6H8.75A2.25 2.25 0 1 1 11 3.75Z" />
        </g>
      ))}
    </svg>
  ) : (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      role="img"
      aria-label="GitHub"
    >
      <circle cx="12" cy="12" r="11.5" fill="#20242e" />
      <path
        fill="white"
        d="M9 23v-3c-3 1-4-1-5-2l-1-1c3 0 2 3 6 2l1-2c-6-1-7-6-4-9L6 5l4 1.5h4L18 5l-.2 3c3 3 2 8-4 9 1 1 1 2 1 3v3Z"
      />
    </svg>
  );
}
