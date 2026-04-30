/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        bg: "#07080f",
        surface: "#0e1018",
        surface2: "#161820",
        surface3: "#1e2030",
        border: "#252738",
        border2: "#2e3048",
        accent: "#f0a500",
        "accent-dim": "rgba(240,165,0,0.12)",
        text1: "#e2e4f0",
        text2: "#8890b0",
        text3: "#555870",
        success: "#4ade80",
        warning: "#fb923c",
        error: "#f87171",
        purple: "#818cf8",
      },
      fontFamily: {
        display: ["Syne", "sans-serif"],
        mono: ["IBM Plex Mono", "monospace"],
        body: ["DM Sans", "sans-serif"],
      },
    },
  },
  plugins: [],
};
