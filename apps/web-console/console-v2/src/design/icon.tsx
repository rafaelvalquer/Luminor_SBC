const paths = {
  overview: "M3 3h7v9H3z M14 3h7v5h-7z M3 16h7v5H3z M14 12h7v9h-7z",
  calls: "M5 3h4l2 5-3 2a16 16 0 0 0 6 6l2-3 5 2v4q0 2-3 2C10 20 4 14 3 6q0-3 2-3Z",
  network: "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
  voip: "M3 6h18M3 12h18M3 18h18M8 4v4m8 2v4m-5 2v4",
  "voip-profiles": "M6 3h10l3 3v15H6zM15 3v5h4M9 12h7m-7 4h7",
  "sip-listeners": "M3 5h18v10H3zM7 9h.01m4 0h.01m4 0h2M7 19h10m-5-4v4",
  configuration: "M3 4h18v6H3z M3 14h18v6H3z M6 7h1m-1 10h1 M15 7h3m-3 10h3",
  routing: "M4 18h4c6 0 3-12 9-12h4m-4-4 4 4-4 4M4 6h3l2 2m5 8 2 2h5m-4-4 4 4-4 4",
  simulation: "M5 3v18l15-9Z",
  ladder: "M5 3v18M19 3v18M8 7h8l-3-3M16 12H8l3-3M8 17h8l-3-3",
  health: "M2 12h5l3-9 4 18 3-9h5",
  "health-check": "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0m5 0 3 3 5-6",
  "health-alert": "M12 3 2 20h20L12 3Zm0 6v4m0 3h.01",
  media: "M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4",
  resources: "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  reports: "M4 3v17h17M9 16V9m5 7V5m5 11v-4",
  "packet-capture": "M9 4H4v5m0 6v5h5m6 0h5v-5m0-6V4h-5M2 12h6l2-4 4 8 2-4h6",
  history: "M3 5v5h5M3 10a9 9 0 1 1 1 7M12 7v6l4 2",
  wizard: "M4 20 15 9l-3-3L1 17Zm14-18v6m-3-3h6m-3 9v6m-3-3h6M6 2v4M4 4h4",
  users: "M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM2 21v-2q0-4 7-4t7 4v2M17 5q5 3 0 6m1 4q4 1 4 5",
  settings: "M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zM13 14h4v6h-4z",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 4 3q-1 .5-1 2m0 3v.2",
  toggle: "M3 4h18v16H3zM9 4v16",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  refresh: "M20 4v6h-6M4 20v-6h6M4 10a8 8 0 0 1 15-2m1 6a8 8 0 0 1-15 2",
  exit: "M10 4H4v16h6M9 12h12m-5-5 5 5-5 5",
  traffic: "M7 20V4L3 8m4-4 4 4m6-4v16l4-4m-4 4-4-4",
};

export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg aria-hidden="true" className="v2-icon" viewBox="0 0 24 24" width="18" height="18"
    fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d={paths[name]} />
  </svg>;
}
