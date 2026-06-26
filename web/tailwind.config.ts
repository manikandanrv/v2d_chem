import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Voice2Data brand palette — deep indigo (V2D primary) with a
        // warm gold accent, reads well in both factory-floor lighting
        // and admin desktop monitors.
        brand: {
          50: "#eef1ff",
          100: "#dbe2ff",
          200: "#b9c3ff",
          300: "#8e9bff",
          400: "#6671ff",
          500: "#4a4ef5",
          600: "#3a36d8",
          700: "#2f2bb0",
          800: "#262590",
          900: "#1f2272",
        },
        accent: {
          400: "#f5b94a",
          500: "#e6a533",
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
